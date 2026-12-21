from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
NEW_YORK = ZoneInfo("America/New_York")
UTC = timezone.utc


def parse_eastmoney_time(value: str) -> datetime:
    """Eastmoney kline timestamps look like '2026-12-21 19:15' and are Beijing time."""
    dt = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M")
    return dt.replace(tzinfo=SHANGHAI).astimezone(UTC)


def parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def session_date_for(ts_utc: datetime) -> str:
    """CME-style trading date: New York local time + 7 hours.

    Sunday 18:00 ET -> Monday session; Monday 17:00 ET -> Tuesday session.
    """
    et = ts_utc.astimezone(NEW_YORK)
    naive = et.replace(tzinfo=None)
    return (naive + timedelta(hours=7)).date().isoformat()


def is_bar_complete(ts_utc: datetime, interval_minutes: int = 5, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    return ts_utc + timedelta(minutes=interval_minutes) <= now


def display_time(ts_utc: datetime, tz: str = "Asia/Shanghai") -> str:
    return ts_utc.astimezone(ZoneInfo(tz)).strftime("%m-%d %H:%M")


def compute_gaps(bars: Iterable[dict[str, Any]], interval_minutes: int = 5) -> list[dict[str, Any]]:
    ordered = sorted(bars, key=lambda b: b["ts_utc"])
    gaps: list[dict[str, Any]] = []
    step = timedelta(minutes=interval_minutes)
    for prev, cur in zip(ordered, ordered[1:]):
        delta = cur["ts_utc"] - prev["ts_utc"]
        if delta > step:
            kind = "session_break" if prev.get("session_date") != cur.get("session_date") else "intraday_gap"
            gaps.append(
                {
                    "from_ts": iso_utc(prev["ts_utc"]),
                    "to_ts": iso_utc(cur["ts_utc"]),
                    "minutes": int(delta.total_seconds() // 60),
                    "kind": kind,
                }
            )
    return gaps
