from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_settings
from app.providers import cn_futures as cf
from app.providers.eastmoney import DataFetchError

BJ = timezone(timedelta(hours=8))


def _row(day: str, hhmm: str, base: float, vol: float = 100.0) -> dict[str, object]:
    return {
        "time": f"{day} {hhmm}",
        "open": round(base, 2),
        "high": round(base + 2, 2),
        "low": round(base - 2, 2),
        "close": round(base + 1, 2),
        "volume": float(vol),
    }


def _em_line(day: str, hhmm: str, base: float, vol: float = 100.0) -> str:
    """Eastmoney kline line: time, open, close, high, low, volume, ..."""
    return (
        f"{day} {hhmm},{base:.2f},{base + 1:.2f},{base + 2:.2f},{base - 2:.2f},"
        f"{vol:.0f},1000000,0.50,0.20,0.00,0.10"
    )


def _em_payload(klines: list[str], **data_extra: object) -> dict[str, object]:
    return {
        "rc": 0,
        "data": {
            "code": "AU0",
            "name": "沪金主连",
            "decimal": 2,
            "dktotal": len(klines),
            "preKPrice": 780.0,
            "klines": klines,
            **data_extra,
        },
    }


def _item(day: str, hhmm: str, base: float, vol: int = 100) -> dict[str, str]:
    return {
        "d": f"{day} {hhmm}:00",
        "o": f"{base:.2f}",
        "h": f"{base + 2:.2f}",
        "l": f"{base - 2:.2f}",
        "c": f"{base + 1:.2f}",
        "v": str(vol),
    }


def _sina_batch(rows: list[dict[str, object]]) -> list[dict[str, str]]:
    out = []
    for r in rows:
        day, hhmm = str(r["time"]).split(" ")
        out.append(_item(day, hhmm, float(r["open"]), int(float(r["volume"]))))
    return out


# ---------------------------------------------------------------------------
# Instrument mapping / secid generation
# ---------------------------------------------------------------------------
def test_futures_eastmoney_secid_mapping_and_catalog_metadata():
    from app.instruments import INSTRUMENTS, futures_eastmoney_secid

    assert futures_eastmoney_secid("AU0") == "113.aum"
    assert futures_eastmoney_secid("RB0") == "113.rbm"
    assert futures_eastmoney_secid("SC0") == "142.scm"
    assert futures_eastmoney_secid("PP0") == "114.ppm"
    assert futures_eastmoney_secid("SA0") == "115.SAM"
    assert futures_eastmoney_secid("IF0") == "220.IFM"
    assert futures_eastmoney_secid("IM0") == "220.IMM"

    assert futures_eastmoney_secid("RB2705") == "113.rb2705"
    assert futures_eastmoney_secid("m2705") == "114.m2705"
    assert futures_eastmoney_secid("PP2705") == "114.pp2705"
    assert futures_eastmoney_secid("SA2705") == "115.SA705"
    assert futures_eastmoney_secid("IF2703") == "220.IF2703"
    # Custom codes outside the product table have no Eastmoney mapping.
    assert futures_eastmoney_secid("ZN0") == ""
    assert futures_eastmoney_secid("XYZ") == ""

    catalog = [i for i in INSTRUMENTS if i.market == "cn_futures"]
    assert len(catalog) == 38
    assert all(i.provider == "eastmoney_futures" and i.eastmoney_secid for i in catalog)
    assert {i.provider_label for i in catalog} == {"东方财富期货"}

    au = get_settings("AU0")
    assert au.provider == "eastmoney_futures" and au.provider_label == "东方财富期货"
    assert au.eastmoney_secid == "113.aum" and au.tick_size == 0.02
    assert get_settings("XAUUSD").eastmoney_secid == "122.XAU"
    custom = get_settings("ZN0")
    assert custom.market == "cn_futures" and custom.eastmoney_secid == ""
    assert custom.exchange == "自定义合约"


