"""Sector rotation API — rolling RS / breadth / RRG quadrants (deterministic).

Registered in app/main.py.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.sector_rotation import (
    build_sector_rotation,
    build_sector_rotation_series,
)

router = APIRouter(prefix="/api/sector-rotation", tags=["sector-rotation"])


@router.get("")
@router.get("/")
def sector_rotation_snapshot(
    windows: str = Query(
        "5,10,20",
        description="Comma-separated session windows, e.g. 5,10,20",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """Rolling sector momentum + RS vs NIFTY + RRG-style quadrants.

    Always 200 with ``data_gaps`` when inputs are thin. Echoes ``methodology``.
    """
    return build_sector_rotation(db, windows=windows)


@router.get("/series")
def sector_rotation_series(
    sector: str = Query(..., min_length=1, description="Sector name"),
    days: int = Query(60, ge=5, le=252, description="Sessions of RS history"),
    window: Optional[int] = Query(
        None,
        ge=1,
        le=120,
        description="Rolling RS window (default primary=20)",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """RS time series for one sector (charting). Static path before any param paths."""
    sec = sector.strip()
    if not sec:
        raise HTTPException(status_code=422, detail="sector is required")
    return build_sector_rotation_series(db, sector=sec, days=days, window=window)
