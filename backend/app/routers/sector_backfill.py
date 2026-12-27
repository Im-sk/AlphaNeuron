"""Sector backfill API.

  GET  /api/sector-backfill/status            — sector coverage of ohlcv symbols
  POST /api/sector-backfill/run?max_symbols=  — background backfill (single-flight lock)
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..services import sector_backfill as svc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/sector-backfill", tags=["sector-backfill"])

_last_summary: dict | None = None


@router.get("/status")
def sector_backfill_status(db: Session = Depends(get_db)) -> dict:
    out = svc.coverage_status(db)
    out["running"] = svc.RUN_LOCK.locked()
    out["last_run"] = _last_summary
    return out


@router.post("/run")
def sector_backfill_run(
    background_tasks: BackgroundTasks,
    max_symbols: int = Query(400, ge=1, le=2000),
) -> dict:
    if svc.RUN_LOCK.locked():
        return {"status": "already_running"}

    def _job() -> None:
        global _last_summary
        if not svc.RUN_LOCK.acquire(blocking=False):
            return
        try:
            with SessionLocal() as bg:
                _last_summary = svc.backfill_sectors(bg, max_symbols=max_symbols)
        except Exception:  # noqa: BLE001
            logger.exception("sector backfill job failed")
        finally:
            svc.RUN_LOCK.release()

    background_tasks.add_task(_job)
    return {"status": "queued", "max_symbols": max_symbols}
