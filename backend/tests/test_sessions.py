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


def test_session_date_winter_and_summer_dst():
    # Sunday 18:00 ET starts Monday's CME session.
    winter = datetime(2026, 12, 20, 23, 0, tzinfo=timezone.utc)  # 18:00 EST
    assert session_date_for(winter) == "2026-12-21"
    summer = datetime(2026, 6, 21, 22, 0, tzinfo=timezone.utc)  # 18:00 EDT
    assert session_date_for(summer) == "2026-06-22"
    # Monday 16:55 ET still belongs to Monday; 18:00 ET belongs to Tuesday.
    before_close = datetime(2026, 12, 21, 21, 55, tzinfo=timezone.utc)
    after_open = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc)
    assert session_date_for(before_close) == "2026-12-21"
    assert session_date_for(after_open) == "2026-12-22"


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
