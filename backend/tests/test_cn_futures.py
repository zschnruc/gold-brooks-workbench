from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.providers import cn_futures as cf
from app.providers.eastmoney import DataFetchError

BJ = timezone(timedelta(hours=8))


def _item(day: str, hhmm: str, base: float, vol: int = 100) -> dict[str, str]:
    return {
        "d": f"{day} {hhmm}:00",
        "o": f"{base:.2f}",
        "h": f"{base + 2:.2f}",
        "l": f"{base - 2:.2f}",
        "c": f"{base + 1:.2f}",
        "v": str(vol),
    }


def test_parse_jsonp_and_normalize_filters_placeholders_and_bad_rows():
    items = [
        _item("2026-12-25", "23:00", 2978),
        _item("2026-12-25", "22:55", 2977),
        _item("2026-12-25", "23:00", 2981, vol=200),  # duplicate: last wins
        _item("2026-12-28", "00:00", 2900),  # future placeholder bar from Sina
        {"d": "bad-time", "o": "1", "h": "2", "l": "1", "c": "1", "v": "1"},
        {"d": "2026-12-25 22:50:00", "o": "1", "h": "0.5", "l": "2", "c": "1", "v": "1"},  # invalid OHLC
    ]
    raw = "/*<script>location.href='//sina.com';</script>*/\nvar _t=(" + json.dumps(items) + ");"
    parsed = cf.parse_sina_jsonp(raw)
    assert len(parsed) == 6

    now = datetime(2026, 12, 26, 7, 0, tzinfo=timezone.utc)  # 15:00 Beijing, Saturday
    rows, stats = cf.normalize_sina_rows(parsed, now=now)
    assert [r["time"] for r in rows] == ["2026-12-25 22:55", "2026-12-25 23:00"]
    assert rows[-1]["open"] == 2981.0 and rows[-1]["close"] == 2982.0 and rows[-1]["volume"] == 200.0
    assert stats["future_skipped"] == 1
    assert stats["skipped"] == 2
    assert stats["duplicates"] == 1
    assert stats["received"] == 6

    with pytest.raises(DataFetchError) as exc:
        cf.parse_sina_jsonp("")
    assert exc.value.code == "DATA_EMPTY"
    with pytest.raises(DataFetchError) as exc2:
        cf.parse_sina_jsonp("not jsonp at all")
    assert exc2.value.code == "DATA_INVALID_RESPONSE"


def test_parse_jsonp_rejects_non_list_payload():
    with pytest.raises(DataFetchError) as exc:
        cf.parse_sina_jsonp("var _t=({});")
    assert exc.value.code == "DATA_INVALID_RESPONSE"


