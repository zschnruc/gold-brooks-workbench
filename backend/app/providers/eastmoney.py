from __future__ import annotations

import json
import math
import socket
import ssl
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..config import Settings

EASTMONEY_HOST = "push2his.eastmoney.com"
KLINE_PATH = "/api/qt/stock/kline/get"
TRENDS_PATH = "/api/qt/stock/trends2/get"

STORE_FILE = "eastmoney_122_XAU_5m_local.json"
KLINE_CACHE_FILE = "eastmoney_122_XAU_5m.json"
TRENDS_CACHE_FILE = "eastmoney_122_XAU_trends_5d.json"
RESAMPLED_CACHE_FILE = "eastmoney_122_XAU_5m_resampled.json"

# Backoff (seconds) after a successful request that returned nothing new.
NO_CHANGE_BACKOFF = (300, 900, 1800)
# Backoff (seconds) after a failed Eastmoney request. Measured rate-limit
# windows last ~15+ minutes (empty response on every edge IP), so start at
# 3 minutes to avoid pointless probes.
FAILURE_BACKOFF = (180, 600, 900, 1200, 1800)
# A trends2 catch-up is only attempted when the local newest bar is this stale.
STALE_CATCHUP_MINUTES = 30
MIN_DELTA_LMT = 6
DELTA_OVERLAP_BARS = 3
BEIJING_TZ = timezone(timedelta(hours=8))

# Eastmoney's push2his cluster resolves to different edge IPs. This sandbox /
# some home networks drop the IPv6 route or fail through an HTTP proxy, while a
# direct IPv4 TCP + TLS(SNI) connection works. We therefore resolve A records and
# fall back to known edge IPs, connecting directly instead of relying on the
# system proxy or httpx's DNS order.
SEED_IPS = (
    "101.42.128.173",
    "103.220.167.80",
    "140.207.67.156",
    "117.184.38.143",
    "14.103.188.89",
    "101.226.30.221",
)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "*/*",
}
KLINE_FIELDS1 = "f1,f2,f3,f4,f5,f6"
KLINE_FIELDS2 = "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
TRENDS_FIELDS1 = "f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13"
TRENDS_FIELDS2 = "f51,f52,f53,f54,f55,f56,f57,f58"


class DataFetchError(RuntimeError):
    def __init__(self, message: str, code: str = "DATA_FETCH_FAILED"):
        super().__init__(message)
        self.message = message
        self.code = code


def _now_iso(now: datetime | None = None) -> str:
    dt = now or datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_iso(text: str) -> datetime:
    dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _beijing_now(now_utc: datetime) -> datetime:
    return (now_utc.astimezone(timezone.utc) + timedelta(hours=8)).replace(tzinfo=None)


