"""Signal change alerts API.

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import signal_alerts as svc

router = APIRouter(prefix="/api/signal-alerts", tags=["signal-alerts"])


class MarkReadBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    mark_all: bool = False


@router.get("")
def list_signal_alerts(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    items = svc.list_alerts(db, unread_only=unread_only, limit=limit)
    return {"items": items, "count": len(items)}


@router.get("/unread-count")
def signal_alerts_unread_count(db: Session = Depends(get_db)) -> dict:
    return {"count": svc.unread_count(db)}


@router.post("/scan")
def signal_alerts_scan(
    since_hours: int = Query(default=24, ge=1, le=168),
    dry_run: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    return svc.scan_for_alerts(db, since_hours=since_hours, dry_run=dry_run)


@router.post("/mark-read")
def signal_alerts_mark_read(
    body: MarkReadBody,
    db: Session = Depends(get_db),
) -> dict:
    return svc.mark_read(db, body.ids, mark_all=body.mark_all)