# ---------------------------------------------------------------------------
# Eastmoney parsing
# ---------------------------------------------------------------------------
def test_parse_eastmoney_klines_maps_fields_and_filters_bad_rows():
    klines = [
        _em_line("2025-12-25", "22:55", 2977),
        _em_line("2025-12-25", "23:00", 2978),
        _em_line("2025-12-25", "23:00", 2981, vol=200),  # duplicate: last wins
        _em_line("2099-01-01", "00:00", 2900),  # future line
        "bad-time,1,1,1,1,1",
        "2025-12-25 22:50,1,1,0.5,2,1,0,0,0,0,0",  # low > high: invalid OHLC
        "short,line",
    ]
    rows, stats = cf.parse_eastmoney_klines(_em_payload(klines))
    assert [r["time"] for r in rows] == ["2025-12-25 22:55", "2025-12-25 23:00"]
    last = rows[-1]
    # Field order is time, open, close, high, low, volume.
    assert last["open"] == 2981.0 and last["close"] == 2982.0
    assert last["high"] == 2983.0 and last["low"] == 2979.0 and last["volume"] == 200.0
    assert stats["future_skipped"] == 1
    assert stats["duplicates"] == 1
    assert stats["skipped"] >= 3
    assert stats["code"] == "AU0" and stats["name"] == "沪金主连" and stats["decimal"] == 2
    assert stats["dktotal"] == len(klines)

    with pytest.raises(DataFetchError) as exc:
        cf.parse_eastmoney_klines({"rc": 102, "data": None})
    assert exc.value.code == "DATA_SOURCE_ERROR"
    with pytest.raises(DataFetchError) as exc2:
        cf.parse_eastmoney_klines({"rc": 0, "data": {"klines": []}})
    assert exc2.value.code == "DATA_EMPTY"
    with pytest.raises(DataFetchError) as exc3:
        cf.parse_eastmoney_klines([])
    assert exc3.value.code == "DATA_INVALID_RESPONSE"


def test_fetch_eastmoney_rows_builds_full_and_range_params(monkeypatch, tmp_path):
    settings = replace(get_settings("RB0"), cache_dir=tmp_path)
    calls: list[dict[str, object]] = []

    def fake_http(host, path, params, timeout=15.0):
        calls.append({"host": host, "path": path, "params": dict(params), "timeout": timeout})
        return _em_payload(
            [_em_line("2025-12-25", "09:00", 3000), _em_line("2025-12-25", "09:05", 3001)]
        )

    monkeypatch.setattr(cf, "_https_get_json", fake_http)
    rows, stats = cf._fetch_eastmoney_rows(settings)
    assert [r["time"] for r in rows] == ["2025-12-25 09:00", "2025-12-25 09:05"]
    assert stats["fetch_mode"] == "eastmoney_futures_kline_5m"
    p = calls[0]["params"]  # type: ignore[index]
    assert calls[0]["host"] == "push2his.eastmoney.com"
    assert calls[0]["path"] == "/api/qt/stock/kline/get"
    assert p["secid"] == "113.rbm" and p["klt"] == "5" and p["fqt"] == "1"
    assert p["beg"] == "0" and p["end"] == "20500101" and p["lmt"] == str(cf.EASTMONEY_FUTURES_LMT)

    start = datetime(2025, 12, 25, 10, 0, tzinfo=BJ).astimezone(timezone.utc)
    end = datetime(2025, 12, 25, 10, 30, tzinfo=BJ).astimezone(timezone.utc)
    cf._fetch_eastmoney_rows(settings, start_utc=start, end_utc=end)
    p2 = calls[1]["params"]  # type: ignore[index]
    # One extra day on each side so Beijing/UTC boundaries never clip the range.
    assert p2["beg"] == "20251224" and p2["end"] == "20251226"
    assert p2["lmt"] == str(cf.EASTMONEY_RANGE_LMT)

    # A custom contract without an Eastmoney secid skips the primary source
    # without touching the network.
    custom = get_settings("ZN0")
    before = len(calls)
    with pytest.raises(DataFetchError) as exc:
        cf._fetch_eastmoney_rows(custom)
    assert exc.value.code == "DATA_SOURCE_SKIPPED"
    assert len(calls) == before


