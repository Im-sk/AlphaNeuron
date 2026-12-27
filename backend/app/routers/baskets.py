from __future__ import annotations

import threading
import logging
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas.common import BasketDataHealth, BasketPerformanceRequest, BasketPerformanceSeries
from ..services.basket_health import check_basket_data_health
from ..services.basket_service import compute_basket_performance, get_basket_performance_cached

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/baskets", tags=["baskets"])

# Module-level lock so only one refresh runs at a time.
_refresh_lock = threading.Lock()
_refresh_running = False


@router.get("/performance", response_model=BasketPerformanceSeries)
def basket_performance_cached(
    response: Response,
    range: str = Query(default="3M", description="1M | 3M | 6M | 1Y"),
    top_n: int = Query(default=7, ge=1, le=50),
    cadence: str = Query(default="W", description="W (weekly) | 2W (bi-weekly) | M (monthly)"),
    db: Session = Depends(get_db),
) -> BasketPerformanceSeries:
    """Precomputed reshuffling KPI baskets vs NIFTY benchmarks (reads SQLite cache)."""
    # Must not be cached by browsers/proxies — stale JSON kept an old ``cached_at``
    # after manual refresh even though the DB snapshot was rewritten.
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return get_basket_performance_cached(db, range, top_n, cadence)


@router.post("/performance", response_model=BasketPerformanceSeries)
def basket_performance_live(
    body: BasketPerformanceRequest,
    db: Session = Depends(get_db),
) -> BasketPerformanceSeries:
    """On-demand compute from client-supplied scores (debug / legacy)."""
    return compute_basket_performance(db, body)


@router.post("/refresh")
def basket_refresh(background_tasks: BackgroundTasks) -> dict:
    """Manually trigger a full basket cache rebuild (OHLCV + all 24 combinations).

    Returns 409 if a refresh is already in progress so the UI can avoid duplicate calls.
    Runs in the background; the client should poll GET /performance after a short delay.
    """
    global _refresh_running
    if not _refresh_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Basket refresh already in progress.")
    _refresh_running = True
    _refresh_lock.release()

    background_tasks.add_task(_do_refresh)
    return {"status": "refresh_queued"}


@router.get("/refresh/status")
def basket_refresh_status() -> dict:
    """Check whether a basket refresh is currently running."""
    return {"running": _refresh_running}


@router.get("/health", response_model=BasketDataHealth)
def basket_data_health(
    db: Session = Depends(get_db),
    range: str = Query(default="3M", description="Probe range for cadence-distinct check"),
    top_n: int = Query(default=7, ge=1, le=50),
) -> BasketDataHealth:
    """Basket cache completeness, cadence sanity, and benchmark warnings."""
    return check_basket_data_health(db, probe_range=range, probe_top_n=top_n)


def _do_refresh() -> None:
    global _refresh_running
    try:
        from ..services.basket_cache_job import refresh_kpi_basket_cache
        result = refresh_kpi_basket_cache(force=True)
        logger.info("Manual basket refresh complete: %s", result)
    except Exception:
        logger.exception("Manual basket refresh failed")
    finally:
        _refresh_running = False
