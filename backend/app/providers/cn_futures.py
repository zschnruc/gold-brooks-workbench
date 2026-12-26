"""Chinese futures 5-minute K-line provider (Sina Finance futures endpoint).

Sina's ``InnerFuturesNewService.getFewMinLine`` returns a JSONP array of the most
recent ~1023 five-minute bars for a continuous main contract (``AU0``, ``RB0``,
``IF0`` …) or a specific contract month (``RB2605``).  Timestamps are Beijing
wall time; night-session bars after midnight keep the natural Beijing date.  The
feed occasionally appends a placeholder bar dated at the next trading day's
00:00, which is filtered out because it lies in the future.

Each symbol keeps its own local JSON store.  Every manual refresh merges the
incoming window into that store, so history keeps accumulating across refreshes
and a failed network request can still be served from the local cache.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from ..config import Settings
from .eastmoney import DataFetchError

SINA_FEW_MIN_URL = (
    "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
    "var%20_=/InnerFuturesNewService.getFewMinLine"
)
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
RANGE_PRE_BUFFER = timedelta(days=1)
RANGE_POST_BUFFER = timedelta(minutes=15)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://finance.sina.com.cn/",
    "Accept": "*/*",
}

_SAFE_SYMBOL_RE = re.compile(r"[^A-Za-z0-9_]")


def _now_iso(now: datetime | None = None) -> str:
    dt = now or datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _beijing_key(dt_utc: datetime) -> str:
    return dt_utc.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M")


def _store_path(settings: Settings) -> Path:
    safe = _SAFE_SYMBOL_RE.sub("_", settings.symbol or "UNKNOWN")
    return settings.cache_dir / f"sina_futures_{safe}_5m_local.json"


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------
def parse_sina_jsonp(text: str) -> list[Any]:
    """Extract the JSON array from Sina's JSONP wrapper."""
    if not text or not text.strip():
        raise DataFetchError("新浪期货接口返回空响应", "DATA_EMPTY")
    start = text.find("(")
    end = text.rfind(")")
    if start < 0 or end <= start:
        raise DataFetchError("新浪期货接口返回格式异常（非 JSONP）", "DATA_INVALID_RESPONSE")
    try:
        data = json.loads(text[start + 1 : end])
    except json.JSONDecodeError as exc:
        raise DataFetchError("新浪期货接口返回内容无法解析为 JSON", "DATA_INVALID_RESPONSE") from exc
    if not isinstance(data, list):
        raise DataFetchError("新浪期货接口返回结构异常", "DATA_INVALID_RESPONSE")
    return data


