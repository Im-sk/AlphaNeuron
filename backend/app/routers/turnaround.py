"""Turnaround / Re-rating detector API (rule-based, no AI).

Registered in app/main.py.

Analyze tab entry (AnalyzePage.tsx — lead wires later):

    // SECTIONS
    { id: "turnaround", label: "Turnaround" }
    // JSX
    {section === "turnaround" && <TurnaroundScanner alwaysOpen />}
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.turnaround_detector import (
    DEFAULT_LIMIT,
    DEFAULT_MIN_SCORE,
    get_turnaround_symbol,
    scan_turnaround,
)

router = APIRouter(prefix="/api/turnaround", tags=["turnaround"])


@router.get("/scan")
def turnaround_scan(
    min_score: int = Query(DEFAULT_MIN_SCORE, ge=0, le=100),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=200),
    symbols: Optional[str] = Query(
        None,
        description="Optional comma-separated symbol override (else watchlist∪holdings)",
    ),
    include_no_signal: bool = Query(False),
    db: Session = Depends(get_db),
) -> dict:
    """Scan universe for turnaround / re-rating stages.

    Always returns 200 with ``rules``, ``by_stage``, and ``data`` gaps reflected
    in per-candidate ``missing_criteria`` / ``confidence``. Never writes.
    """
    sym_list = None
    if symbols:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    return scan_turnaround(
        db,
        symbols=sym_list,
        min_score=min_score,
        limit=limit,
        include_no_signal=include_no_signal,
    )


@router.get("/{symbol}")
def turnaround_symbol(symbol: str, db: Session = Depends(get_db)) -> dict:
    """Full criteria breakdown for one symbol (includes ``rules`` + ``all_criteria``)."""
    plain = symbol.strip().upper()
    if not plain:
        raise HTTPException(status_code=400, detail="symbol required")
    return get_turnaround_symbol(db, plain)
