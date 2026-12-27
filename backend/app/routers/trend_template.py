"""Trend Template scanner API — Minervini Stage-2 + near-high + EMA/volume.

Registered in app/main.py.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.trend_template_scanner import scan_trend_template

router = APIRouter(prefix="/api/trend-template", tags=["trend-template"])

ModeQ = Literal["template", "near-high", "ema"]
ScopeQ = Literal["watchlist", "all"]


@router.get("/scan")
def trend_template_scan(
    mode: ModeQ = Query("template", description="template | near-high | ema"),
    min_criteria: int = Query(7, ge=0, le=8, description="Min Stage-2 criteria (template mode)"),
    limit: int = Query(100, ge=1, le=500),
    scope: ScopeQ = Query("watchlist", description="watchlist | all (ohlcv_daily symbols)"),
    db: Session = Depends(get_db),
) -> dict:
    """Scan OHLCV for Minervini Stage-2 template, near-52w-high buckets, or EMA/volume.

    Always returns 200 with counts even when the universe is empty.
    """
    return scan_trend_template(
        db,
        mode=mode,
        min_criteria=min_criteria,
        limit=limit,
        scope=scope,
    )