# ---------------------------------------------------------------------------
# Sina fallback parsing / local merge
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Fetch: Eastmoney primary, Sina fallback, local store
# ---------------------------------------------------------------------------
def test_fetch_uses_eastmoney_primary_and_local_cache(monkeypatch, tmp_path):
    settings = replace(get_settings("AU0"), cache_dir=tmp_path)
    assert settings.market == "cn_futures" and settings.sina_symbol == "AU0"
    assert settings.eastmoney_secid == "113.aum" and settings.tick_size == 0.02
    now = datetime(2026, 12, 26, 7, 0, tzinfo=timezone.utc)

    batch1 = [_row("2026-12-25", "21:00", 780), _row("2026-12-25", "21:05", 781)]

    def fake_em(settings, *, start_utc=None, end_utc=None):
        return list(batch1), {"fetch_mode": "eastmoney_futures_kline_5m", "parsed": len(batch1)}

    monkeypatch.setattr(cf, "_fetch_eastmoney_rows", fake_em)
    monkeypatch.setattr(cf, "_fetch_sina_rows", lambda symbol: pytest.fail("Sina should not be called"))

    rows, meta = cf.fetch_cn_futures_klines(settings, now=now)
    assert [r["time"] for r in rows] == ["2026-12-25 21:00", "2026-12-25 21:05"]
    assert meta["source"] == "eastmoney_futures" and meta["from_cache"] is False
    assert meta["meta"]["fetch_mode"] == "eastmoney_futures_kline_5m"
    assert meta["meta"]["sync_mode"] == "eastmoney_full"
    assert meta["meta"]["primary_source"] == "eastmoney_futures"
    assert meta["meta"]["fallback_used"] is False and meta["meta"]["primary_error"] is None
    assert meta["meta"]["bars_added"] == 2 and meta["meta"]["bars_total"] == 2
    store_file = tmp_path / "cn_futures_AU0_5m_local.json"
    assert store_file.exists()
    saved = json.loads(store_file.read_text(encoding="utf-8"))
    assert saved["symbol"] == "AU0" and saved["source"] == "eastmoney_futures"
    assert saved["eastmoney_secid"] == "113.aum" and len(saved["rows"]) == 2

    # Second refresh overlaps one bar (updated) and adds one new bar.
    batch2 = [_row("2026-12-25", "21:05", 781, vol=333), _row("2026-12-25", "21:10", 782)]
    monkeypatch.setattr(
        cf,
        "_fetch_eastmoney_rows",
        lambda settings, *, start_utc=None, end_utc=None: (
            list(batch2),
            {"fetch_mode": "eastmoney_futures_kline_5m"},
        ),
    )
    rows2, meta2 = cf.fetch_cn_futures_klines(settings, now=now)
    assert len(rows2) == 3
    assert meta2["meta"]["sync_mode"] == "eastmoney_full"
    assert meta2["meta"]["bars_added"] == 1 and meta2["meta"]["bars_updated"] == 1
    assert rows2[1]["volume"] == 333.0

    # Both network sources fail: serve the accumulated local store instead.
    def boom_em(settings, *, start_utc=None, end_utc=None):
        raise DataFetchError("东方财富期货接口返回空响应", "DATA_EMPTY")

    def boom_sina(symbol):
        raise DataFetchError("新浪期货接口网络请求失败：timeout", "DATA_SOURCE_ERROR")

    monkeypatch.setattr(cf, "_fetch_eastmoney_rows", boom_em)
    monkeypatch.setattr(cf, "_fetch_sina_rows", boom_sina)
    rows3, meta3 = cf.fetch_cn_futures_klines(settings, now=now)
    assert [r["time"] for r in rows3] == [r["time"] for r in rows2]
    assert meta3["from_cache"] is True and meta3["cache_reason"] == "network_error"
    assert meta3["meta"]["sync_mode"] == "local_only"
    assert meta3["source"] == "eastmoney_futures"
    assert meta3["errors"] and "东方财富期货" in meta3["errors"][0]
    assert "新浪期货" in meta3["errors"][1]
    assert "DATA_EMPTY" in meta3["meta"]["primary_error"]


