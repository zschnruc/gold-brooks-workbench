from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.providers import tradingvue as tv
from app.providers.eastmoney import DataFetchError

BJ = timezone(timedelta(hours=8))


def _payload(rows):
    return {
        "code": 200,
        "message": "操作成功",
        "data": {
            "code": "GOLD",
            "systime": 20261223141735,
            "total": 231166,
            "begin": 0,
            "end": len(rows),
            "kline": rows,
        },
    }


def _athens_bars(last_athens: datetime, count: int, price_base: float = 3600.0) -> list[list[object]]:
    rows: list[list[object]] = []
    for i in range(count - 1, -1, -1):
        t = last_athens - timedelta(minutes=5 * i)
        price = price_base + i * 0.1
        rows.append(
            [
                t.strftime("%Y%m%d%H%M%S"),
                round(price, 2),
                round(price + 1.0, 2),
                round(price - 1.0, 2),
                round(price + 0.5, 2),
                100 + i,
                t.strftime("%Y%m%d"),
            ]
        )
    return rows


def _bj_now(day: int, hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=BJ).astimezone(timezone.utc)


def test_parse_payload_converts_athens_time_to_beijing():
    rows, meta = tv._parse_payload(
        _payload(
            [
                # winter: Athens = UTC+2 -> Beijing = UTC+8 = +6h
                [20261223141500, 3602.81, 3603.21, 3602.61, 3602.82, 116, 20261223],
                # summer (DST): Athens = UTC+3 -> Beijing = +5h
                [20260701141500, 3650.0, 3652.0, 3649.0, 3651.0, 80, 20260701],
            ]
        )
    )
    assert [r["time"] for r in rows] == ["2026-07-01 19:15", "2026-12-23 20:15"]
    first = rows[1]
    # TradingVue order: date, open, high, low, close, volume, tradeDay
    assert (first["open"], first["high"], first["low"], first["close"], first["volume"]) == (
        3602.81,
        3603.21,
        3602.61,
        3602.82,
        116.0,
    )
    assert meta["provider"] == "TradingVue"
    assert meta["code"] == "GOLD"
    assert meta["name"] == "黄金现货/美元"
    assert meta["skipped_bars"] == 0


def test_parse_payload_skips_bad_rows_and_raises_on_errors():
    rows, meta = tv._parse_payload(
        _payload(
            [
                [20261223141500, 3602.81, 3603.21, 3602.61, 3602.82, 116, 20261223],
                ["bad-time", 1, 2, 0.5, 1.5, 1, 20261223],
                [20261223142000, 3600, 3590, 3610, 3605, 10, 20261223],  # high < close
            ]
        )
    )
    assert len(rows) == 1 and meta["skipped_bars"] == 2

    with pytest.raises(DataFetchError) as exc:
        tv._parse_payload({"code": 500, "message": "服务异常", "data": None})
    assert exc.value.code == "DATA_SOURCE_ERROR"
    with pytest.raises(DataFetchError) as exc2:
        tv._parse_payload(_payload([]))
    assert exc2.value.code == "DATA_EMPTY"


def test_full_then_incremental_delta_and_skip_when_not_due(monkeypatch, tmp_path):
    settings = replace(get_settings(), cache_dir=tmp_path)
    calls: list[dict[str, str]] = []
    last_athens = datetime(2026, 12, 23, 14, 15)  # 20:15 Beijing

    def fake_get(params, timeout=12.0):
        calls.append(dict(params))
        if params["begin"] == f"-{tv.FULL_BARS}":
            return _payload(_athens_bars(last_athens, 12))
        # incremental: overlaps 4 bars (20:00-20:15 Beijing) and adds 20:20, 20:25
        return _payload(_athens_bars(last_athens + timedelta(minutes=10), 6, price_base=3610.0))

    monkeypatch.setattr(tv, "_http_get_json", fake_get)

    rows, meta = tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 17))
    assert calls[-1]["code"] == "GOLD" and calls[-1]["period"] == "5" and calls[-1]["type"] == "min"
    assert calls[-1]["begin"] == f"-{tv.FULL_BARS}"
    assert len(rows) == 12
    assert rows[0]["time"] == "2026-12-23 19:20" and rows[-1]["time"] == "2026-12-23 20:15"
    assert meta["from_cache"] is False and meta["cache_reason"] is None
    assert meta["meta"]["sync_mode"] == "full" and meta["meta"]["bars_added"] == 12
    store_file = tmp_path / tv.STORE_FILE
    assert store_file.exists()
    assert (tmp_path / "tradingvue_X_GOLD_5m_last_response.json").exists()
    assert len(calls) == 1

    # Before the newest bar closes (20:20 Beijing): no network request at all.
    rows2, meta2 = tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 19))
    assert len(calls) == 1
    assert rows2 == rows
    assert meta2["from_cache"] is True and meta2["cache_reason"] == "up_to_date"
    assert meta2["meta"]["sync_mode"] == "local_only"

    # After 20:20 closes (with 10s margin): missing = 2 -> delta = 2 + 3 = 5 -> min 6 bars.
    rows3, meta3 = tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 26))
    assert len(calls) == 2 and calls[-1]["begin"] == "-6"
    assert meta3["from_cache"] is False and meta3["meta"]["sync_mode"] == "incremental"
    assert meta3["meta"]["delta_requested"] == 6 and meta3["meta"]["delta_received"] == 6
    assert meta3["meta"]["bars_added"] == 2 and meta3["meta"]["bars_updated"] == 4
    assert len(rows3) == 14
    assert rows3[-1]["time"] == "2026-12-23 20:25"
    assert meta3["meta"]["local_bar_count"] == 14

    # Newest bar 20:25 is not closed yet at 20:29 -> skip again.
    tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 29))
    assert len(calls) == 2


