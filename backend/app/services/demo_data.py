from __future__ import annotations

import math
import random
from datetime import datetime, timedelta
from typing import Any

from .sessions import SHANGHAI


def _regime_drift(bar_in_session: int, session_idx: int) -> float:
    """Piecewise drift (USD per 5-minute bar) to create trends, pullbacks and ranges."""
    if session_idx == 0:  # Thu: bullish trend with pullbacks -> H1/H2 candidates
        if bar_in_session < 68:
            return 0.34
        if bar_in_session < 112:
            return -0.24
        if bar_in_session < 176:
            return 0.30
        if bar_in_session < 224:
            return -0.16
        return 0.20
    if session_idx == 1:  # Fri: range -> bear trend -> rebound -> bear leg -> L1/L2 candidates
        if bar_in_session < 52:
            return 0.02
        if bar_in_session < 82:
            return 0.24
        if bar_in_session < 148:
            return -0.32
        if bar_in_session < 190:
            return 0.20
        if bar_in_session < 242:
            return -0.29
        return -0.06
    # Mon (partial): trend up, pullback, trend up
    if bar_in_session < 52:
        return 0.36
    if bar_in_session < 84:
        return -0.22
    if bar_in_session < 132:
        return 0.32
    return -0.08


def generate_demo_raw_rows() -> list[dict[str, Any]]:
    """Deterministic synthetic XAUUSD-like 5m bars across three Beijing natural days.

    This is explicitly demo data (source=demo), not real market data. It is
    shaped to exercise trend, pullback, wedge and range branches of the
    ported analyzer so the workbench can be reviewed offline.
    """
    rng = random.Random(20261221)
    start_price = 3628.40
    # (Beijing date start, number of 5m bars) for Beijing natural days 12-17, 12-18, 12-21.
    sessions = [
        (datetime(2026, 12, 17, 0, 0, tzinfo=SHANGHAI), 276),
        (datetime(2026, 12, 18, 0, 0, tzinfo=SHANGHAI), 276),
        (datetime(2026, 12, 21, 0, 0, tzinfo=SHANGHAI), 157),
    ]
    rows: list[dict[str, Any]] = []
    prev_close = start_price

    for s_idx, (start_dt, n_bars) in enumerate(sessions):
        for i in range(n_bars):
            ts = start_dt + timedelta(minutes=5 * i)
            drift = _regime_drift(i, s_idx)
            # Slow wave + noise so pullbacks form naturally around EMA20.
            wave = 0.10 * math.sin(i / 6.0 + s_idx) + 0.06 * math.sin(i / 2.7)
            noise = rng.gauss(0.0, 0.62)
            delta = drift + wave + noise

            open_ = prev_close
            # Inject periodic small-body / doji bars and occasional pullback bars.
            if i % 19 == 7:
                delta *= 0.12
            elif i % 11 == 4:
                delta -= 0.55  # a down bar inside an up move (or up bar inside a down move)
            close = open_ + delta
            body_hi = max(open_, close)
            body_lo = min(open_, close)
            wick_up = abs(rng.gauss(0.0, 0.32)) + 0.05
            wick_dn = abs(rng.gauss(0.0, 0.32)) + 0.05
            # Keep wicks asymmetric in the direction of the regime; makes cleaner signals.
            if drift > 0.15:
                wick_dn *= 1.2
            elif drift < -0.15:
                wick_up *= 1.2
            high = body_hi + wick_up
            low = body_lo - wick_dn
            # Keep numbers realistic and rounded to 0.01.
            o, h, l, c = (round(v, 2) for v in (open_, high, low, close))
            if l <= 0 or h <= 0:
                h, l, c = 1.0, 0.5, 0.8
            rows.append(
                {
                    "time": ts.strftime("%Y-%m-%d %H:%M"),
                    "open": o,
                    "high": h,
                    "low": l,
                    "close": c,
                    "volume": 0.0,
                }
            )
            prev_close = c
    _ = timedelta
    return rows
