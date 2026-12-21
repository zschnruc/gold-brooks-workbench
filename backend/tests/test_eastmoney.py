from __future__ import annotations

import pytest

from app.providers.eastmoney import DataFetchError, _parse_payload


def _payload(klines):
    return {"rc": 0, "data": {"code": "XAU", "name": "黄金/美元", "decimal": 2, "klines": klines}}


def test_parse_payload_field_order_is_time_open_close_high_low():
    rows, meta = _parse_payload(
        _payload(
            [
                "2026-12-21 19:00,3644.05,3644.32,3644.34,3643.11,0,0.00,0.03",
                "2026-12-21 19:05,3644.33,3644.99,3647.08,3642.60,0,0.00,0.12",
            ]
        )
    )
    assert len(rows) == 2
    assert rows[0]["time"] == "2026-12-21 19:00"
    assert rows[0]["open"] == 3644.05
    assert rows[0]["close"] == 3644.32
    assert rows[0]["high"] == 3644.34
    assert rows[0]["low"] == 3643.11
    assert meta["name"] == "黄金/美元"


def test_parse_payload_errors():
    with pytest.raises(DataFetchError):
        _parse_payload({"rc": 0, "data": None})
    with pytest.raises(DataFetchError):
        _parse_payload({"rc": 100, "data": None})
    with pytest.raises(DataFetchError):
        _parse_payload(_payload(["bad,row"]))


def _trends_payload(lines):
    return {
        "rc": 0,
        "data": {
            "code": "XAU",
            "name": "黄金/美元",
            "decimal": 2,
            "trendsTotal": len(lines),
            "trends": lines,
        },
    }


def test_parse_trends_resamples_1m_to_5m_and_drops_weekend():
    from app.providers.eastmoney import _parse_trends_payload

    payload = _trends_payload(
        [
            # Thursday 10:00-10:06: two 5m buckets
            "2026-12-17 10:00,0.00,3601.00,3601.50,3600.00,0,0.00,0.000",
            "2026-12-17 10:01,3601.20,3602.40,3602.60,3600.80,0,0.00,0.000",
            "2026-12-17 10:02,3602.40,3601.80,3602.80,3601.30,0,0.00,0.000",
            "2026-12-17 10:03,3601.80,3603.10,3603.20,3601.50,0,0.00,0.000",
            "2026-12-17 10:04,3603.10,3602.90,3603.40,3602.40,0,0.00,0.000",
            "2026-12-17 10:05,3602.90,3604.00,3604.30,3602.50,0,0.00,0.000",
            "2026-12-17 10:06,3604.00,3603.50,3604.20,3603.10,0,0.00,0.000",
            # Saturday 02:00 Beijing -> Friday NY tail, must be dropped
            "2026-12-19 02:00,3660.00,3661.00,3662.00,3659.00,0,0.00,0.000",
        ]
    )
    rows, meta = _parse_trends_payload(payload)
    assert [r["time"] for r in rows] == ["2026-12-17 10:00", "2026-12-17 10:05"]
    first = rows[0]
    # first minute open=0.00 falls back to close
    assert first["open"] == 3601.00
    assert first["close"] == 3602.90
    assert first["high"] == 3603.40
    assert first["low"] == 3600.00
    assert first["volume"] == 0.0
    second = rows[1]
    assert second["open"] == 3602.90
    assert second["close"] == 3603.50
    assert second["high"] == 3604.30
    assert second["low"] == 3602.50
    assert meta["name"] == "黄金/美元"
    assert meta["skipped_weekend_minutes"] == 1
    assert meta["bar_count"] == 2


def test_parse_trends_empty_raises():
    from app.providers.eastmoney import _parse_trends_payload

    with pytest.raises(DataFetchError):
        _parse_trends_payload(_trends_payload([]))
    with pytest.raises(DataFetchError):
        _parse_trends_payload({"rc": 102, "data": None})


def _kline_line(ts: str, o: float, c: float, h: float, l: float) -> str:
    return f"{ts},{o},{c},{h},{l},0,0.00,0.00"


def _bj_now(hour: int, minute: int, second: int = 0):
    from datetime import datetime, timedelta, timezone

    return datetime(2026, 12, 21, hour, minute, second, tzinfo=timezone(timedelta(hours=8))).astimezone(timezone.utc)


