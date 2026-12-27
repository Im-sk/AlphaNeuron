"""OHLCV backfill API.

Registered in app/main.py.
"""

from __future__ import annotations

import threading
import time
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..services.ohlcv_backfill import (
    DEFAULT_TARGET_START,
    SCOPES,
    backfill_status,
    plan_backfill,
    run_backfill,
)

router = APIRouter(prefix="/api/ohlcv-backfill", tags=["ohlcv-backfill"])

_RUN_LOCK = threading.Lock()
_JOB: dict[str, Any] = {"state": "idle"}


def _check_scope(scope: str) -> None:
    if scope not in SCOPES:
        raise HTTPException(status_code=400, detail=f"scope must be one of {list(SCOPES)}")


@router.get("/status")
def get_status(db: Session = Depends(get_db)):
    return backfill_status(db)


@router.get("/plan")
def get_plan(
    scope: str = Query("ipos"),
    start_date: date = Query(DEFAULT_TARGET_START),
    limit: int = Query(50, ge=0, le=1000),
    db: Session = Depends(get_db),
):
    _check_scope(scope)
    plan = plan_backfill(db, scope=scope, start_date=start_date)
    return {
        "scope": scope,
        "start_date": start_date,
        "total": plan["total"],
        "items": plan["items"][:limit],
    }


def _worker(scope: str, max_symbols: Optional[int], start_date: date) -> None:
    db = SessionLocal()
    try:
        _JOB.update(state="running")
        summary = run_backfill(db, scope=scope, max_symbols=max_symbols, start_date=start_date)
        _JOB.update(state="done", summary=summary, finished_at=time.time())
    except Exception as e:  # noqa: BLE001
        _JOB.update(state="error", error=str(e), finished_at=time.time())
    finally:
        db.close()
        _RUN_LOCK.release()


@router.post("/run")
def post_run(
    scope: str = Query("ipos"),
    max_symbols: Optional[int] = Query(None, ge=1, le=2000),
    start_date: date = Query(DEFAULT_TARGET_START),
):
    _check_scope(scope)
    if not _RUN_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="a backfill run is already in progress")
    _JOB.clear()
    _JOB.update(
        state="starting", scope=scope, max_symbols=max_symbols,
        start_date=start_date.isoformat(), started_at=time.time(),
    )
    try:
        threading.Thread(
            target=_worker, args=(scope, max_symbols, start_date), daemon=True, name="ohlcv-backfill"
        ).start()
    except Exception:
        _RUN_LOCK.release()
        raise
    return {"started": True, "job": dict(_JOB)}


@router.get("/job")
def get_job():
    return dict(_JOB)
