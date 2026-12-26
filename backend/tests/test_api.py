from __future__ import annotations


def test_empty_then_demo_workbench(client):
    r = client.get("/api/workbench")
    assert r.status_code == 200
    assert r.json()["has_data"] is False

    r = client.post("/api/data/demo")
    assert r.status_code == 200, r.text
    wb = r.json()
    assert wb["has_data"] is True
    assert wb["summary"]["source"] == "demo"
    assert wb["summary"]["sessions"] == ["2026-12-17", "2026-12-18", "2026-12-21"]
    assert wb["summary"]["bar_count"] > 600
    assert len(wb["annotations"]) > 10
    assert len(wb["bars"]) == wb["summary"]["bar_count"]
    assert "ai" not in wb
    assert any(a["setup_code"].startswith("H") for a in wb["annotations"])
    assert any(a["setup_code"].startswith("L") for a in wb["annotations"])
    assert wb["config"]["analyzer_version"] == "pa_analyzer_v2.0"
    assert wb["summary"]["analyzer_version"] == "pa_analyzer_v2.0"
    assert len(wb["wedges"]) > 0  # v2.0 causal wedges (forming/confirmed)
    assert wb["context_v2"]["version"] == "2.0"
    assert "always_in" in wb["context_v2"] and "scenarios" in wb["context_v2"]
    assert "report_text" in wb["context_v2"]
    assert "ema20" in wb["bars"][0]
    assert all("gold_session" in b for b in wb["bars"])
    assert {b["gold_session"] for b in wb["bars"]} >= {"asian", "european", "us"}
    assert all("gold_session" in a for a in wb["annotations"])
    assert wb["config"]["gold_sessions"]["timezone"] == "Asia/Shanghai"
    assert "asian" in wb["config"]["gold_sessions"]["windows"]
    assert all("gold_session" in b for b in client.get("/api/bars").json()["bars"])


def test_confirm_reject_edit_and_audit(client):
    wb = client.post("/api/data/demo").json()
    ann = next(a for a in wb["annotations"] if a["status"] == "pending" and a["direction"] == "long")

    r = client.patch(f"/api/annotations/{ann['id']}", json={"status": "confirmed"})
    assert r.status_code == 200
    updated = r.json()
    assert updated["status"] == "confirmed"
    assert updated["human_touched"] is True
    assert updated["confirmed_at"]

    r = client.patch(f"/api/annotations/{ann['id']}", json={"status": "rejected", "review_note": "测试驳回"})
    assert r.status_code == 200
    assert r.json()["review_note"] == "测试驳回"

    # Invalid price logic for a long setup: stop above trigger.
    r = client.patch(f"/api/annotations/{ann['id']}", json={"stop_price": round(updated["entry_trigger"] + 1, 2)})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "ANNOTATION_INVALID"

    events = client.get(f"/api/annotations/{ann['id']}/events").json()
    actions = [e["action"] for e in events]
    assert "confirm" in actions and "reject" in actions
    assert any(e.get("before_json") and e.get("after_json") for e in events)


def test_manual_create_and_validation(client):
    wb = client.post("/api/data/demo").json()
    last = wb["bars"][-1]
    trigger = round(last["high"] + 0.01, 2)
    stop = round(last["low"] - 0.01, 2)
    risk = round(trigger - stop, 2)
    body = {
        "signal_bar_ts": last["ts"],
        "direction": "long",
        "setup_code": "H2",
        "entry_trigger": trigger,
        "stop_price": stop,
        "target_1": round(trigger + risk, 2),
        "target_2": round(trigger + 2 * risk, 2),
        "review_note": "手动补标测试",
    }
    r = client.post("/api/annotations", json=body)
    assert r.status_code == 200, r.text
    ann = r.json()
    assert ann["origin"] == "manual"
    assert ann["human_touched"] is True
    assert ann["status"] == "pending"
    assert ann["outcome"] == "pending_trigger"

    bad = dict(body, stop_price=round(trigger + 1, 2))
    r = client.post("/api/annotations", json=bad)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "ANNOTATION_INVALID"