def test_fetch_falls_back_to_sina_when_eastmoney_unavailable(monkeypatch, tmp_path):
    settings = replace(get_settings("AU0"), cache_dir=tmp_path)
    now = datetime(2026, 12, 26, 7, 0, tzinfo=timezone.utc)

    def boom_em(settings, *, start_utc=None, end_utc=None):
        raise DataFetchError("东方财富期货接口返回空响应", "DATA_EMPTY")

    batch = [_item("2026-12-25", "21:05", 781), _item("2026-12-25", "21:10", 782)]
    monkeypatch.setattr(cf, "_fetch_eastmoney_rows", boom_em)
    monkeypatch.setattr(cf, "_fetch_sina_rows", lambda symbol: batch)

    rows, meta = cf.fetch_cn_futures_klines(settings, now=now)
    assert [r["time"] for r in rows] == ["2026-12-25 21:05", "2026-12-25 21:10"]
    assert meta["source"] == "sina_futures" and meta["from_cache"] is False
    assert meta["meta"]["fetch_mode"] == "sina_futures_5m"
    assert meta["meta"]["sync_mode"] == "sina_full"
    assert meta["meta"]["fallback_used"] is True
    assert "DATA_EMPTY" in meta["meta"]["primary_error"]
    assert meta["errors"] and "东方财富期货" in meta["errors"][0]
    saved = json.loads((tmp_path / "cn_futures_AU0_5m_local.json").read_text(encoding="utf-8"))
    assert saved["source"] == "sina_futures" and len(saved["rows"]) == 2


def test_custom_contract_without_secid_uses_sina_fallback(monkeypatch, tmp_path):
    settings = replace(get_settings("ZN0"), cache_dir=tmp_path)
    assert settings.eastmoney_secid == ""
    now = datetime(2026, 12, 26, 7, 0, tzinfo=timezone.utc)
    batch = [_item("2026-12-25", "21:00", 25000)]
    monkeypatch.setattr(cf, "_fetch_sina_rows", lambda symbol: batch)

    rows, meta = cf.fetch_cn_futures_klines(settings, now=now)
    assert len(rows) == 1 and rows[0]["time"] == "2026-12-25 21:00"
    assert meta["source"] == "sina_futures"
    assert meta["meta"]["fallback_used"] is True
    assert "DATA_SOURCE_SKIPPED" in str(meta["meta"]["primary_error"])
    assert meta["eastmoney_secid"] == "" and meta["sina_symbol"] == "ZN0"


def test_fetch_without_cache_and_all_sources_down_raises(monkeypatch, tmp_path):
    settings = replace(get_settings("RB0"), cache_dir=tmp_path)
    assert settings.market == "cn_futures" and settings.symbol == "RB0" and settings.tick_size == 1.0

    def boom_em(settings, *, start_utc=None, end_utc=None):
        raise DataFetchError("东方财富期货接口返回空响应", "DATA_EMPTY")

    def boom_sina(symbol):
        raise DataFetchError("新浪期货接口网络请求失败：refused", "DATA_SOURCE_ERROR")

    monkeypatch.setattr(cf, "_fetch_eastmoney_rows", boom_em)
    monkeypatch.setattr(cf, "_fetch_sina_rows", boom_sina)
    with pytest.raises(DataFetchError) as exc:
        cf.fetch_cn_futures_klines(settings)
    assert exc.value.code == "DATA_FETCH_FAILED"
    assert "RB0" in exc.value.message
    assert "东方财富期货" in exc.value.message and "新浪期货" in exc.value.message


