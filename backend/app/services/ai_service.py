from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import Settings, get_settings
from ..db import get_conn, init_db, utc_now_iso
from .legacy_analyzer import AnalysisResult
from .llm_client import (
    LLMError,
    LLMNotConfiguredError,
    call_llm_json,
    validate_llm_review,
)
from .sessions import SHANGHAI, display_time, parse_iso_utc
from .workbench_service import (
    NotFoundError,
    _find_complete_bars_and_analysis,
    get_annotation,
    list_annotations,
    update_ai_fields,
)

PROMPT_VERSION = "brooks_review_v1"


def _prompt_text() -> str:
    path = Path(__file__).resolve().parents[1] / "prompts" / "brooks_review_v1.md"
    return path.read_text(encoding="utf-8")


def _time_short(ts_iso: str) -> str:
    try:
        return display_time(parse_iso_utc(ts_iso), "Asia/Shanghai")
    except Exception:
        return ts_iso


def build_review_context(annotation: dict[str, Any], settings: Settings) -> tuple[str, dict[str, Any]]:
    """Build a point-in-time prompt. Bars after the signal bar are never included."""
    init_db(settings.db_path)
    conn = get_conn(settings.db_path)
    try:
        _, analysis = _find_complete_bars_and_analysis(conn, settings)
    finally:
        conn.close()

    bars = analysis.bars
    signal_idx = next((i for i, b in enumerate(bars) if b["ts"] == annotation["signal_bar_ts"]), None)
    if signal_idx is None:
        raise LLMError("信号 K 线不在当前完整 K 线数据中，无法生成 AI 点评", "LLM_CONTEXT_MISSING")

    start = max(0, signal_idx - settings.llm_max_bars + 1)
    window = bars[start : signal_idx + 1]
    bars_compact = [
        [
            _time_short(b["ts"]),
            round(b["open"], 2),
            round(b["high"], 2),
            round(b["low"], 2),
            round(b["close"], 2),
            round(b["ema20"], 2),
            b["bar_type_zh"],
        ]
        for b in window
    ]

    # Only swings/wedges already confirmed at or before the signal bar.
    confirmed_highs = [
        {"time": _time_short(p.ts_utc.isoformat().replace("+00:00", "Z")), "price": round(p.price, 2)}
        for p in analysis.swing_highs
        if p.index + 3 <= signal_idx and p.index >= start
    ][-6:]
    confirmed_lows = [
        {"time": _time_short(p.ts_utc.isoformat().replace("+00:00", "Z")), "price": round(p.price, 2)}
        for p in analysis.swing_lows
        if p.index + 3 <= signal_idx and p.index >= start
    ][-6:]
    confirmed_wedges = []
    for w in analysis.wedges:
        if w.confirmed_index >= 0 and w.confirmed_index <= signal_idx and w.first_index >= start:
            confirmed_wedges.append(
                {
                    "label": "楔形底" if w.type == "WEDGE_BOTTOM" else "楔形顶",
                    "points": [{"time": _time_short(p.ts_utc.isoformat().replace("+00:00", "Z")), "price": round(p.price, 2)} for p in w.points],
                }
            )
    confirmed_wedges = confirmed_wedges[-3:]

    signal_bar = bars[signal_idx]
    context = {
        "symbol": settings.symbol,
        "interval": settings.interval,
        "signal_bar_time_beijing": _time_short(annotation["signal_bar_ts"]),
        "session_date": annotation["session_date"],
        "latest_bar_in_window": _time_short(signal_bar["ts"]),
        "bars_after_signal_included": 0,
        "rule_annotation": {
            "origin": annotation["origin"],
            "setup_code": annotation["setup_code"],
            "direction": "做多" if annotation["direction"] == "long" else "做空",
            "entry_trigger": annotation["entry_trigger"],
            "stop_price": annotation["stop_price"],
            "target_1": annotation["target_1"],
            "target_2": annotation["target_2"],
            "market_cycle": annotation.get("market_cycle"),
            "rule_rationale": annotation.get("rationale"),
            "rule_invalidation": annotation.get("invalidation"),
        },
        "market_cycle_at_signal": signal_bar["market_cycle"],
        "ema20_at_signal": round(signal_bar["ema20"], 2),
        "signal_bar": {
            "open": round(signal_bar["open"], 2),
            "high": round(signal_bar["high"], 2),
            "low": round(signal_bar["low"], 2),
            "close": round(signal_bar["close"], 2),
            "bar_type": signal_bar["bar_type_zh"],
        },
        "confirmed_swing_highs_in_window": confirmed_highs,
        "confirmed_swing_lows_in_window": confirmed_lows,
        "confirmed_wedges_in_window": confirmed_wedges,
        "bars_window": {
            "count": len(bars_compact),
            "format": ["北京时间", "open", "high", "low", "close", "ema20", "bar_type"],
            "note": "只包含截至信号K线收盘的数据；信号K线是最后一行。",
            "rows": bars_compact,
        },
    }

    user_prompt = (
        "请复核以下规则标注，严格按系统要求的 JSON 字段输出。"
        "如果规则结构不成立或上下文不足，请输出 reject；不要参考任何未提供的数据。\n\n"
        + json.dumps(context, ensure_ascii=False, separators=(",", ":"))
    )
    return user_prompt, context


