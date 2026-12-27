"""Event-driven dirty-symbol refresh API (Lane D5).

Registered in app/main.py.

Scheduler snippet (snapshot_job.py — owned elsewhere):

    from .event_refresh import refresh_dirty_symbols as _event_refresh

    @safe_job("event_refresh_dirty")
    def _event_refresh_in_session() -> None:
        from ..db import SessionLocal
        with SessionLocal() as db:
            result = _event_refresh(db, max_symbols=25, dry_run=False)
        logger.info("event_refresh dirty symbols: %s", result.get("totals"))

    # Every 30 min Mon–Fri after morning results window (08:30–18:00 IST)
    _scheduler.add_job(
        _event_refresh_in_session,
        trigger=CronTrigger(
            day_of_week="mon-fri",
            hour="3-12",   # 08:30–18:00 IST ≈ 03:00–12:xx UTC; minute=0/30 below
            minute="0,30",
            timezone="UTC",
        ),
        id="event_refresh_dirty",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..services import event_refresh as svc

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/event-refresh", tags=["event-refresh"])


@router.get("/status")
def event_refresh_status(db: Session = Depends(get_db)) -> dict:
    """Dirty-symbol counts, oldest dirty date, and last run summary."""
    return svc.get_refresh_status(db)


@router.post("/run")
def event_refresh_run(
    background_tasks: BackgroundTasks,
    dry_run: bool = Query(default=True, description="If true, list dirty symbols without refreshing"),
    max_symbols: int = Query(default=25, ge=1, le=100),
    sync: bool = Query(
        default=False,
        description="If true, run inline (useful for dry_run). Else queue in background.",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """Refresh symbols with StockResultsCalendar.needs_refresh=True.

    Concurrent runs are rejected (module-level lock). Prefer dry_run=true first.
    """
    if dry_run or sync:
        if not svc.try_acquire_run_lock():
            return {"status": "already_running", "running": True}
        try:
            return svc.refresh_dirty_symbols(db, max_symbols=max_symbols, dry_run=dry_run)
        finally:
            svc.release_run_lock()

    if not svc.try_acquire_run_lock():
        return {"status": "already_running", "running": True}

    def _run() -> None:
        try:
            with SessionLocal() as bg_db:
                result = svc.refresh_dirty_symbols(
                    bg_db, max_symbols=max_symbols, dry_run=False
                )
            logger.info(
                "event_refresh background done: %s",
                result.get("totals"),
            )
        except Exception:  # noqa: BLE001
            logger.exception("event_refresh background failed")
        finally:
            svc.release_run_lock()

    background_tasks.add_task(_run)
    return {
        "status": "queued",
        "dry_run": False,
        "max_symbols": max_symbols,
        "message": "Event refresh queued in background.",
    }
