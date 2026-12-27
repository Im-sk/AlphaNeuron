"""Similar stocks API — PROJECT.md §15 #8 peer comparison.

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.similar_stocks import DEFAULT_N, find_similar_stocks

router = APIRouter(prefix="/api/similar-stocks", tags=["similar-stocks"])


@router.get("/{symbol}")
def similar_stocks(
    symbol: str,
    n: int = Query(default=DEFAULT_N, ge=1, le=20, description="Top-N peers to return"),
    scope: str = Query(
        default="all",
        description="Candidate universe: watchlist | all (watchlist+holdings)",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """Stocks with similar signal profiles (deterministic, no AI).

    Always returns 200 with ``data_gaps`` when the query vector is too sparse
    or candidates lack overlap. Never raises on missing data.
    """
    return find_similar_stocks(db, symbol, n=n, scope=scope)
