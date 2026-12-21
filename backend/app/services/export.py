from __future__ import annotations

import csv
import io
import json
from typing import Any

from ..config import Settings, get_settings
from ..db import utc_now_iso
from .sessions import display_time, parse_iso_utc
from .workbench_service import load_workbench

CSV_COLUMNS = [
    "id", "setup_code", "direction", "origin", "session_date",
    "signal_bar_ts", "signal_bar_beijing", "entry_bar_ts", "entry_bar_beijing",
    "entry_trigger", "entry_price", "stop_price", "target_1", "target_2",
    "status", "outcome", "r_multiple", "market_cycle",
    "rationale", "invalidation", "review_note",
    "ai_decision", "ai_confidence", "ai_rationale", "ai_invalidation",
    "ai_risk_flags", "ai_model", "analyzer_version",
]


def _bj(ts: str | None) -> str:
    if not ts:
        return ""
    try:
        return display_time(parse_iso_utc(ts), "Asia/Shanghai")
    except Exception:
        return ts


def _filename(workbench: dict[str, Any], ext: str) -> str:
    sessions = workbench.get("summary", {}).get("sessions") or []
    first = sessions[0] if sessions else "nodata"
    last = sessions[-1] if sessions else "nodata"
    return f"xauusd_5m_{first}_{last}_annotations.{ext}"


def build_export(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    wb = load_workbench(settings)
    annotations = wb.get("annotations", [])
    summary = wb.get("summary", {})
    return {
        "exported_at": utc_now_iso(),
        "symbol": summary.get("symbol", settings.symbol),
        "interval": summary.get("interval", settings.interval),
        "source": summary.get("source"),
        "is_demo": summary.get("is_demo", False),
        "summary": summary,
        "config": wb.get("config", {}),
        "analyzer_version": wb.get("config", {}).get("analyzer_version"),
        "prompt_version": "brooks_review_v1",
        "stats": wb.get("stats", {}),
        "annotations": annotations,
    }


def export_json(settings: Settings | None = None) -> tuple[bytes, str, str]:
    settings = settings or get_settings()
    data = build_export(settings)
    body = json.dumps(data, ensure_ascii=False, indent=2, default=str).encode("utf-8")
    return body, _filename(data, "json"), "application/json; charset=utf-8"


def export_csv(settings: Settings | None = None) -> tuple[bytes, str, str]:
    settings = settings or get_settings()
    data = build_export(settings)
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for a in data["annotations"]:
        row = dict(a)
        row["signal_bar_beijing"] = _bj(a.get("signal_bar_ts"))
        row["entry_bar_beijing"] = _bj(a.get("entry_bar_ts"))
        flags = a.get("ai_risk_flags") or []
        row["ai_risk_flags"] = "；".join(str(x) for x in flags) if isinstance(flags, list) else str(flags)
        writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in CSV_COLUMNS})
    body = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return body, _filename(data, "csv"), "text/csv; charset=utf-8"
