from __future__ import annotations

import json
import math
import socket
import ssl
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from ..config import Settings

EASTMONEY_HOST = "push2his.eastmoney.com"
KLINE_PATH = "/api/qt/stock/kline/get"
TRENDS_PATH = "/api/qt/stock/trends2/get"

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


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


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


def _load_kline_cache(cache_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cached = json.loads(cache_path.read_text(encoding="utf-8"))
    rows, meta = _parse_payload(cached.get("payload", {}))
    return rows, {
        "from_cache": True,
        "fetched_at": cached.get("fetched_at") or _now_iso(),
        "meta": {**meta, "fetch_mode": "kline_5m", "endpoint": KLINE_PATH, "cache_file": cache_path.name},
        "errors": [],
    }


def _load_resampled_cache(resampled_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cached = json.loads(resampled_path.read_text(encoding="utf-8"))
    rows = cached.get("rows") or []
    if not rows:
        raise DataFetchError("本地 5 分钟聚合缓存为空", "DATA_EMPTY")
    meta = cached.get("meta") or {}
    return rows, {
        "from_cache": True,
        "fetched_at": cached.get("fetched_at") or _now_iso(),
        "meta": {**meta, "fetch_mode": "trends2_resampled_5m", "endpoint": TRENDS_PATH, "cache_file": resampled_path.name},
        "errors": [],
    }


def fetch_raw_klines(settings: Settings, force_refresh: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch XAUUSD 5-minute bars from Eastmoney.

    Order:
    1. Official 5-minute K-line endpoint: ``kline/get`` with ``secid=122.XAU``,
       ``klt=5``. Response is cached to ``data/cache/eastmoney_122_XAU_5m.json``.
    2. Eastmoney ``trends2/get`` 1-minute data for 5 days, resampled locally to
       5-minute bars. Raw payload is cached to
       ``data/cache/eastmoney_122_XAU_trends_5d.json`` and the aggregated bars to
       ``data/cache/eastmoney_122_XAU_5m_resampled.json``.
    3. Local cache fallback if the network is unavailable.

    Returns (raw_rows, meta) where rows use Beijing wall time and
    open/high/low/close/volume keys.
    """
    cache_path: Path = settings.cache_dir / "eastmoney_122_XAU_5m.json"
    trends_cache_path: Path = settings.cache_dir / "eastmoney_122_XAU_trends_5d.json"
    resampled_path: Path = settings.cache_dir / "eastmoney_122_XAU_5m_resampled.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    kline_error = ""

    # 1) Official 5-minute K-line interface.
    for attempt in range(1):
        try:
            payload = _https_get_json(EASTMONEY_HOST, KLINE_PATH, _kline_params(settings))
            rows, meta = _parse_payload(payload)
            fetched_at = _now_iso()
            _write_json(
                cache_path,
                {
                    "fetched_at": fetched_at,
                    "request": {k: v for k, v in _kline_params(settings).items() if k != "ut"},
                    "meta": {**meta, "fetch_mode": "kline_5m"},
                    "payload": payload,
                },
            )
            return rows, {
                "from_cache": False,
                "fetched_at": fetched_at,
                "meta": {**meta, "fetch_mode": "kline_5m", "endpoint": KLINE_PATH},
                "errors": errors,
            }
        except Exception as exc:  # noqa: BLE001
            kline_error = f"{type(exc).__name__}: {exc}"
            errors.append(f"东方财富 5 分钟 K 线接口(kline klt=5)第{attempt + 1}次: {kline_error[:180]}")
            if attempt == 0:
                time.sleep(0.4)

    # 2) Eastmoney 1-minute trends aggregated to 5-minute bars.
    for attempt in range(1):
        try:
            payload = _https_get_json(EASTMONEY_HOST, TRENDS_PATH, _trends_params(settings), timeout=10.0)
            rows, meta = _parse_trends_payload(payload)
            fetched_at = _now_iso()
            _write_json(
                trends_cache_path,
                {
                    "fetched_at": fetched_at,
                    "request": {k: v for k, v in _trends_params(settings).items() if k != "ut"},
                    "meta": {**meta, "fetch_mode": "trends2_1m"},
                    "payload": payload,
                },
            )
            _write_json(
                resampled_path,
                {
                    "fetched_at": fetched_at,
                    "meta": {**meta, "fetch_mode": "trends2_resampled_5m"},
                    "rows": rows,
                },
            )
            return rows, {
                "from_cache": False,
                "fetched_at": fetched_at,
                "meta": {
                    **meta,
                    "fetch_mode": "trends2_resampled_5m",
                    "endpoint": TRENDS_PATH,
                    "primary_kline_error": kline_error[:220],
                },
                "errors": errors,
            }
        except Exception as exc:  # noqa: BLE001
            errors.append(f"东方财富分时聚合(trends2)第{attempt + 1}次: {type(exc).__name__}: {str(exc)[:180]}")
            if attempt == 0:
                time.sleep(0.4)

    # 3) Local cache fallback.
    if cache_path.exists():
        try:
            rows, meta = _load_kline_cache(cache_path)
            meta["errors"] = errors
            return rows, meta
        except Exception as exc:  # noqa: BLE001
            errors.append(f"读取 5 分钟 K 线缓存失败: {type(exc).__name__}: {str(exc)[:120]}")
    if resampled_path.exists():
        try:
            rows, meta = _load_resampled_cache(resampled_path)
            meta["errors"] = errors
            return rows, meta
        except Exception as exc:  # noqa: BLE001
            errors.append(f"读取分时聚合缓存失败: {type(exc).__name__}: {str(exc)[:120]}")

    raise DataFetchError(
        "无法访问东方财富 K 线/分时接口，且本地没有可用缓存。请稍后重试，或点击“加载演示数据”先体验工作台。"
        f" 错误详情：{'；'.join(errors[-4:])}",
        "DATA_FETCH_FAILED",
    )
