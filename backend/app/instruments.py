"""Instrument catalog: spot gold (XAUUSD) plus Chinese futures 5m instruments.

The workbench is multi-instrument: bars, annotations and fetch runs are keyed by
``Settings.symbol``.  This module is the single source of truth for which
symbols are selectable, how their prices should be ticked and which providers
can serve their 5-minute data.

Chinese futures chain (implemented in :mod:`app.providers.cn_futures`):

1. TradingVue futures (``shfe`` / ``dce`` / ``zce``) for the 70 products it
   covers (e.g. ``rb666`` / ``rb2705``).
2. Eastmoney futures ``kline/get`` for every catalog product (79 products,
   including INE / CFFEX which TradingVue does not carry).
3. Sina futures rolling window.
4. Per-symbol local store.

Hand-typed contract months in the same product family reuse the same mappings
(e.g. ``RB2705`` -> TradingVue ``shfe:rb2705`` + Eastmoney ``113.rb2705``;
``SA2705`` -> TradingVue ``zce:SA2705`` + Eastmoney ``115.SA705``).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_SYMBOL = "XAUUSD"

_CUSTOM_FUTURES_RE = re.compile(r"^(?:[A-Z]{1,3}0|[A-Z]{1,2}\d{3,4})$")
_PRODUCT_SYMBOL_RE = re.compile(r"^([A-Z]{1,2})(\d+)$")


class UnknownInstrumentError(ValueError):
    """Raised when an API caller asks for a symbol outside the catalog."""

    def __init__(self, symbol: str) -> None:
        self.symbol = symbol
        super().__init__(f"未知品种代码：{symbol}（可选 XAUUSD 或中国期货合约，如 AU0、RB0、RB2705）")


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    market: str            # "xauusd" | "cn_futures"
    market_label: str
    exchange: str
    provider: str          # "tradingvue" | "tradingvue_futures" | "eastmoney_futures" | "sina_futures"
    provider_label: str
    session_mode: str      # "gold" | "cn_futures"
    price_decimals: int
    tick_size: float
    sina_symbol: str = ""
    eastmoney_secid: str = ""
    tradingvue_exchange: str = ""
    tradingvue_symbol: str = ""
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
        tradingvue_exchange="X",
        tradingvue_symbol="GOLD",
    )


@dataclass(frozen=True)
class _Product:
    """Per-product metadata shared by the catalog and the symbol mappers."""

    name: str               # display name, e.g. "沪金主连"
    exchange: str           # exchange label shown in the UI
    tick_size: float
    em_market: int          # Eastmoney market id: 113/142/114/115/220
    em_style: str           # "lower" | "upper" | "czce"
    tv_exchange: str = ""   # TradingVue futures path: "shfe" | "dce" | "zce"
    tv_code: str = ""       # TradingVue product code, e.g. "rb", "m", "SA"


def _prod(
    name: str,
    exchange: str,
    tick_size: float,
    em_market: int,
    em_style: str,
    tv_exchange: str = "",
    tv_code: str = "",
) -> _Product:
    return _Product(name, exchange, tick_size, em_market, em_style, tv_exchange, tv_code)


# Product prefix -> metadata.  Insertion order is the catalog display order.
# Covers all 70 products carried by TradingVue's shfe/dce/zce feeds plus the 9
# INE (上期能源) / CFFEX (中金所) products served by Eastmoney/Sina only.
# Eastmoney code forms: SHFE/INE/DCE lowercase + 4 digits (main = "<code>m"),
# CZCE uppercase + 3 digits (main = "<code>M"), CFFEX uppercase + 4 digits.
# TradingVue code forms: SHFE/DCE lowercase + 4 digits / main "<code>666",
# CZCE uppercase + 4 digits (main "<code>666").
_FUTURES_PRODUCTS: dict[str, _Product] = {
    # 上期所 SHFE (20 products, all on TradingVue)
    "AU": _prod("沪金主连", "上期所", 0.02, 113, "lower", "shfe", "au"),
    "AG": _prod("沪银主连", "上期所", 1.0, 113, "lower", "shfe", "ag"),
    "CU": _prod("沪铜主连", "上期所", 10.0, 113, "lower", "shfe", "cu"),
    "RB": _prod("螺纹钢主连", "上期所", 1.0, 113, "lower", "shfe", "rb"),
    "HC": _prod("热卷主连", "上期所", 1.0, 113, "lower", "shfe", "hc"),
    "BU": _prod("沥青主连", "上期所", 1.0, 113, "lower", "shfe", "bu"),
    "FU": _prod("燃油主连", "上期所", 1.0, 113, "lower", "shfe", "fu"),
    "RU": _prod("天然橡胶主连", "上期所", 5.0, 113, "lower", "shfe", "ru"),
    "SS": _prod("不锈钢主连", "上期所", 5.0, 113, "lower", "shfe", "ss"),
    "AO": _prod("氧化铝主连", "上期所", 1.0, 113, "lower", "shfe", "ao"),
    "AD": _prod("铝合金主连", "上期所", 5.0, 113, "lower", "shfe", "ad"),
    "AL": _prod("沪铝主连", "上期所", 5.0, 113, "lower", "shfe", "al"),
    "BR": _prod("合成橡胶主连", "上期所", 5.0, 113, "lower", "shfe", "br"),
    "NI": _prod("沪镍主连", "上期所", 10.0, 113, "lower", "shfe", "ni"),
    "OP": _prod("胶版纸主连", "上期所", 1.0, 113, "lower", "shfe", "op"),
    "PB": _prod("沪铅主连", "上期所", 5.0, 113, "lower", "shfe", "pb"),
    "SN": _prod("沪锡主连", "上期所", 10.0, 113, "lower", "shfe", "sn"),
    "SP": _prod("纸浆主连", "上期所", 2.0, 113, "lower", "shfe", "sp"),
    "WR": _prod("线材主连", "上期所", 1.0, 113, "lower", "shfe", "wr"),
    "ZN": _prod("沪锌主连", "上期所", 5.0, 113, "lower", "shfe", "zn"),
    # 上期能源 INE (5 products, Eastmoney/Sina only)
    "SC": _prod("原油主连", "上期能源", 0.1, 142, "lower"),
    "LU": _prod("低硫燃料油主连", "上期能源", 1.0, 142, "lower"),
    "NR": _prod("20号胶主连", "上期能源", 5.0, 142, "lower"),
    "BC": _prod("国际铜主连", "上期能源", 10.0, 142, "lower"),
    "EC": _prod("集运指数(欧线)主连", "上期能源", 0.1, 142, "lower"),
    # 大商所 DCE (23 products, all on TradingVue)
    "I": _prod("铁矿石主连", "大商所", 0.5, 114, "lower", "dce", "i"),
    "JM": _prod("焦煤主连", "大商所", 0.5, 114, "lower", "dce", "jm"),
    "J": _prod("焦炭主连", "大商所", 0.5, 114, "lower", "dce", "j"),
    "M": _prod("豆粕主连", "大商所", 1.0, 114, "lower", "dce", "m"),
    "Y": _prod("豆油主连", "大商所", 2.0, 114, "lower", "dce", "y"),
    "P": _prod("棕榈油主连", "大商所", 2.0, 114, "lower", "dce", "p"),
    "L": _prod("塑料主连", "大商所", 1.0, 114, "lower", "dce", "l"),
    "V": _prod("PVC主连", "大商所", 1.0, 114, "lower", "dce", "v"),
    "PP": _prod("聚丙烯主连", "大商所", 1.0, 114, "lower", "dce", "pp"),
    "EG": _prod("乙二醇主连", "大商所", 1.0, 114, "lower", "dce", "eg"),
    "EB": _prod("苯乙烯主连", "大商所", 1.0, 114, "lower", "dce", "eb"),
    "PG": _prod("液化石油气主连", "大商所", 1.0, 114, "lower", "dce", "pg"),
    "A": _prod("豆一主连", "大商所", 1.0, 114, "lower", "dce", "a"),
    "B": _prod("豆二主连", "大商所", 1.0, 114, "lower", "dce", "b"),
    "BB": _prod("胶合板主连", "大商所", 0.05, 114, "lower", "dce", "bb"),
    "BZ": _prod("纯苯主连", "大商所", 1.0, 114, "lower", "dce", "bz"),
    "C": _prod("玉米主连", "大商所", 1.0, 114, "lower", "dce", "c"),
    "CS": _prod("玉米淀粉主连", "大商所", 1.0, 114, "lower", "dce", "cs"),
    "FB": _prod("纤维板主连", "大商所", 0.5, 114, "lower", "dce", "fb"),
    "JD": _prod("鸡蛋主连", "大商所", 1.0, 114, "lower", "dce", "jd"),
    "LG": _prod("原木主连", "大商所", 0.5, 114, "lower", "dce", "lg"),
    "LH": _prod("生猪主连", "大商所", 5.0, 114, "lower", "dce", "lh"),
    "RR": _prod("粳米主连", "大商所", 1.0, 114, "lower", "dce", "rr"),
    # 郑商所 CZCE (27 products, all on TradingVue)
    "SA": _prod("纯碱主连", "郑商所", 1.0, 115, "czce", "zce", "SA"),
    "TA": _prod("PTA主连", "郑商所", 2.0, 115, "czce", "zce", "TA"),
    "MA": _prod("甲醇主连", "郑商所", 1.0, 115, "czce", "zce", "MA"),
    "FG": _prod("玻璃主连", "郑商所", 1.0, 115, "czce", "zce", "FG"),
    "RM": _prod("菜粕主连", "郑商所", 1.0, 115, "czce", "zce", "RM"),
    "CF": _prod("棉花主连", "郑商所", 5.0, 115, "czce", "zce", "CF"),
    "SR": _prod("白糖主连", "郑商所", 1.0, 115, "czce", "zce", "SR"),
    "AP": _prod("苹果主连", "郑商所", 1.0, 115, "czce", "zce", "AP"),
    "CJ": _prod("红枣主连", "郑商所", 5.0, 115, "czce", "zce", "CJ"),
    "CY": _prod("棉纱主连", "郑商所", 5.0, 115, "czce", "zce", "CY"),
    "JR": _prod("粳稻主连", "郑商所", 1.0, 115, "czce", "zce", "JR"),
    "OI": _prod("菜籽油主连", "郑商所", 1.0, 115, "czce", "zce", "OI"),
    "PF": _prod("短纤主连", "郑商所", 2.0, 115, "czce", "zce", "PF"),
    "PK": _prod("花生主连", "郑商所", 2.0, 115, "czce", "zce", "PK"),
    "PL": _prod("丙烯主连", "郑商所", 1.0, 115, "czce", "zce", "PL"),
    "PM": _prod("普麦主连", "郑商所", 1.0, 115, "czce", "zce", "PM"),
    "PR": _prod("瓶片主连", "郑商所", 2.0, 115, "czce", "zce", "PR"),
    "PX": _prod("对二甲苯主连", "郑商所", 2.0, 115, "czce", "zce", "PX"),
    "RI": _prod("早籼稻主连", "郑商所", 1.0, 115, "czce", "zce", "RI"),
    "RS": _prod("菜籽主连", "郑商所", 1.0, 115, "czce", "zce", "RS"),
    "SF": _prod("硅铁主连", "郑商所", 2.0, 115, "czce", "zce", "SF"),
    "SH": _prod("烧碱主连", "郑商所", 1.0, 115, "czce", "zce", "SH"),
    "SM": _prod("锰硅主连", "郑商所", 2.0, 115, "czce", "zce", "SM"),
    "SO": _prod("葵油主连", "郑商所", 1.0, 115, "czce", "zce", "SO"),
    "UR": _prod("尿素主连", "郑商所", 1.0, 115, "czce", "zce", "UR"),
    "WH": _prod("强麦主连", "郑商所", 1.0, 115, "czce", "zce", "WH"),
    "ZC": _prod("动力煤主连", "郑商所", 0.2, 115, "czce", "zce", "ZC"),
    # 中金所 CFFEX (4 products, no night session; Eastmoney/Sina only)
    "IF": _prod("沪深300股指主连", "中金所", 0.2, 220, "upper"),
    "IH": _prod("上证50股指主连", "中金所", 0.2, 220, "upper"),
    "IC": _prod("中证500股指主连", "中金所", 0.2, 220, "upper"),
    "IM": _prod("中证1000股指主连", "中金所", 0.2, 220, "upper"),
}


def futures_eastmoney_secid(symbol: str) -> str:
    """Map a catalog / custom futures code to Eastmoney's ``<market>.<code>``.

    ``RB0`` -> ``113.rbm`` (main continuous), ``RB2705`` -> ``113.rb2705``,
    ``SA2705`` / ``SA705`` -> ``115.SA705`` (CZCE drops the leading year digit),
    ``IF2703`` -> ``220.IF2703``.  Unknown product prefixes return ``""``.
    """
    m = _PRODUCT_SYMBOL_RE.fullmatch(symbol.strip().upper())
    if not m:
        return ""
    product, digits = m.group(1), m.group(2)
    info = _FUTURES_PRODUCTS.get(product)
    if info is None:
        return ""
    if digits == "0":
        code = product.lower() + "m" if info.em_style == "lower" else product.upper() + "M"
    elif info.em_style == "czce":
        if len(digits) == 4:
            digits = digits[1:]
        if len(digits) != 3:
            return ""
        code = product.upper() + digits
    elif info.em_style in ("lower", "upper"):
        if len(digits) != 4:
            return ""
        code = (product.lower() if info.em_style == "lower" else product.upper()) + digits
    else:
        return ""
    return f"{info.em_market}.{code}"


def futures_tradingvue_code(symbol: str) -> tuple[str, str]:
    """Map a catalog / custom futures code to ``(tv_exchange, tv_code)``.

    TradingVue carries SHFE / DCE / CZCE only:
      * ``AU0`` -> ``("shfe", "au666")`` (``{code}666`` is 主连)
      * ``RB2705`` -> ``("shfe", "rb2705")``; ``M2705`` -> ``("dce", "m2705")``
      * ``SA2705`` / ``SA705`` -> ``("zce", "SA2705")`` (CZCE 4-digit code)
    INE / CFFEX and unknown product prefixes return ``("", "")``.
    """
    m = _PRODUCT_SYMBOL_RE.fullmatch(symbol.strip().upper())
    if not m:
        return "", ""
    product, digits = m.group(1), m.group(2)
    info = _FUTURES_PRODUCTS.get(product)
    if info is None or not info.tv_exchange or not info.tv_code:
        return "", ""
    if digits == "0":
        return info.tv_exchange, f"{info.tv_code}666"
    if info.tv_exchange in ("shfe", "dce"):
        if len(digits) != 4:
            return "", ""
        return info.tv_exchange, f"{info.tv_code}{digits}"
    if info.tv_exchange == "zce":
        if len(digits) == 3:
            # CZCE's 3-digit short form (SA705) belongs to the 2020s (SA2705).
            digits = "2" + digits
        if len(digits) != 4:
            return "", ""
        return info.tv_exchange, f"{info.tv_code}{digits}"
    return "", ""


def _cn(symbol: str, name: str, exchange: str, tick_size: float, *, custom: bool = False) -> Instrument:
    em_secid = futures_eastmoney_secid(symbol)
    tv_exchange, tv_symbol = futures_tradingvue_code(symbol)
    if tv_symbol:
        provider, provider_label = "tradingvue_futures", "TradingVue 期货"
    elif em_secid:
        provider, provider_label = "eastmoney_futures", "东方财富期货"
    else:
        provider, provider_label = "sina_futures", "新浪期货"
    return Instrument(
        symbol=symbol,
        name=name,
        market="cn_futures",
        market_label="中国期货",
        exchange=exchange,
        provider=provider,
        provider_label=provider_label,
        session_mode="cn_futures",
        price_decimals=2,
        tick_size=tick_size,
        sina_symbol=symbol,
        eastmoney_secid=em_secid,
        tradingvue_exchange=tv_exchange,
        tradingvue_symbol=tv_symbol,
        custom=custom,
    )


INSTRUMENTS: tuple[Instrument, ...] = (
    _gold(),
    *(
        _cn(f"{prefix}0", product.name, product.exchange, product.tick_size)
        for prefix, product in _FUTURES_PRODUCTS.items()
    ),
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
        # Custom futures contract code, e.g. RB2705 (specific month) or XX0.
        m = _PRODUCT_SYMBOL_RE.fullmatch(sym)
        info = _FUTURES_PRODUCTS.get(m.group(1)) if m else None
        exchange = info.exchange if info else "自定义合约"
        tick_size = info.tick_size if info else 1.0
        return _cn(sym, f"{sym} 中国期货", exchange, tick_size, custom=True)
    raise UnknownInstrumentError(sym)


def list_instruments() -> list[Instrument]:
    return list(INSTRUMENTS)


def catalog_public() -> list[dict[str, Any]]:
    return [i.to_public() for i in INSTRUMENTS]
