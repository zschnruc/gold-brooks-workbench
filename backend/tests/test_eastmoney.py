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


def test_fetch_raw_klines_uses_kline_then_trends_fallback(monkeypatch, tmp_path):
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
    rows, meta = em.fetch_raw_klines(settings)
    assert len(kline_calls) == 1 and kline_calls[0]["klt"] == "5" and kline_calls[0]["secid"] == "122.XAU"
    assert len(trends_calls) == 1 and trends_calls[0]["ndays"] == "5"
    assert rows[0]["time"] == "2026-12-21 09:00" and rows[0]["high"] == 3642.00
    assert meta["from_cache"] is False
    assert meta["meta"]["fetch_mode"] == "trends2_resampled_5m"
    assert "primary_kline_error" in meta["meta"]
    # Resampled bars and raw trends payload are persisted locally.
    assert (tmp_path / "eastmoney_122_XAU_trends_5d.json").exists()
    assert (tmp_path / "eastmoney_122_XAU_5m_resampled.json").exists()
    assert (tmp_path / "eastmoney_122_XAU_5m.json").exists() is False

    # Next call: network fully down -> falls back to the local resampled cache.
    def down_get(*args, **kwargs):
        raise DataFetchError("down", "DATA_NETWORK_ERROR")

    monkeypatch.setattr(em, "_https_get_json", down_get)
    rows2, meta2 = em.fetch_raw_klines(settings)
    assert meta2["from_cache"] is True
    assert meta2["meta"]["fetch_mode"] == "trends2_resampled_5m"
    assert rows2[0]["time"] == "2026-12-21 09:00"
