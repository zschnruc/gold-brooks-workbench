"""Adapter between the workbench bar model and pa_analyzer v2.0.

The v2.0 framework (`pa_analyzer_v2.py`) is the authoritative analysis engine.
This module feeds the workbench's UTC-normalized bars into `AlBrooksPAAnalyzer`
(using Beijing wall time for its date/session grouping) and maps its rich output
back onto the workbench's `AnalysisResult` so that review, replay, session
filtering, stats and exports keep working unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pandas as pd

from ..config import Settings, get_settings
from . import pa_analyzer_v2 as v2
from .legacy_analyzer import (
    BULL_CYCLE,
    BEAR_CYCLE,
    RANGE_CYCLE,
    AnalysisResult,
    Bar,
    SetupEvent,
    SwingPoint,
    WedgePattern,
)
from .sessions import SHANGHAI

ANALYZER_VERSION = "pa_analyzer_v2.0"

_BAR_TYPE_ZH = {
    "Bull Trend Bar": "多头趋势K",
    "Bear Trend Bar": "空头趋势K",
    "Doji": "十字/犹豫K",
    "Trading Range Bar": "区间K",
}


@dataclass
class AnalysisResultV2(AnalysisResult):
    """AnalysisResult extended with the v2.0 context / scenario payload."""

    context_v2: dict[str, Any] = field(default_factory=dict)


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        return value.item()  # numpy scalar
    except AttributeError:
        return str(value)


def _beijing_date(ts_utc: datetime) -> str:
    return ts_utc.astimezone(SHANGHAI).strftime("%Y-%m-%d %H:%M")


def _build_dataframe(bars: list[Bar]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "date": _beijing_date(b.ts_utc),
                "open": float(b.open),
                "high": float(b.high),
                "low": float(b.low),
                "close": float(b.close),
                "volume": float(b.volume or 0.0),
            }
            for b in bars
        ]
    )


def _make_config(settings: Settings) -> v2.PAConfig:
    return v2.PAConfig(
        tick_size=settings.tick_size,
        target_scalp_r=settings.target_r,
        target_swing_r=settings.target2_r,
        session="RTH",  # only affects cosmetic df["session"] label; no A_SHARE special case
    )


def _per_bar_cycle(always_in_series: list[str]) -> list[str]:
    mapping = {"Long": BULL_CYCLE, "Short": BEAR_CYCLE}
    return [mapping.get(state, RANGE_CYCLE) for state in always_in_series]


def _swing_point(bars: list[Bar], item: dict[str, Any]) -> SwingPoint:
    idx = int(item["index"])
    b = bars[idx]
    return SwingPoint(
        index=idx,
        ts_utc=b.ts_utc,
        session_date=b.session_date,
        price=float(item["price"]),
    )


def analyze_bars_v2(
    bars: list[Bar],
    settings: Settings | None = None,
) -> AnalysisResultV2:
    """Run the v2.0 Al Brooks pipeline on complete, time-sorted workbench bars."""
    if not bars:
        return AnalysisResultV2(bars=[])

    settings = settings or get_settings()
    bars = sorted(bars, key=lambda b: b.ts_utc)
    n = len(bars)
    df = _build_dataframe(bars)
    cfg = _make_config(settings)
    engine = v2.AlBrooksPAAnalyzer(df, config=cfg)
    raw = engine.run_analysis(include_preview=False)

    enriched_df = engine.df
    cycles = _per_bar_cycle(engine.always_in_series or ["Neutral"] * n)
    h_setup = [int(v) for v in enriched_df["h_setup"].values] if "h_setup" in enriched_df else [0] * n
    l_setup = [int(v) for v in enriched_df["l_setup"].values] if "l_setup" in enriched_df else [0] * n
    bar_types = list(enriched_df["bar_type"].values) if "bar_type" in enriched_df else ["Trading Range Bar"] * n
    bar_descs = list(enriched_df["bar_desc"].values) if "bar_desc" in enriched_df else [""] * n
    body_pct = [float(v) for v in enriched_df["body_pct"].values]
    close_pos = [float(v) for v in enriched_df["close_pos"].values]
    ema20 = [float(v) for v in enriched_df["ema20"].values]
    ema50 = [float(v) for v in enriched_df["ema50"].values]
    atr = [float(v) for v in enriched_df["atr"].values]
    always_in_series = list(engine.always_in_series or ["Neutral"] * n)

    enriched: list[dict[str, Any]] = []
    for i, b in enumerate(bars):
        rng = b.high - b.low
        if rng == 0:
            rng = 0.0001
        body = abs(b.close - b.open)
        bt = str(bar_types[i])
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
                "ema20": ema20[i],
                "ema50": ema50[i],
                "atr": atr[i],
                "range": rng,
                "body": body,
                "body_pct": body_pct[i],
                "close_pos": close_pos[i],
                "bar_type": bt,
                "bar_desc": str(bar_descs[i]),
                "bar_type_zh": _BAR_TYPE_ZH.get(bt, "区间K"),
                "h_setup": h_setup[i],
                "l_setup": l_setup[i],
                "always_in": always_in_series[i],
                "market_cycle": cycles[i],
                "is_complete": b.is_complete,
            }
        )

    swing_highs = [_swing_point(bars, p) for p in engine.swing_highs]
    swing_lows = [_swing_point(bars, p) for p in engine.swing_lows]

    wedges: list[WedgePattern] = []
    for w in engine.wedges:
        pts = [_swing_point(bars, p) for p in w["points"]]
        third = pts[-1]
        confirm_idx = int(w["points"][-1]["confirm_index"])
        wedges.append(
            WedgePattern(
                type="WEDGE_BOTTOM" if w["direction"] == "bullish" else "WEDGE_TOP",
                points=pts,
                third_index=third.index,
                confirmed_index=confirm_idx,
                first_index=pts[0].index,
                status=str(w.get("status", "forming")),
                severity=str(w.get("severity", "")),
                trigger_level=w.get("trigger_level"),
                invalidation=w.get("invalidation"),
                type_label=str(w.get("type", "")),
            )
        )

    tick = settings.tick_size
    events: list[SetupEvent] = []
    for s in engine.setups:
        is_long = s["side"] == "long"
        targets = s.get("targets") or []
        t1 = float(targets[0]["price"]) if len(targets) > 0 else None
        t2 = float(targets[1]["price"]) if len(targets) > 1 else None
        events.append(
            SetupEvent(
                kind="legacy",
                setup_code=str(s["name"]),
                direction=s["side"],
                signal_index=int(s["signal_bar"]),
                event_index=int(s["trigger_bar"]),
                confirm_index=int(s["trigger_bar"]),
                entry_trigger=float(s["entry_trigger"]),
                stop_price=float(s["stop"]),
                target_1=t1,
                target_2=t2,
                invalidation=f"结构失效价 {s.get('invalidation')}；触发后跌破止损 {s.get('stop')} 视为结构失败。"
                if is_long
                else f"结构失效价 {s.get('invalidation')}；触发后突破止损 {s.get('stop')} 视为结构失败。",
                rationale=(
                    f"v2.0 H/L 点数入场：{s['name']}（{s['context']}），"
                    f"回调极值 {s.get('pullback_low' if is_long else 'pullback_high')}，"
                    f"信号K线 {s['signal_date']}（北京），触发K线 {s['trigger_date']}（北京）。"
                    f"入场 {s['entry_trigger']}，止损 {s['stop']}，风险 {s['risk']}，目标 1R/2R。"
                ),
            )
        )

    raw_wedges = list(engine.wedges)
    for w_idx, w in enumerate(raw_wedges):
        if w.get("status") != "confirmed":
            continue
        if w_idx >= len(wedges):
            continue
        wp = wedges[w_idx]
        direction = "long" if w["direction"] == "bullish" else "short"
        trigger_level = w.get("trigger_level")
        invalidation = w.get("invalidation")
        if trigger_level is None or invalidation is None:
            continue
        events.append(
            SetupEvent(
                kind="wedge",
                setup_code=wp.type,
                direction=direction,
                signal_index=wp.confirmed_index,
                event_index=wp.third_index,
                confirm_index=wp.confirmed_index,
                wedge_points=wp.points,
                entry_trigger=float(trigger_level),
                stop_price=float(invalidation),
                rationale=(
                    f"v2.0 {w['type']}（{w.get('severity', '')}）：三推动量衰减且收敛，"
                    f"触发位 {trigger_level}，失效位 {invalidation}。"
                ),
                invalidation=f"结构失效价 {invalidation}；触发后跌破/突破止损视为反转失败。",
            )
        )

    events.sort(key=lambda e: (e.signal_index, e.kind, e.setup_code))

    context_v2 = _json_safe(
        {
            "version": raw.get("version"),
            "market_cycle": raw.get("market_cycle"),
            "higher_tf_trend": raw.get("higher_tf_trend"),
            "always_in": raw.get("always_in"),
            "day_type": raw.get("day_type"),
            "trading_range": raw.get("trading_range"),
            "key_levels": raw.get("key_levels"),
            "patterns": raw.get("patterns"),
            "scenarios": raw.get("scenarios"),
            "execution_style": raw.get("execution_style"),
            "breakouts": raw.get("breakouts"),
            "gaps": raw.get("gaps"),
            "measured_moves": raw.get("measured_moves"),
            "wedges": raw.get("wedges"),
            "setups": raw.get("setups"),
            "swing_highs": raw.get("swing_highs"),
            "swing_lows": raw.get("swing_lows"),
            "warnings": raw.get("warnings"),
            "heuristic_note": raw.get("heuristic_note"),
            "report_text": raw.get("report_text"),
            "config": raw.get("config"),
        }
    )

    return AnalysisResultV2(
        bars=enriched,
        swing_highs=swing_highs,
        swing_lows=swing_lows,
        wedges=wedges,
        events=events,
        latest_market_cycle=str(raw.get("market_cycle") or RANGE_CYCLE),
        analyzer_version=ANALYZER_VERSION,
        context_v2=context_v2,
    )