def test_fetch_full_then_incremental_delta_and_skip_when_not_due(monkeypatch, tmp_path):
    from dataclasses import replace

    from app.config import get_settings
    from app.providers import eastmoney as em

    settings = replace(get_settings(), cache_dir=tmp_path)
    calls = []

    def fake_get(host, path, params, timeout=8.0):
        calls.append((path, dict(params)))
        lmt = int(params["lmt"])
        if lmt == 2000:
            return _payload(
                [
                    _kline_line("2026-12-21 09:00", 3640.0, 3641.0, 3641.5, 3639.5),
                    _kline_line("2026-12-21 09:05", 3641.0, 3642.0, 3642.5, 3640.5),
                    _kline_line("2026-12-21 09:10", 3642.0, 3642.5, 3643.0, 3641.5),
                ]
            )
        # Delta response: 09:05 unchanged, 09:10 updated close, 09:15 new.
        return _payload(
            [
                _kline_line("2026-12-21 09:05", 3641.0, 3642.0, 3642.5, 3640.5),
                _kline_line("2026-12-21 09:10", 3642.0, 3642.8, 3643.2, 3641.5),
                _kline_line("2026-12-21 09:15", 3642.8, 3643.0, 3643.5, 3642.0),
            ]
        )

    monkeypatch.setattr(em, "_https_get_json", fake_get)

    # 1) First fetch: full pull (lmt=2000), saved locally.
    rows, meta = em.fetch_raw_klines(settings, now=_bj_now(9, 12))
    assert len(calls) == 1 and calls[0][0] == em.KLINE_PATH and calls[0][1]["lmt"] == 2000
    assert meta["from_cache"] is False
    assert meta["cache_reason"] is None
    assert meta["meta"]["sync_mode"] == "full"
    assert meta["meta"]["fetch_mode"] == "kline_5m"
    assert meta["meta"]["bars_added"] == 3
    assert len(rows) == 3 and rows[-1]["time"] == "2026-12-21 09:10"
    store_path = tmp_path / em.STORE_FILE
    assert store_path.exists()
    assert len(em._read_store_file(store_path)["rows"]) == 3
    assert (tmp_path / em.KLINE_CACHE_FILE).exists()

    # 2) Click again before the newest bar closes (09:15): no network request.
    rows2, meta2 = em.fetch_raw_klines(settings, now=_bj_now(9, 13))
    assert len(calls) == 1
    assert meta2["from_cache"] is True
    assert meta2["cache_reason"] == "up_to_date"
    assert meta2["meta"]["fetch_mode"] == "local_cache"
    assert meta2["meta"]["sync_mode"] == "local_only"
    assert meta2["meta"]["local_last_bar"] == "2026-12-21 09:10"
    assert len(rows2) == 3

    # 3) After 09:15 closes: only the missing tail is requested (lmt=6), then merged.
    rows3, meta3 = em.fetch_raw_klines(settings, now=_bj_now(9, 17))
    assert len(calls) == 2
    assert calls[1][0] == em.KLINE_PATH and calls[1][1]["lmt"] == 6
    assert meta3["from_cache"] is False
    assert meta3["meta"]["sync_mode"] == "incremental"
    assert meta3["meta"]["delta_requested"] == 6
    assert meta3["meta"]["delta_received"] == 3
    assert meta3["meta"]["bars_added"] == 1
    assert meta3["meta"]["bars_updated"] == 1
    assert [r["time"] for r in rows3] == [
        "2026-12-21 09:00",
        "2026-12-21 09:05",
        "2026-12-21 09:10",
        "2026-12-21 09:15",
    ]
    # The previously incomplete bar was refreshed in place.
    assert next(r for r in rows3 if r["time"] == "2026-12-21 09:10")["close"] == 3642.8
    assert next(r for r in rows3 if r["time"] == "2026-12-21 09:10")["high"] == 3643.2
    assert len(em._read_store_file(store_path)["rows"]) == 4

    # 4) Again before 09:20 closes: still no request.
    _, meta4 = em.fetch_raw_klines(settings, now=_bj_now(9, 18))
    assert len(calls) == 2
    assert meta4["cache_reason"] == "up_to_date"

    # 5) Delta returns nothing new -> no-change backoff, next click does not hit network.
    def unchanged_get(host, path, params, timeout=8.0):
        calls.append((path, dict(params)))
        return _payload([_kline_line("2026-12-21 09:15", 3642.8, 3643.0, 3643.5, 3642.0)])

    monkeypatch.setattr(em, "_https_get_json", unchanged_get)
    rows5, meta5 = em.fetch_raw_klines(settings, now=_bj_now(9, 21))
    assert len(calls) == 3
    assert meta5["meta"]["sync_mode"] == "incremental"
    assert meta5["meta"]["bars_added"] == 0 and meta5["meta"]["bars_updated"] == 0
    assert len(rows5) == 4
    store = em._read_store_file(store_path)
    assert store["no_change_streak"] == 1
    assert store["next_check_at"] > "2026-12-21T01:25:00Z"  # 09:21 Beijing + 5 min

    _, meta6 = em.fetch_raw_klines(settings, now=_bj_now(9, 23))
    assert len(calls) == 3
    assert meta6["from_cache"] is True and meta6["cache_reason"] == "up_to_date"


