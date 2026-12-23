from __future__ import annotations

from datetime import datetime

import pytest

from app.providers import market_data
from app.providers.cnbc import _parse_payload
from app.providers.eastmoney import DataFetchError

def _ms(year: int, month: int, day: int, hour: int, minute: int) -> int:
    from zoneinfo import ZoneInfo

    dt = datetime(year, month, day, hour, minute, tzinfo=ZoneInfo("Asia/Shanghai"))
    return int(dt.timestamp() * 1000)


def _payload():
    bars = []
    specs = [
        (2026, 12, 16, 10, 4, "3600.00", "3602.00", "3599.00", "3601.00"),
        (2026, 12, 17, 10, 4, "3610.00", "3612.00", "3609.00", "3611.00"),
        (2026, 12, 18, 10, 9, "3620.00", "3623.00", "3619.00", "3622.00"),
        (2026, 12, 19, 8, 4, "3630.00", "3631.00", "3629.00", "3630.50"),  # Saturday -> dropped
        (2026, 12, 21, 7, 4, "3640.00", "3642.00", "3639.00", "3641.00"),
        (2026, 12, 21, 7, 9, "3641.00", "3644.00", "3640.50", "3643.00"),
    ]
    for y, mo, d, h, mi, o, hi, lo, c in specs:
        bars.append(
            {
                "open": o,
                "high": hi,
                "low": lo,
                "close": c,
                "volume": 0,
                "tradeTimeinMills": _ms(y, mo, d, h, mi),
            }
        )
    return {
        "barData": {
            "priceBars": bars,
            "symbol": "XAU=",
            "companyName": "Gold / US Dollar Spot",
        }
    }


def test_parse_payload_aligns_to_beijing_5m_bucket_and_drops_weekend():
    rows, meta = _parse_payload(_payload())
    times = [r["time"] for r in rows]
    assert times == [
        "2026-12-16 10:00",
        "2026-12-17 10:00",
        "2026-12-18 10:05",
        "2026-12-21 07:00",
        "2026-12-21 07:05",
    ]
    assert "2026-12-19 08:00" not in times
    first = rows[0]
    assert first["open"] == 3600.00 and first["high"] == 3602.00
    assert first["low"] == 3599.00 and first["close"] == 3601.00
    assert meta["provider"] == "CNBC"
    assert meta["skipped_weekend_bars"] == 1


def test_parse_payload_rejects_empty():
    with pytest.raises(DataFetchError):
        _parse_payload({"barData": {"priceBars": []}})
    with pytest.raises(DataFetchError):
        _parse_payload({})


def test_cnbc_rows_keep_last_three_beijing_trading_days():
    from app.config import get_settings
    from app.services.data_service import normalize_raw_rows

    rows, _ = _parse_payload(_payload())
    normalized = normalize_raw_rows(
        rows,
        get_settings(),
        source="cnbc",
        days=3,
        now=datetime.fromisoformat("2026-12-21T13:00:00+00:00"),
    )
    assert normalized.sessions == ["2026-12-17", "2026-12-18", "2026-12-21"]
    assert normalized.source == "cnbc"


def test_fetch_market_data_prefers_tradingvue(monkeypatch):
    def fake_tv(settings, force_refresh=False):
        return [{"time": "2026-12-21 07:00", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 0}], {
            "from_cache": False,
            "fetched_at": "2026-12-21T12:00:00Z",
            "meta": {"provider": "TradingVue", "name": "黄金现货/美元"},
            "errors": [],
        }

    monkeypatch.setattr(market_data, "fetch_tradingvue_klines", fake_tv)
    monkeypatch.setattr(market_data, "fetch_raw_klines", lambda *a, **k: pytest.fail("should not call Eastmoney"))
    monkeypatch.setattr(market_data, "fetch_cnbc_klines", lambda settings: pytest.fail("should not call CNBC"))
    rows, meta = market_data.fetch_market_data(settings=object())
    assert len(rows) == 1
    assert meta["source"] == "tradingvue"
    assert meta["fallback"] is False


def test_fetch_market_data_falls_back_to_eastmoney(monkeypatch):
    def fake_tv(settings, force_refresh=False):
        raise DataFetchError("TradingVue 连接被重置", "DATA_NETWORK_ERROR")

    def fake_em(settings, force_refresh=False):
        return [{"time": "2026-12-21 07:00", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 0}], {
            "from_cache": False,
            "fetched_at": "2026-12-21T12:00:00Z",
            "meta": {"name": "黄金/美元"},
            "errors": [],
        }

    monkeypatch.setattr(market_data, "fetch_tradingvue_klines", fake_tv)
    monkeypatch.setattr(market_data, "fetch_raw_klines", fake_em)
    monkeypatch.setattr(market_data, "fetch_cnbc_klines", lambda settings: pytest.fail("should not call CNBC"))
    rows, meta = market_data.fetch_market_data(settings=object())
    assert len(rows) == 1
    assert meta["source"] == "eastmoney"
    assert meta["fallback"] is True
    assert meta["fallback_from"] == "tradingvue"
    assert "TradingVue 连接被重置" in meta["primary_errors"][0]
    assert any("TradingVue 主源失败" in e for e in meta["errors"])


def test_fetch_market_data_falls_back_to_cnbc(monkeypatch):
    def fake_tv(settings, force_refresh=False):
        raise DataFetchError("TradingVue 不可达", "DATA_FETCH_FAILED")

    def fake_em(settings, force_refresh=False):
        raise DataFetchError("东方财富连接被断开", "DATA_FETCH_FAILED")

    def fake_cnbc(settings):
        return [{"time": "2026-12-21 07:00", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 0}], {
            "from_cache": False,
            "fetched_at": "2026-12-21T12:00:00Z",
            "meta": {"provider": "CNBC"},
            "errors": [],
        }

    monkeypatch.setattr(market_data, "fetch_tradingvue_klines", fake_tv)
    monkeypatch.setattr(market_data, "fetch_raw_klines", fake_em)
    monkeypatch.setattr(market_data, "fetch_cnbc_klines", fake_cnbc)
    rows, meta = market_data.fetch_market_data(settings=object(), force_refresh=True)
    assert len(rows) == 1
    assert meta["source"] == "cnbc"
    assert meta["fallback"] is True
    assert meta["fallback_from"] == "tradingvue"
    assert "TradingVue 不可达" in meta["primary_errors"][0]
    assert "东方财富连接被断开" in meta["primary_errors"][1]
    assert any("TradingVue 主源失败" in e for e in meta["errors"])
    assert any("东方财富次源失败" in e for e in meta["errors"])


def test_fetch_market_data_raises_when_all_fail(monkeypatch):
    def boom_tv(settings, force_refresh=False):
        raise DataFetchError("TradingVue 不可达", "DATA_FETCH_FAILED")

    def boom_em(settings, force_refresh=False):
        raise DataFetchError("主源不可达", "DATA_FETCH_FAILED")

    def boom_cnbc(settings):
        raise DataFetchError("备用源不可达", "FALLBACK_FETCH_FAILED")

    monkeypatch.setattr(market_data, "fetch_tradingvue_klines", boom_tv)
    monkeypatch.setattr(market_data, "fetch_raw_klines", boom_em)
    monkeypatch.setattr(market_data, "fetch_cnbc_klines", boom_cnbc)
    with pytest.raises(DataFetchError) as exc:
        market_data.fetch_market_data(settings=object())
    assert "TradingVue、东方财富与备用数据源 CNBC 均无法访问" in exc.value.message
