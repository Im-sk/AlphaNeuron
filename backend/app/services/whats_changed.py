"""D12 — What's Changed.

Compares a stock's previous unified snapshot with the freshly built one and
records material moves (GV / MPS / NMS / FRGS deltas and Phase / NMS-band flips).
Rows are tagged with the latest results quarter from stock_results_calendar.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import StockMetricChange, StockResultsCalendar

logger = logging.getLogger(__name__)

# metric -> minimum absolute delta that counts as material
NUMERIC_THRESHOLDS: dict[str, float] = {
    "growth_visibility": 5.0,
    "mps": 5.0,
    "nms": 5.0,
    "frgs": 5.0,
}
CATEGORICAL_FIELDS = ("phase_label", "nms_band", "egr_label", "risk_label")
TRACKED_FIELDS = tuple(NUMERIC_THRESHOLDS) + CATEGORICAL_FIELDS


def snapshot_values(row: Any) -> dict[str, Any]:
    """Extract tracked fields from a unified snapshot row (or None)."""
    if row is None:
        return {}
    return {f: getattr(row, f, None) for f in TRACKED_FIELDS}


def compute_changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict]:
    """Return {metric: {before, after, delta}} for material differences only."""
    if not before:
        return {}
    out: dict[str, dict] = {}
    for f, thr in NUMERIC_THRESHOLDS.items():
        b, a = before.get(f), after.get(f)
        if b is None or a is None:
            continue
        delta = float(a) - float(b)
        if abs(delta) >= thr:
            out[f] = {"before": round(float(b), 2), "after": round(float(a), 2), "delta": round(delta, 2)}
    for f in CATEGORICAL_FIELDS:
        b, a = before.get(f), after.get(f)
        if b and a and b != a:
            out[f] = {"before": b, "after": a, "delta": None}
    return out


_LABELS = {
    "growth_visibility": "GV",
    "mps": "MPS",
    "nms": "NMS",
    "frgs": "FRGS",
    "phase_label": "Phase",
    "nms_band": "NMS band",
    "egr_label": "EGR",
    "risk_label": "Risk",
}


def make_headline(changes: dict[str, dict]) -> str:
    parts: list[str] = []
    for f, c in changes.items():
        if c["delta"] is not None:
            parts.append(f"{_LABELS[f]} {c['before']:g}→{c['after']:g}")
        else:
            parts.append(f"{_LABELS[f]} {c['before']}→{c['after']}")
    return ", ".join(parts)[:200]


def record_change(
    db: Session, symbol: str, before: dict[str, Any], after: dict[str, Any]
) -> Optional[StockMetricChange]:
    """Persist a change row if material. Caller commits. One row per symbol per day (latest wins)."""
    changes = compute_changes(before, after)
    if not changes:
        return None
    today = date.today()
    cal = db.get(StockResultsCalendar, symbol)
    quarter = cal.latest_quarter if cal else None

    existing = db.scalars(
        select(StockMetricChange).where(
            StockMetricChange.symbol == symbol, StockMetricChange.change_date == today
        )
    ).first()
    if existing:
        # Merge: keep the earliest "before", take the newest "after".
        prev = json.loads(existing.changes_json)
        for f, c in changes.items():
            if f in prev:
                c["before"] = prev[f]["before"]
                if c["delta"] is not None and isinstance(c["before"], (int, float)):
                    c["delta"] = round(float(c["after"]) - float(c["before"]), 2)
        merged = {**prev, **changes}
        existing.changes_json = json.dumps(merged)
        existing.headline = make_headline(merged)
        existing.quarter_label = quarter or existing.quarter_label
        return existing

    row = StockMetricChange(
        symbol=symbol,
        change_date=today,
        quarter_label=quarter,
        changes_json=json.dumps(changes),
        headline=make_headline(changes),
    )
    db.add(row)
    return row


def get_recent_changes(
    db: Session, *, days: int = 30, symbols: Optional[list[str]] = None, limit: int = 100
) -> list[dict]:
    since = date.today() - timedelta(days=days)
    q = select(StockMetricChange).where(StockMetricChange.change_date >= since)
    if symbols:
        q = q.where(StockMetricChange.symbol.in_([s.upper() for s in symbols]))
    q = q.order_by(StockMetricChange.change_date.desc(), StockMetricChange.id.desc()).limit(limit)
    out = []
    for r in db.scalars(q).all():
        out.append(
            {
                "symbol": r.symbol,
                "change_date": r.change_date.isoformat(),
                "quarter_label": r.quarter_label,
                "headline": r.headline,
                "changes": json.loads(r.changes_json),
            }
        )
    return out
