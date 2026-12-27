"""Decision History API — §28 + §23 Thesis Change Log.

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.decision_history import get_thesis_log, list_decision_history

router = APIRouter(prefix="/api/decision-history", tags=["decision-history"])


@router.get("")
def decision_history_list(
    accounts: str = Query(default="all"),
    symbol: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    """§28 — recent decision history (backfills from state_transitions if empty)."""
    items = list_decision_history(
        db, accounts=accounts, symbol=symbol, limit=limit
    )
    return {"items": items, "count": len(items)}


@router.get("/{symbol}/thesis-log")
def thesis_change_log(
    symbol: str,
    accounts: str = Query(default="all"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict:
    """§23 — human thesis change log derived from sub_scores_json deltas."""
    return get_thesis_log(db, symbol, accounts=accounts, limit=limit)
