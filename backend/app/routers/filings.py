"""Recent company filings of one stock (stored by services/corporate_filings.py)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.corporate_filings import recent_for_symbol

router = APIRouter(prefix="/api/filings", tags=["filings"])


@router.get("/{symbol}")
def stock_filings(symbol: str, db: Session = Depends(get_db)) -> dict:
    return recent_for_symbol(db, symbol)
