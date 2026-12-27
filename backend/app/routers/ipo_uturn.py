"""IPO U-Turn scanner API.

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.ipo_uturn import (
    DEFAULT_LIMIT,
    DEFAULT_LOOKBACK_DAYS,
    DEFAULT_MAX_CORR,
    DEFAULT_MIN_CORR,
    DEFAULT_UTURN_LOOKBACK,
    scan_ipo_uturn,
)

router = APIRouter(prefix="/api/ipo-uturn", tags=["ipo-uturn"])


@router.get("/scan")
def ipo_uturn_scan(
    min_corr: float = Query(DEFAULT_MIN_CORR, ge=0, le=50, description="% min correction from ATH"),
    max_corr: float = Query(DEFAULT_MAX_CORR, ge=1, le=80, description="% max correction before Broken"),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=200),
    lookback_days: int = Query(DEFAULT_LOOKBACK_DAYS, ge=30, le=730),
    uturn_lookback: int = Query(
        DEFAULT_UTURN_LOOKBACK,
        ge=5,
        le=60,
        description="Sessions to look back for the ≤ATH×0.95 dip",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """Scan recent IPOs for correction / turning / U-turn / broken stages.

    Never raises on empty universe — returns counts and an advisory note.
    """
    if max_corr < min_corr:
        min_corr, max_corr = max_corr, min_corr
    return scan_ipo_uturn(
        db,
        lookback_days=lookback_days,
        min_corr=min_corr,
        max_corr=max_corr,
        limit=limit,
        uturn_lookback=uturn_lookback,
    )
