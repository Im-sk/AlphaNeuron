"""Portfolio alerts API — compute-on-request allocation / P&L / trade-plan alerts.

Registered in app/main.py.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.portfolio_alerts import compute_portfolio_alerts

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/portfolio-alerts", tags=["portfolio-alerts"])


@router.get("")
def get_portfolio_alerts(
    accounts: str = Query(default="all", description="Account ids or 'all'"),
    min_severity: str = Query(
        default="info",
        description="Minimum severity: info | warn | high",
    ),
    range_tolerance_pct: Optional[float] = Query(default=None),
    top_n_concentration: Optional[int] = Query(default=None, ge=1, le=20),
    top_n_weight_pct: Optional[float] = Query(default=None),
    sector_concentration_pct: Optional[float] = Query(default=None),
    day_move_holding_pct: Optional[float] = Query(default=None),
    portfolio_day_pnl_pct: Optional[float] = Query(default=None),
    trailing_stop_below_52w_pct: Optional[float] = Query(default=None),
    trade_plan_near_pct: Optional[float] = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Compute portfolio alerts. Never raises."""
    try:
        overrides = {
            "range_tolerance_pct": range_tolerance_pct,
            "top_n_concentration": top_n_concentration,
            "top_n_weight_pct": top_n_weight_pct,
            "sector_concentration_pct": sector_concentration_pct,
            "day_move_holding_pct": day_move_holding_pct,
            "portfolio_day_pnl_pct": portfolio_day_pnl_pct,
            "trailing_stop_below_52w_pct": trailing_stop_below_52w_pct,
            "trade_plan_near_pct": trade_plan_near_pct,
        }
        return compute_portfolio_alerts(
            db,
            accounts or "all",
            min_severity=min_severity or "info",
            rules_override=overrides,
        )
    except Exception:
        logger.exception("get_portfolio_alerts failed")
        return {
            "accounts": accounts or "all",
            "min_severity": min_severity or "info",
            "count": 0,
            "alerts": [],
            "counts_by_type": {},
            "counts_by_severity": {},
            "rules": {},
            "data_gaps": ["endpoint_failed"],
            "holdings_count": 0,
            "as_of": None,
            "error": "unavailable",
        }