def test_merge_rows_counts_added_and_updated():
    old = [
        {"time": "2026-12-25 21:00", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0},
        {"time": "2026-12-25 21:05", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0},
    ]
    new = [
        {"time": "2026-12-25 21:05", "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.6, "volume": 11.0},
        {"time": "2026-12-25 21:10", "open": 1.6, "high": 2.2, "low": 1.2, "close": 2.0, "volume": 12.0},
    ]
    rows, added, updated = cf.merge_rows(old, new)
    assert [r["time"] for r in rows] == ["2026-12-25 21:00", "2026-12-25 21:05", "2026-12-25 21:10"]
    assert added == 1 and updated == 1
    assert rows[1]["close"] == 1.6


def test_fetch_merges_store_and_falls_back_to_local_cache(monkeypatch, tmp_path):
    settings = replace(get_settings("AU0"), cache_dir=tmp_path)
    assert settings.market == "cn_futures" and settings.sina_symbol == "AU0" and settings.tick_size == 0.02
    now = datetime(2026, 12, 26, 7, 0, tzinfo=timezone.utc)

    batch1 = [_item("2026-12-25", "21:00", 780), _item("2026-12-25", "21:05", 781)]
    monkeypatch.setattr(cf, "_fetch_sina_rows", lambda symbol: batch1)
    rows, meta = cf.fetch_cn_futures_klines(settings, now=now)
    assert [r["time"] for r in rows] == ["2026-12-25 21:00", "2026-12-25 21:05"]
    assert meta["source"] == "sina_futures" and meta["from_cache"] is False
    assert meta["meta"]["sync_mode"] == "sina_full"
    assert meta["meta"]["bars_added"] == 2 and meta["meta"]["bars_total"] == 2
    store_file = tmp_path / "sina_futures_AU0_5m_local.json"
    assert store_file.exists()
    saved = json.loads(store_file.read_text(encoding="utf-8"))
    assert saved["symbol"] == "AU0" and len(saved["rows"]) == 2

    # Second refresh overlaps one bar (updated) and adds one new bar.
    batch2 = [
        _item("2026-12-25", "21:05", 781, vol=333),
        _item("2026-12-25", "21:10", 782),
    ]
    monkeypatch.setattr(cf, "_fetch_sina_rows", lambda symbol: batch2)
    rows2, meta2 = cf.fetch_cn_futures_klines(settings, now=now)
    assert len(rows2) == 3
    assert meta2["meta"]["sync_mode"] == "sina_full"
    assert meta2["meta"]["bars_added"] == 1 and meta2["meta"]["bars_updated"] == 1
    assert rows2[1]["volume"] == 333.0

    # Network failure: serve the accumulated local store instead of failing.
    def boom(symbol):
        raise DataFetchError("新浪期货接口网络请求失败：timeout", "DATA_SOURCE_ERROR")

    monkeypatch.setattr(cf, "_fetch_sina_rows", boom)
    rows3, meta3 = cf.fetch_cn_futures_klines(settings, now=now)
    assert [r["time"] for r in rows3] == [r["time"] for r in rows2]
    assert meta3["from_cache"] is True and meta3["cache_reason"] == "network_error"
    assert meta3["meta"]["sync_mode"] == "local_only"
    assert meta3["errors"] and "DATA_SOURCE_ERROR" in meta3["errors"][0]


def test_fetch_without_cache_and_network_error_raises(monkeypatch, tmp_path):
    settings = replace(get_settings("RB0"), cache_dir=tmp_path)
    assert settings.market == "cn_futures" and settings.symbol == "RB0" and settings.tick_size == 1.0

    def boom(symbol):
        raise DataFetchError("新浪期货接口网络请求失败：refused", "DATA_SOURCE_ERROR")

    monkeypatch.setattr(cf, "_fetch_sina_rows", boom)
    with pytest.raises(DataFetchError) as exc:
        cf.fetch_cn_futures_klines(settings)
    assert exc.value.code == "DATA_FETCH_FAILED"
    assert "RB0" in exc.value.message and "新浪期货" in exc.value.message


def test_range_fetch_adds_warmup_and_rejects_uncovered_range(monkeypatch, tmp_path):
    settings = replace(get_settings("RB0"), cache_dir=tmp_path)
    now = datetime(2026, 12, 26, 7, 0, tzinfo=timezone.utc)
    items = [
        _item("2026-12-24", "09:00", 3000),
        _item("2026-12-24", "15:00", 3010),
        _item("2026-12-25", "09:00", 3020),
        _item("2026-12-25", "10:00", 3030),
        _item("2026-12-25", "10:05", 3031),
        _item("2026-12-25", "10:30", 3035),
        _item("2026-12-25", "15:00", 3040),
    ]
    monkeypatch.setattr(cf, "_fetch_sina_rows", lambda symbol: items)
    start = datetime(2026, 12, 25, 10, 0, tzinfo=BJ).astimezone(timezone.utc)
    end = datetime(2026, 12, 25, 10, 30, tzinfo=BJ).astimezone(timezone.utc)
    rows, meta = cf.fetch_cn_futures_klines(settings, start_utc=start, end_utc=end, now=now)
    times = [r["time"] for r in rows]
    # warm-up prefix starts one day before the range (so 24th 09:00 falls before it), range bars include both ends
    assert times[0] == "2026-12-24 15:00"
    assert times[-1] == "2026-12-25 10:30"
    assert meta["meta"]["sync_mode"] == "range"
    assert meta["meta"]["range_bars"] == 3
    assert meta["meta"]["warmup_bars"] == len(rows) - 3
    assert meta["meta"]["range_request"] == {"start_bj": "2026-12-25 10:00", "end_bj": "2026-12-25 10:30"}

    # Range outside available data raises a readable error with coverage info.
    old_start = datetime(2026, 12, 20, 9, 0, tzinfo=BJ).astimezone(timezone.utc)
    old_end = datetime(2026, 12, 20, 15, 0, tzinfo=BJ).astimezone(timezone.utc)
    monkeypatch.setattr(cf, "_fetch_sina_rows", lambda symbol: items)  # store already saved
    with pytest.raises(DataFetchError) as exc:
        cf.fetch_cn_futures_klines(settings, start_utc=old_start, end_utc=old_end, now=now)
    assert exc.value.code == "DATA_RANGE_UNAVAILABLE"
    assert "2026-12-24 09:00 ~ 2026-12-25 15:00" in exc.value.message
