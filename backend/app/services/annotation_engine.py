from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any

from ..config import Settings
from .legacy_analyzer import AnalysisResult, SetupEvent
from .pa_v2_adapter import ANALYZER_VERSION
from .sessions import display_time, parse_iso_utc
ALLOWED_DIRECTIONS = {"long", "short"}
MANUAL_SETUP_CODES = {
    "H1", "H2", "H3", "H4",
    "L1", "L2", "L3", "L4",
    "WEDGE_BOTTOM", "WEDGE_TOP", "DB", "DT", "OTHER",
}
SETUP_CODE_RE = re.compile(r"^[HL]\d{1,2}$")


def is_valid_setup_code(code: str) -> bool:
    return code in MANUAL_SETUP_CODES or bool(SETUP_CODE_RE.match(code))


class AnnotationValidationError(ValueError):
    def __init__(self, message: str, field: str = "annotation"):
        super().__init__(message)
        self.message = message
        self.field = field


def round_price(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def _sign(direction: str) -> int:
    return 1 if direction == "long" else -1


def validate_price_logic(
    direction: str,
    entry_trigger: float,
    stop_price: float,
    target_1: float,
    target_2: float,
) -> dict[str, float]:
    if direction not in ALLOWED_DIRECTIONS:
        raise AnnotationValidationError("方向必须是 long 或 short", "direction")
    try:
        trigger = float(entry_trigger)
        stop = float(stop_price)
        t1 = float(target_1)
        t2 = float(target_2)
    except (TypeError, ValueError) as exc:
        raise AnnotationValidationError("价格必须是数字", "price") from exc

    for name, val in (
        ("entry_trigger", trigger),
        ("stop_price", stop),
        ("target_1", t1),
        ("target_2", t2),
    ):
        if val <= 0:
            raise AnnotationValidationError(f"{name} 必须大于 0", name)
        if abs(val - round(val, 2)) > 1e-6:
            raise AnnotationValidationError(f"{name} 最多保留 2 位小数（0.01 报价精度）", name)

    if direction == "long":
        if not (stop < trigger < t1 < t2):
            raise AnnotationValidationError(
                "做多价格需满足：止损 < 触发 < 目标1 < 目标2", "price_logic"
            )
    else:
        if not (stop > trigger > t1 > t2):
            raise AnnotationValidationError(
                "做空价格需满足：止损 > 触发 > 目标1 > 目标2", "price_logic"
            )

    if abs(trigger - stop) < 0.01 - 1e-9:
        raise AnnotationValidationError("触发价与止损价距离必须至少 0.01", "stop_price")

    return {
        "entry_trigger": round_price(trigger),
        "stop_price": round_price(stop),
        "target_1": round_price(t1),
        "target_2": round_price(t2),
    }


def simulate_trigger(
    bars: list[dict[str, Any]],
    signal_idx: int,
    direction: str,
    entry_trigger: float,
    stop_price: float,
    target_1: float,
    entry_valid_bars: int = 3,
    horizon_bars: int = 24,
) -> dict[str, Any]:
    """Evaluate a planned stop-entry on subsequent completed bars.

    Conservative intrabar rule: if a bar touches both stop and target, stop is
    assumed first. This block never feeds back into rule signal generation.
    """
    n = len(bars)
    eps = 1e-9
    if signal_idx < 0 or signal_idx >= n:
        return {
            "entry_index": None,
            "entry_bar_ts": None,
            "entry_price": None,
            "outcome": "pending_trigger",
            "status": "pending",
            "r_multiple": None,
        }

    sign = _sign(direction)
    entry_idx: int | None = None
    entry_price: float | None = None
    last_check = min(n - 1, signal_idx + entry_valid_bars)

    for j in range(signal_idx + 1, last_check + 1):
        b = bars[j]
        if direction == "long":
            triggered = b["high"] >= entry_trigger - eps
            price = max(entry_trigger, b["open"]) if triggered else None
        else:
            triggered = b["low"] <= entry_trigger + eps
            price = min(entry_trigger, b["open"]) if triggered else None
        if triggered:
            entry_idx = j
            entry_price = float(price)
            break

    if entry_idx is None or entry_price is None:
        enough_bars = signal_idx + entry_valid_bars <= n - 1
        if enough_bars:
            return {
                "entry_index": None,
                "entry_bar_ts": None,
                "entry_price": None,
                "outcome": "expired",
                "status": "expired",
                "r_multiple": None,
            }
        return {
            "entry_index": None,
            "entry_bar_ts": None,
            "entry_price": None,
            "outcome": "pending_trigger",
            "status": "pending",
            "r_multiple": None,
        }

    risk = abs(entry_price - stop_price)
    if risk <= eps:
        return {
            "entry_index": entry_idx,
            "entry_bar_ts": bars[entry_idx]["ts"],
            "entry_price": round_price(entry_price),
            "outcome": "open",
            "status": "pending",
            "r_multiple": None,
        }

    def win_r() -> float:
        if direction == "long":
            return round((target_1 - entry_price) / risk, 3)  # type: ignore[operator]
        return round((entry_price - target_1) / risk, 3)  # type: ignore[operator]

    # Entry bar (after the stop order fills). If price gapped through target,
    # treat it as a win at the planned target; otherwise evaluate stop/target.
    eb = bars[entry_idx]
    if direction == "long":
        if entry_price >= target_1 - eps:
            outcome, r_mult = "win", 1.0
        else:
            hit_stop = eb["low"] <= stop_price + eps
            hit_target = eb["high"] >= target_1 - eps
            if hit_stop:
                outcome, r_mult = "loss", -1.0
            elif hit_target:
                outcome, r_mult = "win", win_r()
            else:
                outcome, r_mult = "open", None
    else:
        if entry_price <= target_1 + eps:
            outcome, r_mult = "win", 1.0
        else:
            hit_stop = eb["high"] >= stop_price - eps
            hit_target = eb["low"] <= target_1 + eps
            if hit_stop:
                outcome, r_mult = "loss", -1.0
            elif hit_target:
                outcome, r_mult = "win", win_r()
            else:
                outcome, r_mult = "open", None

    if outcome == "open":
        entry_session = eb["session_date"]
        last_idx = min(n - 1, entry_idx + horizon_bars)
        for j in range(entry_idx + 1, last_idx + 1):
            b = bars[j]
            if b["session_date"] != entry_session:
                break
            if direction == "long":
                hit_stop = b["low"] <= stop_price + eps
                hit_target = b["high"] >= target_1 - eps
            else:
                hit_stop = b["high"] >= stop_price - eps
                hit_target = b["low"] <= target_1 + eps
            if hit_stop:
                outcome, r_mult = "loss", -1.0
                break
            if hit_target:
                outcome, r_mult = "win", win_r()
                break

    return {
        "entry_index": entry_idx,
        "entry_bar_ts": bars[entry_idx]["ts"],
        "entry_price": round_price(entry_price),
        "outcome": outcome,
        "status": "pending",
        "r_multiple": r_mult,
    }


def _make_key(
    symbol: str, origin: str, signal_ts: str, setup_code: str, direction: str, salt: str = ""
) -> str:
    """Stable per-instrument annotation key (identical signals on different symbols must not collide)."""
    raw = f"{symbol}|{origin}|{signal_ts}|{setup_code}|{direction}|{salt}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:32]


def _fmt_dt(ts_iso: str) -> str:
    try:
        return display_time(parse_iso_utc(ts_iso), "Asia/Shanghai")
    except Exception:
        return ts_iso


def _build_rationale(
    event: SetupEvent,
    bars: list[dict[str, Any]],
    direction: str,
    trigger: float,
    stop: float,
    tick: float,
) -> tuple[str, str]:
    sig = bars[event.signal_index]
    side = "多头" if direction == "long" else "空头"
    context = sig["market_cycle"]
    cycle_zh = {
        "Bull Channel / Bull Trend": "多头趋势/通道",
        "Bear Channel / Bear Trend": "空头趋势/通道",
        "Trading Range": "震荡区间",
    }.get(context, context)

    if event.kind == "wedge":
        pts = event.wedge_points or []
        pstr = " → ".join(f"{p.price:.2f}" for p in pts)
        kind = "楔形底" if direction == "long" else "楔形顶"
        move = "依次降低" if direction == "long" else "依次升高"
        first_ts = event.wedge_points[0].ts_utc if event.wedge_points else sig["ts"]
        span = f"{event.event_index - event.wedge_points[0].index} 根" if event.wedge_points else "—"
        _ = first_ts
        rationale = (
            f"{kind}：三个摆动{'低点' if direction == 'long' else '高点'}{move}（{pstr}），"
            f"跨度 {span}；第三推后第 3 根 K 线确认（{_fmt_dt(sig['ts'])}，当时市场周期：{cycle_zh}）。"
            f"触发={trigger:.2f}，止损={stop:.2f}。"
        )
        invalidation = (
            f"触发后跌破止损 {stop:.2f}（多头结构失败）或信号后 3 根内未触发；"
            if direction == "long"
            else f"触发后突破止损 {stop:.2f}（空头结构失败）或信号后 3 根内未触发；"
        )
        return rationale, invalidation

    prev = bars[event.signal_index - 1] if event.signal_index - 1 >= 0 else None
    if direction == "long":
        rationale = (
            f"EMA20 上方多头背景，回调后当根高点突破前一根高点，{event.setup_code} 计数成立"
            f"（信号K线 {_fmt_dt(sig['ts'])}，当时市场周期：{cycle_zh}）。"
            f"触发=前高 {sig['high']:.2f}+{tick:.2f}，止损=信号低点 {sig['low']:.2f}-{tick:.2f}。"
        )
        invalidation = f"触发后跌破止损 {stop:.2f} 视为多头结构失败；信号后 3 根 K 线内未触发则过期。"
    else:
        rationale = (
            f"EMA20 下方空头背景，反弹后当根低点跌破前一根低点，{event.setup_code} 计数成立"
            f"（信号K线 {_fmt_dt(sig['ts'])}，当时市场周期：{cycle_zh}）。"
            f"触发=前低 {sig['low']:.2f}-{tick:.2f}，止损=信号高点 {sig['high']:.2f}+{tick:.2f}。"
        )
        invalidation = f"触发后突破止损 {stop:.2f} 视为空头结构失败；信号后 3 根 K 线内未触发则过期。"
    _ = prev, side
    return rationale, invalidation


def generate_rule_annotations(
    analysis: AnalysisResult,
    display_sessions: set[str],
    settings: Settings,
    data_hash: str,
) -> list[dict[str, Any]]:
    """Convert legacy analyzer events into reviewable workbench annotations."""
    bars = analysis.bars
    tick = settings.tick_size
    out: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for event in analysis.events:
        if event.signal_index < 0 or event.signal_index >= len(bars):
            continue
        sig = bars[event.signal_index]
        if sig["session_date"] not in display_sessions:
            continue

        direction = event.direction
        has_v2_prices = (
            event.entry_trigger is not None
            and event.stop_price is not None
            and event.target_1 is not None
            and event.target_2 is not None
        )
        if has_v2_prices:
            # v2.0 framework already resolved the entry/stop/targets from its
            # causal pullback state machine / wedge trigger levels.
            trigger = round_price(event.entry_trigger)
            stop = round_price(event.stop_price)
            target_1 = round_price(event.target_1)
            target_2 = round_price(event.target_2)
        elif event.kind == "wedge":
            if not event.wedge_points:
                continue
            third_price = event.wedge_points[-1].price
            if direction == "long":
                trigger = round_price(sig["high"] + tick)
                stop = round_price(min(third_price, sig["low"]) - tick)
            else:
                trigger = round_price(sig["low"] - tick)
                stop = round_price(max(third_price, sig["high"]) + tick)
            risk = abs(trigger - stop)
            if risk < tick - 1e-9:
                continue
            sign = _sign(direction)
            target_1 = round_price(trigger + sign * risk * settings.target_r)
            target_2 = round_price(trigger + sign * risk * settings.target2_r)
        else:
            if direction == "long":
                trigger = round_price(sig["high"] + tick)
                stop = round_price(sig["low"] - tick)
            else:
                trigger = round_price(sig["low"] - tick)
                stop = round_price(sig["high"] + tick)
            risk = abs(trigger - stop)
            if risk < tick - 1e-9:
                continue
            sign = _sign(direction)
            target_1 = round_price(trigger + sign * risk * settings.target_r)
            target_2 = round_price(trigger + sign * risk * settings.target2_r)
        try:
            validate_price_logic(direction, trigger, stop, target_1, target_2)
        except AnnotationValidationError:
            continue

        sim = simulate_trigger(
            bars,
            event.signal_index,
            direction,
            trigger,
            stop,
            target_1,
            entry_valid_bars=settings.entry_valid_bars,
            horizon_bars=settings.horizon_bars,
        )
        if event.rationale and event.invalidation:
            rationale, invalidation = event.rationale, event.invalidation
        else:
            rationale, invalidation = _build_rationale(event, bars, direction, trigger, stop, tick)
        key = _make_key(settings.symbol, event.kind, sig["ts"], event.setup_code, direction)
        if key in seen_keys:
            continue
        seen_keys.add(key)

        out.append(
            {
                "key": key,
                "symbol": settings.symbol,
                "interval": settings.interval,
                "origin": event.kind,
                "setup_code": event.setup_code,
                "direction": direction,
                "session_date": sig["session_date"],
                "signal_bar_ts": sig["ts"],
                "entry_bar_ts": sim["entry_bar_ts"],
                "entry_trigger": trigger,
                "entry_price": sim["entry_price"],
                "stop_price": stop,
                "target_1": target_1,
                "target_2": target_2,
                "market_cycle": sig["market_cycle"],
                "rationale": rationale,
                "invalidation": invalidation,
                "rule_strength": None,
                "status": sim["status"],
                "outcome": sim["outcome"],
                "r_multiple": sim["r_multiple"],
                "review_note": "",
                "human_touched": 0,
                "data_hash": data_hash,
                "analyzer_version": ANALYZER_VERSION,
            }
        )
    return out


def build_manual_annotation(
    analysis_bars: list[dict[str, Any]],
    signal_bar_ts: str,
    direction: str,
    setup_code: str,
    entry_trigger: float,
    stop_price: float,
    target_1: float,
    target_2: float,
    review_note: str,
    settings: Settings,
    data_hash: str,
) -> dict[str, Any]:
    direction = (direction or "").strip().lower()
    setup_code = (setup_code or "").strip().upper()
    if not is_valid_setup_code(setup_code):
        raise AnnotationValidationError("结构代码不在允许列表中", "setup_code")
    prices = validate_price_logic(direction, entry_trigger, stop_price, target_1, target_2)
    idx = next((b["index"] for b in analysis_bars if b["ts"] == signal_bar_ts), None)
    if idx is None:
        raise AnnotationValidationError("信号 K 线不在当前完整 K 线数据中", "signal_bar_ts")
    sig = analysis_bars[idx]
    sim = simulate_trigger(
        analysis_bars,
        idx,
        direction,
        prices["entry_trigger"],
        prices["stop_price"],
        prices["target_1"],
        entry_valid_bars=settings.entry_valid_bars,
        horizon_bars=settings.horizon_bars,
    )
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    key = _make_key(settings.symbol, "manual", sig["ts"], setup_code, direction, salt=now)
    side = "做多" if direction == "long" else "做空"
    rationale = f"手动新增：{setup_code} {side}，信号K线 {_fmt_dt(sig['ts'])}（市场周期：{sig['market_cycle']}）。"
    invalidation = (
        f"跌破止损 {prices['stop_price']:.2f} 失效；信号后 {settings.entry_valid_bars} 根内未触发则过期。"
        if direction == "long"
        else f"突破止损 {prices['stop_price']:.2f} 失效；信号后 {settings.entry_valid_bars} 根内未触发则过期。"
    )
    return {
        "key": key,
        "symbol": settings.symbol,
        "interval": settings.interval,
        "origin": "manual",
        "setup_code": setup_code,
        "direction": direction,
        "session_date": sig["session_date"],
        "signal_bar_ts": sig["ts"],
        "entry_bar_ts": sim["entry_bar_ts"],
        "entry_trigger": prices["entry_trigger"],
        "entry_price": sim["entry_price"],
        "stop_price": prices["stop_price"],
        "target_1": prices["target_1"],
        "target_2": prices["target_2"],
        "market_cycle": sig["market_cycle"],
        "rationale": rationale,
        "invalidation": invalidation,
        "rule_strength": None,
        "status": sim["status"],
        "outcome": sim["outcome"],
        "r_multiple": sim["r_multiple"],
        "review_note": (review_note or "").strip()[:500],
        "human_touched": 1,
        "data_hash": data_hash,
        "analyzer_version": ANALYZER_VERSION,
    }
