"""Analyst view API (V2-5): analysts' targets beside the app's own view."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import analyst_view as svc

router = APIRouter(prefix="/api/analyst-view", tags=["analyst-view"])


@router.get("")
def analyst_view(db: Session = Depends(get_db)) -> dict:
    return {
        "rows": svc.build_rows(db),
        "refresh": svc.progress(),
        "min_analysts": svc.MIN_ANALYSTS,
        "positive_gap_pct": round(svc.POSITIVE_GAP * 100),
        "negative_gap_pct": round(svc.NEGATIVE_GAP * 100),
    }


@router.post("/refresh")
def analyst_view_refresh() -> dict:
    """Start a background fetch for every held and watched stock (a few minutes). Safe to repeat."""
    svc.refresh_in_background()
    return svc.progress()
