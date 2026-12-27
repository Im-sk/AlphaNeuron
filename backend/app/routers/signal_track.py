"""Signal track record API (AI4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import signal_track as svc

router = APIRouter(prefix="/api/signal-track", tags=["signal-track"])


@router.get("")
def signal_track_record(
    recent: int = Query(default=100, ge=0, le=500),
    current_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    """Summary per signal type and horizon, plus the most recent signals with their results."""
    return svc.track_record(db, recent=recent, current_only=current_only)


@router.post("/record")
def signal_track_record_now(db: Session = Depends(get_db)) -> dict:
    """Record the current signals now (the evening job does this automatically). Safe to repeat."""
    return svc.record_signals(db)
