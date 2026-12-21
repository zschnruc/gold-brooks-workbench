from __future__ import annotations

import time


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
    assert wb["ai"]["configured"] is False
    assert any(a["setup_code"].startswith("H") for a in wb["annotations"])
    assert any(a["setup_code"].startswith("L") for a in wb["annotations"])
    assert any(a["setup_code"].startswith("WEDGE") for a in wb["annotations"])
    assert "ema20" in wb["bars"][0]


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


def test_ai_not_configured_returns_409(client):
    wb = client.post("/api/data/demo").json()
    ann = wb["annotations"][0]
    r = client.post(f"/api/annotations/{ann['id']}/ai-review")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "LLM_NOT_CONFIGURED"


def test_ai_review_mock_and_batch_job(client, monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.test/v1")
    monkeypatch.setenv("LLM_API_KEY", "sk-test-secret")
    monkeypatch.setenv("LLM_MODEL", "mock-model")

    def fake_call(system_prompt, user_prompt, settings):
        assert "bars_after_signal_included" in user_prompt
        assert "bars_after_signal_included\":0" in user_prompt.replace(" ", "")
        return (
            {
                "decision": "accept",
                "confidence": 0.78,
                "rationale": "多头背景下的回调入场，信号K线收盘较强。",
                "invalidation": "跌破止损失效",
                "risk_flags": ["5分钟噪音较大"],
            },
            "mock-model",
        )

    monkeypatch.setattr("app.services.ai_service.call_llm_json", fake_call)
    wb = client.post("/api/data/demo").json()
    ann = next(a for a in wb["annotations"] if a["status"] == "pending")
    r = client.post(f"/api/annotations/{ann['id']}/ai-review")
    assert r.status_code == 200, r.text
    reviewed = r.json()
    assert reviewed["ai_status"] == "ok"
    assert reviewed["ai_decision"] == "accept"
    assert reviewed["ai_confidence"] == 0.78
    assert reviewed["status"] == "pending"  # AI never changes human status
    assert reviewed["human_touched"] is False

    r = client.post("/api/ai/jobs", json={"annotation_ids": [ann["id"]], "limit": 1})
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    for _ in range(50):
        job = client.get(f"/api/ai/jobs/{job_id}").json()
        if job["status"] in {"completed", "partial_failed", "failed"}:
            break
        time.sleep(0.05)
    assert job["status"] == "completed"
    assert job["completed"] == 1
