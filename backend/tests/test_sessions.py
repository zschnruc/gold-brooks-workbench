from __future__ import annotations

from datetime import datetime, timezone

from app.services.sessions import (
    compute_gaps,
    is_bar_complete,
    parse_eastmoney_time,
    session_date_for,
)


def test_eastmoney_time_is_beijing():
    dt = parse_eastmoney_time("2026-12-21 07:00")
    assert dt == datetime(2026, 12, 20, 23, 0, tzinfo=timezone.utc)


def test_session_date_uses_beijing_natural_day():
    # Beijing natural day is 00:00–24:00 Asia/Shanghai (UTC+8).
    # 2026-12-20 15:59 UTC = 2026-12-20 23:59 Beijing -> 12-20
    # 2026-12-20 16:00 UTC = 2026-12-21 00:00 Beijing -> 12-21
    assert session_date_for(datetime(2026, 12, 20, 15, 59, tzinfo=timezone.utc)) == "2026-12-20"
    assert session_date_for(datetime(2026, 12, 20, 16, 0, tzinfo=timezone.utc)) == "2026-12-21"
    # No DST change in Beijing time.
    assert session_date_for(datetime(2026, 6, 21, 15, 59, tzinfo=timezone.utc)) == "2026-06-21"
    assert session_date_for(datetime(2026, 6, 21, 16, 0, tzinfo=timezone.utc)) == "2026-06-22"
    # Eastmoney wall time 07:00 Beijing stays on the same Beijing date.
    bj_morning = parse_eastmoney_time("2026-12-21 07:00")
    assert session_date_for(bj_morning) == "2026-12-21"


def test_bar_completion():
    ts = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    assert is_bar_complete(ts, 5, now=datetime(2026, 12, 21, 12, 5, tzinfo=timezone.utc))
    assert not is_bar_complete(ts, 5, now=datetime(2026, 12, 21, 12, 4, 59, tzinfo=timezone.utc))


def test_gaps_distinguish_session_break_and_intraday_gap():
    t0 = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
    bars = [
        {"ts_utc": t0, "session_date": "2026-12-21"},
        {"ts_utc": datetime(2026, 12, 21, 7, 5, tzinfo=timezone.utc), "session_date": "2026-12-21"},
        {"ts_utc": datetime(2026, 12, 21, 7, 20, tzinfo=timezone.utc), "session_date": "2026-12-21"},
        {"ts_utc": datetime(2026, 12, 21, 8, 30, tzinfo=timezone.utc), "session_date": "2026-12-22"},
    ]
    gaps = compute_gaps(bars)
    assert [g["kind"] for g in gaps] == ["intraday_gap", "session_break"]
    assert gaps[0]["minutes"] == 15  # missing 07:10 K line -> 07:05 to 07:20 is 15 minutes
    assert gaps[1]["minutes"] == 70
