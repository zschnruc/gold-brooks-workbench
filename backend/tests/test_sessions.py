from __future__ import annotations

from datetime import datetime, timedelta, timezone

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
    # Asia is fixed Beijing 09:00-15:00; US is RTH 09:30-16:00 New York.
    # Winter (EST, UTC-5): US RTH = Beijing 22:30-next day 05:00.
    assert gold_session_for(parse_eastmoney_time("2026-12-21 08:55")) is None
    assert gold_session_for(parse_eastmoney_time("2026-12-21 09:00")) == "asian"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 14:55")) == "asian"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 15:00")) == "european"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 22:25")) == "european"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 22:30")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-12-21 23:55")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-12-22 00:00")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-12-22 04:55")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-12-22 05:00")) is None

    # Summer (EDT, UTC-4): US RTH = Beijing 21:30-next day 04:00.
    assert gold_session_for(parse_eastmoney_time("2026-07-15 08:55")) is None
    assert gold_session_for(parse_eastmoney_time("2026-07-15 09:00")) == "asian"
    assert gold_session_for(parse_eastmoney_time("2026-07-15 14:55")) == "asian"
    assert gold_session_for(parse_eastmoney_time("2026-07-15 15:00")) == "european"
    assert gold_session_for(parse_eastmoney_time("2026-07-15 21:25")) == "european"
    assert gold_session_for(parse_eastmoney_time("2026-07-15 21:30")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-07-16 03:55")) == "us"
    assert gold_session_for(parse_eastmoney_time("2026-07-16 04:00")) is None


def test_us_rth_boundaries_map_to_gold_session():
    from zoneinfo import ZoneInfo

    new_york = ZoneInfo("America/New_York")
    for month, day in ((12, 21), (7, 15)):
        for hour, minute in ((9, 30), (15, 55)):
            assert gold_session_for(datetime(2026, month, day, hour, minute, tzinfo=new_york)) == "us"
        for hour, minute in ((9, 25), (16, 0)):
            assert gold_session_for(datetime(2026, month, day, hour, minute, tzinfo=new_york)) != "us"


def test_gold_session_meta_reflects_season():
    winter = gold_session_meta(datetime(2026, 12, 21, tzinfo=timezone.utc))
    assert winter["season"] == "winter" and winter["dst"] is False
    assert winter["windows"]["asian"]["text"] == "09:00–15:00"
    assert winter["windows"]["european"]["text"] == "15:00–22:30"
    assert winter["windows"]["us"]["text"] == "22:30–次日 05:00"

    summer = gold_session_meta(datetime(2026, 7, 15, tzinfo=timezone.utc))
    assert summer["season"] == "summer" and summer["dst"] is True
    assert summer["windows"]["asian"]["text"] == "09:00–15:00"
    assert summer["windows"]["european"]["text"] == "15:00–21:30"
    assert summer["windows"]["us"]["text"] == "21:30–次日 04:00"


def test_futures_session_day_night_and_meta():
    from app.services.sessions import futures_session_for, futures_session_meta

    bj = timezone(timedelta(hours=8))
    assert futures_session_for(datetime(2026, 12, 25, 9, 30, tzinfo=bj)) == "day"
    assert futures_session_for(datetime(2026, 12, 25, 15, 10, tzinfo=bj)) == "day"
    assert futures_session_for(datetime(2026, 12, 25, 21, 5, tzinfo=bj)) == "night"
    assert futures_session_for(datetime(2026, 12, 26, 2, 30, tzinfo=bj)) == "night"
    assert futures_session_for(datetime(2026, 12, 25, 16, 30, tzinfo=bj)) is None
    meta = futures_session_meta()
    assert meta["season"] == "cn_futures" and meta["keys"] == ["day", "night"]
    assert meta["windows"]["day"]["text"] == "09:00–15:15"
    assert meta["windows"]["night"]["text"] == "21:00–次日 03:00"
