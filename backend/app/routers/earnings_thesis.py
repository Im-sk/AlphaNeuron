"""Earnings thesis tracker API (§23.3).

Registered in app/main.py.
    # db.init_db: from . import models_thesis_tracker  # noqa: F401
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import earnings_thesis as svc

router = APIRouter(prefix="/api/earnings-thesis", tags=["earnings-thesis"])

_METRIC_PATTERN = "^(" + "|".join(svc.METRICS) + ")$"
_PERIOD_PATTERN = r"^(Q[1-4])?FY\d{2}$"


class GuidanceIn(BaseModel):
    metric: str = Field(pattern=_METRIC_PATTERN)
    period: str = Field(min_length=4, max_length=8, pattern=_PERIOD_PATTERN)
    target_value: float = Field(ge=-1e12, le=1e12)
    target_high: Optional[float] = Field(default=None, ge=-1e12, le=1e12)
    weight: int = Field(default=1, ge=1, le=svc.MAX_WEIGHT)
    miss_band: Optional[float] = Field(default=None, ge=0, le=1e12)
    source_note: Optional[str] = Field(default=None, max_length=500)
    source_date: Optional[date] = None
    thesis_note: Optional[str] = Field(default=None, max_length=1000)


class GuidanceUpdate(BaseModel):
    metric: Optional[str] = Field(default=None, pattern=_METRIC_PATTERN)
    period: Optional[str] = Field(default=None, min_length=4, max_length=8, pattern=_PERIOD_PATTERN)
    target_value: Optional[float] = Field(default=None, ge=-1e12, le=1e12)
    target_high: Optional[float] = Field(default=None, ge=-1e12, le=1e12)
    weight: Optional[int] = Field(default=None, ge=1, le=svc.MAX_WEIGHT)
    miss_band: Optional[float] = Field(default=None, ge=0, le=1e12)
    source_note: Optional[str] = Field(default=None, max_length=500)
    source_date: Optional[date] = None
    thesis_note: Optional[str] = Field(default=None, max_length=1000)


class ActualIn(BaseModel):
    value: Optional[float] = Field(default=None, ge=-1e12, le=1e12)  # null clears
    asof: Optional[date] = None
    note: Optional[str] = Field(default=None, max_length=300)


class NoteIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=4000)


def _sym(symbol: str) -> str:
    try:
        return svc.normalize_symbol(symbol)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# Static routes first -------------------------------------------------------

@router.get("/overview")
def overview(accounts: str = Query(default="all", max_length=100), db: Session = Depends(get_db)) -> dict:
    return svc.portfolio_overview(db, accounts)


@router.get("/rules")
def rules() -> dict:
    return svc.RULES


@router.put("/guidance/{item_id}/actual")
def put_actual(item_id: int, body: ActualIn, db: Session = Depends(get_db)) -> dict:
    try:
        item = svc.set_actual(db, item_id, body.value, body.asof, body.note)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if item is None:
        raise HTTPException(status_code=404, detail="Guidance item not found")
    return svc.evaluate_item(db, item)


@router.put("/guidance/{item_id}")
def put_guidance(item_id: int, body: GuidanceUpdate, db: Session = Depends(get_db)) -> dict:
    fields = body.model_dump(exclude_unset=True)
    try:
        item = svc.update_guidance(db, item_id, **fields)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if item is None:
        raise HTTPException(status_code=404, detail="Guidance item not found")
    return svc.evaluate_item(db, item)


@router.delete("/guidance/{item_id}")
def del_guidance(item_id: int, db: Session = Depends(get_db)) -> dict:
    if not svc.delete_guidance(db, item_id):
        raise HTTPException(status_code=404, detail="Guidance item not found")
    return {"deleted": item_id}


# Parametrised routes -------------------------------------------------------

@router.get("/{symbol}")
def company(symbol: str, db: Session = Depends(get_db)) -> dict:
    return svc.evaluate_company(db, _sym(symbol))


@router.post("/{symbol}/guidance")
def post_guidance(symbol: str, body: GuidanceIn, db: Session = Depends(get_db)) -> dict:
    try:
        item = svc.add_guidance(db, _sym(symbol), **body.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return svc.evaluate_item(db, item)


@router.put("/{symbol}/note")
def put_note(symbol: str, body: NoteIn, db: Session = Depends(get_db)) -> dict:
    try:
        return svc.set_note(db, _sym(symbol), body.note)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