def test_rerun_demo_preserves_human_decisions(client):
    wb = client.post("/api/data/demo").json()
    ann = next(a for a in wb["annotations"] if a["status"] == "pending")
    client.patch(f"/api/annotations/{ann['id']}", json={"status": "confirmed", "review_note": "保留我"})
    wb2 = client.post("/api/data/demo").json()
    same = next(a for a in wb2["annotations"] if a["id"] == ann["id"])
    assert same["status"] == "confirmed"
    assert same["review_note"] == "保留我"


def test_export_and_stats(client):
    wb = client.post("/api/data/demo").json()
    ann = next(a for a in wb["annotations"] if a["status"] == "pending")
    client.patch(f"/api/annotations/{ann['id']}", json={"status": "confirmed"})
    r = client.get("/api/export?format=json")
    assert r.status_code == 200
    data = r.json()
    assert data["symbol"] == "XAUUSD"
    assert "annotations" in data and len(data["annotations"]) >= len(wb["annotations"])
    assert "stats" in data

    r = client.get("/api/export?format=csv")
    assert r.status_code == 200
    assert r.content.startswith(b"\xef\xbb\xbf")
    text = r.content.decode("utf-8-sig")
    assert "setup_code" in text.splitlines()[0]
    assert "WEDGE" in text or "H1" in text

    stats = client.get("/api/stats").json()
    assert stats["confirmed"] >= 1


def test_ai_endpoints_removed(client):
    wb = client.post("/api/data/demo").json()
    ann = wb["annotations"][0]
    assert client.post(f"/api/annotations/{ann['id']}/ai-review").status_code in {404, 405}
    assert client.post("/api/ai/jobs", json={}).status_code in {404, 405}
    assert client.get("/api/ai/jobs/1").status_code in {404, 405}
    health = client.get("/api/health").json()
    assert "llm" not in health
    assert "ai" not in client.get("/api/workbench").json()


def test_manual_refresh_fetches_and_reanalyzes(client, monkeypatch):
    from app.services.demo_data import generate_demo_raw_rows

    calls = []

    def fake_fetch(settings, force_refresh=False):
        calls.append(force_refresh)
        return (
            generate_demo_raw_rows(),
            {
                "source": "eastmoney",
                "fallback": False,
                "from_cache": False,
                "fetched_at": "2026-12-21T12:00:00Z",
                "meta": {"name": "黄金/美元"},
                "errors": [],
                "primary_errors": [],
            },
        )

    monkeypatch.setattr("app.main.fetch_market_data", fake_fetch)
    wb = client.post("/api/data/fetch", json={"days": 3, "force_refresh": True})
    assert wb.status_code == 200, wb.text
    data = wb.json()
    assert calls == [True]
    assert data["has_data"] is True
    assert data["summary"]["source"] == "eastmoney"
    assert data["summary"]["is_demo"] is False
    assert data["summary"]["sessions"] == ["2026-12-17", "2026-12-18", "2026-12-21"]
    assert data["summary"]["bar_count"] > 600
    assert data["ingest"]["from_cache"] is False
    assert len(data["annotations"]) > 10


def test_manual_refresh_falls_back_to_cnbc_source(client, monkeypatch):
    from app.services.demo_data import generate_demo_raw_rows

    def fake_fetch(settings, force_refresh=False):
        return (
            generate_demo_raw_rows(),
            {
                "source": "cnbc",
                "fallback": True,
                "from_cache": False,
                "fetched_at": "2026-12-21T12:00:00Z",
                "meta": {"code": "XAU=", "name": "Gold / US Dollar Spot", "provider": "CNBC"},
                "errors": ["东方财富主源失败（DATA_FETCH_FAILED）：Empty reply from server"],
                "primary_errors": ["Empty reply from server"],
            },
        )

    monkeypatch.setattr("app.main.fetch_market_data", fake_fetch)
    r = client.post("/api/data/fetch", json={"days": 3, "force_refresh": True})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["summary"]["source"] == "cnbc"
    assert data["summary"]["is_demo"] is False
    assert data["ingest"]["source"] == "cnbc"
    assert data["ingest"]["fetch_errors"]
    assert data["summary"]["sessions"] == ["2026-12-17", "2026-12-18", "2026-12-21"]
    assert client.get("/api/health").json()["data_source"] == "cnbc"


