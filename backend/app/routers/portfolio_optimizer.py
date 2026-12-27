"""Portfolio Optimizer API — D1–D10 (no OHLC)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas.common import (
    PortfolioOptimizerAnalysis,
    PortfolioOptimizerSettingsRead,
    PortfolioOptimizerSettingsUpdate,
)
from ..services import portfolio_optimizer as svc

router = APIRouter(prefix="/api/portfolio-optimizer", tags=["portfolio-optimizer"])


@router.get("/analysis", response_model=PortfolioOptimizerAnalysis)
def portfolio_optimizer_analysis(
    accounts: str = Query(default="all"),
    db: Session = Depends(get_db),
) -> PortfolioOptimizerAnalysis:
    """Full portfolio analysis: scores, rankings, next ₹1, replacements, transitions."""
    return svc.analyze_portfolio(db, accounts)


@router.get("/settings", response_model=PortfolioOptimizerSettingsRead)
def get_optimizer_settings(
    accounts: str = Query(default="all"),
    db: Session = Depends(get_db),
) -> PortfolioOptimizerSettingsRead:
    row = svc.get_settings(db, accounts)
    return PortfolioOptimizerSettingsRead(
        account_scope=row.account_scope,
        target_holdings=row.target_holdings,
        max_position_pct=svc.effective_max_position_pct(row),
        max_position_pct_is_custom=row.max_position_pct is not None,
        updated_at=row.updated_at,
    )


@router.put("/settings", response_model=PortfolioOptimizerSettingsRead)
def update_optimizer_settings(
    body: PortfolioOptimizerSettingsUpdate,
    accounts: str = Query(default="all"),
    db: Session = Depends(get_db),
) -> PortfolioOptimizerSettingsRead:
    row = svc.update_settings(
        db,
        accounts_param=accounts,
        target_holdings=body.target_holdings,
        max_position_pct=body.max_position_pct,
        reset_max_position_pct=body.reset_max_position_pct,
    )
    return PortfolioOptimizerSettingsRead(
        account_scope=row.account_scope,
        target_holdings=row.target_holdings,
        max_position_pct=svc.effective_max_position_pct(row),
        max_position_pct_is_custom=row.max_position_pct is not None,
        updated_at=row.updated_at,
    )


@router.get("/transitions")
def optimizer_transitions(
    accounts: str = Query(default="all"),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Recent HOLD→ACCUMULATE / CONSOLIDATE state transitions."""
    return svc.get_recent_transitions(db, accounts, limit=limit)


@router.get("/history/{symbol}")
def optimizer_score_history(
    symbol: str,
    accounts: str = Query(default="all"),
    limit: int = Query(default=90, ge=1, le=365),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Daily score history for one holding."""
    return svc.get_score_history(db, symbol, accounts, limit=limit)
