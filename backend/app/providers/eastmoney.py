from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from ..config import Settings

EASTMONEY_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "application/json,text/plain,*/*",
}


class DataFetchError(RuntimeError):
    def __init__(self, message: str, code: str = "DATA_FETCH_FAILED"):
        super().__init__(message)
        self.message = message
        self.code = code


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


def fetch_raw_klines(settings: Settings, force_refresh: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch 5-minute bars from Eastmoney; fall back to local cache on network failure.

    Returns (raw_rows, meta) where meta has from_cache, fetched_at, meta.
    """
    cache_path: Path = settings.cache_dir / "eastmoney_122_XAU_5m.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    params = {
        "secid": settings.eastmoney_secid,
        "ut": settings.eastmoney_ut,
        "klt": settings.eastmoney_klt,
        "fqt": "0",
        "lmt": settings.eastmoney_lmt,
        "end": "20500101",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    }
    errors: list[str] = []
    for attempt in range(3):
        try:
            with httpx.Client(timeout=15.0, headers=HEADERS, follow_redirects=True) as client:
                resp = client.get(EASTMONEY_KLINE_URL, params=params)
                if resp.status_code != 200:
                    raise DataFetchError(f"东方财富 HTTP {resp.status_code}", "DATA_HTTP_ERROR")
                payload = resp.json()
            rows, meta = _parse_payload(payload)
            fetched_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            cache_payload = {
                "fetched_at": fetched_at,
                "request": {k: v for k, v in params.items() if k not in ("ut",)},
                "meta": meta,
                "payload": payload,
            }
            try:
                cache_path.write_text(json.dumps(cache_payload, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            return rows, {"from_cache": False, "fetched_at": fetched_at, "meta": meta, "errors": []}
        except Exception as exc:  # noqa: BLE001 - convert all to one readable error
            errors.append(f"第{attempt + 1}次: {type(exc).__name__}: {str(exc)[:160]}")
            if attempt < 2:
                time.sleep(0.7 * (attempt + 1))

    detail = "；".join(errors)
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
            detail += f"；读取缓存失败: {type(exc).__name__}: {str(exc)[:120]}"

    raise DataFetchError(
        "无法访问东方财富 K 线接口，且本地没有可用缓存。请稍后重试，或点击“加载演示数据”先体验工作台。"
        f" 错误详情：{detail}",
        "DATA_FETCH_FAILED",
    )
