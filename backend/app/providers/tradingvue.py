from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from ..config import Settings
from .eastmoney import DataFetchError, _clean_rows, _merge_rows

# TradingVue (交易无忧) public chart endpoint.
#   exchange = "X"     (spot FX / metals feed shown as 黄金现货/美元)
#   code     = "GOLD"  -> 黄金现货/美元 (XAUUSD spot)
#   period   = 5 + type=min -> 5-minute bars
# Bar timestamps are in the exchange timezone Europe/Athens (UTC+2 in winter,
# UTC+3 in summer DST); they are converted to Beijing wall time so the rest of
# the workbench (which expects Beijing natural-day keys) needs no changes.
KLINE_HOST = "mkt.tradingvue.com"
KLINE_PATH = "/v1/X/other/spechisperiodkline"
KLINE_URL = f"https://{KLINE_HOST}{KLINE_PATH}"
EXCHANGE = "X"
SYMBOL = "GOLD"
PROVIDER_NAME = "TradingVue"
SYMBOL_NAME = "黄金现货/美元"

STORE_FILE = "tradingvue_X_GOLD_5m_local.json"
FULL_BARS = 1500          # ~5.4 trading days, enough for the last 3 sessions
RANGE_PRE_BUFFER = timedelta(days=1)   # extra history to warm up indicators
RANGE_POST_BUFFER = timedelta(minutes=15)
MAX_DELTA_BARS = 288      # one day of 5m bars, caps catch-up requests
MIN_DELTA_BARS = 6
DELTA_OVERLAP_BARS = 3    # re-fetch a few bars to refresh the in-progress bar
NO_CHANGE_BACKOFF = (300, 900, 1800)
FAILURE_BACKOFF = (60, 180, 300, 600, 900)

BEIJING_TZ = ZoneInfo("Asia/Shanghai")
ATHENS_TZ = ZoneInfo("Europe/Athens")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.tradingvue.com/",
    "Origin": "https://www.tradingvue.com",
    "Accept": "application/json, text/plain, */*",
}
SELECT_FIELDS = "date,open,high,low,close,volume,tradeDay"