def _parse_row_time(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if len(raw) < 16:
        return None
    try:
        dt = datetime.strptime(raw[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    return dt.replace(tzinfo=BEIJING_TZ).astimezone(timezone.utc)


def normalize_sina_rows(
    items: list[Any],
    *,
    now: datetime | None = None,
    interval_minutes: int = 5,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate Sina rows and turn them into workbench raw rows (Beijing time keys)."""
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    # The feed labels the latest (in-progress) bar with its closing time, so
    # allow a small forward tolerance; anything further ahead is a placeholder.
    latest_allowed = now_utc + timedelta(minutes=max(interval_minutes, 5))
    by_time: dict[str, dict[str, Any]] = {}
    skipped = 0
    future_skipped = 0
    duplicates = 0

    for item in items:
        if not isinstance(item, dict):
            skipped += 1
            continue
        time_key = str(item.get("d") or "").strip()[:16]
        ts_utc = _parse_row_time(time_key)
        if ts_utc is None:
            skipped += 1
            continue
        if ts_utc > latest_allowed:
            future_skipped += 1
            continue
        try:
            open_ = float(item.get("o"))
            high = float(item.get("h"))
            low = float(item.get("l"))
            close = float(item.get("c"))
            volume = float(item.get("v") or 0.0)
        except (TypeError, ValueError):
            skipped += 1
            continue
        if not all(math.isfinite(v) and v > 0 for v in (open_, high, low, close)):
            skipped += 1
            continue
        eps = 1e-6
        if low > min(open_, close) + eps or high < max(open_, close) - eps or low > high + eps:
            skipped += 1
            continue
        if time_key in by_time:
            duplicates += 1
        by_time[time_key] = {
            "time": time_key,
            "open": round(open_, 2),
            "high": round(high, 2),
            "low": round(low, 2),
            "close": round(close, 2),
            "volume": round(volume, 2) if math.isfinite(volume) and volume >= 0 else 0.0,
        }

    rows = [by_time[k] for k in sorted(by_time)]
    stats = {
        "received": len(items),
        "parsed": len(rows),
        "skipped": skipped,
        "future_skipped": future_skipped,
        "duplicates": duplicates,
    }
    return rows, stats


# ---------------------------------------------------------------------------
# Local store
# ---------------------------------------------------------------------------
def _load_store(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        return None
    return data


def _save_store(path: Path, store: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        # A failed local cache write must not fail an otherwise good fetch.
        pass


def merge_rows(
    old_rows: list[dict[str, Any]], new_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int, int]:
    """Merge rows by Beijing time key; newer rows win. Returns (rows, added, updated)."""
    merged: dict[str, dict[str, Any]] = {}
    for row in old_rows:
        key = str(row.get("time") or "")
        if key:
            merged[key] = row
    added = 0
    updated = 0
    for row in new_rows:
        key = str(row.get("time") or "")
        if not key:
            continue
        old = merged.get(key)
        if old is None:
            added += 1
        elif any(old.get(f) != row.get(f) for f in ("open", "high", "low", "close", "volume")):
            updated += 1
        merged[key] = row
    rows = [merged[k] for k in sorted(merged)]
    return rows, added, updated


# ---------------------------------------------------------------------------
# Range slicing
# ---------------------------------------------------------------------------
def _available_text(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "无可用数据"
    return f"{rows[0]['time']} ~ {rows[-1]['time']}"


def slice_rows_for_range(
    rows: list[dict[str, Any]], start_utc: datetime, end_utc: datetime, label: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (rows with 1-day warm-up prefix, rows inside the requested range)."""
    warmup_key = _beijing_key(start_utc - RANGE_PRE_BUFFER)
    start_key = _beijing_key(start_utc)
    end_key = _beijing_key(end_utc)
    in_range = [r for r in rows if start_key <= str(r.get("time")) <= end_key]
    if not in_range:
        raise DataFetchError(
            f"{label} 5 分钟数据仅覆盖 {_available_text(rows)}（共 {len(rows)} 根），未覆盖所选区间 "
            f"北京时间 {start_key} ~ {end_key}；请缩短时间范围，或先刷新累积本地历史后重试",
            "DATA_RANGE_UNAVAILABLE",
        )
    with_warmup = [r for r in rows if warmup_key <= str(r.get("time")) <= end_key]
    return with_warmup, in_range


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------
def _fetch_sina_rows(symbol: str) -> list[Any]:
    try:
        resp = httpx.get(
            SINA_FEW_MIN_URL,
            params={"symbol": symbol, "type": "5"},
            headers=HEADERS,
            timeout=12.0,
        )
    except httpx.HTTPError as exc:
        raise DataFetchError(f"新浪期货接口网络请求失败：{exc}", "DATA_SOURCE_ERROR") from exc
    if resp.status_code >= 400:
        raise DataFetchError(f"新浪期货接口返回 HTTP {resp.status_code}", "DATA_SOURCE_ERROR")
    return parse_sina_jsonp(resp.text)


def fetch_cn_futures_klines(
    settings: Settings,
    force_refresh: bool = False,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch Chinese futures 5m rows, merging into the per-symbol local store."""
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    label = f"{settings.symbol}（{settings.exchange}）" if settings.exchange else settings.symbol
    sina_symbol = settings.sina_symbol or settings.symbol
    path = _store_path(settings)
    store = _load_store(path)
    old_rows: list[dict[str, Any]] = list(store.get("rows") or []) if store else []
    old_updated_at = store.get("updated_at") if store else None
    errors: list[str] = []
    stats: dict[str, Any] = {}
    fetched_rows: list[dict[str, Any]] | None = None
    from_cache = False
    cache_reason: str | None = None
    sync_mode = "sina_full"

    try:
        items = _fetch_sina_rows(sina_symbol)
        fetched_rows, stats = normalize_sina_rows(
            items, now=now_utc, interval_minutes=settings.interval_minutes
        )
        if not fetched_rows:
            raise DataFetchError(f"新浪期货 {sina_symbol} 未返回有效的 5 分钟 K 线", "DATA_EMPTY")
    except DataFetchError as exc:
        errors.append(f"{exc.code}: {str(exc.message)[:200]}")
        fetched_rows = None

    if fetched_rows is None:
        if not old_rows:
            reason = errors[0] if errors else "未知错误"
            raise DataFetchError(
                f"无法抓取 {label} 5 分钟 K 线：新浪期货接口不可用（{reason}）",
                "DATA_FETCH_FAILED",
            )
        rows = old_rows
        from_cache = True
        cache_reason = "network_error"
        sync_mode = "local_only"
        updated_at = str(old_updated_at or _now_iso(now_utc))
        added = 0
        updated = 0
    else:
        rows, added, updated = merge_rows(old_rows, fetched_rows)
        updated_at = _now_iso(now_utc)
        sync_mode = "sina_full"
        store_payload = {
            "symbol": settings.symbol,
            "sina_symbol": sina_symbol,
            "source": "sina_futures",
            "updated_at": updated_at,
            "rows": rows,
            "meta": {
                "bars_total": len(rows),
                "last_batch": stats,
                "price_decimals": settings.price_decimals,
            },
        }
        _save_store(path, store_payload)

    in_range: list[dict[str, Any]] | None = None
    if start_utc is not None and end_utc is not None:
        rows_out, in_range = slice_rows_for_range(rows, start_utc, end_utc, label)
        sync_mode = "range_cache" if from_cache else "range"
    else:
        rows_out = rows

    meta: dict[str, Any] = {
        "source": "sina_futures",
        "provider": "sina_futures",
        "symbol": settings.symbol,
        "sina_symbol": sina_symbol,
        "exchange": settings.exchange,
        "from_cache": from_cache,
        "fetched_at": updated_at,
        "cache_reason": cache_reason,
        "errors": errors,
        "meta": {
            "fetch_mode": "sina_futures_5m",
            "sync_mode": sync_mode,
            "bars_total": len(rows),
            "bars_added": added,
            "bars_updated": updated,
            "bars_returned": len(rows_out),
            "local_updated_at": updated_at,
            "available_first": rows[0]["time"] if rows else None,
            "available_last": rows[-1]["time"] if rows else None,
            "future_skipped": stats.get("future_skipped", 0),
            "skipped_bars": stats.get("skipped", 0),
        },
    }
    if start_utc is not None and end_utc is not None and in_range is not None:
        meta["meta"]["range_request"] = {
            "start_bj": _beijing_key(start_utc),
            "end_bj": _beijing_key(end_utc),
        }
        meta["meta"]["range_bars"] = len(in_range)
        meta["meta"]["warmup_bars"] = max(0, len(rows_out) - len(in_range))
    return rows_out, meta
