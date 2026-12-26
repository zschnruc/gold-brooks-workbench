from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from ..config import Settings, get_settings
from ..db import get_conn, init_db, row_to_dict, utc_now_iso
from .annotation_engine import (
    ALLOWED_DIRECTIONS,
    AnnotationValidationError,
    build_manual_annotation,
    generate_rule_annotations,
    is_valid_setup_code,
    simulate_trigger,
    validate_price_logic,
)
from .data_service import NormalizedData, bar_to_db_row, hash_bars, normalize_raw_rows
from .demo_data import generate_demo_raw_rows
from .legacy_analyzer import AnalysisResult, Bar
from .pa_v2_adapter import ANALYZER_VERSION, analyze_bars_v2
from .sessions import (
    compute_gaps,
    futures_session_for,
    futures_session_meta,
    gold_session_for,
    gold_session_meta,
    iso_utc,
    parse_iso_utc,
    session_date_for,
)
from .stats import compute_stats


class NotFoundError(LookupError):
    pass


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------
ANNOTATION_COLUMNS = [
    "key", "symbol", "interval", "origin", "setup_code", "direction", "session_date",
    "signal_bar_ts", "entry_bar_ts", "entry_trigger", "entry_price", "stop_price",
    "target_1", "target_2", "market_cycle", "rationale", "invalidation", "rule_strength",
    "status", "outcome", "r_multiple", "review_note", "human_touched", "data_hash",
    "analyzer_version", "created_at", "updated_at",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _bar_from_row(row: sqlite3.Row) -> Bar:
    return Bar(
        index=0,
        ts_utc=parse_iso_utc(row["ts_utc"]),
        session_date=row["session_date"],
        open=float(row["open"]),
        high=float(row["high"]),
        low=float(row["low"]),
        close=float(row["close"]),
        volume=float(row["volume"]) if row["volume"] is not None else None,
        is_complete=bool(row["is_complete"]),
    )


def _load_all_bars(conn: sqlite3.Connection, settings: Settings) -> list[Bar]:
    rows = conn.execute(
        "SELECT * FROM bars WHERE symbol=? AND interval=? ORDER BY ts_utc ASC",
        (settings.symbol, settings.interval),
    ).fetchall()
    bars = [_bar_from_row(r) for r in rows]
    for i, b in enumerate(bars):
        b.index = i
    return bars


def _complete_bars(all_bars: list[Bar]) -> list[Bar]:
    complete = [b for b in all_bars if b.is_complete]
    for i, b in enumerate(complete):
        b.index = i
    return complete


def session_for_bar(settings: Settings, ts_utc: datetime) -> str | None:
    """Session tag for a bar: gold Asia/Europe/US, or Chinese futures day/night."""
    if settings.session_mode == "cn_futures":
        return futures_session_for(ts_utc)
    return gold_session_for(ts_utc)


def session_meta_for(settings: Settings) -> dict[str, Any]:
    if settings.session_mode == "cn_futures":
        return futures_session_meta()
    return gold_session_meta()


def _analysis_from_db(conn: sqlite3.Connection, settings: Settings) -> tuple[list[Bar], AnalysisResult]:
    all_bars = _load_all_bars(conn, settings)
    complete = _complete_bars(all_bars)
    return all_bars, analyze_bars_v2(complete, settings)


# ---------------------------------------------------------------------------
# Ingest & auto analysis
# ---------------------------------------------------------------------------
def _auto_annotation_row(ann: dict[str, Any], now: str) -> dict[str, Any]:
    row = {k: ann.get(k) for k in ANNOTATION_COLUMNS}
    row["created_at"] = now
    row["updated_at"] = now
    return row


def _upsert_auto_annotations(conn: sqlite3.Connection, generated: list[dict[str, Any]], settings: Settings) -> None:
    now = _now_iso()
    existing_rows = conn.execute(
        "SELECT * FROM annotations WHERE symbol=? AND interval=?",
        (settings.symbol, settings.interval),
    ).fetchall()
    existing = {r["key"]: dict(r) for r in existing_rows}
    new_keys = {a["key"] for a in generated}

    for ann in generated:
        old = existing.get(ann["key"])
        if old is None:
            row = _auto_annotation_row(ann, now)
            cols = list(row.keys())
            placeholders = ",".join("?" for _ in cols)
            conn.execute(
                f"INSERT INTO annotations ({','.join(cols)}) VALUES ({placeholders})",
                [row[c] for c in cols],
            )
            continue
        if old.get("human_touched"):
            # Never overwrite human decisions or edits on re-analysis.
            continue
        conn.execute(
            """
            UPDATE annotations SET
                origin=?, setup_code=?, direction=?, session_date=?,
                signal_bar_ts=?, entry_bar_ts=?, entry_trigger=?, entry_price=?,
                stop_price=?, target_1=?, target_2=?, market_cycle=?,
                rationale=?, invalidation=?, rule_strength=?, status=?, outcome=?,
                r_multiple=?, data_hash=?, analyzer_version=?, updated_at=?
            WHERE id=?
            """,
            (
                ann["origin"], ann["setup_code"], ann["direction"], ann["session_date"],
                ann["signal_bar_ts"], ann["entry_bar_ts"], ann["entry_trigger"], ann["entry_price"],
                ann["stop_price"], ann["target_1"], ann["target_2"], ann["market_cycle"],
                ann["rationale"], ann["invalidation"], ann["rule_strength"], ann["status"], ann["outcome"],
                ann["r_multiple"], ann["data_hash"], ann["analyzer_version"], now, old["id"],
            ),
        )

    # Remove stale untouched auto annotations (e.g. after the 3-day window slides).
    for key, old in existing.items():
        if key in new_keys:
            continue
        if old.get("human_touched"):
            continue
        if old.get("origin") in {"legacy", "wedge"}:
            conn.execute("DELETE FROM annotations WHERE id=?", (old["id"],))


def ingest_raw_rows(
    raw_rows: list[dict[str, Any]],
    source: str,
    settings: Settings | None = None,
    from_cache: bool = False,
    fetched_at: str | None = None,
    meta: dict[str, Any] | None = None,
    fetch_errors: list[str] | None = None,
    days: int | None = None,
    cache_reason: str | None = None,
    start_utc: datetime | None = None,
    end_utc: datetime | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    init_db(settings.db_path)
    normalized: NormalizedData = normalize_raw_rows(
        raw_rows,
        settings,
        source=source,
        days=days,
        start_utc=start_utc,
        end_utc=end_utc,
    )
    fetched_at = fetched_at or _now_iso()
    now = _now_iso()

    conn = get_conn(settings.db_path)
    try:
        with conn:
            conn.execute(
                "DELETE FROM bars WHERE symbol=? AND interval=?",
                (settings.symbol, settings.interval),
            )
            conn.executemany(
                """
                INSERT INTO bars (symbol, interval, ts_utc, session_date, open, high, low, close,
                                  volume, source, fetched_at, is_complete)
                VALUES (:symbol, :interval, :ts_utc, :session_date, :open, :high, :low, :close,
                        :volume, :source, :fetched_at, :is_complete)
                """,
                [bar_to_db_row(b, settings, source, fetched_at) for b in normalized.bars],
            )
            conn.execute(
                """
                INSERT INTO fetch_runs (started_at, finished_at, status, source, symbol, interval,
                    sessions_json, bar_count, gap_count, intraday_gap_count, incomplete_count,
                    data_hash, error_message, from_cache, range_start_utc, range_end_utc, range_days)
                VALUES (?, ?, 'success', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fetched_at, now, source, settings.symbol, settings.interval,
                    json.dumps(normalized.sessions, ensure_ascii=False),
                    len(normalized.display_bars), len(normalized.gaps), len(normalized.intraday_gaps),
                    normalized.incomplete_count, normalized.data_hash, None, 1 if from_cache else 0,
                    iso_utc(start_utc) if start_utc is not None else None,
                    iso_utc(end_utc) if end_utc is not None else None,
                    days if days is not None else (None if start_utc is not None else settings.default_days),
                ),
            )

            complete = _complete_bars(normalized.bars)
            analysis = analyze_bars_v2(complete, settings)
            generated = generate_rule_annotations(analysis, normalized.display_sessions, settings, normalized.data_hash)
            if start_utc is not None and end_utc is not None:
                generated = [
                    a for a in generated
                    if start_utc <= parse_iso_utc(a["signal_bar_ts"]) <= end_utc
                ]
            _upsert_auto_annotations(conn, generated, settings)
    finally:
        conn.close()

    result = load_workbench(settings)
    result["ingest"] = {
        "source": source,
        "from_cache": from_cache,
        "cache_reason": cache_reason,
        "sessions": normalized.sessions,
        "bar_count": len(normalized.display_bars),
        "rejected_count": normalized.rejected_count,
        "duplicate_count": normalized.duplicate_count,
        "warnings": normalized.warnings,
        "fetch_errors": fetch_errors or [],
        "meta": meta or {},
        "generated_annotations": len(generated),
        "range_start_utc": iso_utc(start_utc) if start_utc is not None else None,
        "range_end_utc": iso_utc(end_utc) if end_utc is not None else None,
    }
    _ = now
    return result


def ingest_demo(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    rows = generate_demo_raw_rows()
    return ingest_raw_rows(rows, "demo", settings=settings, fetched_at=_now_iso())


# ---------------------------------------------------------------------------
# Workbench view
# ---------------------------------------------------------------------------
def load_workbench(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    init_db(settings.db_path)
    conn = get_conn(settings.db_path)
    try:
        all_bars = _load_all_bars(conn, settings)
        latest_run_row = conn.execute(
            "SELECT * FROM fetch_runs WHERE status='success' AND symbol=? AND interval=? ORDER BY id DESC LIMIT 1",
            (settings.symbol, settings.interval),
        ).fetchone()
        latest_run = dict(latest_run_row) if latest_run_row else None

        if not all_bars:
            return {
                "has_data": False,
                "summary": {
                    "symbol": settings.symbol,
                    "symbol_name": settings.symbol_name,
                    "market": settings.market,
                    "market_label": settings.market_label,
                    "exchange": settings.exchange,
                    "provider_label": settings.provider_label,
                    "price_decimals": settings.price_decimals,
                    "interval": settings.interval,
                    "source": None,
                    "is_demo": False,
                    "sessions": [],
                    "bar_count": 0,
                    "fetched_at": None,
                    "from_cache": False,
                    "data_hash": None,
                    "data_hash_short": None,
                    "intraday_gap_count": 0,
                    "gap_count": 0,
                    "incomplete_count": 0,
                    "range_mode": "days",
                    "range_start_utc": None,
                    "range_end_utc": None,
                    "requested_days": None,
                },
                "bars": [],
                "swing_highs": [],
                "swing_lows": [],
                "wedges": [],
                "annotations": [],
                "stats": compute_stats([]),
                "config": _public_config(settings),
                "context_v2": {},
                "sessions": [],
            }

        all_sessions = sorted({b.session_date for b in all_bars})
        range_start: datetime | None = None
        range_end: datetime | None = None
        if latest_run:
            try:
                if latest_run.get("range_start_utc") and latest_run.get("range_end_utc"):
                    range_start = parse_iso_utc(latest_run["range_start_utc"])
                    range_end = parse_iso_utc(latest_run["range_end_utc"])
            except (TypeError, ValueError):
                range_start = range_end = None
        display_sessions = None
        if range_start is not None and range_end is not None:
            display_bars = [b for b in all_bars if range_start <= b.ts_utc <= range_end]
            if display_bars:
                display_sessions = sorted({b.session_date for b in display_bars})
            else:
                range_start = range_end = None
        if range_start is None or range_end is None:
            if latest_run and latest_run.get("sessions_json"):
                try:
                    run_sessions = [s for s in json.loads(latest_run["sessions_json"]) if s in all_sessions]
                    if run_sessions:
                        display_sessions = run_sessions
                except (TypeError, json.JSONDecodeError):
                    display_sessions = None
            if not display_sessions:
                display_sessions = all_sessions[-settings.default_days:]
            display_set = set(display_sessions)
            display_bars = [b for b in all_bars if b.session_date in display_set]
        else:
            display_set = set(display_sessions or [])

        complete = _complete_bars(all_bars)
        analysis = analyze_bars_v2(complete, settings)
        enriched_by_ts = {b["ts"]: b for b in analysis.bars}

        bars_out: list[dict[str, Any]] = []
        for b in display_bars:
            ts = iso_utc(b.ts_utc)
            enr = enriched_by_ts.get(ts) if b.is_complete else None
            bars_out.append(
                {
                    "ts": ts,
                    "session_date": b.session_date,
                    "open": round(b.open, 2),
                    "high": round(b.high, 2),
                    "low": round(b.low, 2),
                    "close": round(b.close, 2),
                    "is_complete": b.is_complete,
                    "ema20": round(enr["ema20"], 4) if enr else None,
                    "ema50": round(enr["ema50"], 4) if enr else None,
                    "atr": round(enr["atr"], 4) if enr else None,
                    "body_pct": round(enr["body_pct"], 4) if enr else None,
                    "close_pos": round(enr["close_pos"], 4) if enr else None,
                    "bar_type": enr["bar_type"] if enr else None,
                    "bar_type_zh": enr["bar_type_zh"] if enr else None,
                    "market_cycle": enr["market_cycle"] if enr else None,
                    "always_in": enr.get("always_in") if enr else None,
                    "gold_session": session_for_bar(settings, b.ts_utc),
                }
            )

        swing_highs = [p.to_dict() for p in analysis.swing_highs if p.session_date in display_set]
        swing_lows = [p.to_dict() for p in analysis.swing_lows if p.session_date in display_set]

        wedges_out = []
        for w in analysis.wedges:
            if w.confirmed_index < 0 or w.confirmed_index >= len(analysis.bars):
                continue
            if not all(p.session_date in display_set for p in w.points):
                continue
            d = w.to_dict()
            d["confirmed_ts"] = analysis.bars[w.confirmed_index]["ts"]
            wedges_out.append(d)

        ann_rows = conn.execute(
            "SELECT * FROM annotations WHERE symbol=? AND interval=? ORDER BY signal_bar_ts DESC, id DESC",
            (settings.symbol, settings.interval),
        ).fetchall()
        annotations: list[dict[str, Any]] = []
        for r in ann_rows:
            d = row_to_dict(r)
            if d is None:
                continue
            if d.get("session_date") not in display_set:
                continue
            if range_start is not None and range_end is not None:
                try:
                    sig_ts = parse_iso_utc(d.get("signal_bar_ts") or "")
                except (TypeError, ValueError):
                    continue
                if not (range_start <= sig_ts <= range_end):
                    continue
            pub = _public_annotation(d)
            try:
                pub["gold_session"] = session_for_bar(settings, parse_iso_utc(pub["signal_bar_ts"]))
            except (KeyError, TypeError, ValueError):
                pub["gold_session"] = None
            annotations.append(pub)
        annotations.sort(key=lambda a: (a["status"] != "pending", a["signal_bar_ts"]), reverse=False)
        # Pending first, then signal time descending within each status.
        annotations.sort(key=lambda a: a["signal_bar_ts"], reverse=True)
        annotations.sort(key=lambda a: {"pending": 0, "confirmed": 1, "rejected": 2, "expired": 3}.get(a["status"], 9))

        gaps = compute_gaps(
            [{"ts_utc": b.ts_utc, "session_date": b.session_date} for b in display_bars],
            interval_minutes=settings.interval_minutes,
        )
        intraday_gaps = [g for g in gaps if g["kind"] == "intraday_gap"]
        incomplete_count = sum(1 for b in display_bars if not b.is_complete)
        data_hash = hash_bars(display_bars)

        source = latest_run.get("source") if latest_run else None
        if source is None:
            row = conn.execute(
                "SELECT source FROM bars WHERE symbol=? AND interval=? LIMIT 1",
                (settings.symbol, settings.interval),
            ).fetchone()
            source = row["source"] if row else "unknown"

        fetched_at = latest_run.get("finished_at") if latest_run else None
        if not fetched_at:
            row = conn.execute(
                "SELECT MAX(fetched_at) AS f FROM bars WHERE symbol=? AND interval=?",
                (settings.symbol, settings.interval),
            ).fetchone()
            fetched_at = row["f"] if row and row["f"] else None

        session_meta = []
        for s in display_sessions:
            sb = [b for b in display_bars if b.session_date == s]
            session_meta.append(
                {
                    "session_date": s,
                    "bar_count": len(sb),
                    "first_ts": iso_utc(sb[0].ts_utc) if sb else None,
                    "last_ts": iso_utc(sb[-1].ts_utc) if sb else None,
                }
            )

        summary = {
            "symbol": settings.symbol,
            "symbol_name": settings.symbol_name,
            "market": settings.market,
            "market_label": settings.market_label,
            "exchange": settings.exchange,
            "provider_label": _provider_label_for(settings, source),
            "price_decimals": settings.price_decimals,
            "interval": settings.interval,
            "source": source,
            "is_demo": source == "demo",
            "sessions": display_sessions,
            "session_meta": session_meta,
            "bar_count": len(display_bars),
            "complete_bar_count": sum(1 for b in display_bars if b.is_complete),
            "first_ts": iso_utc(display_bars[0].ts_utc),
            "last_ts": iso_utc(display_bars[-1].ts_utc),
            "last_price": round(display_bars[-1].close, 2),
            "fetched_at": fetched_at,
            "from_cache": bool(latest_run.get("from_cache")) if latest_run else False,
            "data_hash": data_hash,
            "data_hash_short": data_hash[:12],
            "gap_count": len(gaps),
            "intraday_gap_count": len(intraday_gaps),
            "incomplete_count": incomplete_count,
            "latest_market_cycle": analysis.latest_market_cycle,
            "analyzer_version": ANALYZER_VERSION,
            "range_mode": (
                "custom"
                if (range_start is not None and range_end is not None and not (latest_run and latest_run.get("range_days") is not None))
                else "days"
            ),
            "range_start_utc": iso_utc(range_start) if range_start is not None else None,
            "range_end_utc": iso_utc(range_end) if range_end is not None else None,
            "requested_days": (
                int(latest_run["range_days"])
                if latest_run and latest_run.get("range_days") is not None
                else (len(display_sessions) if range_start is None else None)
            ),
            "gaps": gaps,
        }

        return {
            "has_data": True,
            "summary": summary,
            "bars": bars_out,
            "swing_highs": swing_highs,
            "swing_lows": swing_lows,
            "wedges": wedges_out,
            "annotations": annotations,
            "stats": compute_stats(annotations),
            "config": _public_config(settings),
            "context_v2": getattr(analysis, "context_v2", {}),
            "sessions": session_meta,
        }
    finally:
        conn.close()


_CN_FUTURES_SOURCE_LABELS = {
    "tradingvue_futures": "TradingVue 期货",
    "eastmoney_futures": "东方财富期货",
    "sina_futures": "新浪期货",
}


def _provider_label_for(settings: Settings, source: str | None) -> str:
    """Show the provider that actually served the latest futures fetch."""
    if getattr(settings, "market", "xauusd") == "cn_futures":
        return _CN_FUTURES_SOURCE_LABELS.get(source or "", settings.provider_label)
    return settings.provider_label


def _public_config(settings: Settings) -> dict[str, Any]:
    return {
        "entry_valid_bars": settings.entry_valid_bars,
        "horizon_bars": settings.horizon_bars,
        "tick_size": settings.tick_size,
        "target_r": settings.target_r,
        "target2_r": settings.target2_r,
        "default_days": settings.default_days,
        "display_timezone": settings.timezone_display,
        "analyzer_version": ANALYZER_VERSION,
        "gold_sessions": session_meta_for(settings),
        "instrument": {
            "symbol": settings.symbol,
            "name": settings.symbol_name,
            "market": settings.market,
            "market_label": settings.market_label,
            "exchange": settings.exchange,
            "provider": settings.provider,
            "provider_label": settings.provider_label,
            "tradingvue_exchange": settings.tradingvue_exchange,
            "tradingvue_symbol": settings.tradingvue_symbol,
            "eastmoney_secid": settings.eastmoney_secid,
            "session_mode": settings.session_mode,
            "price_decimals": settings.price_decimals,
            "tick_size": settings.tick_size,
        },
    }


def _public_annotation(d: dict[str, Any]) -> dict[str, Any]:
    d = dict(d)
    d["human_touched"] = bool(d.get("human_touched"))
    for key in ("entry_trigger", "entry_price", "stop_price", "target_1", "target_2", "r_multiple"):
        if d.get(key) is not None:
            d[key] = float(d[key])
    # Drop legacy AI columns if an older local SQLite file is still present.
    for key in [k for k in d if k.startswith("ai_")]:
        d.pop(key, None)
    return d


# ---------------------------------------------------------------------------
# Annotation CRUD / review
# ---------------------------------------------------------------------------
def _find_complete_bars_and_analysis(conn: sqlite3.Connection, settings: Settings) -> tuple[list[Bar], AnalysisResult]:
    all_bars = _load_all_bars(conn, settings)
    complete = _complete_bars(all_bars)
    return complete, analyze_bars_v2(complete, settings)


def get_annotation(annotation_id: int, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    conn = get_conn(settings.db_path)
    try:
        row = conn.execute("SELECT * FROM annotations WHERE id=?", (annotation_id,)).fetchone()
        if not row:
            raise NotFoundError(f"标注 #{annotation_id} 不存在")
        d = _public_annotation(row_to_dict(row))  # type: ignore[arg-type]
        return d
    finally:
        conn.close()


def list_annotations(settings: Settings | None = None, status: str | None = None, direction: str | None = None,
                     setup_code: str | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    conn = get_conn(settings.db_path)
    try:
        sql = "SELECT * FROM annotations WHERE symbol=? AND interval=?"
        params: list[Any] = [settings.symbol, settings.interval]
        if status:
            sql += " AND status=?"
            params.append(status)
        if direction:
            sql += " AND direction=?"
            params.append(direction)
        if setup_code:
            sql += " AND setup_code=?"
            params.append(setup_code)
        sql += " ORDER BY signal_bar_ts DESC, id DESC"
        rows = conn.execute(sql, params).fetchall()
        return [_public_annotation(row_to_dict(r)) for r in rows if r is not None]  # type: ignore[arg-type]
    finally:
        conn.close()


def _insert_annotation(conn: sqlite3.Connection, ann: dict[str, Any]) -> int:
    now = _now_iso()
    row = _auto_annotation_row(ann, now)
    cols = list(row.keys())
    placeholders = ",".join("?" for _ in cols)
    cur = conn.execute(
        f"INSERT INTO annotations ({','.join(cols)}) VALUES ({placeholders})",
        [row[c] for c in cols],
    )
    return int(cur.lastrowid)


def _insert_event(conn: sqlite3.Connection, annotation_id: int, action: str,
                  before: dict[str, Any] | None, after: dict[str, Any] | None) -> None:
    conn.execute(
        "INSERT INTO review_events (annotation_id, action, before_json, after_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (
            annotation_id,
            action,
            json.dumps(before, ensure_ascii=False, default=str) if before is not None else None,
            json.dumps(after, ensure_ascii=False, default=str) if after is not None else None,
            _now_iso(),
        ),
    )


def create_manual_annotation(payload: dict[str, Any], settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    init_db(settings.db_path)
    conn = get_conn(settings.db_path)
    try:
        complete, analysis = _find_complete_bars_and_analysis(conn, settings)
        if not complete:
            raise AnnotationValidationError("当前没有可用的完整 K 线，无法新增标注", "signal_bar_ts")
        all_sessions = sorted({b.session_date for b in complete})
        display_sessions = set(all_sessions[-settings.default_days:])
        latest_run = conn.execute(
            "SELECT data_hash FROM fetch_runs WHERE status='success' AND symbol=? AND interval=? ORDER BY id DESC LIMIT 1",
            (settings.symbol, settings.interval),
        ).fetchone()
        data_hash = latest_run["data_hash"] if latest_run else hash_bars(complete)
        ann = build_manual_annotation(
            analysis_bars=analysis.bars,
            signal_bar_ts=str(payload.get("signal_bar_ts", "")),
            direction=str(payload.get("direction", "")),
            setup_code=str(payload.get("setup_code", "")),
            entry_trigger=payload.get("entry_trigger"),  # type: ignore[arg-type]
            stop_price=payload.get("stop_price"),  # type: ignore[arg-type]
            target_1=payload.get("target_1"),  # type: ignore[arg-type]
            target_2=payload.get("target_2"),  # type: ignore[arg-type]
            review_note=str(payload.get("review_note", "")),
            settings=settings,
            data_hash=data_hash,
        )
        _ = display_sessions
        with conn:
            ann_id = _insert_annotation(conn, ann)
            after = get_annotation_in_conn(conn, ann_id)
            _insert_event(conn, ann_id, "manual_create", None, after)
        return get_annotation(ann_id, settings)
    finally:
        conn.close()


def get_annotation_in_conn(conn: sqlite3.Connection, annotation_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM annotations WHERE id=?", (annotation_id,)).fetchone()
    if not row:
        raise NotFoundError(f"标注 #{annotation_id} 不存在")
    return _public_annotation(row_to_dict(row))  # type: ignore[arg-type]


def update_annotation(annotation_id: int, payload: dict[str, Any], settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    conn = get_conn(settings.db_path)
    try:
        row = conn.execute("SELECT * FROM annotations WHERE id=?", (annotation_id,)).fetchone()
        if not row:
            raise NotFoundError(f"标注 #{annotation_id} 不存在")
        before = _public_annotation(dict(row))
        allowed = {"status", "setup_code", "direction", "entry_trigger", "stop_price",
                   "target_1", "target_2", "review_note"}
        unknown = set(payload.keys()) - allowed
        if unknown:
            raise AnnotationValidationError(f"不支持修改字段：{', '.join(sorted(unknown))}", "payload")

        status = payload.get("status", before["status"])
        if status not in {"pending", "confirmed", "rejected", "expired"}:
            raise AnnotationValidationError("状态必须是 pending/confirmed/rejected/expired", "status")
        setup_code = str(payload.get("setup_code", before["setup_code"])).strip().upper()
        if not is_valid_setup_code(setup_code):
            raise AnnotationValidationError("结构代码不在允许列表中", "setup_code")
        direction = str(payload.get("direction", before["direction"])).strip().lower()
        if direction not in ALLOWED_DIRECTIONS:
            raise AnnotationValidationError("方向必须是 long 或 short", "direction")

        prices = validate_price_logic(
            direction,
            payload.get("entry_trigger", before["entry_trigger"]),
            payload.get("stop_price", before["stop_price"]),
            payload.get("target_1", before["target_1"]),
            payload.get("target_2", before["target_2"]),
        )
        review_note = str(payload.get("review_note", before.get("review_note") or ""))[:500]

        price_or_dir_changed = (
            direction != before["direction"]
            or prices["entry_trigger"] != float(before["entry_trigger"])
            or prices["stop_price"] != float(before["stop_price"])
            or prices["target_1"] != float(before["target_1"])
            or prices["target_2"] != float(before["target_2"])
        )

        entry_bar_ts = before.get("entry_bar_ts")
        entry_price = before.get("entry_price")
        outcome = before.get("outcome")
        r_multiple = before.get("r_multiple")

        if price_or_dir_changed:
            complete, analysis = _find_complete_bars_and_analysis(conn, settings)
            idx = next((b["index"] for b in analysis.bars if b["ts"] == before["signal_bar_ts"]), None)
            if idx is None:
                raise AnnotationValidationError("信号 K 线不在当前完整 K 线中，无法重算触发结果", "signal_bar_ts")
            sim = simulate_trigger(
                analysis.bars, idx, direction,
                prices["entry_trigger"], prices["stop_price"], prices["target_1"],
                entry_valid_bars=settings.entry_valid_bars, horizon_bars=settings.horizon_bars,
            )
            entry_bar_ts = sim["entry_bar_ts"]
            entry_price = sim["entry_price"]
            outcome = sim["outcome"]
            r_multiple = sim["r_multiple"]

        confirmed_at = before.get("confirmed_at")
        now = _now_iso()
        if status == "confirmed" and before["status"] != "confirmed":
            confirmed_at = now

        with conn:
            conn.execute(
                """
                UPDATE annotations SET
                    setup_code=?, direction=?, entry_trigger=?, stop_price=?,
                    target_1=?, target_2=?, entry_bar_ts=?, entry_price=?,
                    outcome=?, r_multiple=?, status=?, review_note=?,
                    human_touched=1, confirmed_at=?, updated_at=?
                WHERE id=?
                """,
                (
                    setup_code, direction, prices["entry_trigger"], prices["stop_price"],
                    prices["target_1"], prices["target_2"], entry_bar_ts, entry_price,
                    outcome, r_multiple, status, review_note, confirmed_at, now, annotation_id,
                ),
            )
            after = get_annotation_in_conn(conn, annotation_id)
            if status == "confirmed" and before["status"] != "confirmed":
                action = "confirm"
            elif status == "rejected" and before["status"] != "rejected":
                action = "reject"
            elif status == "pending" and before["status"] in {"confirmed", "rejected"}:
                action = "reopen"
            else:
                action = "edit"
            _insert_event(conn, annotation_id, action, before, after)
        return get_annotation(annotation_id, settings)
    finally:
        conn.close()


def list_events(annotation_id: int, settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    conn = get_conn(settings.db_path)
    try:
        exists = conn.execute("SELECT id FROM annotations WHERE id=?", (annotation_id,)).fetchone()
        if not exists:
            raise NotFoundError(f"标注 #{annotation_id} 不存在")
        rows = conn.execute(
            "SELECT * FROM review_events WHERE annotation_id=? ORDER BY id DESC",
            (annotation_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in ("before_json", "after_json"):
                if d.get(k):
                    try:
                        d[k] = json.loads(d[k])
                    except json.JSONDecodeError:
                        pass
            out.append(d)
        return out
    finally:
        conn.close()


