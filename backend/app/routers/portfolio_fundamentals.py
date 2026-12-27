"""Portfolio Fundamentals API — §12.12d value-weighted holding fundamentals.

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.portfolio_fundamentals import compute_portfolio_fundamentals

router = APIRouter(prefix="/api/portfolio-fundamentals", tags=["portfolio-fundamentals"])


@router.get("")
def portfolio_fundamentals(
    accounts: str | None = Query(
        default="all",
        description="Account ids comma-separated, or 'all' (same as portfolio summary)",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """Weighted PE/ROE/ROCE/margins/D/E/growth across holdings + contributors."""
    return compute_portfolio_fundamentals(db, accounts or "all")
