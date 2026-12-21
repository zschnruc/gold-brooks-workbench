from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings
from .eastmoney import DataFetchError

# CNBC public chart endpoint: Gold / US Dollar Spot (XAU=), ~5 trading days of 5m bars.
CNBC_5D_URL = "https://ts-api.cnbc.com/harmony/app/charts/5D.json"
CNBC_SYMBOL = "XAU="
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Referer": "https://www.cnbc.com/quotes/XAU=",
}
SHANGHAI_OFFSET = timedelta(hours=8)


def _beijing_bucket(ms: int) -> datetime:
    """Convert epoch ms to Beijing time and align the bar to its 5-minute bucket start.

    CNBC labels a 5m bar with its last trade time (e.g. 07:04, 07:09), so flooring
    to the 5-minute boundary yields the standard bar-open timestamp (07:00, 07:05).
    """
    dt_utc = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    bj = dt_utc + SHANGHAI_OFFSET
    return bj.replace(minute=(bj.minute // 5) * 5, second=0, microsecond=0)


def _parse_payload(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if not isinstance(payload, dict):
        raise DataFetchError("CNBC 备用源返回内容不是 JSON 对象", "FALLBACK_INVALID_RESPONSE")
    bar_data = payload.get("barData")
    if not isinstance(bar_data, dict) or not bar_data.get("priceBars"):
        raise DataFetchError("CNBC 备用源未返回 priceBars", "FALLBACK_EMPTY")

    by_time: dict[str, dict[str, Any]] = {}
    skipped_weekend = 0
    for item in bar_data["priceBars"]:
        if not isinstance(item, dict):
            continue
        raw_ms = item.get("tradeTimeinMills")
        if raw_ms in (None, ""):
            continue
        try:
            bucket = _beijing_bucket(int(raw_ms))
            open_ = float(item["open"])
            high = float(item["high"])
            low = float(item["low"])
            close = float(item["close"])
            volume = float(item.get("volume") or 0.0)
        except (KeyError, TypeError, ValueError):
            continue
        # Trading-day selection uses Beijing natural days; drop weekend leftovers so
        # the last 3 sessions are real weekdays (e.g. Thu/Fri/Mon, not Sat/Sun bars).
        if bucket.weekday() >= 5:
            skipped_weekend += 1
            continue
        key = bucket.strftime("%Y-%m-%d %H:%M")
        by_time[key] = {
            "time": key,
            "open": open_,
            "close": close,
            "high": high,
            "low": low,
            "volume": volume,
        }

    rows = [by_time[k] for k in sorted(by_time)]
    if not rows:
        raise DataFetchError("CNBC 备用源 K 线解析后为空", "FALLBACK_PARSE_ERROR")
    meta = {
        "code": CNBC_SYMBOL,
        "name": bar_data.get("companyName") or "Gold / US Dollar Spot",
        "decimal": 2,
        "total": len(rows),
        "provider": "CNBC",
        "skipped_weekend_bars": skipped_weekend,
    }
    return rows, meta


def fetch_cnbc_klines(settings: Settings) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch CNBC XAU= 5m bars as a fallback when Eastmoney is unreachable.

    Returns (raw_rows, meta) where raw_rows use the same schema as the Eastmoney
    provider: Beijing wall-clock time string plus open/high/low/close/volume.
    """
    cache_path: Path = settings.cache_dir / "cnbc_XAU_5d.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    params = {"symbol": CNBC_SYMBOL}
    errors: list[str] = []
    for attempt in range(2):
        try:
            with httpx.Client(timeout=15.0, headers=HEADERS, follow_redirects=True) as client:
                resp = client.get(CNBC_5D_URL, params=params)
                if resp.status_code != 200:
                    raise DataFetchError(f"CNBC 备用源 HTTP {resp.status_code}", "FALLBACK_HTTP_ERROR")
                payload = resp.json()
            rows, meta = _parse_payload(payload)
            fetched_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            try:
                cache_path.write_text(
                    json.dumps({"fetched_at": fetched_at, "meta": meta, "payload": payload}, ensure_ascii=False),
                    encoding="utf-8",
                )
            except OSError:
                pass
            return rows, {"from_cache": False, "fetched_at": fetched_at, "meta": meta, "errors": []}
        except Exception as exc:  # noqa: BLE001 - normalized into one readable error
            errors.append(f"第{attempt + 1}次: {type(exc).__name__}: {str(exc)[:140]}")

    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            rows, meta = _parse_payload(cached.get("payload", {}))
            return rows, {
                "from_cache": True,
                "fetched_at": cached.get("fetched_at") or datetime.now(timezone.utc).isoformat(),
                "meta": meta,
                "errors": errors,
            }
        except Exception as exc:  # noqa: BLE001
            errors.append(f"读取 CNBC 缓存失败: {type(exc).__name__}: {str(exc)[:120]}")

    raise DataFetchError(
        "CNBC 备用源不可用：" + "；".join(errors),
        "FALLBACK_FETCH_FAILED",
    )
