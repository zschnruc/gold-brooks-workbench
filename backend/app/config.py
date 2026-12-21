from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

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


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    root_dir: Path
    data_dir: Path
    db_path: Path
    cache_dir: Path
    symbol: str
    display_symbol: str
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
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout: float
    llm_temperature: float
    llm_max_bars: int
    llm_enabled: bool

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_enabled and self.llm_base_url and self.llm_api_key and self.llm_model)

    @property
    def llm_base_url_host(self) -> str:
        if not self.llm_base_url:
            return ""
        try:
            from urllib.parse import urlparse

            return urlparse(self.llm_base_url).netloc
        except Exception:
            return ""


def get_settings() -> Settings:
    data_dir = Path(os.environ.get("WORKBENCH_DATA_DIR", str(ROOT_DIR / "data"))).resolve()
    db_path = Path(os.environ.get("WORKBENCH_DB_PATH", str(data_dir / "workbench.sqlite"))).resolve()
    return Settings(
        root_dir=ROOT_DIR,
        data_dir=data_dir,
        db_path=db_path,
        cache_dir=data_dir / "cache",
        symbol="XAUUSD",
        display_symbol="XAUUSD",
        interval="5m",
        interval_minutes=5,
        eastmoney_secid=os.environ.get("EASTMONEY_SECID", "122.XAU"),
        eastmoney_klt=os.environ.get("EASTMONEY_KLT", "5"),
        eastmoney_lmt=int(os.environ.get("EASTMONEY_LMT", "2000")),
        eastmoney_ut="fa5fd1943c7b386f172d6893dbfba10b",
        default_days=int(os.environ.get("DEFAULT_DAYS", "3")),
        tick_size=0.01,
        entry_valid_bars=int(os.environ.get("ENTRY_VALID_BARS", "3")),
        horizon_bars=int(os.environ.get("HORIZON_BARS", "24")),
        target_r=float(os.environ.get("TARGET_R", "1.0")),
        target2_r=float(os.environ.get("TARGET2_R", "2.0")),
        timezone_display=os.environ.get("DISPLAY_TIMEZONE", "Asia/Shanghai"),
        llm_base_url=os.environ.get("LLM_BASE_URL", "").rstrip("/"),
        llm_api_key=os.environ.get("LLM_API_KEY", ""),
        llm_model=os.environ.get("LLM_MODEL", ""),
        llm_timeout=float(os.environ.get("LLM_TIMEOUT", "60")),
        llm_temperature=float(os.environ.get("LLM_TEMPERATURE", "0.1")),
        llm_max_bars=int(os.environ.get("LLM_MAX_BARS", "60")),
        llm_enabled=_env_bool("LLM_ENABLED", True),
    )
