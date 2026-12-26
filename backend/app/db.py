from __future__ import annotations

import hashlib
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
    from_cache INTEGER DEFAULT 0,
    range_start_utc TEXT,
    range_end_utc TEXT,
    range_days INTEGER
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


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    """Additive migration for older local SQLite files."""
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, decl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def _legacy_annotation_key(origin: str, signal_ts: str, setup_code: str, direction: str) -> str:
    raw = f"{origin}|{signal_ts}|{setup_code}|{direction}|"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:32]


def _scoped_annotation_key(symbol: str, origin: str, signal_ts: str, setup_code: str, direction: str) -> str:
    raw = f"{symbol}|{origin}|{signal_ts}|{setup_code}|{direction}|"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:32]


def _migrate_annotation_keys(conn: sqlite3.Connection) -> None:
    """Rewrite legacy (pre-v0.12.0) auto-annotation keys to include the symbol.

    Auto keys used to hash only ``origin|signal_ts|setup_code|direction``, so
    identical rule signals on two instruments collided on the UNIQUE key.
    Legacy untouched/human-touched rows are migrated in place; manual rows
    already carry a creation-time salt and are left as-is.
    """
    rows = conn.execute(
        "SELECT id, key, symbol, origin, setup_code, direction, signal_bar_ts "
        "FROM annotations WHERE origin != 'manual'"
    ).fetchall()
    for row in rows:
        legacy = _legacy_annotation_key(
            row["origin"], row["signal_bar_ts"], row["setup_code"], row["direction"]
        )
        if row["key"] != legacy:
            continue
        scoped = _scoped_annotation_key(
            row["symbol"], row["origin"], row["signal_bar_ts"], row["setup_code"], row["direction"]
        )
        if scoped == row["key"]:
            continue
        try:
            conn.execute("UPDATE annotations SET key=? WHERE id=?", (scoped, row["id"]))
        except sqlite3.IntegrityError:
            pass


def init_db(db_path: Path | str | None = None) -> None:
    conn = get_conn(db_path)
    try:
        conn.executescript(SCHEMA)
        _migrate_annotation_keys(conn)
        _ensure_columns(
            conn,
            "fetch_runs",
            {
                "range_start_utc": "TEXT",
                "range_end_utc": "TEXT",
                "range_days": "INTEGER",
            },
        )
        conn.commit()
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return dict(row)
