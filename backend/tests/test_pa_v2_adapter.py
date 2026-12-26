from __future__ import annotations

from datetime import datetime, timezone

from app.config import get_settings
from app.services.demo_data import generate_demo_raw_rows
from app.services.data_service import normalize_raw_rows
from app.services.pa_v2_adapter import ANALYZER_VERSION, analyze_bars_v2


def _demo_bars():
    settings = get_settings()
    norm = normalize_raw_rows(generate_demo_raw_rows(), settings, source="demo")
    return norm.bars, settings


def test_v2_adapter_runs_full_pipeline():
    bars, settings = _demo_bars()
    res = analyze_bars_v2(bars, settings)
    assert res.analyzer_version == ANALYZER_VERSION == "pa_analyzer_v2.0"
    assert len(res.bars) == len(bars)
    assert all(b["ema20"] is not None and b["ema50"] is not None and b["atr"] > 0 for b in res.bars)
    assert all(b["always_in"] in {"Long", "Short", "Neutral"} for b in res.bars)
    assert res.swing_highs and res.swing_lows
    assert res.events
    assert any(e.setup_code.startswith("H") for e in res.events)
    assert any(e.setup_code.startswith("L") for e in res.events)


def test_v2_adapter_causal_swings_and_setups_have_prices():
    bars, settings = _demo_bars()
    res = analyze_bars_v2(bars, settings)
    # v2.0 setups carry entry/stop/targets directly from its state machine.
    priced = [e for e in res.events if e.entry_trigger is not None and e.stop_price is not None]
    assert priced
    for e in priced:
        if e.direction == "long":
            assert e.stop_price < e.entry_trigger
            assert e.target_1 is not None and e.target_2 is not None
            assert e.entry_trigger < e.target_1 < e.target_2
        else:
            assert e.stop_price > e.entry_trigger
            assert e.target_1 is not None and e.target_2 is not None
            assert e.entry_trigger > e.target_1 > e.target_2
        assert e.signal_index >= 0 and e.event_index > e.signal_index
        assert e.rationale and "v2.0" in e.rationale


def test_v2_context_contains_phase1_and_phase2_fields():
    bars, settings = _demo_bars()
    res = analyze_bars_v2(bars, settings)
    ctx = res.context_v2
    assert ctx["version"] == "2.0"
    assert ctx["always_in"]["state"] in {"Long", "Short", "Neutral"}
    assert ctx["higher_tf_trend"]["state"] in {"bull_trend", "bear_trend", "trading_range", "unknown"}
    assert ctx["day_type"]["type"]
    assert "is_trading_range" in ctx["trading_range"]
    assert isinstance(ctx["key_levels"], list)
    assert isinstance(ctx["patterns"], list)
    assert isinstance(ctx["scenarios"], list) and len(ctx["scenarios"]) == 3
    assert abs(sum(s["probability"] for s in ctx["scenarios"]) - 1.0) < 1e-6
    assert "Brooks" in ctx["report_text"]


def test_v2_adapter_empty_bars():
    res = analyze_bars_v2([])
    assert res.bars == []
    assert res.context_v2 == {}
    assert res.events == []


def test_v2_adapter_uses_beijing_wall_time_for_day_grouping():
    """Dates in the DataFrame must be Beijing wall time so day_type/gaps align with session_date."""
    bars, settings = _demo_bars()
    res = analyze_bars_v2(bars, settings)
    assert res.bars[0]["session_date"] == bars[0].session_date
    assert res.swing_highs[0].session_date in {b.session_date for b in bars}