def review_annotation_ai(annotation_id: int, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    if not settings.llm_configured:
        raise LLMNotConfiguredError("未配置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL，无法调用 AI 点评")
    annotation = get_annotation(annotation_id, settings)
    now = utc_now_iso()
    try:
        user_prompt, _ = build_review_context(annotation, settings)
        obj, model = call_llm_json(_prompt_text(), user_prompt, settings)
        review = validate_llm_review(obj)
        fields = {
            "ai_decision": review.decision,
            "ai_confidence": review.confidence,
            "ai_rationale": review.rationale,
            "ai_invalidation": review.invalidation,
            "ai_risk_flags_json": json.dumps(review.risk_flags, ensure_ascii=False),
            "ai_model": model,
            "ai_status": "ok",
            "ai_error": None,
            "ai_reviewed_at": now,
        }
        return update_ai_fields(annotation_id, fields, settings)
    except Exception as exc:  # noqa: BLE001
        message = getattr(exc, "message", str(exc))[:300]
        fields = {
            "ai_decision": annotation.get("ai_decision"),
            "ai_confidence": annotation.get("ai_confidence"),
            "ai_rationale": annotation.get("ai_rationale"),
            "ai_invalidation": annotation.get("ai_invalidation"),
            "ai_risk_flags_json": json.dumps(annotation.get("ai_risk_flags") or [], ensure_ascii=False),
            "ai_model": annotation.get("ai_model"),
            "ai_status": "error",
            "ai_error": message,
            "ai_reviewed_at": now,
        }
        try:
            update_ai_fields(annotation_id, fields, settings)
        except Exception:
            pass
        if isinstance(exc, (LLMError, LLMNotConfiguredError, NotFoundError)):
            raise
        raise LLMError(f"AI 点评失败：{message}", "AI_REVIEW_FAILED") from exc


# ---------------------------------------------------------------------------
# Batch jobs (in-process thread + SQLite job row; single-user local app)
# ---------------------------------------------------------------------------
def _set_job(job_id: int, settings: Settings, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    conn = get_conn(settings.db_path)
    try:
        with conn:
            conn.execute(f"UPDATE ai_jobs SET {cols} WHERE id=?", [*fields.values(), job_id])
    finally:
        conn.close()


def _run_ai_job(job_id: int, ids: list[int], settings: Settings) -> None:
    completed = 0
    failed = 0
    try:
        _set_job(job_id, settings, status="running")
        for ann_id in ids:
            _set_job(job_id, settings, current_annotation_id=ann_id)
            try:
                review_annotation_ai(ann_id, settings)
                completed += 1
            except Exception:  # noqa: BLE001
                failed += 1
            _set_job(job_id, settings, completed=completed, failed=failed)
        status = "completed" if failed == 0 else "partial_failed"
        _set_job(
            job_id,
            settings,
            status=status,
            current_annotation_id=None,
            finished_at=utc_now_iso(),
            error_message=(f"{failed} 条 AI 点评失败" if failed else None),
        )
    except Exception as exc:  # noqa: BLE001
        _set_job(
            job_id,
            settings,
            status="failed",
            current_annotation_id=None,
            finished_at=utc_now_iso(),
            error_message=str(exc)[:300],
        )


def create_ai_job(
    annotation_ids: list[int] | None = None,
    only_pending: bool = True,
    limit: int = 20,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    if not settings.llm_configured:
        raise LLMNotConfiguredError("未配置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL，无法创建 AI 点评任务")
    init_db(settings.db_path)
    limit = max(1, min(int(limit or 20), 100))
    if annotation_ids:
        ids = [int(x) for x in annotation_ids][:limit]
    else:
        anns = list_annotations(settings, status="pending" if only_pending else None)
        ids = [int(a["id"]) for a in anns[:limit]]
    if not ids:
        raise LLMError("没有可点评的标注", "NO_ANNOTATIONS")

    conn = get_conn(settings.db_path)
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO ai_jobs (status, total, completed, failed, started_at) VALUES ('queued', ?, 0, 0, ?)",
                (len(ids), utc_now_iso()),
            )
            job_id = int(cur.lastrowid)
    finally:
        conn.close()

    thread = threading.Thread(target=_run_ai_job, args=(job_id, ids, settings), daemon=True)
    thread.start()
    return get_ai_job(job_id, settings)


def get_ai_job(job_id: int, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    conn = get_conn(settings.db_path)
    try:
        row = conn.execute("SELECT * FROM ai_jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise NotFoundError(f"AI 任务 #{job_id} 不存在")
        return dict(row)
    finally:
        conn.close()
