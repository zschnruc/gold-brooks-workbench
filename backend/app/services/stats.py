from __future__ import annotations

from collections import defaultdict
from typing import Any


def compute_stats(annotations: list[dict[str, Any]]) -> dict[str, Any]:
    status_counts = {"pending": 0, "confirmed": 0, "rejected": 0, "expired": 0}
    for a in annotations:
        st = a.get("status", "pending")
        if st in status_counts:
            status_counts[st] += 1

    confirmed = [a for a in annotations if a.get("status") == "confirmed"]
    closed = [a for a in confirmed if a.get("outcome") in {"win", "loss"}]
    wins = sum(1 for a in closed if a["outcome"] == "win")
    losses = sum(1 for a in closed if a["outcome"] == "loss")
    open_count = sum(1 for a in confirmed if a.get("outcome") == "open")
    expired_confirmed = sum(1 for a in confirmed if a.get("outcome") == "expired")

    win_rate = (wins / len(closed)) if closed else None
    r_values = [float(a["r_multiple"]) for a in closed if a.get("r_multiple") is not None]
    avg_r = (sum(r_values) / len(r_values)) if r_values else None

    by_setup: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"setup_code": "", "total": 0, "confirmed": 0, "wins": 0, "losses": 0}
    )
    for a in annotations:
        code = a.get("setup_code") or "OTHER"
        bucket = by_setup[code]
        bucket["setup_code"] = code
        bucket["total"] += 1
        if a.get("status") == "confirmed":
            bucket["confirmed"] += 1
            if a.get("outcome") == "win":
                bucket["wins"] += 1
            elif a.get("outcome") == "loss":
                bucket["losses"] += 1

    by_setup_list = []
    for code in sorted(by_setup):
        b = dict(by_setup[code])
        denom = b["wins"] + b["losses"]
        b["win_rate"] = (b["wins"] / denom) if denom else None
        by_setup_list.append(b)

    return {
        "total": len(annotations),
        "pending": status_counts["pending"],
        "confirmed": status_counts["confirmed"],
        "rejected": status_counts["rejected"],
        "expired": status_counts["expired"],
        "triggered": sum(1 for a in annotations if a.get("entry_price") is not None),
        "confirmed_closed": len(closed),
        "wins": wins,
        "losses": losses,
        "win_rate": win_rate,
        "avg_r": avg_r,
        "open": open_count,
        "expired_confirmed": expired_confirmed,
        "by_setup": by_setup_list,
        "ai_reviewed": sum(1 for a in annotations if a.get("ai_status") == "ok"),
        "sample_note": "仅统计已确认且已出结果的标注；3 个交易日样本很小，仅供复盘参考。",
    }
