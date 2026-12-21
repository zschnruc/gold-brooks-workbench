from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..config import Settings
from ..providers.eastmoney import DataFetchError
from .legacy_analyzer import Bar
from .sessions import SHANGHAI, compute_gaps, is_bar_complete, iso_utc, parse_eastmoney_time, session_date_for


@dataclass
class NormalizedData:
    bars: list[Bar]
    display_bars: list[Bar]
    sessions: list[str]
    display_sessions: set[str]
    gaps: list[dict[str, Any]]
    intraday_gaps: list[dict[str, Any]]
    incomplete_count: int
    data_hash: str
    data_hash_short: str
    source: str
    rejected_count: int = 0
    duplicate_count: int = 0
    warnings: list[str] = field(default_factory=list)


def _valid_ohlc(open_: float, high: float, low: float, close: float) -> bool:
    if not all(math.isfinite(v) and v > 0 for v in (open_, high, low, close)):
        return False
    eps = 1e-6
    return low <= min(open_, close) + eps and high >= max(open_, close) - eps and low <= high + eps


def hash_bars(bars: list[Bar]) -> str:
    h = hashlib.sha256()
    for b in sorted(bars, key=lambda x: x.ts_utc):
        h.update(
            f"{b.ts_utc.astimezone(timezone.utc).isoformat()}|{b.open:.2f}|{b.high:.2f}|"
            f"{b.low:.2f}|{b.close:.2f};".encode("utf-8")
        )
    return h.hexdigest()


def normalize_raw_rows(
    raw_rows: list[dict[str, Any]],
    settings: Settings,
    source: str = "eastmoney",
    days: int | None = None,
    now: datetime | None = None,
) -> NormalizedData:
    """Normalize provider rows into workbench bars.

    raw row keys: time (Beijing wall time), open, high, low, close, volume.
    """
    days = days or settings.default_days
    now = now or datetime.now(timezone.utc)
    warnings: list[str] = []

    by_ts: dict[datetime, Bar] = {}
    rejected = 0
    duplicates = 0
    for row in raw_rows:
        try:
            ts_utc = parse_eastmoney_time(str(row["time"]))
            o = float(row["open"])
            h = float(row["high"])
            l = float(row["low"])
            c = float(row["close"])
            v = float(row.get("volume") or 0.0)
        except (KeyError, TypeError, ValueError):
            rejected += 1
            continue
        if not _valid_ohlc(o, h, l, c):
            rejected += 1
            continue
        if ts_utc in by_ts:
            duplicates += 1
        bar = Bar(
            index=0,
            ts_utc=ts_utc,
            session_date=session_date_for(ts_utc),
            open=round(o, 2),
            high=round(h, 2),
            low=round(l, 2),
            close=round(c, 2),
            volume=round(v, 2),
            is_complete=is_bar_complete(ts_utc, settings.interval_minutes, now),
        )
        by_ts[ts_utc] = bar

    if not by_ts:
        raise DataFetchError("没有通过校验的 K 线数据（可能全部字段非法）", "DATA_INVALID")

    all_bars = sorted(by_ts.values(), key=lambda b: b.ts_utc)
    for i, b in enumerate(all_bars):
        b.index = i

    sessions_all = sorted({b.session_date for b in all_bars})
    display_sessions_list = sessions_all[-days:]
    display_set = set(display_sessions_list)
    display_bars = [b for b in all_bars if b.session_date in display_set]

    gaps = compute_gaps(
        [
            {
                "ts_utc": b.ts_utc,
                "session_date": b.session_date,
            }
            for b in display_bars
        ],
        interval_minutes=settings.interval_minutes,
    )
    intraday_gaps = [g for g in gaps if g["kind"] == "intraday_gap"]
    incomplete_count = sum(1 for b in display_bars if not b.is_complete)
    data_hash = hash_bars(display_bars)

    if rejected:
        warnings.append(f"{rejected} 行 K 线未通过 OHLC 校验，已忽略")
    if duplicates:
        warnings.append(f"{duplicates} 个重复时间戳，已保留最后一条")
    if intraday_gaps:
        warnings.append(f"盘内存在 {len(intraday_gaps)} 处 5 分钟以上缺口")
    if incomplete_count:
        warnings.append(f"末尾有 {incomplete_count} 根未完成 K 线（不参与规则分析）")

    return NormalizedData(
        bars=all_bars,
        display_bars=display_bars,
        sessions=display_sessions_list,
        display_sessions=display_set,
        gaps=gaps,
        intraday_gaps=intraday_gaps,
        incomplete_count=incomplete_count,
        data_hash=data_hash,
        data_hash_short=data_hash[:12],
        source=source,
        rejected_count=rejected,
        duplicate_count=duplicates,
        warnings=warnings,
    )


def bar_to_db_row(bar: Bar, settings: Settings, source: str, fetched_at: str) -> dict[str, Any]:
    return {
        "symbol": settings.symbol,
        "interval": settings.interval,
        "ts_utc": iso_utc(bar.ts_utc),
        "session_date": bar.session_date,
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "volume": bar.volume,
        "source": source,
        "fetched_at": fetched_at,
        "is_complete": 1 if bar.is_complete else 0,
    }


def raw_row_time_to_beijing(ts_utc: datetime) -> str:
    return ts_utc.astimezone(SHANGHAI).strftime("%Y-%m-%d %H:%M")