def test_incremental_failure_returns_local_store_and_backs_off(monkeypatch, tmp_path):
    from dataclasses import replace

    from app.config import get_settings
    from app.providers import eastmoney as em

    settings = replace(get_settings(), cache_dir=tmp_path)
    calls = []

    def seed_get(host, path, params, timeout=8.0):
        calls.append(path)
        return _payload(
            [
                _kline_line("2026-12-21 09:00", 3640.0, 3641.0, 3641.5, 3639.5),
                _kline_line("2026-12-21 09:05", 3641.0, 3642.0, 3642.5, 3640.5),
                _kline_line("2026-12-21 09:10", 3642.0, 3642.5, 3643.0, 3641.5),
            ]
        )

    monkeypatch.setattr(em, "_https_get_json", seed_get)
    em.fetch_raw_klines(settings, now=_bj_now(9, 12))
    assert len(calls) == 1

    def down_get(host, path, params, timeout=8.0):
        calls.append(path)
        raise DataFetchError("空响应（可能触发东方财富频控）", "DATA_NETWORK_ERROR")

    monkeypatch.setattr(em, "_https_get_json", down_get)

    # Delta fails; local bar is only 7 min old, so no trends2 catch-up is attempted.
    rows, meta = em.fetch_raw_klines(settings, now=_bj_now(9, 17))
    assert calls == [em.KLINE_PATH, em.KLINE_PATH]
    assert meta["from_cache"] is True
    assert meta["cache_reason"] == "network_error"
    assert meta["meta"]["fetch_mode"] == "local_cache"
    assert meta["meta"]["sync_mode"] == "local_only"
    assert meta["meta"]["retry_after_seconds"] == 180
    assert len(rows) == 3 and rows[-1]["time"] == "2026-12-21 09:10"
    assert any("增量请求" in e for e in meta["errors"])
    store = em._read_store_file(tmp_path / em.STORE_FILE)
    assert store["failure_streak"] == 1
    assert store["rows"][-1]["time"] == "2026-12-21 09:10"

    # Within the 180s failure backoff: no request at all.
    _, meta2 = em.fetch_raw_klines(settings, now=_bj_now(9, 17, 30))
    assert len(calls) == 2
    assert meta2["from_cache"] is True and meta2["cache_reason"] == "network_error"
    assert "退避" in meta2["meta"]["note"]

    # After the backoff expires: one retry, failure streak grows, backoff widens.
    _, meta3 = em.fetch_raw_klines(settings, now=_bj_now(9, 21))
    assert len(calls) == 3
    assert meta3["meta"]["retry_after_seconds"] == 600
    assert em._read_store_file(tmp_path / em.STORE_FILE)["failure_streak"] == 2


def test_stale_local_store_on_weekday_catches_up_via_trends2(monkeypatch, tmp_path):
    from dataclasses import replace

    from app.config import get_settings
    from app.providers import eastmoney as em

    settings = replace(get_settings(), cache_dir=tmp_path)
    calls = []

    def seed_get(host, path, params, timeout=8.0):
        calls.append(path)
        return _payload(
            [
                _kline_line("2026-12-21 09:00", 3640.0, 3641.0, 3641.5, 3639.5),
                _kline_line("2026-12-21 09:05", 3641.0, 3642.0, 3642.5, 3640.5),
                _kline_line("2026-12-21 09:10", 3642.0, 3642.5, 3643.0, 3641.5),
            ]
        )

    monkeypatch.setattr(em, "_https_get_json", seed_get)
    em.fetch_raw_klines(settings, now=_bj_now(9, 12))
    calls.clear()

    def mixed_get(host, path, params, timeout=8.0):
        calls.append(path)
        if path == em.KLINE_PATH:
            raise DataFetchError("空响应（可能触发东方财富频控）", "DATA_NETWORK_ERROR")
        return _trends_payload(
            [
                "2026-12-21 10:20,3650.00,3651.00,3651.50,3649.50,0,0.00,0.000",
                "2026-12-21 10:24,3651.00,3652.00,3652.50,3650.50,0,0.00,0.000",
                "2026-12-21 10:25,3652.00,3653.00,3653.50,3651.50,0,0.00,0.000",
            ]
        )

    monkeypatch.setattr(em, "_https_get_json", mixed_get)
    # Local newest bar (09:10) is 80 min stale on a Monday -> try one trends2 catch-up.
    rows, meta = em.fetch_raw_klines(settings, now=_bj_now(10, 30))
    assert calls == [em.KLINE_PATH, em.TRENDS_PATH]
    assert meta["from_cache"] is False
    assert meta["meta"]["sync_mode"] == "incremental_resampled"
    assert meta["meta"]["fetch_mode"] == "trends2_resampled_5m"
    assert "primary_kline_error" in meta["meta"]
    times = [r["time"] for r in rows]
    assert times[0] == "2026-12-21 09:00"
    assert times[-1] == "2026-12-21 10:25"
    assert "2026-12-21 10:20" in times
    assert meta["meta"]["bars_added"] >= 2
    assert (tmp_path / em.TRENDS_CACHE_FILE).exists()
    assert (tmp_path / em.RESAMPLED_CACHE_FILE).exists()


