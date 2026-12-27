from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import DataAuditLog
from ..services.audit import data_quality_summary
from ..services.sqlite_maintenance import run_sqlite_maintenance

router = APIRouter(prefix="/api", tags=["audit"])


@router.get("/data-quality/summary", response_model=dict)
def quality_summary(db: Session = Depends(get_db)) -> dict:
    return data_quality_summary(db)


@router.get("/audit/events", response_model=list[dict])
def audit_events(
    symbol: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(DataAuditLog).order_by(DataAuditLog.created_at.desc()).limit(limit)
    if symbol:
        stmt = (
            select(DataAuditLog)
            .where(DataAuditLog.symbol == symbol.strip().upper())
            .order_by(DataAuditLog.created_at.desc())
            .limit(limit)
        )
    rows = db.scalars(stmt).all()
    return [
        {
            "id": r.id,
            "event_type": r.event_type,
            "symbol": r.symbol,
            "source": r.source,
            "severity": r.severity,
            "message": r.message,
            "payload_json": r.payload_json,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/maintenance/sqlite", response_model=dict)
def sqlite_maintenance(vacuum: bool = False) -> dict:
    return run_sqlite_maintenance(vacuum=vacuum)