def test_range_fetch_adds_warmup_and_rejects_uncovered_range(monkeypatch, tmp_path):
    settings = replace(get_settings("RB0"), cache_dir=tmp_path)
    now = datetime(2026, 12, 26, 7, 0, tzinfo=timezone.utc)
    rows_all = [
        _row("2026-12-24", "09:00", 3000),
        _row("2026-12-24", "15:00", 3010),
        _row("2026-12-25", "09:00", 3020),
        _row("2026-12-25", "10:00", 3030),
        _row("2026-12-25", "10:05", 3031),
        _row("2026-12-25", "10:30", 3035),
        _row("2026-12-25", "15:00", 3040),
    ]

    monkeypatch.setattr(
        cf,
        "_fetch_eastmoney_rows",
        lambda settings, *, start_utc=None, end_utc=None: (
            list(rows_all),
            {"fetch_mode": "eastmoney_futures_kline_5m"},
        ),
    )
    start = datetime(2026, 12, 25, 10, 0, tzinfo=BJ).astimezone(timezone.utc)
    end = datetime(2026, 12, 25, 10, 30, tzinfo=BJ).astimezone(timezone.utc)
    rows, meta = cf.fetch_cn_futures_klines(settings, start_utc=start, end_utc=end, now=now)
    times = [r["time"] for r in rows]
    # warm-up prefix starts one day before the range (24th 09:00 is before it), range bars include both ends
    assert times[0] == "2026-12-24 15:00"
    assert times[-1] == "2026-12-25 10:30"
    assert meta["source"] == "eastmoney_futures"
    assert meta["meta"]["sync_mode"] == "eastmoney_range"
    assert meta["meta"]["range_bars"] == 3
    assert meta["meta"]["warmup_bars"] == len(rows) - 3
    assert meta["meta"]["range_request"] == {"start_bj": "2026-12-25 10:00", "end_bj": "2026-12-25 10:30"}

    # Range outside available data raises a readable error with coverage info.
    old_start = datetime(2026, 12, 20, 9, 0, tzinfo=BJ).astimezone(timezone.utc)
    old_end = datetime(2026, 12, 20, 15, 0, tzinfo=BJ).astimezone(timezone.utc)
    with pytest.raises(DataFetchError) as exc:
        cf.fetch_cn_futures_klines(settings, start_utc=old_start, end_utc=old_end, now=now)
    assert exc.value.code == "DATA_RANGE_UNAVAILABLE"
    assert "2026-12-24 09:00 ~ 2026-12-25 15:00" in exc.value.message


def test_legacy_sina_store_is_migrated_and_removed(monkeypatch, tmp_path):
    settings = replace(get_settings("AU0"), cache_dir=tmp_path)
    now = datetime(2026, 12, 26, 7, 0, tzinfo=timezone.utc)
    legacy_rows = [
        {"time": "2026-12-25 21:00", "open": 780.0, "high": 782.0, "low": 778.0, "close": 781.0, "volume": 10.0},
        {"time": "2026-12-25 21:05", "open": 781.0, "high": 783.0, "low": 779.0, "close": 782.0, "volume": 11.0},
    ]
    legacy_path = tmp_path / "sina_futures_AU0_5m_local.json"
    legacy_path.write_text(
        json.dumps(
            {"symbol": "AU0", "source": "sina_futures", "updated_at": "2026-12-25T13:10:00Z", "rows": legacy_rows},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    new_batch = [_row("2026-12-25", "21:05", 782, vol=22), _row("2026-12-25", "21:10", 783)]
    monkeypatch.setattr(
        cf,
        "_fetch_eastmoney_rows",
        lambda settings, *, start_utc=None, end_utc=None: (
            list(new_batch),
            {"fetch_mode": "eastmoney_futures_kline_5m"},
        ),
    )
    rows, meta = cf.fetch_cn_futures_klines(settings, now=now)
    assert [r["time"] for r in rows] == ["2026-12-25 21:00", "2026-12-25 21:05", "2026-12-25 21:10"]
    assert rows[1]["volume"] == 22.0
    assert meta["meta"]["store_migrated"] is True
    assert meta["meta"]["bars_added"] == 1 and meta["meta"]["bars_updated"] == 1
    assert not legacy_path.exists()
    new_store = tmp_path / "cn_futures_AU0_5m_local.json"
    assert new_store.exists()
    assert json.loads(new_store.read_text(encoding="utf-8"))["source"] == "eastmoney_futures"
