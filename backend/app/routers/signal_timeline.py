"""Signal timeline + daily delta API.

Registered in app/main.py.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.signal_timeline import get_daily_delta, get_signal_timeline

router = APIRouter(prefix="/api/signal-timeline", tags=["signal-timeline"])


@router.get("/daily-delta")
def signal_daily_delta(
    scope: Literal["watchlist", "holdings", "all"] = Query(default="all"),
    min_abs: float = Query(default=5.0, ge=0.0),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    """What changed since the prior trading-day history row (momentum + flips)."""
    return get_daily_delta(db, scope=scope, min_abs=min_abs, limit=limit)


@router.get("/{symbol}")
def signal_timeline(
    symbol: str,
    days: int = Query(default=180, ge=1, le=730),
    db: Session = Depends(get_db),
) -> dict:
    """KPI score timeline for one stock (momentum history + classification flips)."""
    return get_signal_timeline(db, symbol, days=days)
