"""Canonical fundamental unit normalization.

Canonical units (snapshot / growth scenarios):
  - PERCENT for: roe, roce, sales_growth, profit_growth,
    operating_margin, net_profit_margin, dividend_yield
  - PLAIN RATIO for: debt_to_equity (1.5 = 1.5× equity, not 150%)

Source-declared scales (preferred over value heuristics):
  - screener / screener_cache: percent-like fields stored as RATIO
    (screener_refresh._parse_number(..., is_pct=True) divides by 100).
    Growth uses 3Y compounded (TTM fallback); stored scale unchanged
    intentionally so consumers keep using this normaliser.
  - stock_fundamentals / yahoo / tickertape / blended sources: already
    PERCENT via fundamentals._ratio_pct (Yahoo ratio fields always ×100;
    Yahoo debtToEquity stored as plain ratio on fresh fetches; legacy
    Yahoo-style D/E >10 still /100 here).
  - unified: expected to already be canonical PERCENT / plain D/E ratio.

Heuristics (only when source scale is unknown/ambiguous; logged):
  - Percent fields with abs(v) <= 1.5 → treat as ratio → ×100.
    Prefer source-declared scale so legitimately tiny percents
    (e.g. 0.5% dividend from a percent source) are not inflated.
  - debt_to_equity with abs(v) > 10 → Yahoo-style percent → /100.
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

PERCENT_FIELDS = frozenset(
    {
        "roe",
        "roce",
        "sales_growth",
        "profit_growth",
        "operating_margin",
        "net_profit_margin",
        "dividend_yield",
    }
)

# Sources that store percent-declared fields as 0–1 (or small) ratios.
_RATIO_SOURCES = frozenset(
    {
        "screener",
        "screener_cache",
    }
)

# Sources that store percent-declared fields as 0–100 style percents.
_PERCENT_SOURCES = frozenset(
    {
        "fundamentals",
        "stock_fundamentals",
        "yahoo",
        "tickertape",
        "screener+yahoo",
        "screener+tickertape",
        "unified",
        "price_cache",
    }
)

# Ratio → percent conversion band when heuristics must fire.
_RATIO_ABS_MAX = 1.5

# Yahoo debtToEquity is often "82.3" meaning 0.823; convert when clearly inflated.
_DTE_YAHOO_PCT_THRESHOLD = 10.0


def _norm_source(source: Optional[str]) -> str:
    if not source:
        return ""
    return source.strip().lower()


def normalize_pct(
    value: Optional[float],
    field: str,
    source: Optional[str] = None,
) -> Optional[float]:
    """Normalize a fundamental field to its canonical unit.

    Percent fields → percent (e.g. 24.0 for 24% ROE).
    debt_to_equity → plain ratio (e.g. 0.82, not 82).
    Unknown fields are returned unchanged.
    """
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v:  # NaN
        return None

    src = _norm_source(source)
    field_l = (field or "").strip().lower()

    if field_l == "debt_to_equity":
        return _normalize_debt_to_equity(v, src)

    if field_l not in PERCENT_FIELDS:
        return v

    return _normalize_percent_field(v, field_l, src)


def _normalize_percent_field(v: float, field: str, src: str) -> float:
    if src in _RATIO_SOURCES:
        # Declared ratio scale — always ×100 (incl. tiny dividends like 0.0014 → 0.14%).
        return v * 100.0

    if src in _PERCENT_SOURCES:
        # Declared percent — leave alone (do not inflate small legit percents).
        return v

    # Unknown / ambiguous source: value heuristic.
    if abs(v) <= _RATIO_ABS_MAX:
        logger.info(
            "units.normalize_pct heuristic: field=%s source=%r value=%s treated as ratio → ×100",
            field,
            src or None,
            v,
        )
        return v * 100.0
    return v


def _normalize_debt_to_equity(v: float, src: str) -> float:
    # Screener stores plain ratio when present; Yahoo often stores percent-like.
    if src in _RATIO_SOURCES:
        return v
    if abs(v) > _DTE_YAHOO_PCT_THRESHOLD:
        if src not in _PERCENT_SOURCES and src not in _RATIO_SOURCES:
            logger.info(
                "units.normalize_pct heuristic: field=debt_to_equity source=%r value=%s → /100",
                src or None,
                v,
            )
        elif src in _PERCENT_SOURCES:
            # Yahoo / blended fund rows commonly use percent-style D/E.
            logger.info(
                "units.normalize_pct: field=debt_to_equity source=%r value=%s Yahoo-style → /100",
                src or None,
                v,
            )
        return v / 100.0
    return v
