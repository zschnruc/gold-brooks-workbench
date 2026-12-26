from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

ANALYZER_VERSION = "pa_analyzer_port_v1"
BULL_CYCLE = "Bull Channel / Bull Trend"
BEAR_CYCLE = "Bear Channel / Bear Trend"
RANGE_CYCLE = "Trading Range"


@dataclass
class Bar:
    index: int
    ts_utc: datetime
    session_date: str
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None
    is_complete: bool = True


@dataclass
class SwingPoint:
    index: int
    ts_utc: datetime
    session_date: str
    price: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "ts": self.ts_utc.isoformat().replace("+00:00", "Z"),
            "session_date": self.session_date,
            "price": round(self.price, 2),
        }


@dataclass
class WedgePattern:
    type: str  # WEDGE_BOTTOM | WEDGE_TOP
    points: list[SwingPoint]
    third_index: int
    confirmed_index: int
    first_index: int
    status: str | None = None
    severity: str | None = None
    trigger_level: float | None = None
    invalidation: float | None = None
    type_label: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "label": "楔形底" if self.type == "WEDGE_BOTTOM" else "楔形顶",
            "points": [p.to_dict() for p in self.points],
            "third_index": self.third_index,
            "confirmed_index": self.confirmed_index,
            "status": self.status,
            "severity": self.severity,
            "trigger_level": self.trigger_level,
            "invalidation": self.invalidation,
            "type_label": self.type_label,
        }


@dataclass
class SetupEvent:
    kind: str  # legacy | wedge
    setup_code: str
    direction: str  # long | short
    signal_index: int
    event_index: int
    confirm_index: int
    wedge_points: list[SwingPoint] | None = None
    entry_trigger: float | None = None
    stop_price: float | None = None
    target_1: float | None = None
    target_2: float | None = None
    invalidation: str | None = None
    rationale: str | None = None


@dataclass
class AnalysisResult:
    bars: list[dict[str, Any]]
    swing_highs: list[SwingPoint] = field(default_factory=list)
    swing_lows: list[SwingPoint] = field(default_factory=list)
    wedges: list[WedgePattern] = field(default_factory=list)
    events: list[SetupEvent] = field(default_factory=list)
    latest_market_cycle: str = RANGE_CYCLE
    analyzer_version: str = ANALYZER_VERSION


def _ema20(closes: list[float]) -> list[float]:
    if not closes:
        return []
    alpha = 2.0 / (20.0 + 1.0)
    out = [float(closes[0])]
    for close in closes[1:]:
        out.append(float(close) * alpha + out[-1] * (1.0 - alpha))
    return out


def _classify_bar(open_: float, close: float, body_pct: float) -> tuple[str, str]:
    if body_pct >= 0.45:
        if close > open_:
            return "Bull Trend", "Strong Buyers"
        return "Bear Trend", "Strong Sellers"
    if body_pct < 0.25:
        return "Doji", "Indecision/Doji"
    return "Trading Range", "Neutral/Range Bar"


def _count_pullback_setups(
    closes: list[float], highs: list[float], lows: list[float], ema: list[float]
) -> tuple[list[int], list[int]]:
    """Faithful port of AlBrooksPAAnalyzer.count_pullback_setups.

    The original script labels h_setup[i] / l_setup[i] on the bar whose high/low
    breaks the previous bar's high/low after a pullback. We keep that exact
    semantics (including the reset order and EMA context switch).
    """
    n = len(closes)
    h_signals = [0] * n
    l_signals = [0] * n

    h_count = 0
    l_count = 0
    in_bull_pullback = False
    in_bear_pullback = False
    highest_trend_high = -float("inf")
    lowest_trend_low = float("inf")

    for i in range(1, n):
        is_bullish_context = closes[i] > ema[i]
        is_bearish_context = closes[i] < ema[i]

        if is_bullish_context:
            l_count = 0
            in_bear_pullback = False
            lowest_trend_low = float("inf")

            if highs[i] > highest_trend_high:
                highest_trend_high = highs[i]
                h_count = 0
                in_bull_pullback = False

            if highs[i] < highs[i - 1]:
                in_bull_pullback = True

            if in_bull_pullback and highs[i] > highs[i - 1]:
                h_count += 1
                h_signals[i] = h_count
                in_bull_pullback = False

        elif is_bearish_context:
            h_count = 0
            in_bull_pullback = False
            highest_trend_high = -float("inf")

            if lows[i] < lowest_trend_low:
                lowest_trend_low = lows[i]
                l_count = 0
                in_bear_pullback = False

            if lows[i] > lows[i - 1]:
                in_bear_pullback = True

            if in_bear_pullback and lows[i] < lows[i - 1]:
                l_count += 1
                l_signals[i] = l_count
                in_bear_pullback = False
        else:
            h_count = 0
            l_count = 0
            in_bull_pullback = False
            in_bear_pullback = False

    return h_signals, l_signals


def _find_swings(bars: list[Bar], window: int = 3) -> tuple[list[SwingPoint], list[SwingPoint]]:
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    swing_highs: list[SwingPoint] = []
    swing_lows: list[SwingPoint] = []
    n = len(bars)
    for i in range(window, n - window):
        if all(highs[i] >= highs[i - w] for w in range(1, window + 1)) and all(
            highs[i] >= highs[i + w] for w in range(1, window + 1)
        ):
            b = bars[i]
            swing_highs.append(SwingPoint(index=i, ts_utc=b.ts_utc, session_date=b.session_date, price=b.high))
        if all(lows[i] <= lows[i - w] for w in range(1, window + 1)) and all(
            lows[i] <= lows[i + w] for w in range(1, window + 1)
        ):
            b = bars[i]
            swing_lows.append(SwingPoint(index=i, ts_utc=b.ts_utc, session_date=b.session_date, price=b.low))
    return swing_highs, swing_lows


