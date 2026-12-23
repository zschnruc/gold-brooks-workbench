from __future__ import annotations

from datetime import datetime, timezone

from app.services.sessions import (
    compute_gaps,
    gold_session_for,
    gold_session_meta,
    is_bar_complete,
    is_us_dst,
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


def test_us_dst_boundaries():
    # 2026: DST starts 2026-03-08 07:00 UTC, ends 2026-11-01 06:00 UTC.
    assert not is_us_dst(datetime(2026, 3, 8, 6, 59, tzinfo=timezone.utc))
    assert is_us_dst(datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc))
    assert is_us_dst(datetime(2026, 11, 1, 5, 59, tzinfo=timezone.utc))
    assert not is_us_dst(datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc))


def test_gold_sessions_follow_us_dst_in_beijing_time():
    # Winter (EST): Asia 06:00-14:00, Europe 14:00-21:00, US 21:00-next 02:00.
    assert gold_session_for(parse_eastmoney_time("2026-12-21 05:55")) is None
    assert gold_session_for(parse_eastmoney_time("2026-12-21 06:00")) == "asian"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 13:55")) == "asian"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 14:00")) == "european"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 20:55")) == "european"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 21:00")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 23:55")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-12-22 00:00")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-12-22 01:55")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-12-22 02:00")) is None

    # Summer (EDT): Asia 07:00-15:00, Europe 15:00-20:00, US 20:00-next 04:00.
    assert gold_session_for(parse_eastmoney_time("2026-07-15 06:55")) is None
    assert gold_session_for(parse_eastmoney_time("2026-07-15 07:00")) == "asian"
    assert gold_session_for(parse_eastmoney_time("2026-07-15 15:00")) == "european"
    assert gold_session_for(parse_eastmoney_time("2026-07-15 20:00")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-07-16 03:55")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-07-16 04:00")) is None


def test_gold_session_meta_reflects_season():
    winter = gold_session_meta(datetime(2026, 12, 21, tzinfo=timezone.utc))
    assert winter["season"] == "winter" and winter["dst"] is False
    assert winter["windows"]["asian"]["text"] == "06:00–14:00"
    assert winter["windows"]["us"]["text"] == "21:00–次日 02:00"

    summer = gold_session_meta(datetime(2026, 7, 15, tzinfo=timezone.utc))
    assert summer["season"] == "summer" and summer["dst"] is True
    assert summer["windows"]["asian"]["text"] == "07:00–15:00"
    assert summer["windows"]["us"]["text"] == "20:00–次日 04:00"
