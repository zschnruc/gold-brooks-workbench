from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services.legacy_analyzer import Bar, analyze_bars


def _bars_from_highs(highs: list[float]) -> list[Bar]:
    t0 = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
    bars: list[Bar] = []
    for i, h in enumerate(highs):
        c = h - 0.25
        o = c - 0.10
        l = min(o, c) - 0.15
        bars.append(Bar(i, t0 + timedelta(minutes=5 * i), "2026-12-21", o, h, l, c))
    return bars


def test_classify_bars_thresholds():
    t0 = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
    bars = [
        # body/range = 0.50 -> Bull Trend
        Bar(0, t0, "2026-12-21", 100.0, 101.0, 99.8, 100.6),
        # body/range = 0.50 -> Bear Trend
        Bar(1, t0, "2026-12-21", 100.6, 100.8, 99.8, 100.1),
        # body/range = 0.10 -> Doji
        Bar(2, t0, "2026-12-21", 100.1, 100.6, 99.6, 100.2),
        # body/range = 0.30 -> Trading Range
        Bar(3, t0, "2026-12-21", 100.2, 100.7, 99.7, 100.5),
    ]
    res = analyze_bars(bars)
    assert [b["bar_type"] for b in res.bars] == ["Bull Trend", "Bear Trend", "Doji", "Trading Range"]


def _h_series() -> list[float]:
    highs = [12.0 + i * 0.5 for i in range(22)]  # steady rise, new highs
    highs += [25.0, 24.4, 23.8, 24.1, 23.5, 23.9, 24.6, 25.2, 25.8, 26.4]
    return highs


def test_hl_count_matches_source_logic():
    res = analyze_bars(_bars_from_highs(_h_series()))
    events = [(e.setup_code, e.direction, e.signal_index, e.event_index) for e in res.events]
    assert ("H1", "long", 24, 25) in events
    assert ("H2", "long", 26, 27) in events
    # Original script marks h_setup on bar 25 / 27 (the breakout bar).
    assert res.bars[25]["h_setup"] == 1
    assert res.bars[27]["h_setup"] == 2
    assert res.bars[24]["h_setup"] == 0


def test_bear_mirror_l1_l2():
    highs = _h_series()
    # Mirror highs around 40 to create a bear sequence with rebounds.
    mirror_highs = [40.0 - (h - 12.0) for h in highs]
    bars = []
    t0 = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
    for i, h in enumerate(mirror_highs):
        low = h - 0.5
        close = h - 0.25
        open_ = h - 0.20
        bars.append(Bar(i, t0 + timedelta(minutes=5 * i), "2026-12-21", open_, h, low, close))
    res = analyze_bars(bars)
    codes = {e.setup_code for e in res.events}
    assert "L1" in codes
    assert "L2" in codes


def test_swing_points_require_right_side_confirmation():
    res = analyze_bars(_bars_from_highs(_h_series()))
    for p in res.swing_highs + res.swing_lows:
        assert 3 <= p.index <= len(res.bars) - 4


def test_wedges_detected_and_confirmed_index():
    # Three lower swing lows separated by bounce bars, each with right-side 3-bar window.
    t0 = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
    # Build explicit swing lows at indexes 5, 11, 17, descending 100 -> 98 -> 96.
    lows = [105.0] * 25
    centers = {5: 100.0, 11: 98.0, 17: 96.0}
    for i, low in centers.items():
        lows[i] = low
        lows[i + 1] = low + 0.6
        lows[i + 2] = low + 0.9
        lows[i + 3] = low + 1.2
    for i in range(1, 25):
        if i not in centers and i - 1 in centers:
            pass
    bars = []
    for i, low in enumerate(lows):
        high = low + 1.5
        close = low + 1.0
        open_ = low + 0.7
        bars.append(Bar(i, t0 + timedelta(minutes=5 * i), "2026-12-21", open_, high, low, close))
    res = analyze_bars(bars)
    bottoms = [w for w in res.wedges if w.type == "WEDGE_BOTTOM"]
    assert bottoms, [(w.type, w.third_index, [p.price for p in w.points]) for w in res.wedges]
    w = bottoms[0]
    assert [p.price for p in w.points] == [100.0, 98.0, 96.0]
    assert w.third_index == 17
    assert w.confirmed_index == 20  # third swing + window(3), no future leak
    wedge_events = [e for e in res.events if e.kind == "wedge"]
    assert any(e.signal_index == 20 and e.setup_code == "WEDGE_BOTTOM" for e in wedge_events)


def test_market_cycle_bull_and_bear_requires_15_bars():
    highs = [100.0 + i * 0.2 for i in range(30)]
    res = analyze_bars(_bars_from_highs(highs))
    assert res.latest_market_cycle == "Bull Channel / Bull Trend"
    mirror_highs = [200.0 - (h - 100.0) for h in highs]
    bars = _bars_from_highs(mirror_highs)
    # Flip close below open so closes are below EMA in a falling sequence.
    flipped = []
    t0 = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
    for i, b in enumerate(bars):
        c = b.open - 0.05
        flipped.append(Bar(i, t0 + timedelta(minutes=5 * i), "2026-12-21", b.open, b.high, b.low, c))
    res2 = analyze_bars(flipped)
    assert res2.latest_market_cycle == "Bear Channel / Bear Trend"