def _now_iso(now: datetime | None = None) -> str:
    dt = now or datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(text: Any) -> datetime | None:
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _tv_time_to_beijing(text: Any) -> str | None:
    """Convert TradingVue's ``YYYYMMDDHHMMSS`` Athens wall time to Beijing time."""
    raw = str(text).strip()
    parsed: datetime | None = None
    for fmt, size in (("%Y%m%d%H%M%S", 14), ("%Y%m%d%H%M", 12)):
        if len(raw) < size:
            continue
        try:
            parsed = datetime.strptime(raw[:size], fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        return None
    athens = parsed.replace(tzinfo=ATHENS_TZ)
    return athens.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M")


def _parse_payload(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not isinstance(payload, dict):
        raise DataFetchError("TradingVue 返回内容不是 JSON 对象", "DATA_INVALID_RESPONSE")
    code = payload.get("code")
    if code not in (200, "200", 0, "0", None):
        raise DataFetchError(
            f"TradingVue 接口返回错误 code={code}：{str(payload.get('message') or '')[:120]}",
            "DATA_SOURCE_ERROR",
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise DataFetchError("TradingVue 返回缺少 data", "DATA_INVALID_RESPONSE")
    kline = data.get("kline")
    if not isinstance(kline, list) or not kline:
        raise DataFetchError("TradingVue 未返回 K 线数据（data.kline 为空）", "DATA_EMPTY")

    rows: list[dict[str, Any]] = []
    skipped = 0
    for item in kline:
        if not isinstance(item, (list, tuple)) or len(item) < 6:
            skipped += 1
            continue
        time_key = _tv_time_to_beijing(item[0])
        if time_key is None:
            skipped += 1
            continue
        try:
            open_ = float(item[1])
            high = float(item[2])
            low = float(item[3])
            close = float(item[4])
            volume = float(item[5] or 0.0)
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
        rows.append(
            {
                "time": time_key,
                "open": round(open_, 2),
                "high": round(high, 2),
                "low": round(low, 2),
                "close": round(close, 2),
                "volume": round(volume, 2),
            }
        )
    if not rows:
        raise DataFetchError("TradingVue K 线字段解析失败", "DATA_PARSE_ERROR")

    rows.sort(key=lambda r: r["time"])
    meta = {
        "provider": PROVIDER_NAME,
        "exchange": EXCHANGE,
        "code": data.get("code") or SYMBOL,
        "name": SYMBOL_NAME,
        "decimal": 2,
        "total": data.get("total"),
        "systime": data.get("systime"),
        "source_timezone": "Europe/Athens",
        "skipped_bars": skipped,
        "bar_count": len(rows),
    }
    return rows, meta


def _request_params(limit: int) -> dict[str, str]:
    return {
        "select": SELECT_FIELDS,
        "period": "5",
        "code": SYMBOL,
        "type": "min",
        "exempt": "0",
        "dtbeocflag": "open",
        "begin": f"-{int(limit)}",
    }


def _athens_wall(dt_utc: datetime) -> str:
    """UTC instant -> exchange wall-clock token accepted by TradingVue range params."""
    return dt_utc.astimezone(ATHENS_TZ).strftime("%Y%m%d%H%M%S")


def _beijing_key(dt_utc: datetime) -> str:
    return dt_utc.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M")


def _range_params(start_utc: datetime, end_utc: datetime) -> dict[str, str]:
    return {
        "select": SELECT_FIELDS,
        "period": "5",
        "code": SYMBOL,
        "type": "min",
        "exempt": "0",
        "dtbeocflag": "open",
        "begin": _athens_wall(start_utc),
        "end": _athens_wall(end_utc),
    }


def _http_get_json(params: dict[str, Any], timeout: float = 12.0) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=timeout, headers=HEADERS, follow_redirects=True) as client:
            resp = client.get(KLINE_URL, params=params)
    except Exception as exc:  # noqa: BLE001
        raise DataFetchError(
            f"TradingVue 接口网络失败：{type(exc).__name__}: {str(exc)[:120]}",
            "DATA_NETWORK_ERROR",
        ) from exc
    if resp.status_code != 200:
        raise DataFetchError(f"TradingVue 接口 HTTP {resp.status_code}", "DATA_HTTP_ERROR")
    try:
        return resp.json()
    except ValueError as exc:
        raise DataFetchError("TradingVue 返回内容不是合法 JSON", "DATA_INVALID_RESPONSE") from exc


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Local 5-minute bar store (local-first, incremental sync)
# ---------------------------------------------------------------------------
def _store_path(settings: Settings) -> Path:
    return settings.cache_dir / STORE_FILE


def _read_store(path: Path) -> dict[str, Any] | None:
    try:
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        rows = _clean_rows(data.get("rows") or [])
        if not rows:
            return None
        return {
            "version": 1,
            "origin_mode": data.get("origin_mode") or "tradingvue_5m",
            "fetched_at": data.get("fetched_at") or _now_iso(),
            "last_attempt_at": data.get("last_attempt_at"),
            "next_check_at": data.get("next_check_at"),
            "no_change_streak": int(data.get("no_change_streak") or 0),
            "failure_streak": int(data.get("failure_streak") or 0),
            "meta": dict(data.get("meta") or {}),
            "rows": rows,
        }
    except (OSError, ValueError, TypeError):
        return None


def _save_store(settings: Settings, store: dict[str, Any]) -> None:
    _write_json(_store_path(settings), store)


def _bar_close_utc(row: dict[str, Any], settings: Settings) -> datetime:
    """UTC instant when the given Beijing wall-time bar finishes."""
    naive = datetime.strptime(str(row["time"]), "%Y-%m-%d %H:%M")
    return (naive.replace(tzinfo=BEIJING_TZ) + timedelta(minutes=settings.interval_minutes)).astimezone(timezone.utc)


def _next_check_from(rows: list[dict[str, Any]], now_utc: datetime, settings: Settings) -> datetime:
    boundary = _bar_close_utc(rows[-1], settings) + timedelta(seconds=10)
    return max(boundary, now_utc + timedelta(seconds=10))


def _new_store(
    rows: list[dict[str, Any]],
    meta: dict[str, Any] | None,
    now_utc: datetime,
    settings: Settings,
) -> dict[str, Any]:
    clean_meta = {
        k: v
        for k, v in (meta or {}).items()
        if k not in {"fetch_mode", "endpoint", "cache_file", "bar_count"}
    }
    return {
        "version": 1,
        "origin_mode": "tradingvue_5m",
        "fetched_at": _now_iso(now_utc),
        "last_attempt_at": _now_iso(now_utc),
        "next_check_at": _now_iso(_next_check_from(rows, now_utc, settings)),
        "no_change_streak": 0,
        "failure_streak": 0,
        "meta": clean_meta,
        "rows": rows,
    }


def _retry_after_seconds(store: dict[str, Any], now_utc: datetime) -> int:
    next_check = _parse_iso(store.get("next_check_at"))
    if next_check is None:
        return 0
    return max(0, int((next_check - now_utc).total_seconds()))


def _local_result(
    store: dict[str, Any],
    cache_reason: str,
    now_utc: datetime,
    errors: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = store["rows"]
    meta: dict[str, Any] = dict(store.get("meta") or {})
    meta.update(
        {
            "provider": PROVIDER_NAME,
            "fetch_mode": "local_cache",
            "origin_mode": store.get("origin_mode"),
            "sync_mode": "local_only",
            "cache_reason": cache_reason,
            "local_bar_count": len(rows),
            "local_updated_at": store.get("fetched_at"),
            "local_last_bar": rows[-1]["time"] if rows else None,
            "next_check_at": store.get("next_check_at"),
            "retry_after_seconds": _retry_after_seconds(store, now_utc),
            "failure_streak": int(store.get("failure_streak") or 0),
            "no_change_streak": int(store.get("no_change_streak") or 0),
        }
    )
    if extra:
        meta.update(extra)
    return rows, {
        "from_cache": True,
        "cache_reason": cache_reason,
        "fetched_at": store.get("fetched_at") or _now_iso(now_utc),
        "meta": meta,
        "errors": list(errors or []),
    }


def _store_meta_update(store: dict[str, Any], new_meta: dict[str, Any]) -> None:
    merged = dict(store.get("meta") or {})
    for key, value in (new_meta or {}).items():
        if value is not None and key not in {"bar_count", "skipped_bars"}:
            merged[key] = value
    store["meta"] = merged


def _fetch_tradingvue_range(
    settings: Settings,
    start_utc: datetime,
    end_utc: datetime,
    now_utc: datetime,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Pull an explicit historical window with a one-day warm-up prefix."""
    start_utc = start_utc.astimezone(timezone.utc)
    end_utc = end_utc.astimezone(timezone.utc)
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    store = _read_store(_store_path(settings))
    errors: list[str] = []

    warmup_start = start_utc - RANGE_PRE_BUFFER
    range_start_bj = _beijing_key(start_utc)
    range_end_bj = _beijing_key(end_utc)
    warmup_bj = _beijing_key(warmup_start)

    def _slice(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        in_range = [r for r in rows if range_start_bj <= str(r["time"]) <= range_end_bj]
        out = [r for r in rows if warmup_bj <= str(r["time"]) <= range_end_bj]
        return out, in_range

    def _cache_result() -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
        if not (store and store["rows"]):
            return None
        out_rows, range_rows = _slice(store["rows"])
        if not range_rows:
            return None
        meta = dict(store.get("meta") or {})
        meta.update(
            {
                "provider": PROVIDER_NAME,
                "fetch_mode": "tradingvue_5m",
                "origin_mode": store.get("origin_mode"),
                "sync_mode": "range_cache",
                "cache_reason": "network_error",
                "endpoint": KLINE_PATH,
                "range_requested": {"start_utc": start_utc.isoformat(), "end_utc": end_utc.isoformat()},
                "range_bars": len(range_rows),
                "warmup_bars": len(out_rows) - len(range_rows),
                "local_bar_count": len(store["rows"]),
                "local_updated_at": store.get("fetched_at"),
                "note": "所选时间范围的请求失败或处于退避期，已使用本地已保存的同区间 K 线",
            }
        )
        return out_rows, {
            "from_cache": True,
            "cache_reason": "network_error",
            "fetched_at": store.get("fetched_at") or _now_iso(now_utc),
            "meta": meta,
            "errors": list(errors),
        }

    try:
        params = _range_params(warmup_start - RANGE_POST_BUFFER, end_utc + RANGE_POST_BUFFER)
        payload = _http_get_json(params)
        raw_rows, tv_meta = _parse_payload(payload)
        rows = _clean_rows(raw_rows)
        out_rows, range_rows = _slice(rows)
        if not range_rows:
            raise DataFetchError("所选时间范围内没有 TradingVue K 线数据（可能处于休市时段）", "DATA_EMPTY_RANGE")
        fetched_at = _now_iso(now_utc)
        if store and store["rows"]:
            merged, added, updated = _merge_rows(store["rows"], rows)
            store["rows"] = merged
            _store_meta_update(store, tv_meta)
            store["fetched_at"] = fetched_at
            store["last_attempt_at"] = fetched_at
            store["failure_streak"] = 0
            origin_mode = store.get("origin_mode")
        else:
            store = _new_store(out_rows, tv_meta, now_utc, settings)
            store["origin_mode"] = "range_only"
            store["next_check_at"] = None
            added, updated = len(out_rows), 0
            origin_mode = "range_only"
        _save_store(settings, store)
        _write_json(
            settings.cache_dir / "tradingvue_X_GOLD_5m_range_last_response.json",
            {
                "fetched_at": fetched_at,
                "request": params,
                "meta": {**tv_meta, "fetch_mode": "tradingvue_5m_range"},
                "payload": payload,
            },
        )
        meta = {
            **store.get("meta", {}),
            "provider": PROVIDER_NAME,
            "fetch_mode": "tradingvue_5m",
            "origin_mode": origin_mode,
            "sync_mode": "range",
            "cache_reason": None,
            "endpoint": KLINE_PATH,
            "range_requested": {"start_utc": start_utc.isoformat(), "end_utc": end_utc.isoformat()},
            "range_request": {"begin": params["begin"], "end": params["end"]},
            "bars_received": len(rows),
            "range_bars": len(range_rows),
            "warmup_bars": len(out_rows) - len(range_rows),
            "bars_added": added,
            "bars_updated": updated,
            "local_bar_count": len(store["rows"]),
            "local_updated_at": fetched_at,
            "local_last_bar": store["rows"][-1]["time"] if store["rows"] else None,
            "next_check_at": store.get("next_check_at"),
        }
        return out_rows, {
            "from_cache": False,
            "cache_reason": None,
            "fetched_at": fetched_at,
            "meta": meta,
            "errors": errors,
        }
    except Exception as exc:  # noqa: BLE001
        error_text = f"{type(exc).__name__}: {str(exc)[:180]}"
        errors.append(f"TradingVue 指定区间请求失败: {error_text}")
        cached = _cache_result()
        if cached is not None:
            return cached
        code = "DATA_EMPTY_RANGE" if isinstance(exc, DataFetchError) and exc.code == "DATA_EMPTY_RANGE" else "DATA_FETCH_FAILED"
        raise DataFetchError(
            f"无法抓取所选时间范围（北京时间 {range_start_bj} ~ {range_end_bj}）：{error_text}",
            code,
        ) from exc


def fetch_tradingvue_klines(
    settings: Settings,
    force_refresh: bool = False,
    now: datetime | None = None,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch XAUUSD 5-minute bars from TradingVue (X:GOLD) with local-first sync.

    When ``start_utc`` and ``end_utc`` are given, a historical window is pulled
    directly from TradingVue using ``begin``/``end`` exchange-wall-clock tokens;
    a one-day warm-up prefix is included (and merged into the local store) but
    the workbench only displays the requested range.
    
    1. First success (or ``force_refresh``): pull the latest ``FULL_BARS`` bars
       and save them to ``data/cache/tradingvue_X_GOLD_5m_local.json``.
    2. Later calls: only request the missing tail (``begin=-N``), merge it into
       the local store, and return the merged series.
    3. Skip the network entirely when the newest local bar has not closed yet or
       a backoff window is still active.
    4. On failure, return the locally saved bars with a failure backoff instead
       of failing the whole refresh (only raise when no local store exists).
    """
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if start_utc is not None and end_utc is not None:
        return _fetch_tradingvue_range(settings, start_utc, end_utc, now_utc)
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    store = _read_store(_store_path(settings))
    errors: list[str] = []

    if store and store["rows"] and not force_refresh and store.get("origin_mode") != "range_only":
        rows = store["rows"]
        last_time = str(rows[-1]["time"])
        last_beijing = datetime.strptime(last_time, "%Y-%m-%d %H:%M").replace(tzinfo=BEIJING_TZ)
        boundary = last_beijing + timedelta(minutes=settings.interval_minutes)
        next_check = _parse_iso(store.get("next_check_at"))

        if now_utc < boundary:
            return _local_result(
                store,
                "up_to_date",
                now_utc,
                extra={"note": "最新一根 K 线尚未收盘，本地数据已是最新，未请求 TradingVue"},
            )

        if next_check and now_utc < next_check:
            if store.get("failure_streak"):
                return _local_result(
                    store,
                    "network_error",
                    now_utc,
                    extra={"note": "处于失败退避期，未重复请求 TradingVue"},
                )
            return _local_result(
                store,
                "up_to_date",
                now_utc,
                extra={"note": "上次检查后暂无新 K 线，处于检查间隔内，未请求 TradingVue"},
            )

        missing = max(1, int((now_utc - last_beijing).total_seconds() // (settings.interval_minutes * 60)))
        delta_bars = max(MIN_DELTA_BARS, min(missing + DELTA_OVERLAP_BARS, MAX_DELTA_BARS))
        try:
            payload = _http_get_json(_request_params(delta_bars))
            delta_rows, tick_meta = _parse_payload(payload)
            merged, added, updated = _merge_rows(rows, delta_rows)
            fetched_at = _now_iso(now_utc)
            store["rows"] = merged
            _store_meta_update(store, tick_meta)
            store["fetched_at"] = fetched_at
            store["last_attempt_at"] = fetched_at
            store["failure_streak"] = 0
            if added + updated == 0:
                streak = int(store.get("no_change_streak") or 0) + 1
                store["no_change_streak"] = streak
                backoff = NO_CHANGE_BACKOFF[min(streak - 1, len(NO_CHANGE_BACKOFF) - 1)]
                store["next_check_at"] = _now_iso(now_utc + timedelta(seconds=backoff))
            else:
                store["no_change_streak"] = 0
                store["next_check_at"] = _now_iso(_next_check_from(merged, now_utc, settings))
            _save_store(settings, store)
            meta = {
                **store.get("meta", {}),
                "provider": PROVIDER_NAME,
                "fetch_mode": "tradingvue_5m",
                "origin_mode": store.get("origin_mode"),
                "sync_mode": "incremental",
                "cache_reason": None,
                "endpoint": KLINE_PATH,
                "delta_requested": delta_bars,
                "delta_received": len(delta_rows),
                "bars_added": added,
                "bars_updated": updated,
                "local_bar_count": len(merged),
                "local_updated_at": fetched_at,
                "local_last_bar": merged[-1]["time"],
                "next_check_at": store["next_check_at"],
            }
            return merged, {
                "from_cache": False,
                "cache_reason": None,
                "fetched_at": fetched_at,
                "meta": meta,
                "errors": errors,
            }
        except Exception as exc:  # noqa: BLE001
            error_text = f"{type(exc).__name__}: {str(exc)[:180]}"
            errors.append(f"TradingVue 5 分钟 K 线增量请求(begin=-{delta_bars})失败: {error_text}")
            streak = int(store.get("failure_streak") or 0) + 1
            store["failure_streak"] = streak
            store["last_attempt_at"] = _now_iso(now_utc)
            backoff = FAILURE_BACKOFF[min(streak - 1, len(FAILURE_BACKOFF) - 1)]
            store["next_check_at"] = _now_iso(now_utc + timedelta(seconds=backoff))
            _save_store(settings, store)
            return _local_result(
                store,
                "network_error",
                now_utc,
                errors=errors,
                extra={
                    "retry_after_seconds": backoff,
                    "delta_requested": delta_bars,
                    "last_error": error_text,
                },
            )

    # ---------------- full pull: first fetch, or explicit force refresh ----------------
    try:
        payload = _http_get_json(_request_params(FULL_BARS))
        raw_rows, tv_meta = _parse_payload(payload)
        rows = _clean_rows(raw_rows)
        fetched_at = _now_iso(now_utc)
        _write_json(
            settings.cache_dir / "tradingvue_X_GOLD_5m_last_response.json",
            {
                "fetched_at": fetched_at,
                "request": {k: v for k, v in _request_params(FULL_BARS).items()},
                "meta": {**tv_meta, "fetch_mode": "tradingvue_5m"},
                "payload": payload,
            },
        )
        store = _new_store(rows, tv_meta, now_utc, settings)
        _save_store(settings, store)
        meta = {
            **store["meta"],
            "provider": PROVIDER_NAME,
            "fetch_mode": "tradingvue_5m",
            "origin_mode": "tradingvue_5m",
            "sync_mode": "full",
            "cache_reason": None,
            "endpoint": KLINE_PATH,
            "delta_requested": FULL_BARS,
            "delta_received": len(rows),
            "bars_added": len(rows),
            "bars_updated": 0,
            "local_bar_count": len(rows),
            "local_updated_at": fetched_at,
            "local_last_bar": rows[-1]["time"],
            "next_check_at": store["next_check_at"],
        }
        return rows, {
            "from_cache": False,
            "cache_reason": None,
            "fetched_at": fetched_at,
            "meta": meta,
            "errors": errors,
        }
    except Exception as exc:  # noqa: BLE001
        error_text = f"{type(exc).__name__}: {str(exc)[:200]}"
        errors.append(f"TradingVue 5 分钟 K 线全量请求(begin=-{FULL_BARS})失败: {error_text}")

    if store and store["rows"]:
        streak = int(store.get("failure_streak") or 0) + 1
        store["failure_streak"] = streak
        store["last_attempt_at"] = _now_iso(now_utc)
        backoff = FAILURE_BACKOFF[min(streak - 1, len(FAILURE_BACKOFF) - 1)]
        store["next_check_at"] = _now_iso(now_utc + timedelta(seconds=backoff))
        _save_store(settings, store)
        return _local_result(
            store,
            "network_error",
            now_utc,
            errors=errors,
            extra={"retry_after_seconds": backoff, "last_error": error_text},
        )

    raise DataFetchError(
        "无法访问 TradingVue 行情接口，且本地没有可用缓存。"
        f" 错误详情：{'；'.join(errors[-2:])}",
        "DATA_FETCH_FAILED",
    )
