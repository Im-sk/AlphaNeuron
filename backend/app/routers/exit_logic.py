"""Exit Logic API — thesis-break / Approaching Exit framework (§21).

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.exit_logic import evaluate_portfolio_exit, evaluate_symbol_exit

router = APIRouter(prefix="/api/exit-logic", tags=["exit-logic"])


@router.get("")
def exit_logic_portfolio(
    accounts: str | None = Query(
        default="all",
        description="Account ids comma-separated, or 'all' (same as portfolio)",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """All current holdings sorted by exit severity. Never raises."""
    return evaluate_portfolio_exit(db, accounts or "all")


@router.get("/{symbol}")
def exit_logic_symbol(symbol: str, db: Session = Depends(get_db)) -> dict:
    """Thesis-break exit evaluation for one symbol. Never raises."""
    return evaluate_symbol_exit(db, symbol, accounts_param="all")
