"""Instrument catalog: spot gold (XAUUSD) plus Chinese futures 5m sources.

The workbench is multi-instrument: bars, annotations and fetch runs are keyed by
``Settings.symbol``.  This module is the single source of truth for which
symbols are selectable, how their prices should be ticked and which provider
serves their 5-minute data.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_SYMBOL = "XAUUSD"

_CUSTOM_FUTURES_RE = re.compile(r"^(?:[A-Z]{1,3}0|[A-Z]{1,2}\d{3,4})$")


class UnknownInstrumentError(ValueError):
    """Raised when an API caller asks for a symbol outside the catalog."""

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        super().__init__(f"未知品种代码：{symbol}（可选 XAUUSD 或中国期货合约，如 AU0、RB0、RB2605）")


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    market: str            # "xauusd" | "cn_futures"
    market_label: str
    exchange: str
    provider: str          # "tradingvue" | "eastmoney_futures"
    provider_label: str
    session_mode: str      # "gold" | "cn_futures"
    price_decimals: int
    tick_size: float
    sina_symbol: str = ""
    eastmoney_secid: str = ""
    custom: bool = False

    def to_public(self) -> dict[str, Any]:
        return asdict(self)


def _gold() -> Instrument:
    return Instrument(
        symbol="XAUUSD",
        name="现货黄金 / 美元",
        market="xauusd",
        market_label="现货黄金",
        exchange="伦敦金现",
        provider="tradingvue",
        provider_label="TradingVue",
        session_mode="gold",
        price_decimals=2,
        tick_size=0.01,
    )


# Product prefix -> (Eastmoney market id, exchange label, tick size, code style).
# Eastmoney markets: 113 上期所 SHFE, 142 上期能源 INE, 114 大商所 DCE,
# 115 郑商所 CZCE (3-digit month codes, uppercase), 220 中金所 CFFEX (uppercase).
_FUTURES_PRODUCTS: dict[str, tuple[int, str, float, str]] = {
    # 上期所 SHFE
    "AU": (113, "上期所", 0.02, "lower"),
    "AG": (113, "上期所", 1.0, "lower"),
    "CU": (113, "上期所", 10.0, "lower"),
    "RB": (113, "上期所", 1.0, "lower"),
    "HC": (113, "上期所", 1.0, "lower"),
    "BU": (113, "上期所", 1.0, "lower"),
    "FU": (113, "上期所", 1.0, "lower"),
    "RU": (113, "上期所", 5.0, "lower"),
    "SS": (113, "上期所", 5.0, "lower"),
    "AO": (113, "上期所", 1.0, "lower"),
    # 上期能源 INE
    "SC": (142, "上期能源", 0.1, "lower"),
    "LU": (142, "上期能源", 1.0, "lower"),
    "NR": (142, "上期能源", 5.0, "lower"),
    "BC": (142, "上期能源", 10.0, "lower"),
    "EC": (142, "上期能源", 0.1, "lower"),
    # 大商所 DCE
    "I": (114, "大商所", 0.5, "lower"),
    "JM": (114, "大商所", 0.5, "lower"),
    "J": (114, "大商所", 0.5, "lower"),
    "M": (114, "大商所", 1.0, "lower"),
    "Y": (114, "大商所", 2.0, "lower"),
    "P": (114, "大商所", 2.0, "lower"),
    "L": (114, "大商所", 1.0, "lower"),
    "V": (114, "大商所", 1.0, "lower"),
    "PP": (114, "大商所", 1.0, "lower"),
    "EG": (114, "大商所", 1.0, "lower"),
    "EB": (114, "大商所", 1.0, "lower"),
    "PG": (114, "大商所", 1.0, "lower"),
    # 郑商所 CZCE
    "SA": (115, "郑商所", 1.0, "czce"),
    "TA": (115, "郑商所", 2.0, "czce"),
    "MA": (115, "郑商所", 1.0, "czce"),
    "FG": (115, "郑商所", 1.0, "czce"),
    "RM": (115, "郑商所", 1.0, "czce"),
    "CF": (115, "郑商所", 5.0, "czce"),
    "SR": (115, "郑商所", 1.0, "czce"),
    # 中金所 CFFEX（股指期货，无夜盘）
    "IF": (220, "中金所", 0.2, "upper"),
    "IH": (220, "中金所", 0.2, "upper"),
    "IC": (220, "中金所", 0.2, "upper"),
    "IM": (220, "中金所", 0.2, "upper"),
}

_PRODUCT_SYMBOL_RE = re.compile(r"^([A-Z]{1,2})(\d+)$")


def futures_eastmoney_secid(symbol: str) -> str:
    """Map a catalog / custom futures code to Eastmoney's ``<market>.<code>``.

    ``RB0`` -> ``113.rbm`` (main continuous), ``RB2705`` -> ``113.rb2705``,
    ``SA2705`` -> ``115.SA705`` (CZCE drops the leading year digit),
    ``IF2703`` -> ``220.IF2703``.  Unknown product prefixes return ``""`` so the
    provider can fall back to Sina for hand-typed exotic codes.
    """
    m = _PRODUCT_SYMBOL_RE.fullmatch(symbol.strip().upper())
    if not m:
        return ""
    product, digits = m.group(1), m.group(2)
    info = _FUTURES_PRODUCTS.get(product)
    if info is None:
        return ""
    market, _exchange, _tick, style = info
    if digits == "0":
        code = product.lower() + "m" if style == "lower" else product.upper() + "M"
    elif style == "czce":
        if len(digits) == 4:
            digits = digits[1:]
        if len(digits) != 3:
            return ""
        code = product.upper() + digits
    elif style in ("lower", "upper"):
        if len(digits) != 4:
            return ""
        code = (product.lower() if style == "lower" else product.upper()) + digits
    else:
        return ""
    return f"{market}.{code}"


def _cn(symbol: str, name: str, exchange: str, tick_size: float, *, custom: bool = False) -> Instrument:
    return Instrument(
        symbol=symbol,
        name=name,
        market="cn_futures",
        market_label="中国期货",
        exchange=exchange,
        provider="eastmoney_futures",
        provider_label="东方财富期货",
        session_mode="cn_futures",
        price_decimals=2,
        tick_size=tick_size,
        sina_symbol=symbol,
        eastmoney_secid=futures_eastmoney_secid(symbol),
        custom=custom,
    )


# Verified against Sina's InnerFuturesNewService.getFewMinLine (type=5) on
# 2026-12-26.  ``0`` suffix = 主力连续 (main continuous contract).
INSTRUMENTS: tuple[Instrument, ...] = (
    _gold(),
    # 上期所 SHFE
    _cn("AU0", "沪金主连", "上期所", 0.02),
    _cn("AG0", "沪银主连", "上期所", 1.0),
    _cn("CU0", "沪铜主连", "上期所", 10.0),
    _cn("RB0", "螺纹钢主连", "上期所", 1.0),
    _cn("HC0", "热卷主连", "上期所", 1.0),
    _cn("BU0", "沥青主连", "上期所", 1.0),
    _cn("FU0", "燃油主连", "上期所", 1.0),
    _cn("RU0", "天然橡胶主连", "上期所", 5.0),
    _cn("SS0", "不锈钢主连", "上期所", 5.0),
    _cn("AO0", "氧化铝主连", "上期所", 1.0),
    # 上期能源 INE
    _cn("SC0", "原油主连", "上期能源", 0.1),
    _cn("LU0", "低硫燃料油主连", "上期能源", 1.0),
    _cn("NR0", "20号胶主连", "上期能源", 5.0),
    _cn("BC0", "国际铜主连", "上期能源", 10.0),
    _cn("EC0", "集运指数(欧线)主连", "上期能源", 0.1),
    # 大商所 DCE
    _cn("I0", "铁矿石主连", "大商所", 0.5),
    _cn("JM0", "焦煤主连", "大商所", 0.5),
    _cn("J0", "焦炭主连", "大商所", 0.5),
    _cn("M0", "豆粕主连", "大商所", 1.0),
    _cn("Y0", "豆油主连", "大商所", 2.0),
    _cn("P0", "棕榈油主连", "大商所", 2.0),
    _cn("L0", "塑料主连", "大商所", 1.0),
    _cn("V0", "PVC主连", "大商所", 1.0),
    _cn("PP0", "聚丙烯主连", "大商所", 1.0),
    _cn("EG0", "乙二醇主连", "大商所", 1.0),
    _cn("EB0", "苯乙烯主连", "大商所", 1.0),
    _cn("PG0", "液化石油气主连", "大商所", 1.0),
    # 郑商所 CZCE
    _cn("SA0", "纯碱主连", "郑商所", 1.0),
    _cn("TA0", "PTA主连", "郑商所", 2.0),
    _cn("MA0", "甲醇主连", "郑商所", 1.0),
    _cn("FG0", "玻璃主连", "郑商所", 1.0),
    _cn("RM0", "菜粕主连", "郑商所", 1.0),
    _cn("CF0", "棉花主连", "郑商所", 5.0),
    _cn("SR0", "白糖主连", "郑商所", 1.0),
    # 中金所 CFFEX（股指期货，无夜盘）
    _cn("IF0", "沪深300股指主连", "中金所", 0.2),
    _cn("IH0", "上证50股指主连", "中金所", 0.2),
    _cn("IC0", "中证500股指主连", "中金所", 0.2),
    _cn("IM0", "中证1000股指主连", "中金所", 0.2),
)

_BY_SYMBOL: dict[str, Instrument] = {i.symbol: i for i in INSTRUMENTS}


def normalize_symbol(symbol: str | None) -> str:
    raw = (symbol or "").strip().upper()
    return raw or DEFAULT_SYMBOL


def resolve_instrument(symbol: str | None) -> Instrument:
    """Return the catalog entry, or a synthetic entry for custom futures codes."""
    sym = normalize_symbol(symbol)
    hit = _BY_SYMBOL.get(sym)
    if hit is not None:
        return hit
    if _CUSTOM_FUTURES_RE.fullmatch(sym):
        # Custom futures contract code, e.g. RB2705 (specific month) or ZN0.
        m = _PRODUCT_SYMBOL_RE.fullmatch(sym)
        info = _FUTURES_PRODUCTS.get(m.group(1)) if m else None
        exchange = info[1] if info else "自定义合约"
        tick_size = info[2] if info else 1.0
        return _cn(sym, f"{sym} 中国期货", exchange, tick_size, custom=True)
    raise UnknownInstrumentError(sym)


def list_instruments() -> list[Instrument]:
    return list(INSTRUMENTS)


def catalog_public() -> list[dict[str, Any]]:
    return [i.to_public() for i in INSTRUMENTS]