def _detect_wedges(
    swing_highs: list[SwingPoint], swing_lows: list[SwingPoint], n_bars: int, window: int = 3
) -> list[WedgePattern]:
    """Faithful port of detect_wedges + dedupe for display/annotation.

    A wedge is only actionable/annotatable at third_index + window, because the
    third swing point needs `window` bars on the right to be confirmed.
    """
    raw: list[WedgePattern] = []
    for i in range(max(0, len(swing_lows) - 2)):
        sl1, sl2, sl3 = swing_lows[i], swing_lows[i + 1], swing_lows[i + 2]
        if sl1.price > sl2.price > sl3.price and sl3.index - sl1.index < 40:
            raw.append(
                WedgePattern(
                    type="WEDGE_BOTTOM",
                    points=[sl1, sl2, sl3],
                    third_index=sl3.index,
                    confirmed_index=sl3.index + window if sl3.index + window < n_bars else -1,
                    first_index=sl1.index,
                )
            )
    for i in range(max(0, len(swing_highs) - 2)):
        sh1, sh2, sh3 = swing_highs[i], swing_highs[i + 1], swing_highs[i + 2]
        if sh1.price < sh2.price < sh3.price and sh3.index - sh1.index < 40:
            raw.append(
                WedgePattern(
                    type="WEDGE_TOP",
                    points=[sh1, sh2, sh3],
                    third_index=sh3.index,
                    confirmed_index=sh3.index + window if sh3.index + window < n_bars else -1,
                    first_index=sh1.index,
                )
            )

    # Deduplicate by (type, third_index): overlapping triples otherwise produce
    # near-identical wedges. Keep the first (widest) triple as in source order.
    seen: set[tuple[str, int]] = set()
    deduped: list[WedgePattern] = []
    for w in raw:
        key = (w.type, w.third_index)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(w)
    return deduped


def analyze_bars(bars: list[Bar]) -> AnalysisResult:
    """Run the ported Al Brooks analyzer on complete, time-sorted bars."""
    if not bars:
        return AnalysisResult(bars=[])

    bars = sorted(bars, key=lambda b: b.ts_utc)
    n = len(bars)
    opens = [b.open for b in bars]
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    closes = [b.close for b in bars]

    ema = _ema20(closes)
    h_signals, l_signals = _count_pullback_setups(closes, highs, lows, ema)
    swing_highs, swing_lows = _find_swings(bars, window=3)
    wedges = _detect_wedges(swing_highs, swing_lows, n, window=3)

    market_cycles: list[str] = []
    for i in range(n):
        start = max(0, i - 14)
        above = sum(1 for j in range(start, i + 1) if closes[j] > ema[j])
        if above >= 11:
            market_cycles.append(BULL_CYCLE)
        elif above <= 4:
            market_cycles.append(BEAR_CYCLE)
        else:
            market_cycles.append(RANGE_CYCLE)

    enriched: list[dict[str, Any]] = []
    for i, b in enumerate(bars):
        rng = b.high - b.low
        if rng == 0:
            rng = 0.0001
        body = abs(b.close - b.open)
        body_pct = body / rng
        bar_type, bar_desc = _classify_bar(b.open, b.close, body_pct)
        enriched.append(
            {
                "index": i,
                "ts": b.ts_utc.isoformat().replace("+00:00", "Z"),
                "session_date": b.session_date,
                "open": b.open,
                "high": b.high,
                "low": b.low,
                "close": b.close,
                "volume": b.volume,
                "ema20": ema[i],
                "range": rng,
                "body": body,
                "body_pct": body_pct,
                "upper_tail": b.high - max(b.open, b.close),
                "lower_tail": min(b.open, b.close) - b.low,
                "bar_type": bar_type,
                "bar_desc": bar_desc,
                "bar_type_zh": {
                    "Bull Trend": "多头趋势K",
                    "Bear Trend": "空头趋势K",
                    "Doji": "十字/犹豫K",
                    "Trading Range": "区间K",
                }[bar_type],
                "h_setup": h_signals[i],
                "l_setup": l_signals[i],
                "market_cycle": market_cycles[i],
                "is_complete": b.is_complete,
            }
        )

    events: list[SetupEvent] = []
    for i in range(1, n):
        if h_signals[i] > 0:
            events.append(
                SetupEvent(
                    kind="legacy",
                    setup_code=f"H{h_signals[i]}",
                    direction="long",
                    signal_index=i - 1,
                    event_index=i,
                    confirm_index=i,
                )
            )
        if l_signals[i] > 0:
            events.append(
                SetupEvent(
                    kind="legacy",
                    setup_code=f"L{l_signals[i]}",
                    direction="short",
                    signal_index=i - 1,
                    event_index=i,
                    confirm_index=i,
                )
            )

    for w in wedges:
        if w.confirmed_index < 0 or w.confirmed_index >= n:
            continue
        events.append(
            SetupEvent(
                kind="wedge",
                setup_code=w.type,
                direction="long" if w.type == "WEDGE_BOTTOM" else "short",
                signal_index=w.confirmed_index,
                event_index=w.third_index,
                confirm_index=w.confirmed_index,
                wedge_points=w.points,
            )
        )

    events.sort(key=lambda e: (e.signal_index, e.kind, e.setup_code))
    return AnalysisResult(
        bars=enriched,
        swing_highs=swing_highs,
        swing_lows=swing_lows,
        wedges=wedges,
        events=events,
        latest_market_cycle=market_cycles[-1] if market_cycles else RANGE_CYCLE,
    )
