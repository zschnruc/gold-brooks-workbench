from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.annotation_engine import (
    AnnotationValidationError,
    simulate_trigger,
    validate_price_logic,
)


def _bars(rows):
    t0 = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        out.append(
            {
                "ts": (t0 + timedelta(minutes=5 * i)).isoformat().replace("+00:00", "Z"),
                "session_date": "2026-12-21",
                "open": o,
                "high": h,
                "low": l,
                "close": c,
            }
        )
    return out


def test_validate_price_logic_long_short():
    ok = validate_price_logic("long", 100.0, 99.0, 101.0, 102.0)
    assert ok["entry_trigger"] == 100.0
    with pytest.raises(AnnotationValidationError):
        validate_price_logic("long", 100.0, 101.0, 102.0, 103.0)
    with pytest.raises(AnnotationValidationError):
        validate_price_logic("long", 100.0, 99.0, 99.5, 98.0)
    with pytest.raises(AnnotationValidationError):
        validate_price_logic("long", 100.001, 99.0, 101.0, 102.0)
    ok_short = validate_price_logic("short", 100.0, 101.0, 99.0, 98.0)
    assert ok_short["target_1"] == 99.0


def test_simulate_long_win_and_r_multiple():
    bars = _bars(
        [
            (100.0, 100.5, 99.5, 100.2),  # signal
            (100.5, 101.5, 100.2, 101.2),  # entry trigger 101
            (101.2, 103.2, 100.8, 102.8),  # target 103
        ]
    )
    sim = simulate_trigger(bars, 0, "long", 101.0, 99.0, 103.0)
    assert sim["entry_index"] == 1
    assert sim["entry_price"] == 101.0
    assert sim["outcome"] == "win"
    assert sim["r_multiple"] == 1.0


def test_simulate_same_bar_stop_and_target_is_loss():
    bars = _bars(
        [
            (100.0, 100.5, 99.5, 100.2),
            (100.5, 103.5, 98.5, 100.0),  # touches both 99 stop and 103 target
        ]
    )
    sim = simulate_trigger(bars, 0, "long", 101.0, 99.0, 103.0)
    assert sim["entry_index"] == 1
    assert sim["outcome"] == "loss"
    assert sim["r_multiple"] == -1.0


def test_simulate_short_win():
    bars = _bars(
        [
            (100.0, 100.5, 99.5, 99.8),
            (99.5, 99.8, 98.5, 98.8),  # entry at 99
            (98.8, 99.2, 96.8, 97.2),  # target 97
        ]
    )
    sim = simulate_trigger(bars, 0, "short", 99.0, 101.0, 97.0)
    assert sim["entry_index"] == 1
    assert sim["entry_price"] == 99.0
    assert sim["outcome"] == "win"


def test_simulate_expired_after_three_bars_without_trigger():
    bars = _bars(
        [
            (100.0, 100.5, 99.5, 100.2),
            (100.0, 100.8, 99.8, 100.1),
            (100.1, 100.9, 99.9, 100.3),
            (100.3, 100.95, 99.7, 100.4),
        ]
    )
    sim = simulate_trigger(bars, 0, "long", 101.0, 99.0, 103.0)
    assert sim["outcome"] == "expired"
    assert sim["status"] == "expired"


def test_simulate_pending_trigger_when_not_enough_future_bars():
    bars = _bars(
        [
            (100.0, 100.5, 99.5, 100.2),
            (100.0, 100.8, 99.8, 100.1),
            (100.1, 100.9, 99.9, 100.3),
        ]
    )
    sim = simulate_trigger(bars, 0, "long", 101.0, 99.0, 103.0)
    assert sim["outcome"] == "pending_trigger"
    assert sim["status"] == "pending"


def test_simulate_gap_entry_uses_open():
    bars = _bars(
        [
            (100.0, 100.5, 99.5, 100.2),
            (102.0, 103.2, 101.5, 103.0),  # gap above trigger 101; entry at open 102
        ]
    )
    sim = simulate_trigger(bars, 0, "long", 101.0, 99.0, 103.0)
    assert sim["entry_price"] == 102.0
    assert sim["outcome"] == "win"
    assert sim["r_multiple"] == pytest.approx(0.333, abs=1e-3)
