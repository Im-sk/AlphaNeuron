"""Read-only recommendation log API."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.recommendation_log import get_recent_log

router = APIRouter(prefix="/api/recommendation-log", tags=["recommendation-log"])


@router.get("")
def recommendation_log(
    accounts: str = Query(default="all"),
    symbol: Optional[str] = Query(default=None),
    days: int = Query(default=30, ge=1, le=3650),
    db: Session = Depends(get_db),
) -> dict:
    items = get_recent_log(db, accounts, symbol=symbol, days=days)
    return {"account_scope": (accounts or "all").strip().lower() or "all", "days": days,
            "count": len(items), "items": items}
