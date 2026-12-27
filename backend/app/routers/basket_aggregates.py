"""KPI basket fundamental aggregates API (A4).

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.basket_fundamental_aggregates import (
    BASKET_IDS,
    compute_all_basket_aggregates,
    compute_basket_aggregates,
)

router = APIRouter(prefix="/api/basket-aggregates", tags=["basket-aggregates"])


@router.get("")
def basket_aggregates_list(
    baskets: str = Query(
        default="all",
        description="Comma-separated basket ids (momentum,trend,fundamental) or 'all'",
    ),
    top_n: int = Query(default=7, ge=1, le=50),
    accounts: str = Query(
        default="all",
        description="Account ids comma-separated, or 'all' (overlap vs holdings)",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """Fundamental aggregates for one or more KPI baskets (equal-weight members)."""
    return compute_all_basket_aggregates(
        db, top_n=top_n, accounts=accounts or "all", baskets=baskets or "all"
    )


@router.get("/{basket_id}")
def basket_aggregates_one(
    basket_id: str,
    top_n: int = Query(default=7, ge=1, le=50),
    accounts: str = Query(default="all"),
    db: Session = Depends(get_db),
) -> dict:
    """Fundamental aggregates for a single KPI basket id."""
    sid = (basket_id or "").strip().lower()
    # Soft-validate known ids; unknown still returns a gap payload (never 404).
    _ = BASKET_IDS
    return compute_basket_aggregates(db, sid, top_n=top_n, accounts=accounts or "all")
