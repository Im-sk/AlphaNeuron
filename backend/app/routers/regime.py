"""Market regime API — advisory classification only (no basket mutation).

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.regime_detector import detect_regime

router = APIRouter(prefix="/api/regime", tags=["regime"])


@router.get("/current")
def regime_current(db: Session = Depends(get_db)) -> dict:
    """Current NIFTY-based market regime + advisory basket_weight_tilt.

    Always returns 200 with ``data_gaps`` / lowered ``confidence`` when signals
    are missing. Never raises on missing NIFTY history (reported as blocker).
    """
    return detect_regime(db)
