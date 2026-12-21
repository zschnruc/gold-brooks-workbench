from __future__ import annotations

from typing import Any

from ..config import Settings
from .cnbc import fetch_cnbc_klines
from .eastmoney import DataFetchError, fetch_raw_klines


def fetch_market_data(settings: Settings, force_refresh: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch XAUUSD 5m data: Eastmoney first, CNBC XAU= as automatic fallback.

    The returned meta always carries `source` ("eastmoney" or "cnbc") and
    `fallback` so the workbench and UI can show which provider actually served
    the data.
    """
    primary_error: DataFetchError | None = None
    try:
        rows, meta = fetch_raw_klines(settings, force_refresh=force_refresh)
        meta = dict(meta)
        errors = list(meta.get("errors") or [])
        return rows, {
            **meta,
            "source": "eastmoney",
            "fallback": False,
            "primary_errors": [],
            "errors": errors,
        }
    except DataFetchError as exc:
        primary_error = exc

    try:
        rows, meta = fetch_cnbc_klines(settings)
        meta = dict(meta)
        primary_msg = str(primary_error.message) if primary_error else "未知错误"
        errors = [f"东方财富主源失败（{primary_error.code if primary_error else 'ERR'}）：{primary_msg[:220]}"]
        errors.extend(meta.get("errors") or [])
        return rows, {
            **meta,
            "source": "cnbc",
            "fallback": True,
            "primary_errors": [primary_msg[:220]],
            "errors": errors,
        }
    except DataFetchError as exc:
        primary_msg = str(primary_error.message) if primary_error else "未知错误"
        raise DataFetchError(
            "东方财富与备用数据源 CNBC 均无法访问。可稍后重试，或点击“加载演示数据”先体验工作台。"
            f" 东方财富：{primary_msg[:300]}；CNBC：{str(exc.message)[:220]}",
            "DATA_FETCH_FAILED",
        ) from exc
