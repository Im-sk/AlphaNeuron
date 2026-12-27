"""Watchlist Health Score API (Lane H7).

Registered in app/main.py.
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.watchlist_health import compute_watchlist_health

router = APIRouter(prefix="/api/watchlist-health", tags=["watchlist-health"])


@router.get("")
def watchlist_health(
    list_id: Optional[int] = Query(
        None, description="Optional WatchlistList.id when scope=watchlist"
    ),
    scope: Literal["watchlist", "holdings", "all"] = Query(
        "watchlist",
        description="Universe: named watchlist items, holdings, or union",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """Single 0–100 watchlist health score + sub-scores + top drag symbols.

    Always returns 200 with ``data_gaps`` when signals are missing.
    Never raises on empty lists or absent tables.
    """
    return compute_watchlist_health(db, list_id=list_id, scope=scope)
