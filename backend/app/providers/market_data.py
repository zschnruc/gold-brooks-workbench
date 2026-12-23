from __future__ import annotations

from typing import Any

from ..config import Settings
from .cnbc import fetch_cnbc_klines
from .eastmoney import DataFetchError, fetch_raw_klines
from .tradingvue import fetch_tradingvue_klines


def fetch_market_data(settings: Settings, force_refresh: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch XAUUSD 5m data with the source priority:

    1. TradingVue ``X:GOLD`` (黄金现货/美元) — primary, local-first incremental.
    2. Eastmoney ``122.XAU`` — fallback when TradingVue has no local store and
       its network request fails.
    3. CNBC ``XAU=`` — last-resort fallback.

    Each provider maintains its own local 5m store and returns that store when a
    refresh fails, so the chain only advances when a provider cannot serve any
    data at all. The returned meta carries ``source`` (``tradingvue`` /
    ``eastmoney`` / ``cnbc``), ``fallback`` and ``primary_errors``.
    """
    errors: list[str] = []
    primary_errors: list[str] = []

    try:
        rows, meta = fetch_tradingvue_klines(settings, force_refresh=force_refresh)
        meta = dict(meta)
        return rows, {
            **meta,
            "source": "tradingvue",
            "fallback": False,
            "primary_errors": [],
            "errors": list(meta.get("errors") or []),
        }
    except DataFetchError as exc:
        tv_msg = str(exc.message)
        primary_errors.append(tv_msg[:220])
        errors.append(f"TradingVue 主源失败（{exc.code}）：{tv_msg[:220]}")

    try:
        rows, meta = fetch_raw_klines(settings, force_refresh=force_refresh)
        meta = dict(meta)
        return rows, {
            **meta,
            "source": "eastmoney",
            "fallback": True,
            "fallback_from": "tradingvue",
            "primary_errors": primary_errors,
            "errors": errors + list(meta.get("errors") or []),
        }
    except DataFetchError as exc:
        em_msg = str(exc.message)
        primary_errors.append(em_msg[:220])
        errors.append(f"东方财富次源失败（{exc.code}）：{em_msg[:220]}")

    try:
        rows, meta = fetch_cnbc_klines(settings)
        meta = dict(meta)
        return rows, {
            **meta,
            "source": "cnbc",
            "fallback": True,
            "fallback_from": "tradingvue",
            "primary_errors": primary_errors,
            "errors": errors + list(meta.get("errors") or []),
        }
    except DataFetchError as exc:
        cnbc_msg = str(exc.message)
        errors.append(f"CNBC 备用源失败（{exc.code}）：{cnbc_msg[:220]}")
        raise DataFetchError(
            "TradingVue、东方财富与备用数据源 CNBC 均无法访问。可稍后重试，或点击“加载演示数据”先体验工作台。"
            f" TradingVue：{primary_errors[0][:240] if primary_errors else '未知错误'}；"
            f"东方财富：{primary_errors[1][:240] if len(primary_errors) > 1 else '未知错误'}；"
            f"CNBC：{cnbc_msg[:200]}",
            "DATA_FETCH_FAILED",
        ) from exc