def test_fetch_raw_klines_uses_kline_then_trends_fallback_on_first_fetch(monkeypatch, tmp_path):
    from dataclasses import replace

    from app.config import get_settings
    from app.providers import eastmoney as em

    settings = replace(get_settings(), cache_dir=tmp_path)
    kline_calls = []
    trends_calls = []

    def fake_get(host, path, params, timeout=8.0):
        if path == em.KLINE_PATH:
            kline_calls.append(params)
            raise DataFetchError("kline dropped", "DATA_NETWORK_ERROR")
        trends_calls.append(params)
        return _trends_payload(
            [
                "2026-12-21 09:00,3640.00,3641.00,3641.50,3639.50,0,0.00,0.000",
                "2026-12-21 09:01,3641.00,3641.80,3642.00,3640.50,0,0.00,0.000",
            ]
        )

    monkeypatch.setattr(em, "_https_get_json", fake_get)
    rows, meta = em.fetch_raw_klines(settings, now=_bj_now(9, 12))
    assert len(kline_calls) == 1 and kline_calls[0]["klt"] == "5" and kline_calls[0]["secid"] == "122.XAU"
    assert len(trends_calls) == 1 and trends_calls[0]["ndays"] == "5"
    assert rows[0]["time"] == "2026-12-21 09:00" and rows[0]["high"] == 3642.00
    assert meta["from_cache"] is False
    assert meta["meta"]["fetch_mode"] == "trends2_resampled_5m"
    assert meta["meta"]["origin_mode"] == "trends2_resampled_5m"
    assert meta["meta"]["sync_mode"] == "full"
    assert "primary_kline_error" in meta["meta"]
    # Resampled bars, raw trends payload and the unified local store are persisted.
    assert (tmp_path / em.TRENDS_CACHE_FILE).exists()
    assert (tmp_path / em.RESAMPLED_CACHE_FILE).exists()
    assert (tmp_path / em.STORE_FILE).exists()
    assert (tmp_path / em.KLINE_CACHE_FILE).exists() is False

    # Next call: network fully down, local bar fresh -> local store, no trends catch-up.
    def down_get(*args, **kwargs):
        raise DataFetchError("down", "DATA_NETWORK_ERROR")

    monkeypatch.setattr(em, "_https_get_json", down_get)
    rows2, meta2 = em.fetch_raw_klines(settings, now=_bj_now(9, 13))
    assert meta2["from_cache"] is True
    assert meta2["cache_reason"] == "network_error"
    assert meta2["meta"]["fetch_mode"] == "local_cache"
    assert meta2["meta"]["origin_mode"] == "trends2_resampled_5m"
    assert len(trends_calls) == 1
    assert rows2[0]["time"] == "2026-12-21 09:00"


def test_existing_resampled_cache_is_migrated_without_network(monkeypatch, tmp_path):
    import json
    from dataclasses import replace

    from app.config import get_settings
    from app.providers import eastmoney as em

    settings = replace(get_settings(), cache_dir=tmp_path)
    (tmp_path / em.RESAMPLED_CACHE_FILE).write_text(
        json.dumps(
            {
                "fetched_at": "2026-12-21T01:12:00Z",
                "meta": {"name": "黄金/美元", "fetch_mode": "trends2_resampled_5m"},
                "rows": [
                    {"time": "2026-12-21 09:00", "open": 3640.0, "high": 3641.5, "low": 3639.5, "close": 3641.0, "volume": 0.0},
                    {"time": "2026-12-21 09:05", "open": 3641.0, "high": 3642.5, "low": 3640.5, "close": 3642.0, "volume": 0.0},
                ],
            }
        ),
        encoding="utf-8",
    )

    def must_not_call(*args, **kwargs):
        raise AssertionError("should not hit the network while the local bar is still forming")

    monkeypatch.setattr(em, "_https_get_json", must_not_call)
    rows, meta = em.fetch_raw_klines(settings, now=_bj_now(9, 8))
    assert len(rows) == 2 and rows[-1]["time"] == "2026-12-21 09:05"
    assert meta["from_cache"] is True
    assert meta["cache_reason"] == "up_to_date"
    assert meta["meta"]["origin_mode"] == "trends2_resampled_5m"
    assert meta["meta"]["local_updated_at"] == "2026-12-21T01:12:00Z"
    assert (tmp_path / em.STORE_FILE).exists()
