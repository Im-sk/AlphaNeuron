"""Scenarios API — D11 growth scenarios + A3 sector ranking.

Wire in main.py with:
    from .routers.scenarios import router as scenarios_router
    app.include_router(scenarios_router)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.growth_scenarios import build_growth_scenarios
from ..services.sector_ranking import build_sector_ranking, build_sector_ranking_for_symbol

router = APIRouter(prefix="/api/scenarios", tags=["scenarios"])


@router.get("/growth/{symbol}")
def growth_scenarios(symbol: str, db: Session = Depends(get_db)) -> dict:
    """D11 — bear/base/bull revenue/EPS/price projections over 5y and 10y."""
    return build_growth_scenarios(db, symbol)


@router.get("/sector-ranking")
def sector_ranking(
    symbols: str | None = Query(
        default=None,
        description="Comma-separated focal symbols; default = all watchlist+holdings",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """A3 — percentile + rank/N vs sector peers on key scores, plus composite."""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    return build_sector_ranking(db, symbols=syms)


@router.get("/sector-ranking/{symbol}")
def sector_ranking_one(symbol: str, db: Session = Depends(get_db)) -> dict:
    """A3 — sector ranking payload focused on one symbol (for UI cards)."""
    return build_sector_ranking_for_symbol(db, symbol)
