"""Normalisation, validation, and quarter math for shareholding rows.

Centralised so every adapter can call into the same logic.  Doing this in one
place is the difference between "we trust the data" and "we silently ship
garbage if a category mapping shifts upstream".
"""

from __future__ import annotations

import re
from datetime import date
from typing import Optional

from .models import QuarterRow

# ── Quarter parsing ────────────────────────────────────────────────────

# Indian listed companies report fiscal-year quarters by the calendar month
# in which the quarter ends.  Map of month-prefix → fiscal-year quarter index.
_QUARTER_MONTHS = {
    "mar": 1, "march": 1,
    "jun": 2, "june": 2,
    "sep": 3, "sept": 3, "september": 3,
    "dec": 4, "december": 4,
}
_MONTH_TO_QEND = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}


def parse_quarter_label(label: str) -> tuple[Optional[str], Optional[date]]:
    """Convert a human label like 'Sep 2024' into ('2024Q3', date(2024, 9, 30))."""
    if not label:
        return None, None
    s = label.strip().lower()
    m = re.match(r"([a-z]{3,9})[\s\-/]+(\d{4})", s)
    if not m:
        return None, None
    qnum = _QUARTER_MONTHS.get(m.group(1))
    if qnum is None:
        return None, None
    try:
        year = int(m.group(2))
    except ValueError:
        return None, None
    month, day = _MONTH_TO_QEND[qnum]
    return f"{year}Q{qnum}", date(year, month, day)


# ── Bucket normalisation ───────────────────────────────────────────────

# Order matters — first match wins. Used by every adapter that needs to map a
# free-text bucket label (Screener "Public", NSE "Indian Public", Tickertape
# "Retail Investors") into our canonical schema.
BUCKET_KEYWORDS: list[tuple[str, str]] = [
    ("promoter", "promoter_holding"),
    ("fii", "fii_holding"),
    ("foreign portfolio", "fii_holding"),
    ("foreign institution", "fii_holding"),
    ("foreign investor", "fii_holding"),
    ("mutual fund", "mutual_fund_holding"),
    ("dii", "dii_holding"),
    ("domestic institution", "dii_holding"),
    ("insurance", "insurance_holding"),
    ("government", "government_holding"),
    ("public", "retail_holding"),     # screener
    ("retail", "retail_holding"),     # tickertape
    ("indian public", "retail_holding"),  # NSE
    ("others", "others_holding"),
]


def match_bucket(label: str) -> Optional[str]:
    """Return the canonical field name on QuarterRow for a free-text bucket label."""
    if not label:
        return None
    s = label.strip().lower()
    for keyword, field_name in BUCKET_KEYWORDS:
        if keyword in s:
            return field_name
    return None


def parse_pct(text: str) -> Optional[float]:
    """Robust % parser — strips '%', commas, currency symbols; rejects non-numeric."""
    if text is None:
        return None
    s = str(text).strip().replace("%", "").replace(",", "").replace("₹", "")
    if not s or s in {"-", "—", "NA", "N/A"}:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v


# ── Validation ─────────────────────────────────────────────────────────

# Hard ceilings that no real shareholding bucket should exceed; a value above
# is treated as a parse anomaly and dropped to None.
_BUCKET_CEILING_PCT = 100.0
_PLEDGED_CEILING_PCT = 100.0


def validate_row(row: QuarterRow) -> QuarterRow:
    """Apply numeric range checks, sum-to-100 sanity, and anomaly tagging.

    Mutates `row` in place: clears clearly invalid values, populates
    `row.anomalies` and `row.sum_check_pct`.  Never returns None — callers can
    discard the row if they want to enforce stricter quality.
    """
    anomalies: list[str] = []

    bucket_fields = (
        "promoter_holding", "fii_holding", "dii_holding", "mutual_fund_holding",
        "insurance_holding", "government_holding", "retail_holding", "others_holding",
    )
    for f in bucket_fields:
        v = getattr(row, f)
        if v is None:
            continue
        if v < 0 or v > _BUCKET_CEILING_PCT:
            anomalies.append(f"{f}_out_of_range")
            setattr(row, f, None)

    if row.pledged_pct is not None and (row.pledged_pct < 0 or row.pledged_pct > _PLEDGED_CEILING_PCT):
        anomalies.append("pledged_pct_out_of_range")
        row.pledged_pct = None

    # Sum-to-100 check (informational — many sources report only some buckets).
    bucket_values = [getattr(row, f) for f in bucket_fields if getattr(row, f) is not None]
    if bucket_values:
        total = sum(bucket_values)
        row.sum_check_pct = round(total, 2)
        # Tolerate ±2 pp drift (rounding + small unmapped buckets).
        if not (97.0 <= total <= 103.0) and len(bucket_values) >= 4:
            anomalies.append(f"sum_off_100_{total:.1f}")

    row.anomalies = anomalies
    return row


# ── Quarter-on-quarter delta computation ──────────────────────────────

_DELTA_FIELDS: tuple[tuple[str, str], ...] = (
    ("promoter_holding",     "promoter_change"),
    ("fii_holding",          "fii_change"),
    ("dii_holding",          "dii_change"),
    ("mutual_fund_holding",  "mutual_fund_change"),
    ("retail_holding",       "retail_change"),
    ("insurance_holding",    "insurance_change"),
    ("pledged_pct",          "pledged_change"),
)


def compute_changes(history: list[QuarterRow]) -> list[QuarterRow]:
    """Populate QoQ change attributes on each row except the first.

    Computed values are written via `setattr` since the change attrs aren't
    declared on the dataclass — they ride along the instance and are picked up
    by the persistence layer.
    """
    for i, row in enumerate(history):
        if i == 0:
            continue
        prev = history[i - 1]
        for src_field, change_field in _DELTA_FIELDS:
            cur = getattr(row, src_field)
            old = getattr(prev, src_field)
            if cur is not None and old is not None:
                setattr(row, change_field, round(cur - old, 4))
    return history
