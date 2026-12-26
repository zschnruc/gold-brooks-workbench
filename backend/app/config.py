from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

from .instruments import DEFAULT_SYMBOL, Instrument, resolve_instrument

ROOT_DIR = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader so the project needs no extra dependency."""
    if not path.exists():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


_load_dotenv(ROOT_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    root_dir: Path
    data_dir: Path
    db_path: Path
    cache_dir: Path
    symbol: str
    display_symbol: str
    symbol_name: str
    market: str
    market_label: str
    exchange: str
    provider: str
    provider_label: str
    session_mode: str
    sina_symbol: str
    tradingvue_exchange: str
    tradingvue_symbol: str
    price_decimals: int
    interval: str
    interval_minutes: int
    eastmoney_secid: str
    eastmoney_klt: str
    eastmoney_lmt: int
    eastmoney_ut: str
    default_days: int
    tick_size: float
    entry_valid_bars: int
    horizon_bars: int
    target_r: float
    target2_r: float
    timezone_display: str


def _base_settings() -> Settings:
    data_dir = Path(os.environ.get("WORKBENCH_DATA_DIR", str(ROOT_DIR / "data"))).resolve()
    db_path = Path(os.environ.get("WORKBENCH_DB_PATH", str(data_dir / "workbench.sqlite"))).resolve()
    gold = resolve_instrument(DEFAULT_SYMBOL)
    return Settings(
        root_dir=ROOT_DIR,
        data_dir=data_dir,
        db_path=db_path,
        cache_dir=data_dir / "cache",
        symbol=gold.symbol,
        display_symbol=gold.symbol,
        symbol_name=gold.name,
        market=gold.market,
        market_label=gold.market_label,
        exchange=gold.exchange,
        provider=gold.provider,
        provider_label=gold.provider_label,
        session_mode=gold.session_mode,
        sina_symbol=gold.sina_symbol,
        tradingvue_exchange=gold.tradingvue_exchange or "X",
        tradingvue_symbol=gold.tradingvue_symbol or "GOLD",
        price_decimals=gold.price_decimals,
        interval="5m",
        interval_minutes=5,
        eastmoney_secid=os.environ.get("EASTMONEY_SECID", "122.XAU"),
        eastmoney_klt=os.environ.get("EASTMONEY_KLT", "5"),
        eastmoney_lmt=int(os.environ.get("EASTMONEY_LMT", "2000")),
        eastmoney_ut="fa5fd1943c7b386f172d6893dbfba10b",
        default_days=int(os.environ.get("DEFAULT_DAYS", "3")),
        tick_size=gold.tick_size,
        entry_valid_bars=int(os.environ.get("ENTRY_VALID_BARS", "3")),
        horizon_bars=int(os.environ.get("HORIZON_BARS", "24")),
        target_r=float(os.environ.get("TARGET_R", "1.0")),
        target2_r=float(os.environ.get("TARGET2_R", "2.0")),
        timezone_display=os.environ.get("DISPLAY_TIMEZONE", "Asia/Shanghai"),
    )


def _apply_instrument(base: Settings, instrument: Instrument) -> Settings:
    return replace(
        base,
        symbol=instrument.symbol,
        display_symbol=instrument.symbol,
        symbol_name=instrument.name,
        market=instrument.market,
        market_label=instrument.market_label,
        exchange=instrument.exchange,
        provider=instrument.provider,
        provider_label=instrument.provider_label,
        session_mode=instrument.session_mode,
        sina_symbol=instrument.sina_symbol,
        tradingvue_exchange=(
            instrument.tradingvue_exchange if instrument.market == "cn_futures" else base.tradingvue_exchange
        ),
        tradingvue_symbol=(
            instrument.tradingvue_symbol if instrument.market == "cn_futures" else base.tradingvue_symbol
        ),
        price_decimals=instrument.price_decimals,
        tick_size=instrument.tick_size,
        eastmoney_secid=(
            instrument.eastmoney_secid if instrument.market == "cn_futures" else base.eastmoney_secid
        ),
    )


def get_settings(symbol: str | None = None) -> Settings:
    """Settings for the default instrument or an explicitly selected symbol.

    Raises :class:`app.instruments.UnknownInstrumentError` for unknown codes.
    """
    base = _base_settings()
    if symbol is None or str(symbol).strip() == "":
        return base
    return _apply_instrument(base, resolve_instrument(str(symbol)))