def test_incremental_failure_returns_local_store_and_backs_off(monkeypatch, tmp_path):
    settings = replace(get_settings(), cache_dir=tmp_path)
    last_athens = datetime(2026, 12, 23, 14, 15)
    state = {"fail": False, "calls": 0}

    def fake_get(params, timeout=12.0):
        state["calls"] += 1
        if state["fail"]:
            raise DataFetchError("TradingVue 接口网络失败：连接被重置", "DATA_NETWORK_ERROR")
        return _payload(_athens_bars(last_athens, 12))

    monkeypatch.setattr(tv, "_http_get_json", fake_get)
    rows, _ = tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 17))
    assert len(rows) == 12

    state["fail"] = True
    rows2, meta2 = tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 26))
    assert len(rows2) == 12
    assert meta2["from_cache"] is True and meta2["cache_reason"] == "network_error"
    assert meta2["meta"]["sync_mode"] == "local_only"
    assert meta2["meta"]["retry_after_seconds"] == tv.FAILURE_BACKOFF[0]
    assert meta2["errors"] and "TradingVue" in meta2["errors"][0]
    assert state["calls"] == 2

    # Within the 60s failure backoff: no network request.
    _, meta3 = tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 26, 30))
    assert state["calls"] == 2
    assert meta3["cache_reason"] == "network_error"
    assert meta3["meta"]["failure_streak"] == 1

    # After the backoff expires the request is attempted again and succeeds.
    state["fail"] = False
    rows4, meta4 = tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 27, 30))
    assert state["calls"] == 3
    assert meta4["from_cache"] is False and meta4["meta"]["sync_mode"] == "incremental"
    assert rows4[-1]["time"] == "2026-12-23 20:15"


def test_full_failure_without_local_store_raises(monkeypatch, tmp_path):
    settings = replace(get_settings(), cache_dir=tmp_path)

    def boom(params, timeout=12.0):
        raise DataFetchError("TradingVue 接口 HTTP 502", "DATA_HTTP_ERROR")

    monkeypatch.setattr(tv, "_http_get_json", boom)
    with pytest.raises(DataFetchError) as exc:
        tv.fetch_tradingvue_klines(settings, now=_bj_now(23, 20, 17))
    assert "TradingVue" in exc.value.message
    assert not (tmp_path / tv.STORE_FILE).exists()


def test_range_fetch_uses_begin_end_wall_clock_and_includes_warmup(monkeypatch, tmp_path):
    settings = replace(get_settings(), cache_dir=tmp_path)
    last_athens = datetime(2026, 12, 10, 10, 0)
    calls: list[dict[str, str]] = []

    def fake_get(params, timeout=12.0):
        calls.append(dict(params))
        return _payload(_athens_bars(last_athens, 380))

    monkeypatch.setattr(tv, "_http_get_json", fake_get)
    start = datetime(2026, 12, 10, 9, 0, tzinfo=BJ).astimezone(timezone.utc)
    end = datetime(2026, 12, 10, 15, 0, tzinfo=BJ).astimezone(timezone.utc)
    rows, meta = tv.fetch_tradingvue_klines(settings, start_utc=start, end_utc=end)

    assert len(calls) == 1
    # Warm-up starts one day earlier minus a 15m margin; end has a 15m margin too.
    assert calls[0]["begin"] == "20261209024500"
    assert calls[0]["end"] == "20261210091500"
    times = [r["time"] for r in rows]
    assert times == sorted(times)
    assert times[0] == "2026-12-09 09:00"
    assert times[-1] == "2026-12-10 15:00"
    assert meta["from_cache"] is False
    assert meta["meta"]["sync_mode"] == "range"
    assert meta["meta"]["range_request"] == {"begin": "20261209024500", "end": "20261210091500"}
    in_range = [t for t in times if "2026-12-10 09:00" <= t <= "2026-12-10 15:00"]
    assert meta["meta"]["range_bars"] == len(in_range) and len(in_range) > 0
    assert meta["meta"]["warmup_bars"] == len(times) - len(in_range)
    assert (tmp_path / tv.STORE_FILE).exists()


def test_range_fetch_empty_result_raises_data_empty_range(monkeypatch, tmp_path):
    settings = replace(get_settings(), cache_dir=tmp_path)

    def fake_get(params, timeout=12.0):
        return _payload(_athens_bars(datetime(2026, 12, 1, 10, 0), 6))

    monkeypatch.setattr(tv, "_http_get_json", fake_get)
    start = datetime(2026, 12, 10, 9, 0, tzinfo=BJ).astimezone(timezone.utc)
    end = datetime(2026, 12, 10, 15, 0, tzinfo=BJ).astimezone(timezone.utc)
    with pytest.raises(DataFetchError) as exc:
        tv.fetch_tradingvue_klines(settings, start_utc=start, end_utc=end)
    assert exc.value.code == "DATA_EMPTY_RANGE"
