"""Quality scores API — Piotroski F-Score, Altman Z, EV/EBITDA (Lane F5).

Registered in app/main.py.

    # db.init_db — import so Base.metadata sees the table:
    from . import models_financials  # noqa: F401

Scheduler snippet (weekly Sunday off-peak — wire in snapshot_job / main scheduler):

    from .services.financials_ingest import ingest_financials

    @safe_job("financials_ingest_weekly")
    def _financials_ingest_weekly() -> None:
        from ..db import SessionLocal
        from ..models import Holding
        from sqlalchemy import select
        with SessionLocal() as db:
            syms = [r[0] for r in db.execute(select(Holding.symbol).distinct()).all()]
            result = ingest_financials(db, syms, max_symbols=40)
        logger.info("financials_ingest weekly: %s", {
            k: result.get(k) for k in (
                "success_count", "fail_count", "elapsed_s", "stopped_early"
            )
        })

    # Sunday ~02:30 IST ≈ Saturday 21:00 UTC
    _scheduler.add_job(
        _financials_ingest_weekly,
        trigger=CronTrigger(
            day_of_week="sun",
            hour=21,
            minute=0,
            timezone="UTC",
        ),
        id="financials_ingest_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
"""

from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..services.financials_ingest import ingest_financials
from ..services.quality_scores import get_quality_scores

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/quality-scores", tags=["quality-scores"])

_ingest_lock = threading.Lock()


def _try_ingest_lock() -> bool:
    return _ingest_lock.acquire(blocking=False)


def _release_ingest_lock() -> None:
    try:
        _ingest_lock.release()
    except RuntimeError:
        pass


@router.post("/ingest")
def quality_scores_ingest(
    background_tasks: BackgroundTasks,
    max_symbols: int = Query(default=30, ge=1, le=80),
    symbols: str | None = Query(
        default=None,
        description="Optional comma-separated symbols; default = distinct holdings",
    ),
    sync: bool = Query(
        default=False,
        description="If true, run inline and return full result; else queue background",
    ),
    db: Session = Depends(get_db),
) -> dict:
    """Ingest Yahoo annual statements for quality-score inputs.

    Module-level lock rejects concurrent ingest runs.
    """
    if symbols:
        sym_list = [p.strip().upper() for p in symbols.split(",") if p.strip()]
    else:
        from sqlalchemy import select

        from ..models import Holding

        sym_list = [
            r[0]
            for r in db.execute(select(Holding.symbol).distinct()).all()
        ]

    if not _try_ingest_lock():
        return {"status": "already_running", "running": True}

    if sync:
        try:
            result = ingest_financials(db, sym_list, max_symbols=max_symbols)
            return {"status": "done", **result}
        finally:
            _release_ingest_lock()

    def _run() -> None:
        try:
            with SessionLocal() as bg_db:
                result = ingest_financials(
                    bg_db, sym_list, max_symbols=max_symbols
                )
            logger.info(
                "quality_scores ingest done: success=%s fail=%s elapsed=%s",
                result.get("success_count"),
                result.get("fail_count"),
                result.get("elapsed_s"),
            )
        except Exception:  # noqa: BLE001
            logger.exception("quality_scores ingest background failed")
        finally:
            _release_ingest_lock()

    background_tasks.add_task(_run)
    return {
        "status": "queued",
        "max_symbols": max_symbols,
        "symbols_count": min(len(sym_list), max_symbols),
        "message": "Financial statement ingest queued in background.",
    }


@router.get("")
def quality_scores_batch(
    symbols: str = Query(..., description="Comma-separated symbols"),
    db: Session = Depends(get_db),
) -> dict:
    """Batch quality scores. ``symbols=RELIANCE,TCS,HDFCBANK``."""
    parts = [p.strip().upper() for p in symbols.split(",") if p.strip()]
    # Cap batch size to keep response snappy
    parts = parts[:40]
    items = [get_quality_scores(db, s) for s in parts]
    return {"symbols": parts, "results": items, "count": len(items)}


@router.get("/{symbol}")
def quality_scores_one(symbol: str, db: Session = Depends(get_db)) -> dict:
    """Piotroski + Altman + EV/EBITDA for one symbol (from stored statements)."""
    return get_quality_scores(db, symbol)
