"""Realized P&L report API (§12.11) — ledger, series, summary.

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.realized_pnl_report import ledger_page, series_payload, summary_payload

router = APIRouter(prefix="/api/realized-pnl", tags=["realized-pnl"])


@router.get("/ledger")
def realized_pnl_ledger(
    accounts: str | None = Query(default="all"),
    symbol: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    sort: str = Query(default="sell_date"),
    order: str = Query(default="desc"),
    db: Session = Depends(get_db),
) -> dict:
    """Paginated closed-trades ledger (FIFO lots). Unmatched sells listed separately."""
    return ledger_page(
        db,
        accounts or "all",
        symbol=symbol,
        limit=limit,
        offset=offset,
        sort=sort,
        order=order,
    )


@router.get("/series")
def realized_pnl_series(
    accounts: str | None = Query(default="all"),
    db: Session = Depends(get_db),
) -> dict:
    """Cumulative realized P&L by sell date + monthly bars."""
    return series_payload(db, accounts or "all")


@router.get("/summary")
def realized_pnl_summary(
    accounts: str | None = Query(default="all"),
    db: Session = Depends(get_db),
) -> dict:
    """Aggregates: win rate, profit factor, winners/losers, lifetime return + XIRR."""
    return summary_payload(db, accounts or "all")