def test_concurrent_refresh_requests_are_serialized(client, monkeypatch):
    """Rapid / parallel refresh clicks must not reach Eastmoney concurrently."""
    import threading
    import time
    from types import SimpleNamespace

    from app.main import FetchRequest, data_fetch
    from app.services.demo_data import generate_demo_raw_rows

    state = {"active": 0, "max_active": 0, "calls": 0}
    guard = threading.Lock()

    def fake_fetch(settings, force_refresh=False):
        with guard:
            state["active"] += 1
            state["calls"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        time.sleep(0.15)
        with guard:
            state["active"] -= 1
        return (
            generate_demo_raw_rows(),
            {
                "source": "eastmoney",
                "fallback": False,
                "from_cache": True,
                "fetched_at": "2026-12-21T12:00:00Z",
                "meta": {"sync_mode": "local_only", "cache_reason": "network_error"},
                "errors": [],
                "primary_errors": [],
            },
        )

    monkeypatch.setattr("app.main.fetch_market_data", fake_fetch)

    results = []
    errors = []

    def worker():
        try:
            results.append(data_fetch(FetchRequest(days=3, force_refresh=False)))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert state["calls"] == 4
    assert state["max_active"] == 1
    assert all(r["has_data"] is True for r in results)


def test_custom_range_fetch_filters_display_and_validates(client, monkeypatch):
    import json
    from datetime import datetime, timezone

    from app.services.demo_data import generate_demo_raw_rows

    calls = []

    def fake_fetch(settings, force_refresh=False, start_utc=None, end_utc=None):
        calls.append((force_refresh, start_utc, end_utc))
        return (
            generate_demo_raw_rows(),
            {
                "source": "tradingvue",
                "fallback": False,
                "from_cache": False,
                "fetched_at": "2026-12-26T06:00:00Z",
                "meta": {"sync_mode": "range"},
                "errors": [],
                "primary_errors": [],
            },
        )

    monkeypatch.setattr("app.main.fetch_market_data", fake_fetch)
    start_s = "2026-12-18T09:00"
    end_s = "2026-12-18T15:00"
    r = client.post("/api/data/fetch", json={"start": start_s, "end": end_s, "force_refresh": True})
    assert r.status_code == 200, r.text
    data = r.json()
    assert calls == [
        (
            True,
            datetime(2026, 12, 18, 1, 0, tzinfo=timezone.utc),
            datetime(2026, 12, 18, 7, 0, tzinfo=timezone.utc),
        )
    ]
    summary = data["summary"]
    assert summary["range_mode"] == "custom"
    assert summary["range_start_utc"] == "2026-12-18T01:00:00Z"
    assert summary["range_end_utc"] == "2026-12-18T07:00:00Z"
    assert summary["sessions"] == ["2026-12-18"]
    assert summary["bar_count"] == 73  # 09:00..15:00 inclusive, one 5m bar each
    bars = data["bars"]
    assert bars[0]["ts"] == "2026-12-18T01:00:00Z"
    assert bars[-1]["ts"] == "2026-12-18T07:00:00Z"
    assert all("2026-12-18T01:00:00Z" <= b["ts"] <= "2026-12-18T07:00:00Z" for b in bars)
    assert data["ingest"]["range_start_utc"] == "2026-12-18T01:00:00Z"
    assert data["ingest"]["range_end_utc"] == "2026-12-18T07:00:00Z"
    # Annotations generated for this window must stay inside it.
    assert all("2026-12-18T01:00:00Z" <= a["signal_bar_ts"] <= "2026-12-18T07:00:00Z" for a in data["annotations"])
    # Persisted workbench reloads the same custom window.
    wb = client.get("/api/workbench").json()
    assert wb["summary"]["range_mode"] == "custom"
    assert wb["summary"]["bar_count"] == 73
    assert wb["summary"]["sessions"] == ["2026-12-18"]

    # Validation errors use a readable 422.
    bad_payloads = [
        {"start": start_s},
        {"end": end_s},
        {"start": "2026-12-18T15:00", "end": "2026-12-18T09:00"},
        {"start": "2026-11-01T00:00", "end": "2026-12-18T15:00"},
        {"start": "not-a-time", "end": end_s},
    ]
    for payload in bad_payloads:
        rr = client.post("/api/data/fetch", json=payload)
        assert rr.status_code == 422, (payload, rr.text)
        assert rr.json()["error"]["code"] == "INVALID_RANGE"

    # A range without any bars in the fetched rows fails cleanly.
    rr = client.post("/api/data/fetch", json={"start": "2026-12-24T09:00", "end": "2026-12-24T15:00"})
    assert rr.status_code == 502
    assert rr.json()["error"]["code"] == "DATA_EMPTY_RANGE"
    # The failed attempt must not wipe the previously loaded bars.
    wb = client.get("/api/workbench").json()
    assert wb["summary"]["bar_count"] == 73


def test_instruments_catalog_and_futures_symbol_isolation(client, monkeypatch):
    from app.services.demo_data import generate_demo_raw_rows

    cat = client.get("/api/instruments").json()
    assert cat["default"] == "XAUUSD" and cat["active"] == "XAUUSD"
    symbols = {i["symbol"] for i in cat["instruments"]}
    assert {"XAUUSD", "AU0", "RB0", "SC0", "IF0", "IM0"} <= symbols
    # 1 spot gold + 79 Chinese futures (70 TradingVue-covered + 9 INE/CFFEX).
    assert len(cat["instruments"]) == 80
    au = next(i for i in cat["instruments"] if i["symbol"] == "AU0")
    assert au["market"] == "cn_futures" and au["tick_size"] == 0.02
    assert au["provider"] == "tradingvue_futures" and au["provider_label"] == "TradingVue 期货"
    assert au["eastmoney_secid"] == "113.aum" and au["sina_symbol"] == "AU0"
    assert au["tradingvue_exchange"] == "shfe" and au["tradingvue_symbol"] == "au666"
    sc = next(i for i in cat["instruments"] if i["symbol"] == "SC0")
    assert sc["provider"] == "eastmoney_futures" and sc["provider_label"] == "东方财富期货"
    assert sc["eastmoney_secid"] == "142.scm" and sc["tradingvue_symbol"] == ""
    zn = next(i for i in cat["instruments"] if i["symbol"] == "ZN0")
    assert zn["name"] == "沪锌主连" and zn["provider"] == "tradingvue_futures"

    # Unknown codes are rejected with a readable 422; custom futures codes resolve.
    bad = client.get("/api/workbench?symbol=NOPE")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "UNKNOWN_INSTRUMENT"
    custom = client.get("/api/workbench?symbol=rb2705")
    assert custom.status_code == 200
    assert custom.json()["summary"]["symbol"] == "RB2705"
    assert custom.json()["summary"]["market"] == "cn_futures"
    custom_cfg = custom.json()["config"]["instrument"]
    assert custom_cfg["provider"] == "tradingvue_futures"
    assert custom_cfg["tradingvue_exchange"] == "shfe" and custom_cfg["tradingvue_symbol"] == "rb2705"
    assert custom_cfg["eastmoney_secid"] == "113.rb2705"

    # Futures sessions/config are day/night; demo data is gold-only.
    before = client.get("/api/workbench?symbol=AU0").json()
    assert before["has_data"] is False
    assert before["config"]["gold_sessions"]["season"] == "cn_futures"
    assert before["config"]["gold_sessions"]["keys"] == ["day", "night"]
    assert client.post("/api/data/demo?symbol=AU0").status_code == 422

    captured = {}

    def fake_fetch(settings, force_refresh=False, start_utc=None, end_utc=None):
        captured["symbol"] = settings.symbol
        captured["market"] = settings.market
        captured["tick"] = settings.tick_size
        captured["session_mode"] = settings.session_mode
        return (
            generate_demo_raw_rows(),
            {
                "source": "tradingvue_futures",
                "fallback": False,
                "from_cache": False,
                "fetched_at": "2026-12-26T07:00:00Z",
                "meta": {
                    "fetch_mode": "tradingvue_futures_5m",
                    "sync_mode": "tradingvue_full",
                    "bars_added": 900,
                    "primary_source": "tradingvue_futures",
                    "fallback_used": False,
                    "primary_error": None,
                },
                "errors": [],
            },
        )

    monkeypatch.setattr("app.main.fetch_market_data", fake_fetch)
    r = client.post("/api/data/fetch", json={"symbol": "AU0", "days": 3})
    assert r.status_code == 200, r.text
    data = r.json()
    assert captured == {"symbol": "AU0", "market": "cn_futures", "tick": 0.02, "session_mode": "cn_futures"}
    s = data["summary"]
    assert s["symbol"] == "AU0" and s["symbol_name"] == "沪金主连" and s["market"] == "cn_futures"
    assert s["source"] == "tradingvue_futures" and s["provider_label"] == "TradingVue 期货"
    assert set(s["sessions"]) == {"2026-12-17", "2026-12-18", "2026-12-21"}
    assert all(b["gold_session"] in {"day", "night", None} for b in data["bars"])
    assert any(b["gold_session"] == "day" for b in data["bars"])
    assert len(data["annotations"]) > 0
    assert all(a["symbol"] == "AU0" for a in data["annotations"])
    assert all(a["gold_session"] in {"day", "night", None} for a in data["annotations"])

    # Gold stays empty and isolated from the futures fetch.
    gold = client.get("/api/workbench").json()
    assert gold["has_data"] is False
    assert client.get("/api/annotations?symbol=AU0").json()
    assert client.get("/api/annotations").json() == []
    assert client.get("/api/stats?symbol=AU0").json()["total"] == len(data["annotations"])

    # Export follows the symbol and keeps futures annotations separate.
    exp = client.get("/api/export?format=json&symbol=AU0")
    assert exp.status_code == 200
    assert exp.json()["symbol"] == "AU0"
    assert len(exp.json()["annotations"]) == len(data["annotations"])
    assert "au0_5m_" in exp.headers["content-disposition"]

    # Fallback sources are reflected in the summary provider label.
    def fake_fetch_fallback(settings, force_refresh=False, start_utc=None, end_utc=None):
        return (
            generate_demo_raw_rows(),
            {
                "source": "eastmoney_futures",
                "fallback": True,
                "from_cache": False,
                "fetched_at": "2026-12-26T07:00:00Z",
                "meta": {
                    "fetch_mode": "eastmoney_futures_kline_5m",
                    "sync_mode": "eastmoney_full",
                    "bars_added": 0,
                    "primary_source": "tradingvue_futures",
                    "fallback_used": True,
                    "fallback_source": "eastmoney_futures",
                    "primary_error": "DATA_EMPTY: TradingVue 期货接口返回空响应",
                },
                "errors": ["TradingVue 期货：DATA_EMPTY: TradingVue 期货接口返回空响应"],
            },
        )

    monkeypatch.setattr("app.main.fetch_market_data", fake_fetch_fallback)
    fb = client.post("/api/data/fetch", json={"symbol": "AU0", "days": 3})
    assert fb.status_code == 200, fb.text
    fbd = fb.json()
    assert fbd["summary"]["source"] == "eastmoney_futures"
    assert fbd["summary"]["provider_label"] == "东方财富期货"
    assert fbd["ingest"]["meta"]["fallback_used"] is True

    def fake_fetch_sina_fallback(settings, force_refresh=False, start_utc=None, end_utc=None):
        return (
            generate_demo_raw_rows(),
            {
                "source": "sina_futures",
                "fallback": True,
                "from_cache": False,
                "fetched_at": "2026-12-26T07:00:00Z",
                "meta": {
                    "fetch_mode": "sina_futures_5m",
                    "sync_mode": "sina_full",
                    "bars_added": 0,
                    "primary_source": "tradingvue_futures",
                    "fallback_used": True,
                    "fallback_source": "sina_futures",
                    "primary_error": "DATA_EMPTY: TradingVue 期货接口返回空响应",
                },
                "errors": [
                    "TradingVue 期货：DATA_EMPTY: TradingVue 期货接口返回空响应",
                    "东方财富期货：DATA_EMPTY: 东方财富期货接口返回空响应",
                ],
            },
        )

    monkeypatch.setattr("app.main.fetch_market_data", fake_fetch_sina_fallback)
    fb2 = client.post("/api/data/fetch", json={"symbol": "AU0", "days": 3})
    assert fb2.status_code == 200, fb2.text
    fbd2 = fb2.json()
    assert fbd2["summary"]["source"] == "sina_futures"
    assert fbd2["summary"]["provider_label"] == "新浪期货"
    assert fbd2["ingest"]["meta"]["fallback_used"] is True


def test_identical_signal_bars_on_two_symbols_do_not_collide(client, monkeypatch):
    from app.services.demo_data import generate_demo_raw_rows

    def fake_fetch(settings, force_refresh=False, start_utc=None, end_utc=None):
        return (
            generate_demo_raw_rows(),
            {
                "source": "tradingvue_futures",
                "fallback": False,
                "from_cache": False,
                "fetched_at": "2026-12-26T07:00:00Z",
                "meta": {
                    "fetch_mode": "tradingvue_futures_5m",
                    "sync_mode": "tradingvue_full",
                    "primary_source": "tradingvue_futures",
                    "fallback_used": False,
                },
                "errors": [],
            },
        )

    # AD0 and ZN0 share tick_size=5.0, so identical demo bars yield identical
    # signal bars (before the symbol-scoped key fix these collided).
    monkeypatch.setattr("app.main.fetch_market_data", fake_fetch)
    r1 = client.post("/api/data/fetch", json={"symbol": "AD0", "days": 3})
    r2 = client.post("/api/data/fetch", json={"symbol": "ZN0", "days": 3})
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text
    a1 = client.get("/api/annotations?symbol=AD0").json()
    a2 = client.get("/api/annotations?symbol=ZN0").json()
    assert len(a1) == len(a2) > 0
    assert {a["symbol"] for a in a1} == {"AD0"}
    assert {a["symbol"] for a in a2} == {"ZN0"}
    assert not ({a["key"] for a in a1} & {a["key"] for a in a2})


def test_legacy_annotation_keys_are_scoped_on_init(tmp_path):
    from app.db import _legacy_annotation_key, _scoped_annotation_key, get_conn, init_db

    db_path = tmp_path / "legacy.sqlite"
    init_db(db_path)
    old_key = _legacy_annotation_key("legacy", "2026-12-23T15:00:00Z", "H2", "long")
    conn = get_conn(db_path)
    try:
        conn.execute(
            """
            INSERT INTO annotations (
                key, symbol, interval, origin, setup_code, direction, session_date, signal_bar_ts,
                entry_trigger, stop_price, target_1, target_2, rationale, invalidation,
                status, outcome, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                old_key, "AU0", "5m", "legacy", "H2", "long", "2026-12-23", "2026-12-23T15:00:00Z",
                1.0, 0.5, 2.0, 3.0, "r", "i", "pending", "pending_trigger",
                "2026-12-23T00:00:00Z", "2026-12-23T00:00:00Z",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    init_db(db_path)
    conn = get_conn(db_path)
    try:
        row = conn.execute("SELECT key, symbol FROM annotations").fetchone()
    finally:
        conn.close()
    assert row["symbol"] == "AU0"
    assert row["key"] == _scoped_annotation_key("AU0", "legacy", "2026-12-23T15:00:00Z", "H2", "long")
