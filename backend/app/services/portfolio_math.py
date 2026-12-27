"""Shared portfolio / basket aggregation math — one definition for every screen.

Used by: portfolio.compute_summary (Home KPIs, PDF), portfolio_fundamentals
(Fundamentals panel), basket_fundamental_aggregates (KPI baskets).

Rules (decided 2026-12-18, see wiki/SIMPLIFICATION_AUDIT.md):
- Portfolio / basket PE = harmonic mean (earnings-yield average). Only
  loss-making / missing PE (PE <= 0 or None) is skipped; there is NO high-PE
  outlier cap — a harmonic mean already gives very high PEs little pull.
- Other metrics (ROE, ROCE, margins, growth, D/E, PEG, beta) = arithmetic mean.
- Per-stock fundamentals: stock_unified_snapshot first (canonical units), else
  stock_fundamentals normalised via units.normalize_pct.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import StockFundamentals, StockUnifiedSnapshot
from .symbols import plain_symbol
from .units import PERCENT_FIELDS, normalize_pct

METRIC_FIELDS: tuple[str, ...] = (
    "pe",
    "roe",
    "roce",
    "operating_margin",
    "net_profit_margin",
    "debt_to_equity",
    "sales_growth",
    "profit_growth",
)

# Fields that need units.normalize_pct when read from stock_fundamentals.
NORM_FIELDS = frozenset(PERCENT_FIELDS) | {"debt_to_equity"}

PE_METHOD_NOTE = "harmonic (earnings-yield) mean; PE ≤ 0 / missing skipped, no outlier cap"


def weighted_mean(points: Iterable[tuple[Optional[float], Optional[float]]]) -> Optional[float]:
    """Arithmetic weighted mean of (value, weight); skips None values and weights <= 0."""
    num = 0.0
    den = 0.0
    for v, w in points:
        if v is None or w is None or w <= 0:
            continue
        num += float(v) * w
        den += w
    if den <= 0:
        return None
    return num / den


def harmonic_pe(points: Iterable[tuple[Optional[float], Optional[float]]]) -> Optional[float]:
    """Weighted harmonic PE: Σw / Σ(w/PE). Pass weight 1.0 for an equal-weight mean.

    Skips PE <= 0 / None (loss-making or unknown earnings) and weights <= 0.
    """
    num = 0.0
    den = 0.0
    for pe, w in points:
        if pe is None or w is None or w <= 0 or pe <= 0:
            continue
        num += w
        den += w / float(pe)
    if den <= 0 or num <= 0:
        return None
    return num / den


def metrics_from_unified(row: StockUnifiedSnapshot) -> dict[str, Any]:
    return {
        "pe": row.pe,
        "roe": row.roe,
        "roce": row.roce,
        "operating_margin": row.operating_margin,
        "net_profit_margin": row.net_profit_margin,
        "debt_to_equity": row.debt_to_equity,
        "sales_growth": row.sales_growth,
        "profit_growth": row.profit_growth,
        "eps": row.eps,
        "sector": row.sector,
        "source": "unified",
        "fundamentals_source": row.fundamentals_source or "unified",
        "fundamentals_updated_at": row.fundamentals_updated_at,
        "snapshot_built_at": row.snapshot_built_at,
    }


def metrics_from_fundamentals(row: StockFundamentals) -> dict[str, Any]:
    src = row.source or "stock_fundamentals"
    out: dict[str, Any] = {
        "pe": row.pe,
        "eps": row.eps,
        "sector": None,
        "source": "fundamentals",
        "fundamentals_source": src,
        "fundamentals_updated_at": row.updated_at,
        "snapshot_built_at": None,
    }
    for field in METRIC_FIELDS:
        if field == "pe":
            continue
        raw = getattr(row, field, None)
        out[field] = normalize_pct(raw, field, src) if field in NORM_FIELDS else raw
    return out


def pick_metrics(
    unified: Optional[StockUnifiedSnapshot],
    fundamentals: Optional[StockFundamentals],
) -> Optional[dict[str, Any]]:
    """Unified snapshot if it has any metric, else stock_fundamentals, else None."""
    if unified is not None and any(getattr(unified, f, None) is not None for f in METRIC_FIELDS):
        return metrics_from_unified(unified)
    if fundamentals is not None:
        return metrics_from_fundamentals(fundamentals)
    return None


def load_stock_metrics(db: Session, symbols: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Canonical per-stock fundamentals keyed by plain symbol (missing symbols omitted)."""
    plain = sorted({plain_symbol(s) for s in symbols if s})
    if not plain:
        return {}
    unified = {
        plain_symbol(r.symbol): r
        for r in db.scalars(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(plain))
        ).all()
    }
    funds = {
        plain_symbol(r.symbol): r
        for r in db.scalars(
            select(StockFundamentals).where(StockFundamentals.symbol.in_(plain))
        ).all()
    }
    out: dict[str, dict[str, Any]] = {}
    for sym in plain:
        m = pick_metrics(unified.get(sym), funds.get(sym))
        if m is not None:
            out[sym] = m
    return out
