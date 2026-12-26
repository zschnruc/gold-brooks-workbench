from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from ..config import Settings
from .cn_futures import fetch_cn_futures_klines
from .cnbc import fetch_cnbc_klines
from .eastmoney import DataFetchError, fetch_raw_klines
from .tradingvue import RANGE_PRE_BUFFER, fetch_tradingvue_klines

BEIJING_TZ = ZoneInfo("Asia/Shanghai")


def _beijing_key(dt_utc: datetime) -> str:
    return dt_utc.astimezone(BEIJING_TZ).strftime("%Y-%m-%d %H:%M")


def _slice_rows_for_range(
    rows: list[dict[str, Any]], start_utc: datetime, end_utc: datetime
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (rows with warm-up prefix, rows inside the requested range)."""
    warmup_bj = _beijing_key(start_utc - RANGE_PRE_BUFFER)
    start_bj = _beijing_key(start_utc)
    end_bj = _beijing_key(end_utc)
    in_range = [r for r in rows if start_bj <= str(r.get("time")) <= end_bj]
    with_warmup = [r for r in rows if warmup_bj <= str(r.get("time")) <= end_bj]
    return with_warmup, in_range


def fetch_market_data(
    settings: Settings,
    force_refresh: bool = False,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch 5m data for the active instrument.

    Chinese futures (``settings.market == "cn_futures"``) use
    TradingVue futures (``tradingvue_futures``, shfe/dce/zce products) →
    Eastmoney futures (``eastmoney_futures``) → Sina futures
    (``sina_futures``) → per-symbol local store; spot gold keeps the priority
    chain below.

    1. TradingVue ``X:GOLD`` (黄金现货/美元) — primary, local-first incremental.
    2. Eastmoney ``122.XAU`` — fallback when TradingVue has no local store and
       its network request fails.
    3. CNBC ``XAU=`` — last-resort fallback.

    Each provider maintains its own local 5m store and returns that store when a
    refresh fails, so the chain only advances when a provider cannot serve any
    data at all. The returned meta carries ``source`` (``tradingvue`` /
    ``eastmoney`` / ``cnbc`` for gold; ``tradingvue_futures`` /
    ``eastmoney_futures`` / ``sina_futures`` for Chinese futures),
    ``fallback`` and ``primary_errors``.

    When ``start_utc`` / ``end_utc`` are supplied the window is fetched
    explicitly: TradingVue is queried by date range, while the fallback
    providers can only serve what their latest rolling window/time store holds
    (the slice is filtered to the requested range).
    """
    if getattr(settings, "market", "xauusd") == "cn_futures":
        rows, meta = fetch_cn_futures_klines(
            settings,
            force_refresh=force_refresh,
            start_utc=start_utc,
            end_utc=end_utc,
        )
        meta = dict(meta)
        inner = dict(meta.get("meta") or {})
        primary_error = inner.get("primary_error")
        return rows, {
            **meta,
            "source": meta.get("source") or "tradingvue_futures",
            "fallback": bool(inner.get("fallback_used")),
            "primary_errors": [primary_error] if primary_error else [],
            "errors": list(meta.get("errors") or []),
        }

    if start_utc is not None and end_utc is not None:
        return _fetch_market_data_range(settings, force_refresh, start_utc, end_utc)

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


def _fetch_market_data_range(
    settings: Settings,
    force_refresh: bool,
    start_utc: datetime,
    end_utc: datetime,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    errors: list[str] = []
    primary_errors: list[str] = []
    range_text = f"北京时间 {_beijing_key(start_utc)} ~ {_beijing_key(end_utc)}"

    try:
        rows, meta = fetch_tradingvue_klines(
            settings, force_refresh=force_refresh, start_utc=start_utc, end_utc=end_utc
        )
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

    def _fallback_slice(rows: list[dict[str, Any]], label: str) -> list[dict[str, Any]]:
        with_warmup, in_range = _slice_rows_for_range(rows, start_utc, end_utc)
        if not in_range:
            times = sorted(str(r.get("time")) for r in rows if isinstance(r, dict) and r.get("time"))
            avail = f"{times[0]} ~ {times[-1]}" if times else "无数据"
            raise DataFetchError(
                f"{label}可用数据为 {avail}，未覆盖所选区间（{range_text}）",
                "DATA_RANGE_UNAVAILABLE",
            )
        return with_warmup

    try:
        rows, meta = fetch_raw_klines(settings, force_refresh=force_refresh)
        meta = dict(meta)
        sliced = _fallback_slice(rows, "东方财富")
        return sliced, {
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
        sliced = _fallback_slice(rows, "CNBC 备用源")
        return sliced, {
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
            f"无法抓取所选时间范围（{range_text}）。TradingVue 主源失败，且备用源（东方财富 / CNBC）仅保留最近约 5 个交易日的数据，"
            f"无法覆盖更早的区间。TradingVue：{primary_errors[0][:260] if primary_errors else '未知错误'}；"
            f"东方财富：{primary_errors[1][:220] if len(primary_errors) > 1 else '未知错误'}；"
            f"CNBC：{cnbc_msg[:200]}",
            "DATA_RANGE_FETCH_FAILED",
        ) from exc
