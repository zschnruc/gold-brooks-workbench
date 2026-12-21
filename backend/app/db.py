from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS fetch_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    sessions_json TEXT,
    bar_count INTEGER DEFAULT 0,
    gap_count INTEGER DEFAULT 0,
    intraday_gap_count INTEGER DEFAULT 0,
    incomplete_count INTEGER DEFAULT 0,
    data_hash TEXT,
    error_message TEXT,
    from_cache INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS bars (
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    ts_utc TEXT NOT NULL,
    session_date TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL,
    source TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    is_complete INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (symbol, interval, ts_utc)
);

CREATE INDEX IF NOT EXISTS idx_bars_symbol_ts ON bars(symbol, interval, ts_utc);

CREATE TABLE IF NOT EXISTS annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    origin TEXT NOT NULL,
    setup_code TEXT NOT NULL,
    direction TEXT NOT NULL,
    session_date TEXT NOT NULL,
    signal_bar_ts TEXT NOT NULL,
    entry_bar_ts TEXT,
    entry_trigger REAL NOT NULL,
    entry_price REAL,
    stop_price REAL NOT NULL,
    target_1 REAL NOT NULL,
    target_2 REAL NOT NULL,
    market_cycle TEXT,
    rationale TEXT NOT NULL,
    invalidation TEXT NOT NULL,
    rule_strength REAL,
    status TEXT NOT NULL DEFAULT 'pending',
    outcome TEXT NOT NULL DEFAULT 'pending_trigger',
    r_multiple REAL,
    review_note TEXT NOT NULL DEFAULT '',
    human_touched INTEGER NOT NULL DEFAULT 0,
    data_hash TEXT,
    analyzer_version TEXT,
    ai_decision TEXT,
    ai_confidence REAL,
    ai_rationale TEXT,
    ai_invalidation TEXT,
    ai_risk_flags TEXT,
    ai_model TEXT,
    ai_status TEXT,
    ai_error TEXT,
    ai_reviewed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    confirmed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_annotations_signal ON annotations(symbol, interval, signal_bar_ts);
CREATE INDEX IF NOT EXISTS idx_annotations_status ON annotations(status);

CREATE TABLE IF NOT EXISTS review_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    annotation_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    status TEXT NOT NULL,
    total INTEGER NOT NULL DEFAULT 0,
    completed INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    current_annotation_id INTEGER,
    error_message TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def get_conn(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path | str | None = None) -> None:
    conn = get_conn(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    if "ai_risk_flags" in d and isinstance(d["ai_risk_flags"], str):
        try:
            d["ai_risk_flags"] = json.loads(d["ai_risk_flags"]) if d["ai_risk_flags"] else []
        except json.JSONDecodeError:
            d["ai_risk_flags"] = []
    return d
