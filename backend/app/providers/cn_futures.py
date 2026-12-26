"""Chinese futures 5-minute K-line provider.

Primary candidates
    * **TradingVue futures** (``shfe`` / ``dce`` / ``zce``, 70 catalog products)
      ``GET https://mkt.tradingvue.com/v1/{exchange}/other/spechisperiodkline``
      with ``code`` = ``{product}666`` for 主连 (e.g. ``rb666``, ``m666``,
      ``SA666``) or the contract code for specific months (``rb2705``,
      ``m2705``, ``SA2705``), ``period=5&type=min``.  Tokens are Beijing
      wall-clock ``YYYYMMDDHHMMSS``, end-labelled bars (``open,high,low,close``
      order, plus ``tradeDay``).  A full pull returns the latest
      ``TRADINGVUE_FUTURES_FULL_BARS`` bars; ``begin``/``end`` tokens (strict
      bounds) pull explicit historical windows.
    * **Eastmoney futures** (all 79 catalog products incl. INE / CFFEX)
      ``GET https://push2his.eastmoney.com/api/qt/stock/kline/get`` with
      ``secid=<market>.<code>`` (e.g. ``113.rbm`` for 螺纹钢主连, ``113.rb2705``
      for a specific month, ``115.SA705`` for 郑商所, ``220.IFM`` for 中金所),
      ``klt=5&fqt=1``.  Rows are end-labelled Beijing wall-clock bars
      ``time,open,close,high,low,volume,...``; a full pull returns the latest
      ~4000 bars and ``beg``/``end`` (YYYYMMDD) can be used for date ranges.
      Requests go through the direct-IPv4 helper in
      :mod:`app.providers.eastmoney` because Eastmoney's edge aggressively
      rate-limits ordinary HTTP clients, so this source is rate-limited now and
      then.

Fallback — Sina futures 5m
    ``InnerFuturesNewService.getFewMinLine?symbol=AU0&type=5`` (JSONP).  It
    returns about 1023 rolling 5-minute bars and occasionally appends a
    future-dated placeholder bar (next trading day 00:00), which is filtered.

Chain: TradingVue futures (when configured for the symbol) → Eastmoney futures
→ Sina futures → per-symbol local store.  Each symbol keeps one local JSON
store (``cn_futures_{SYMBOL}_5m_local.json``); every refresh merges the incoming
bars into that store (``bars_added`` / ``bars_updated``) so history keeps
accumulating across sources and refreshes, and a failed refresh can still serve
the accumulated local bars.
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
from .eastmoney import DataFetchError, _https_get_json

TRADINGVUE_HOST = "mkt.tradingvue.com"
TRADINGVUE_KLINE_PATH = "/v1/{exchange}/other/spechisperiodkline"
TRADINGVUE_SELECT = "date,open,high,low,close,volume,tradeDay"
TRADINGVUE_FUTURES_FULL_BARS = 4000
TRADINGVUE_RANGE_BUFFER = timedelta(minutes=15)

EASTMONEY_HOST = "push2his.eastmoney.com"
EASTMONEY_KLINE_PATH = "/api/qt/stock/kline/get"
EASTMONEY_KLINE_UT = "fa5fd1943c7b386f172d6893dbfba10b"
EASTMONEY_KLINE_FIELDS1 = "f1,f2,f3,f4,f5,f6"
EASTMONEY_KLINE_FIELDS2 = "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
EASTMONEY_FUTURES_LMT = 5000
EASTMONEY_RANGE_LMT = 10000

SINA_FEW_MIN_URL = (
    "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
    "var%20_=/InnerFuturesNewService.getFewMinLine"
)
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
RANGE_PRE_BUFFER = timedelta(days=1)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://finance.sina.com.cn/",
    "Accept": "*/*",
}

TRADINGVUE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.tradingvue.com/",
    "Origin": "https://www.tradingvue.com",
    "Accept": "application/json, text/plain, */*",
}

_SAFE_SYMBOL_RE = re.compile(r"[^A-Za-z0-9_]")


def _now_iso(now: datetime | None = None) -> str:
    dt = now or datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _beijing_key(dt_utc: datetime) -> str:
    return dt_utc.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M")


def _store_path(settings: Settings) -> Path:
    safe = _SAFE_SYMBOL_RE.sub("_", settings.symbol or "UNKNOWN")
    return settings.cache_dir / f"cn_futures_{safe}_5m_local.json"


def _legacy_store_path(settings: Settings) -> Path:
    """v0.11.0 Sina-only store; migrated on first successful refresh."""
    safe = _SAFE_SYMBOL_RE.sub("_", settings.symbol or "UNKNOWN")
    return settings.cache_dir / f"sina_futures_{safe}_5m_local.json"


# ---------------------------------------------------------------------------
# TradingVue futures: 5m kline (shfe / dce / zce)
# ---------------------------------------------------------------------------
def parse_tradingvue_klines(
    payload: Any, *, now: datetime | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate TradingVue futures 5m klines and return Beijing-time rows."""
    if not isinstance(payload, dict):
        raise DataFetchError("TradingVue 期货返回内容不是 JSON 对象", "DATA_INVALID_RESPONSE")
    code = payload.get("code")
    if code not in (200, "200", 0, "0", None):
        raise DataFetchError(
            f"TradingVue 期货接口返回错误 code={code}：{str(payload.get('message') or '')[:120]}",
            "DATA_SOURCE_ERROR",
        )
    data = payload.get("data")
    if not isinstance(data, dict):
        raise DataFetchError("TradingVue 期货返回缺少 data", "DATA_INVALID_RESPONSE")
    kline = data.get("kline")
    if not isinstance(kline, list) or not kline:
        raise DataFetchError("TradingVue 期货未返回 5 分钟 K 线（data.kline 为空）", "DATA_EMPTY")

    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    latest_allowed = _beijing_key(now_utc + timedelta(minutes=15))
    by_time: dict[str, dict[str, Any]] = {}
    skipped = 0
    future_skipped = 0
    duplicates = 0

    for item in kline:
        if not isinstance(item, (list, tuple)) or len(item) < 6:
            skipped += 1
            continue
        raw_ts = str(item[0]).strip()
        parsed: datetime | None = None
        for fmt, size in (("%Y%m%d%H%M%S", 14), ("%Y%m%d%H%M", 12)):
            if len(raw_ts) < size:
                continue
            try:
                parsed = datetime.strptime(raw_ts[:size], fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            skipped += 1
            continue
        key = parsed.strftime("%Y-%m-%d %H:%M")
        if key > latest_allowed:
            future_skipped += 1
            continue
        try:
            # TradingVue order: date, open, high, low, close, volume, tradeDay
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
        if key in by_time:
            duplicates += 1
        by_time[key] = {
            "time": key,
            "open": round(open_, 2),
            "high": round(high, 2),
            "low": round(low, 2),
            "close": round(close, 2),
            "volume": round(volume, 2) if math.isfinite(volume) and volume >= 0 else 0.0,
        }

    rows = [by_time[k] for k in sorted(by_time)]
    if not rows:
        raise DataFetchError("TradingVue 期货 5 分钟 K 线字段解析失败", "DATA_PARSE_ERROR")
    stats = {
        "received": len(kline),
        "parsed": len(rows),
        "skipped": skipped,
        "future_skipped": future_skipped,
        "duplicates": duplicates,
        "code": data.get("code"),
        "total": data.get("total"),
        "decimal": 2,
        "fetch_mode": "tradingvue_futures_5m",
    }
    return rows, stats


def _tv_wall_token(dt_utc: datetime) -> str:
    return dt_utc.astimezone(BEIJING_TZ).strftime("%Y%m%d%H%M%S")


def _tradingvue_get_json(url: str, params: dict[str, Any], timeout: float = 15.0) -> Any:
    try:
        with httpx.Client(timeout=timeout, headers=TRADINGVUE_HEADERS, follow_redirects=True) as client:
            resp = client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise DataFetchError(
            f"TradingVue 期货接口网络请求失败：{type(exc).__name__}: {str(exc)[:120]}",
            "DATA_SOURCE_ERROR",
        ) from exc
    if resp.status_code != 200:
        raise DataFetchError(f"TradingVue 期货接口返回 HTTP {resp.status_code}", "DATA_SOURCE_ERROR")
    try:
        return resp.json()
    except ValueError as exc:
        raise DataFetchError("TradingVue 期货返回内容不是合法 JSON", "DATA_INVALID_RESPONSE") from exc


def _fetch_tradingvue_rows(
    settings: Settings,
    *,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch 5m rows from TradingVue futures (shfe / dce / zce)."""
    exchange = (getattr(settings, "tradingvue_exchange", "") or "").strip().lower()
    tv_symbol = (getattr(settings, "tradingvue_symbol", "") or "").strip()
    if not exchange or not tv_symbol:
        raise DataFetchError(
            f"{settings.symbol} 未配置 TradingVue 期货代码（将使用其他行情源）",
            "DATA_SOURCE_SKIPPED",
        )
    params: dict[str, str] = {
        "select": TRADINGVUE_SELECT,
        "period": "5",
        "code": tv_symbol,
        "type": "min",
        "exempt": "0",
        "dtbeocflag": "open",
    }
    if start_utc is not None and end_utc is not None:
        # TradingVue range tokens are strict bounds in Beijing wall time; pad a
        # day of warm-up before and 15 minutes after so boundary bars are kept.
        params["begin"] = _tv_wall_token(start_utc - RANGE_PRE_BUFFER - TRADINGVUE_RANGE_BUFFER)
        params["end"] = _tv_wall_token(end_utc + TRADINGVUE_RANGE_BUFFER)
    else:
        params["begin"] = f"-{TRADINGVUE_FUTURES_FULL_BARS}"
    url = f"https://{TRADINGVUE_HOST}" + TRADINGVUE_KLINE_PATH.format(exchange=exchange)
    payload = _tradingvue_get_json(url, params)
    rows, stats = parse_tradingvue_klines(payload, now=now)
    stats["fetch_mode"] = "tradingvue_futures_5m"
    return rows, stats


# ---------------------------------------------------------------------------
# Eastmoney futures: 5m kline
# ---------------------------------------------------------------------------
def parse_eastmoney_klines(payload: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validate Eastmoney futures 5m klines and return Beijing-time rows."""
    if not isinstance(payload, dict):
        raise DataFetchError("东方财富期货返回内容不是 JSON 对象", "DATA_INVALID_RESPONSE")
    rc = payload.get("rc")
    data = payload.get("data")
    if rc not in (0, "0", None):
        raise DataFetchError(f"东方财富期货接口返回错误码 rc={rc}", "DATA_SOURCE_ERROR")
    if not isinstance(data, dict) or not data.get("klines"):
        raise DataFetchError("东方财富期货未返回 5 分钟 K 线（data/klines 为空）", "DATA_EMPTY")

    by_time: dict[str, dict[str, Any]] = {}
    skipped = 0
    future_skipped = 0
    duplicates = 0
    now_utc = datetime.now(timezone.utc)
    latest_allowed = _beijing_key(now_utc + timedelta(minutes=15))

    for line in data["klines"]:
        parts = str(line).split(",")
        if len(parts) < 6:
            skipped += 1
            continue
        key = parts[0].strip()[:16]
        try:
            datetime.strptime(key, "%Y-%m-%d %H:%M")
        except ValueError:
            skipped += 1
            continue
        if key > latest_allowed:
            future_skipped += 1
            continue
        try:
            open_ = float(parts[1])
            close = float(parts[2])
            high = float(parts[3])
            low = float(parts[4])
            volume = float(parts[5]) if parts[5] else 0.0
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
        if key in by_time:
            duplicates += 1
        by_time[key] = {
            "time": key,
            "open": round(open_, 2),
            "high": round(high, 2),
            "low": round(low, 2),
            "close": round(close, 2),
            "volume": round(volume, 2) if math.isfinite(volume) and volume >= 0 else 0.0,
        }

    rows = [by_time[k] for k in sorted(by_time)]
    if not rows:
        raise DataFetchError("东方财富期货 5 分钟 K 线字段解析失败", "DATA_PARSE_ERROR")
    decimal = data.get("decimal")
    stats = {
        "received": len(data["klines"]),
        "parsed": len(rows),
        "skipped": skipped,
        "future_skipped": future_skipped,
        "duplicates": duplicates,
        "code": data.get("code"),
        "name": data.get("name"),
        "decimal": decimal if isinstance(decimal, int) else 2,
        "dktotal": data.get("dktotal"),
        "pre_k_price": data.get("preKPrice"),
    }
    return rows, stats


def _fetch_eastmoney_rows(
    settings: Settings,
    *,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    secid = (getattr(settings, "eastmoney_secid", "") or "").strip()
    if not secid:
        raise DataFetchError(
            f"{settings.symbol} 未配置东方财富期货代码（将尝试新浪期货备用源）",
            "DATA_SOURCE_SKIPPED",
        )
    params: dict[str, str] = {
        "secid": secid,
        "ut": EASTMONEY_KLINE_UT,
        "klt": "5",
        "fqt": "1",
        "fields1": EASTMONEY_KLINE_FIELDS1,
        "fields2": EASTMONEY_KLINE_FIELDS2,
    }
    if start_utc is not None and end_utc is not None:
        beg = (start_utc.astimezone(BEIJING_TZ).date() - timedelta(days=1)).strftime("%Y%m%d")
        end = (end_utc.astimezone(BEIJING_TZ).date() + timedelta(days=1)).strftime("%Y%m%d")
        params.update({"beg": beg, "end": end, "lmt": str(EASTMONEY_RANGE_LMT)})
    else:
        params.update({"beg": "0", "end": "20500101", "lmt": str(EASTMONEY_FUTURES_LMT)})
    payload = _https_get_json(EASTMONEY_HOST, EASTMONEY_KLINE_PATH, params, timeout=15.0)
    rows, stats = parse_eastmoney_klines(payload)
    stats["fetch_mode"] = "eastmoney_futures_kline_5m"
    return rows, stats


# ---------------------------------------------------------------------------
# Sina fallback: JSONP rolling window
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


def _fetch_sina_rows(symbol: str) -> list[Any]:
    try:
        resp = httpx.get(
            SINA_FEW_MIN_URL,
            params={"symbol": symbol, "type": "5"},
            headers=HEADERS,
            timeout=12.0,
            trust_env=False,
        )
    except httpx.HTTPError as exc:
        raise DataFetchError(f"新浪期货接口网络请求失败：{exc}", "DATA_SOURCE_ERROR") from exc
    if resp.status_code >= 400:
        raise DataFetchError(f"新浪期货接口返回 HTTP {resp.status_code}", "DATA_SOURCE_ERROR")
    return parse_sina_jsonp(resp.text)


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
def fetch_cn_futures_klines(
    settings: Settings,
    force_refresh: bool = False,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch Chinese futures 5m rows.

    Chain: TradingVue futures (if configured) → Eastmoney futures → Sina futures
    → per-symbol local store.  The first source that returns bars wins; the
    result is merged into the local store and sliced when a range was given.
    """
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    label = f"{settings.symbol}（{settings.exchange}）" if settings.exchange else settings.symbol
    sina_symbol = settings.sina_symbol or settings.symbol
    eastmoney_secid = (getattr(settings, "eastmoney_secid", "") or "").strip()
    tv_exchange = (getattr(settings, "tradingvue_exchange", "") or "").strip()
    tv_symbol = (getattr(settings, "tradingvue_symbol", "") or "").strip()
    if tv_exchange and tv_symbol:
        primary_source = "tradingvue_futures"
    elif eastmoney_secid:
        primary_source = "eastmoney_futures"
    else:
        primary_source = "sina_futures"

    path = _store_path(settings)
    legacy_path = _legacy_store_path(settings)
    store = _load_store(path)
    migrated = False
    if store is None:
        legacy = _load_store(legacy_path)
        if legacy is not None:
            store = legacy
            migrated = True
    old_rows: list[dict[str, Any]] = list(store.get("rows") or []) if store else []
    old_updated_at = store.get("updated_at") if store else None

    errors: list[str] = []
    stats: dict[str, Any] = {}
    fetched_rows: list[dict[str, Any]] | None = None
    source: str | None = None
    fetch_mode = "local_cache"
    primary_error: str | None = None

    # 1) TradingVue futures (shfe / dce / zce, 70 catalog products).
    if tv_exchange and tv_symbol:
        try:
            tv_rows, tv_stats = _fetch_tradingvue_rows(
                settings, start_utc=start_utc, end_utc=end_utc, now=now_utc
            )
            if not tv_rows:
                raise DataFetchError("TradingVue 期货未返回有效的 5 分钟 K 线", "DATA_EMPTY")
            fetched_rows, stats = tv_rows, tv_stats
            source, fetch_mode = "tradingvue_futures", "tradingvue_futures_5m"
        except DataFetchError as exc:
            message = f"{exc.code}: {str(exc.message)[:220]}"
            if primary_source == "tradingvue_futures":
                primary_error = message
            errors.append(f"TradingVue 期货：{message}")

    # 2) Eastmoney futures (all catalog products incl. INE / CFFEX).
    if fetched_rows is None:
        try:
            em_rows, em_stats = _fetch_eastmoney_rows(settings, start_utc=start_utc, end_utc=end_utc)
            if not em_rows:
                raise DataFetchError("东方财富期货未返回有效的 5 分钟 K 线", "DATA_EMPTY")
            fetched_rows, stats = em_rows, em_stats
            source, fetch_mode = "eastmoney_futures", "eastmoney_futures_kline_5m"
        except DataFetchError as exc:
            message = f"{exc.code}: {str(exc.message)[:220]}"
            if primary_source == "eastmoney_futures":
                primary_error = message
            errors.append(f"东方财富期货：{message}")

    # 3) Sina futures rolling 5m window.
    if fetched_rows is None:
        try:
            items = _fetch_sina_rows(sina_symbol)
            sina_rows, sina_stats = normalize_sina_rows(
                items, now=now_utc, interval_minutes=settings.interval_minutes
            )
            if not sina_rows:
                raise DataFetchError(f"新浪期货 {sina_symbol} 未返回有效的 5 分钟 K 线", "DATA_EMPTY")
            fetched_rows, stats = sina_rows, sina_stats
            source, fetch_mode = "sina_futures", "sina_futures_5m"
        except DataFetchError as exc:
            message = f"{exc.code}: {str(exc.message)[:220]}"
            if primary_source == "sina_futures":
                primary_error = message
            errors.append(f"新浪期货：{message}")

    from_cache = False
    cache_reason: str | None = None
    added = 0
    updated = 0
    if fetched_rows is None:
        if not old_rows:
            detail = "；".join(errors) if errors else "未知错误"
            raise DataFetchError(
                f"无法抓取 {label} 5 分钟 K 线：TradingVue 期货、东方财富期货与新浪期货均不可用，"
                f"且本地没有可用缓存（{detail}）",
                "DATA_FETCH_FAILED",
            )
        rows = old_rows
        from_cache = True
        cache_reason = "network_error"
        sync_mode = "local_only"
        source = str(store.get("source") or primary_source) if store else primary_source
        updated_at = str(old_updated_at or _now_iso(now_utc))
    else:
        rows, added, updated = merge_rows(old_rows, fetched_rows)
        updated_at = _now_iso(now_utc)
        sync_mode = {
            "tradingvue_futures": "tradingvue_full",
            "eastmoney_futures": "eastmoney_full",
            "sina_futures": "sina_full",
        }[source or "sina_futures"]
        store_payload = {
            "symbol": settings.symbol,
            "source": source,
            "eastmoney_secid": eastmoney_secid,
            "sina_symbol": sina_symbol,
            "tradingvue_exchange": tv_exchange,
            "tradingvue_symbol": tv_symbol,
            "updated_at": updated_at,
            "rows": rows,
            "meta": {
                "bars_total": len(rows),
                "last_batch": stats,
                "price_decimals": settings.price_decimals,
            },
        }
        _save_store(path, store_payload)
        if migrated and legacy_path.exists():
            try:
                legacy_path.unlink()
            except OSError:
                pass

    in_range: list[dict[str, Any]] | None = None
    if start_utc is not None and end_utc is not None:
        rows_out, in_range = slice_rows_for_range(rows, start_utc, end_utc, label)
        if from_cache:
            sync_mode = "range_cache"
        else:
            sync_mode = {
                "tradingvue_futures": "tradingvue_range",
                "eastmoney_futures": "eastmoney_range",
                "sina_futures": "sina_range",
            }[source or "sina_futures"]
    else:
        rows_out = rows

    meta: dict[str, Any] = {
        "source": source,
        "provider": source,
        "symbol": settings.symbol,
        "eastmoney_secid": eastmoney_secid,
        "sina_symbol": sina_symbol,
        "tradingvue_exchange": tv_exchange,
        "tradingvue_symbol": tv_symbol,
        "exchange": settings.exchange,
        "from_cache": from_cache,
        "fetched_at": updated_at,
        "cache_reason": cache_reason,
        "errors": errors,
        "meta": {
            "fetch_mode": fetch_mode,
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
            "primary_source": primary_source,
            "fallback_used": bool(not from_cache and source != primary_source),
            "fallback_source": source if source != primary_source else None,
            "primary_error": primary_error,
            "store_migrated": migrated,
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