def _parse_bj(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


def _bj_to_utc(naive_bj: datetime) -> datetime:
    return (naive_bj - timedelta(hours=8)).replace(tzinfo=timezone.utc)


def _resolve_ipv4(host: str) -> list[str]:
    ips: list[str] = []
    try:
        for info in socket.getaddrinfo(host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM):
            ip = info[4][0]
            if ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    for ip in SEED_IPS:
        if ip not in ips:
            ips.append(ip)
    return ips


def _decode_chunked(body: bytes) -> bytes:
    out = bytearray()
    pos = 0
    while True:
        line_end = body.find(b"\r\n", pos)
        if line_end == -1:
            break
        size_token = body[pos:line_end].split(b";", 1)[0].strip()
        try:
            size = int(size_token, 16)
        except ValueError:
            break
        if size == 0:
            break
        start = line_end + 2
        out.extend(body[start : start + size])
        pos = start + size + 2
    return bytes(out)


# The host that last answered successfully; reused first to keep request counts low.
_preferred_ip: str | None = None


def _order_ips(host: str) -> list[str]:
    global _preferred_ip
    ips = _resolve_ipv4(host)
    if _preferred_ip in ips:
        ips.remove(_preferred_ip)
        ips.insert(0, _preferred_ip)
    return ips


def _https_get_json(host: str, path: str, params: dict[str, Any], timeout: float = 8.0) -> dict[str, Any]:
    """GET an Eastmoney JSON endpoint over direct IPv4 with correct TLS SNI.

    Query values keep raw commas (``fields1=f1,f2,...``) and use ``&`` as the
    separator, matching the request format Eastmoney's quote gateway expects.
    A server that closes right after TLS/HTTP is treated as rate-limited: we
    stop immediately instead of hammering the remaining edge IPs.
    """
    global _preferred_ip
    query = "&".join(f"{key}={value}" for key, value in params.items())
    request = (
        f"GET {path}?{query} HTTP/1.1\r\n"
        f"Host: {host}\r\n"
        f"User-Agent: {HEADERS['User-Agent']}\r\n"
        f"Referer: {HEADERS['Referer']}\r\n"
        f"Accept: {HEADERS['Accept']}\r\n"
        "Connection: close\r\n\r\n"
    ).encode("utf-8")

    errors: list[str] = []
    for ip in _order_ips(host)[:4]:
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((ip, 443), timeout=timeout) as raw:
                with ctx.wrap_socket(raw, server_hostname=host) as sock:
                    sock.settimeout(timeout)
                    sock.sendall(request)
                    chunks: list[bytes] = []
                    while True:
                        chunk = sock.recv(65536)
                        if not chunk:
                            break
                        chunks.append(chunk)
            data = b"".join(chunks)
            if not data:
                errors.append(f"{ip}: 空响应（可能触发东方财富频控）")
                break
            head, sep, body = data.partition(b"\r\n\r\n")
            if not sep:
                raise ConnectionError("响应缺少 HTTP 头")
            status_line = head.split(b"\r\n", 1)[0].decode("latin1", errors="replace")
            parts = status_line.split()
            status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            if b"transfer-encoding: chunked" in head.lower():
                body = _decode_chunked(body)
            if status != 200:
                raise ConnectionError(f"HTTP {status or '???'}")
            payload = json.loads(body.decode("utf-8-sig"))
            _preferred_ip = ip
            return payload
        except Exception as exc:  # noqa: BLE001 - try the next edge IP
            errors.append(f"{ip}: {type(exc).__name__}: {str(exc)[:80]}")

    raise DataFetchError(
        "东方财富接口请求失败：" + "；".join(errors[-3:] or ["无可用节点"]),
        "DATA_NETWORK_ERROR",
    )


def _parse_payload(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not isinstance(payload, dict):
        raise DataFetchError("东方财富返回内容不是 JSON 对象", "DATA_INVALID_RESPONSE")
    rc = payload.get("rc")
    data = payload.get("data")
    if rc not in (0, "0", None):
        raise DataFetchError(f"东方财富接口返回错误码 rc={rc}", "DATA_SOURCE_ERROR")
    if not isinstance(data, dict) or not data.get("klines"):
        raise DataFetchError("东方财富未返回 K 线数据（data/klines 为空）", "DATA_EMPTY")

    rows: list[dict[str, Any]] = []
    for line in data["klines"]:
        parts = str(line).split(",")
        if len(parts) < 6:
            continue
        try:
            rows.append(
                {
                    "time": parts[0].strip(),
                    "open": float(parts[1]),
                    "close": float(parts[2]),
                    "high": float(parts[3]),
                    "low": float(parts[4]),
                    "volume": float(parts[5]),
                }
            )
        except (TypeError, ValueError):
            continue
    if not rows:
        raise DataFetchError("东方财富 K 线字段解析失败", "DATA_PARSE_ERROR")
    meta = {
        "code": data.get("code"),
        "name": data.get("name"),
        "decimal": int(data.get("decimal") or 2),
        "total": data.get("dktotal"),
        "pre_k_price": data.get("preKPrice"),
    }
    return rows, meta


def _parse_trends_payload(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Resample Eastmoney's 1-minute trends (XAUUSD) into 5-minute OHLC bars.

    trends2 rows are ``time,open,close,high,low,volume,...`` in Beijing time.
    Buckets are aligned to 5-minute boundaries (e.g. 21:00, 21:05), and Beijing
    weekend bars are dropped so the last 3 sessions stay weekday sessions.
    """
    if not isinstance(payload, dict):
        raise DataFetchError("东方财富分时返回内容不是 JSON 对象", "DATA_INVALID_RESPONSE")
    rc = payload.get("rc")
    data = payload.get("data")
    if rc not in (0, "0", None):
        raise DataFetchError(f"东方财富分时接口返回错误码 rc={rc}", "DATA_SOURCE_ERROR")
    if not isinstance(data, dict) or not data.get("trends"):
        raise DataFetchError("东方财富分时接口未返回 trends 数据", "DATA_EMPTY")

    buckets: dict[str, dict[str, float | str]] = {}
    invalid = 0
    skipped_weekend = 0
    for line in data["trends"]:
        parts = str(line).split(",")
        if len(parts) < 5:
            invalid += 1
            continue
        try:
            ts = datetime.strptime(parts[0].strip(), "%Y-%m-%d %H:%M")
            open_ = float(parts[1])
            close = float(parts[2])
            high = float(parts[3])
            low = float(parts[4])
            volume = float(parts[5]) if len(parts) > 5 and parts[5] else 0.0
        except (TypeError, ValueError):
            invalid += 1
            continue
        if ts.weekday() >= 5:
            skipped_weekend += 1
            continue
        if open_ <= 0:
            open_ = close
        if not all(math.isfinite(v) and v > 0 for v in (open_, high, low, close)):
            invalid += 1
            continue
        eps = 1e-6
        if low > min(open_, close) + eps or high < max(open_, close) - eps or low > high + eps:
            invalid += 1
            continue
        bucket = ts.replace(minute=(ts.minute // 5) * 5)
        key = bucket.strftime("%Y-%m-%d %H:%M")
        cur = buckets.get(key)
        if cur is None:
            buckets[key] = {
                "time": key,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
            }
        else:
            cur["high"] = max(float(cur["high"]), high)
            cur["low"] = min(float(cur["low"]), low)
            cur["close"] = close
            cur["volume"] = float(cur["volume"]) + volume

    rows: list[dict[str, Any]] = []
    for key in sorted(buckets):
        b = buckets[key]
        rows.append(
            {
                "time": key,
                "open": round(float(b["open"]), 2),
                "high": round(float(b["high"]), 2),
                "low": round(float(b["low"]), 2),
                "close": round(float(b["close"]), 2),
                "volume": round(float(b["volume"]), 2),
            }
        )
    if not rows:
        raise DataFetchError("东方财富分时数据聚合 5 分钟 K 线后为空", "DATA_PARSE_ERROR")
    meta = {
        "code": data.get("code"),
        "name": data.get("name"),
        "decimal": int(data.get("decimal") or 2),
        "trends_total": len(data["trends"]) or data.get("trendsTotal"),
        "skipped_weekend_minutes": skipped_weekend,
        "invalid_minutes": invalid,
        "bar_count": len(rows),
    }
    return rows, meta


def _kline_params(settings: Settings) -> dict[str, Any]:
    return {
        "secid": settings.eastmoney_secid,
        "ut": settings.eastmoney_ut,
        "klt": settings.eastmoney_klt,
        "fqt": "0",
        "lmt": settings.eastmoney_lmt,
        "end": "20500101",
        "fields1": KLINE_FIELDS1,
        "fields2": KLINE_FIELDS2,
    }


def _trends_params(settings: Settings) -> dict[str, Any]:
    return {
        "secid": settings.eastmoney_secid,
        "ut": settings.eastmoney_ut,
        "ndays": "5",
        "iscr": "0",
        "fields1": TRENDS_FIELDS1,
        "fields2": TRENDS_FIELDS2,
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Local 5-minute bar store (the single source of truth for Eastmoney data)
# ---------------------------------------------------------------------------
def _clean_rows(rows: Any) -> list[dict[str, Any]]:
    """Validate, round and sort raw 5m rows by Beijing time key."""
    by_time: dict[str, dict[str, Any]] = {}
    for raw in rows or []:
        if not isinstance(raw, dict):
            continue
        try:
            key = str(raw["time"]).strip()
            datetime.strptime(key, "%Y-%m-%d %H:%M")
            row = {
                "time": key,
                "open": round(float(raw["open"]), 2),
                "high": round(float(raw["high"]), 2),
                "low": round(float(raw["low"]), 2),
                "close": round(float(raw["close"]), 2),
                "volume": round(float(raw.get("volume") or 0.0), 2),
            }
        except (KeyError, TypeError, ValueError):
            continue
        by_time[key] = row
    return [by_time[k] for k in sorted(by_time)]


def _row_signature(row: dict[str, Any]) -> tuple[float, float, float, float, float]:
    return tuple(round(float(row[k]), 2) for k in ("open", "high", "low", "close", "volume"))  # type: ignore[return-value]


def _merge_rows(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int, int]:
    """Upsert incoming bars into the local bars by Beijing timestamp.

    Returns (merged_rows, added_count, updated_count). The previously incomplete
    last bar is refreshed because the incremental request overlaps a few bars.
    """
    merged: dict[str, dict[str, Any]] = {str(r["time"]): dict(r) for r in existing}
    added = 0
    updated = 0
    for raw in _clean_rows(incoming):
        key = raw["time"]
        old = merged.get(key)
        if old is None:
            added += 1
        elif _row_signature(old) != _row_signature(raw):
            updated += 1
        else:
            continue
        merged[key] = raw
    rows = [merged[k] for k in sorted(merged)]
    return rows, added, updated


def _store_path(settings: Settings) -> Path:
    return settings.cache_dir / STORE_FILE


def _read_store_file(path: Path) -> dict[str, Any] | None:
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
            "origin_mode": data.get("origin_mode") or "kline_5m",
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


def _migrate_legacy_store(settings: Settings) -> dict[str, Any] | None:
    """Adopt pre-existing cache files from v0.3.2 as the initial local store."""
    candidates: list[dict[str, Any]] = []
    kline_cache = settings.cache_dir / KLINE_CACHE_FILE
    try:
        if kline_cache.exists():
            cached = json.loads(kline_cache.read_text(encoding="utf-8"))
            rows, meta = _parse_payload(cached.get("payload", {}))
            rows = _clean_rows(rows)
            if rows:
                candidates.append(
                    {
                        "fetched_at": cached.get("fetched_at") or _now_iso(),
                        "origin_mode": "kline_5m",
                        "meta": meta,
                        "rows": rows,
                    }
                )
    except Exception:  # noqa: BLE001 - broken legacy cache is simply ignored
        pass
    resampled_cache = settings.cache_dir / RESAMPLED_CACHE_FILE
    try:
        if resampled_cache.exists():
            cached = json.loads(resampled_cache.read_text(encoding="utf-8"))
            rows = _clean_rows(cached.get("rows") or [])
            if rows:
                candidates.append(
                    {
                        "fetched_at": cached.get("fetched_at") or _now_iso(),
                        "origin_mode": "trends2_resampled_5m",
                        "meta": dict(cached.get("meta") or {}),
                        "rows": rows,
                    }
                )
    except Exception:  # noqa: BLE001
        pass
    if not candidates:
        return None
    best = max(candidates, key=lambda c: str(c["fetched_at"]))
    return {
        "version": 1,
        "origin_mode": best["origin_mode"],
        "fetched_at": best["fetched_at"],
        "last_attempt_at": None,
        "next_check_at": None,
        "no_change_streak": 0,
        "failure_streak": 0,
        "meta": dict(best["meta"]),
        "rows": best["rows"],
    }


def _load_store(settings: Settings) -> dict[str, Any] | None:
    store = _read_store_file(_store_path(settings))
    if store is not None:
        return store
    store = _migrate_legacy_store(settings)
    if store is not None:
        _save_store(settings, store)
    return store


def _save_store(settings: Settings, store: dict[str, Any]) -> None:
    _write_json(_store_path(settings), store)


def _next_check_from(rows: list[dict[str, Any]], now_utc: datetime, settings: Settings) -> datetime:
    """Earliest time worth asking Eastmoney again: after the newest bar closes."""
    last_bj = _parse_bj(rows[-1]["time"])
    boundary = _bj_to_utc(last_bj + timedelta(minutes=settings.interval_minutes)) + timedelta(seconds=10)
    return max(boundary, now_utc + timedelta(seconds=10))


def _new_store(
    rows: list[dict[str, Any]],
    meta: dict[str, Any] | None,
    origin_mode: str,
    now_utc: datetime,
    settings: Settings,
) -> dict[str, Any]:
    clean_meta = {
        k: v
        for k, v in (meta or {}).items()
        if k not in {"fetch_mode", "endpoint", "cache_file", "primary_kline_error", "trends_total"}
    }
    return {
        "version": 1,
        "origin_mode": origin_mode,
        "fetched_at": _now_iso(now_utc),
        "last_attempt_at": _now_iso(now_utc),
        "next_check_at": _now_iso(_next_check_from(rows, now_utc, settings)),
        "no_change_streak": 0,
        "failure_streak": 0,
        "meta": clean_meta,
        "rows": rows,
    }


def _retry_after_seconds(store: dict[str, Any], now_utc: datetime) -> int:
    next_check = store.get("next_check_at")
    if not next_check:
        return 0
    try:
        return max(0, int((_parse_iso(next_check) - now_utc).total_seconds()))
    except ValueError:
        return 0


def _local_result(
    store: dict[str, Any],
    settings: Settings,
    cache_reason: str,
    now_utc: datetime,
    errors: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return the locally saved bars without touching the network."""
    rows = store["rows"]
    meta: dict[str, Any] = dict(store.get("meta") or {})
    meta.update(
        {
            "fetch_mode": "local_cache",
            "origin_mode": store.get("origin_mode"),
            "sync_mode": "local_only",
            "cache_reason": cache_reason,
            "local_bar_count": len(rows),
            "local_updated_at": store.get("fetched_at"),
            "local_last_bar": rows[-1]["time"] if rows else None,
            "next_check_at": store.get("next_check_at"),
            "retry_after_seconds": _retry_after_seconds(store, now_utc),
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
        if value is not None:
            merged[key] = value
    store["meta"] = merged


def fetch_raw_klines(
    settings: Settings,
    force_refresh: bool = False,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch XAUUSD 5-minute bars from Eastmoney with local-first incremental sync.

    1. First success (or ``force_refresh``): full pull — 5-minute ``kline/get``
       (``lmt=2000``) first, then ``trends2/get`` resampled to 5-minute bars as a
       same-source fallback. The merged result is saved to
       ``data/cache/eastmoney_122_XAU_5m_local.json``.
    2. Later calls: only the missing tail is requested — the newest local bar
       time decides how many bars are needed, and ``kline/get`` is called with a
       small ``lmt`` (missing bars + a 3-bar overlap). The delta is merged into
       the local store and the full merged series is returned to the workbench.
    3. No request at all when the newest local bar has not closed yet, or when a
       previous "nothing new" / failure backoff window is still active.
    4. When the incremental request fails, the locally saved bars are returned
       unchanged (with a failure backoff) instead of hammering Eastmoney. A
       stale local store on a weekday may try one ``trends2`` catch-up.

    Returns (raw_rows, meta) where rows use Beijing wall time and
    open/high/low/close/volume keys. ``meta["meta"]`` carries ``sync_mode``
    (``full`` / ``incremental`` / ``incremental_resampled`` / ``local_only``)
    and ``cache_reason`` (``None`` / ``up_to_date`` / ``network_error``).
    """
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_bj = _beijing_now(now_utc)
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path: Path = settings.cache_dir / KLINE_CACHE_FILE
    trends_cache_path: Path = settings.cache_dir / TRENDS_CACHE_FILE
    resampled_path: Path = settings.cache_dir / RESAMPLED_CACHE_FILE

    store = _load_store(settings)
    errors: list[str] = []

    # ---------------- incremental sync from the local store ----------------
    if store and store["rows"] and not force_refresh:
        rows = store["rows"]
        last_bj = _parse_bj(rows[-1]["time"])
        boundary = last_bj + timedelta(minutes=settings.interval_minutes)
        next_check = _parse_iso(store["next_check_at"]) if store.get("next_check_at") else None

        if now_bj < boundary:
            return _local_result(
                store,
                settings,
                "up_to_date",
                now_utc,
                extra={"note": "最新一根 K 线尚未收盘，本地数据已是最新，未请求东方财富"},
            )

        if next_check and now_utc < next_check:
            if store.get("failure_streak"):
                return _local_result(
                    store,
                    settings,
                    "network_error",
                    now_utc,
                    extra={"note": "处于失败退避期，未重复请求东方财富"},
                )
            return _local_result(
                store,
                settings,
                "up_to_date",
                now_utc,
                extra={"note": "上次检查后暂无新 K 线，处于检查间隔内，未请求东方财富"},
            )

        missing = max(1, int((now_bj - last_bj).total_seconds() // (settings.interval_minutes * 60)))
        delta_lmt = max(MIN_DELTA_LMT, min(missing + DELTA_OVERLAP_BARS, settings.eastmoney_lmt))
        delta_params = {**_kline_params(settings), "lmt": delta_lmt}
        try:
            payload = _https_get_json(EASTMONEY_HOST, KLINE_PATH, delta_params)
            delta_rows, kline_meta = _parse_payload(payload)
            merged, added, updated = _merge_rows(rows, delta_rows)
            fetched_at = _now_iso(now_utc)
            store["rows"] = merged
            _store_meta_update(store, kline_meta)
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
                **store["meta"],
                "fetch_mode": "kline_5m",
                "origin_mode": store.get("origin_mode"),
                "sync_mode": "incremental",
                "cache_reason": None,
                "endpoint": KLINE_PATH,
                "delta_requested": delta_lmt,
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
            kline_error = f"{type(exc).__name__}: {exc}"
            errors.append(f"东方财富 5 分钟 K 线增量请求(lmt={delta_lmt})失败: {kline_error[:180]}")

            # Only a local store that has fallen noticeably behind gets a
            # same-source trends2 catch-up, and only on a Beijing weekday.
            local_stale = (now_bj - last_bj) > timedelta(minutes=STALE_CATCHUP_MINUTES)
            if now_bj.weekday() < 5 and local_stale:
                try:
                    payload = _https_get_json(EASTMONEY_HOST, TRENDS_PATH, _trends_params(settings), timeout=10.0)
                    trend_rows, trend_meta = _parse_trends_payload(payload)
                    fetched_at = _now_iso(now_utc)
                    _write_json(
                        trends_cache_path,
                        {
                            "fetched_at": fetched_at,
                            "request": {k: v for k, v in _trends_params(settings).items() if k != "ut"},
                            "meta": {**trend_meta, "fetch_mode": "trends2_1m"},
                            "payload": payload,
                        },
                    )
                    _write_json(
                        resampled_path,
                        {
                            "fetched_at": fetched_at,
                            "meta": {**trend_meta, "fetch_mode": "trends2_resampled_5m"},
                            "rows": trend_rows,
                        },
                    )
                    merged, added, updated = _merge_rows(rows, trend_rows)
                    store["rows"] = merged
                    _store_meta_update(store, trend_meta)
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
                        **store["meta"],
                        "fetch_mode": "trends2_resampled_5m",
                        "origin_mode": store.get("origin_mode"),
                        "sync_mode": "incremental_resampled",
                        "cache_reason": None,
                        "endpoint": TRENDS_PATH,
                        "primary_kline_error": kline_error[:220],
                        "delta_requested": delta_lmt,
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
                except Exception as exc2:  # noqa: BLE001
                    errors.append(f"东方财富分时补齐(trends2)失败: {type(exc2).__name__}: {str(exc2)[:180]}")

            streak = int(store.get("failure_streak") or 0) + 1
            store["failure_streak"] = streak
            store["last_attempt_at"] = _now_iso(now_utc)
            backoff = FAILURE_BACKOFF[min(streak - 1, len(FAILURE_BACKOFF) - 1)]
            store["next_check_at"] = _now_iso(now_utc + timedelta(seconds=backoff))
            _save_store(settings, store)
            return _local_result(
                store,
                settings,
                "network_error",
                now_utc,
                errors=errors,
                extra={
                    "retry_after_seconds": backoff,
                    "delta_requested": delta_lmt,
                    "last_error": kline_error[:220],
                },
            )

    # ---------------- full pull: first fetch, or explicit force refresh ----------------
    kline_error = ""
    try:
        payload = _https_get_json(EASTMONEY_HOST, KLINE_PATH, _kline_params(settings))
        raw_rows, kline_meta = _parse_payload(payload)
        rows = _clean_rows(raw_rows)
        fetched_at = _now_iso(now_utc)
        _write_json(
            cache_path,
            {
                "fetched_at": fetched_at,
                "request": {k: v for k, v in _kline_params(settings).items() if k != "ut"},
                "meta": {**kline_meta, "fetch_mode": "kline_5m"},
                "payload": payload,
            },
        )
        store = _new_store(rows, kline_meta, "kline_5m", now_utc, settings)
        _save_store(settings, store)
        meta = {
            **store["meta"],
            "fetch_mode": "kline_5m",
            "origin_mode": "kline_5m",
            "sync_mode": "full",
            "cache_reason": None,
            "endpoint": KLINE_PATH,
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
        kline_error = f"{type(exc).__name__}: {exc}"
        errors.append(f"东方财富 5 分钟 K 线接口(kline klt=5)全量请求失败: {kline_error[:180]}")

    try:
        payload = _https_get_json(EASTMONEY_HOST, TRENDS_PATH, _trends_params(settings), timeout=10.0)
        trend_rows, trend_meta = _parse_trends_payload(payload)
        rows = _clean_rows(trend_rows)
        fetched_at = _now_iso(now_utc)
        _write_json(
            trends_cache_path,
            {
                "fetched_at": fetched_at,
                "request": {k: v for k, v in _trends_params(settings).items() if k != "ut"},
                "meta": {**trend_meta, "fetch_mode": "trends2_1m"},
                "payload": payload,
            },
        )
        _write_json(
            resampled_path,
            {
                "fetched_at": fetched_at,
                "meta": {**trend_meta, "fetch_mode": "trends2_resampled_5m"},
                "rows": rows,
            },
        )
        store = _new_store(rows, trend_meta, "trends2_resampled_5m", now_utc, settings)
        _save_store(settings, store)
        meta = {
            **store["meta"],
            "fetch_mode": "trends2_resampled_5m",
            "origin_mode": "trends2_resampled_5m",
            "sync_mode": "full",
            "cache_reason": None,
            "endpoint": TRENDS_PATH,
            "primary_kline_error": kline_error[:220],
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
        errors.append(f"东方财富分时聚合(trends2)全量请求失败: {type(exc).__name__}: {str(exc)[:180]}")

    # Full pull failed (e.g. force_refresh while rate-limited): keep the local store.
    if store and store["rows"]:
        streak = int(store.get("failure_streak") or 0) + 1
        store["failure_streak"] = streak
        store["last_attempt_at"] = _now_iso(now_utc)
        backoff = FAILURE_BACKOFF[min(streak - 1, len(FAILURE_BACKOFF) - 1)]
        store["next_check_at"] = _now_iso(now_utc + timedelta(seconds=backoff))
        _save_store(settings, store)
        return _local_result(
            store,
            settings,
            "network_error",
            now_utc,
            errors=errors,
            extra={"retry_after_seconds": backoff, "last_error": kline_error[:220]},
        )

    raise DataFetchError(
        "无法访问东方财富 K 线/分时接口，且本地没有可用缓存。请稍后重试，或点击“加载演示数据”先体验工作台。"
        f" 错误详情：{'；'.join(errors[-4:])}",
        "DATA_FETCH_FAILED",
    )
