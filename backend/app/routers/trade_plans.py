"""CRUD for saved position/exit plans (Feature: Position & exit planner).

Persistence only — sizing/R-multiple math lives in the frontend since it is
pure arithmetic on the stored prices. Data source: local DB (no external API).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import TradePlan
from ..schemas.common import TradePlanCreate, TradePlanRead, TradePlanUpdate

router = APIRouter(prefix="/api/trade-plans", tags=["trade-plans"])


@router.get("", response_model=list[TradePlanRead])
def list_trade_plans(
    include_closed: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[TradePlan]:
    q = select(TradePlan).order_by(TradePlan.updated_at.desc(), TradePlan.id.desc())
    if not include_closed:
        q = q.where(TradePlan.status == "active")
    return db.scalars(q).all()


@router.post("", response_model=TradePlanRead, status_code=status.HTTP_201_CREATED)
def create_trade_plan(payload: TradePlanCreate, db: Session = Depends(get_db)) -> TradePlan:
    symbol = payload.symbol.strip().upper()
    if not symbol:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Symbol is required")
    row = TradePlan(
        symbol=symbol,
        kind=payload.kind,
        entry_price=payload.entry_price,
        stop_price=payload.stop_price,
        target_price=payload.target_price,
        planned_qty=payload.planned_qty,
        risk_pct=payload.risk_pct,
        capital_base=payload.capital_base,
        notes=(payload.notes or "").strip() or None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.patch("/{plan_id}", response_model=TradePlanRead)
def update_trade_plan(
    plan_id: int, payload: TradePlanUpdate, db: Session = Depends(get_db)
) -> TradePlan:
    row = db.get(TradePlan, plan_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Trade plan not found")
    data = payload.model_dump(exclude_unset=True)
    if "notes" in data:
        data["notes"] = (data["notes"] or "").strip() or None
    for field, value in data.items():
        setattr(row, field, value)
    db.commit()
    db.refresh(row)
    return row


@router.delete("/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trade_plan(plan_id: int, db: Session = Depends(get_db)) -> None:
    row = db.get(TradePlan, plan_id)
    if row is None:
        return None
    db.delete(row)
    db.commit()
    return None
