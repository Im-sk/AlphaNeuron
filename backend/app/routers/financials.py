"""Financials Results REST API — Yearly & Quarterly Revenue / Profit / Debt (₹ Cr).

GET /api/financials/{symbol}?refresh=false
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.financials_quarterly import get_stock_financials

router = APIRouter(prefix="/api/financials", tags=["financials"])


@router.get("/{symbol}")
def stock_financials(
    symbol: str,
    refresh: bool = Query(False, description="Force fresh fetch from Yahoo Finance"),
    db: Session = Depends(get_db),
) -> dict:
    sym = symbol.strip().upper()
    if not sym:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "symbol required")
    return get_stock_financials(db, sym, force_refresh=refresh)
