from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
UTC = timezone.utc

# Gold trading sessions in Beijing time (UTC+8).
# Asia is fixed 09:00-15:00 Beijing. US is RTH 09:30-16:00 New York, so its
# Beijing window shifts with US daylight saving time:
# DST: second Sunday of March 07:00 UTC -> first Sunday of November 06:00 UTC.
# Summer (EDT, UTC-4): US RTH = Beijing 21:30-next day 04:00; Europe 15:00-21:30.
# Winter (EST, UTC-5): US RTH = Beijing 22:30-next day 05:00; Europe 15:00-22:30.
GOLD_SESSION_IDS = ("asian", "european", "us")
SESSION_WINDOWS = {
    "summer": {
        "asian": (9 * 60, 15 * 60, "09:00–15:00"),
        "european": (15 * 60, 21 * 60 + 30, "15:00–21:30"),
        "us": (21 * 60 + 30, 28 * 60, "21:30–次日 04:00"),
    },
    "winter": {
        "asian": (9 * 60, 15 * 60, "09:00–15:00"),
        "european": (15 * 60, 22 * 60 + 30, "15:00–22:30"),
        "us": (22 * 60 + 30, 29 * 60, "22:30–次日 05:00"),
    },
}


def _nth_weekday(year: int, month: int, weekday: int, nth: int) -> datetime:
    first = datetime(year, month, 1, tzinfo=UTC)
    day = 1 + (weekday - first.weekday()) % 7 + (nth - 1) * 7
    return datetime(year, month, day, tzinfo=UTC)


def is_us_dst(ts_utc: datetime) -> bool:
    """Whether US daylight saving time is active at the given UTC instant."""
    ts_utc = ts_utc.astimezone(UTC)
    start = _nth_weekday(ts_utc.year, 3, 6, 2).replace(hour=7, minute=0)  # 02:00 EST = 07:00 UTC
    end = _nth_weekday(ts_utc.year, 11, 6, 1).replace(hour=6, minute=0)  # 02:00 EDT = 06:00 UTC
    return start <= ts_utc < end


def gold_session_for(ts_utc: datetime) -> str | None:
    """Classify a bar into asian / european / us (Beijing time, US DST aware).

    Returns None for the overnight/market-close gap between sessions.
    """
    local = ts_utc.astimezone(SHANGHAI)
    minute_of_day = local.hour * 60 + local.minute
    season = "summer" if is_us_dst(ts_utc) else "winter"
    for name in GOLD_SESSION_IDS:
        start, end, _ = SESSION_WINDOWS[season][name]
        if start <= minute_of_day < end:
            return name
        # Sessions past midnight also cover 00:00..(end-1440) on the same Beijing date.
        if end > 1440 and 0 <= minute_of_day < end - 1440:
            return name
    return None


def gold_session_meta(ts_utc: datetime | None = None) -> dict[str, Any]:
    """Public description of the active session windows for UI display."""
    ts_utc = ts_utc or datetime.now(UTC)
    season = "summer" if is_us_dst(ts_utc) else "winter"
    windows = SESSION_WINDOWS[season]
    return {
        "season": season,
        "dst": season == "summer",
        "label": "夏令时（EDT）" if season == "summer" else "冬令时（EST）",
        "timezone": "Asia/Shanghai",
        "keys": list(GOLD_SESSION_IDS),
        "windows": {
            name: {"start": start, "end": end, "text": text}
            for name, (start, end, text) in windows.items()
        },
    }


# Chinese futures (Beijing time): day session covers SHFE/DCE/CZCE 09:00-11:30,
# 13:30-15:00 and CFFEX 09:30-11:30, 13:00-15:00 (all inside 09:00-15:15);
# night session starts at 21:00 and ends at latest 02:30 (inside 21:00-03:00).
CN_FUTURES_SESSION_IDS = ("day", "night")
CN_FUTURES_SESSION_WINDOWS = {
    "day": {"start": 9 * 60, "end": 15 * 60 + 15, "text": "09:00–15:15"},
    "night": {"start": 21 * 60, "end": 27 * 60, "text": "21:00–次日 03:00"},
}


def futures_session_for(ts_utc: datetime) -> str | None:
    """Classify a Chinese futures bar into day / night session (Beijing time)."""
    local = ts_utc.astimezone(SHANGHAI)
    minute_of_day = local.hour * 60 + local.minute
    if minute_of_day >= CN_FUTURES_SESSION_WINDOWS["night"]["start"] or minute_of_day < 180:
        return "night"
    if CN_FUTURES_SESSION_WINDOWS["day"]["start"] <= minute_of_day < CN_FUTURES_SESSION_WINDOWS["day"]["end"]:
        return "day"
    return None


def futures_session_meta() -> dict[str, Any]:
    return {
        "season": "cn_futures",
        "dst": False,
        "label": "日盘 / 夜盘（北京时间）",
        "timezone": "Asia/Shanghai",
        "keys": list(CN_FUTURES_SESSION_IDS),
        "windows": {name: dict(win) for name, win in CN_FUTURES_SESSION_WINDOWS.items()},
    }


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
    """Beijing natural day: 00:00–24:00 Asia/Shanghai belongs to the same date."""
    return ts_utc.astimezone(SHANGHAI).date().isoformat()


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
