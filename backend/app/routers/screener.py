"""Screener.in data refresh API.

Endpoints:
  GET  /api/screener/status   — coverage stats (no refresh triggered)
  POST /api/screener/refresh  — force-refresh fundamentals from Screener for all symbols

Architecture note:
  Screener is Tier-1 in the fundamentals fallback chain (fundamentals.py).
  Data lands in stock_fundamentals with source="screener" or "screener+yahoo".
  This endpoint provides manual + programmatic control over that refresh.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.screener_refresh import get_screener_coverage, refresh_screener_data

router = APIRouter(prefix="/api/screener", tags=["screener"])

_refresh_running = False


@router.get("/status")
def screener_status(db: Session = Depends(get_db)) -> dict:
    """Current Screener coverage — how many symbols have Screener-grade data."""
    return get_screener_coverage(db)


@router.post("/refresh")
def screener_refresh(background_tasks: BackgroundTasks, db: Session = Depends(get_db)) -> dict:
    """Force-refresh fundamentals from Screener for all watchlist + holdings symbols.

    Runs in background so HTTP responds immediately.
    Screener fetches sequentially (~1 req/symbol) — expect 2–5 minutes for 100+ symbols.
    """
    global _refresh_running
    if _refresh_running:
        return {"status": "already_running", "message": "A Screener refresh is already in progress."}

    def _run() -> None:
        global _refresh_running
        _refresh_running = True
        try:
            from ..db import SessionLocal
            with SessionLocal() as bg_db:
                refresh_screener_data(bg_db)
        finally:
            _refresh_running = False

    background_tasks.add_task(_run)
    return {"status": "queued", "message": "Screener refresh started in background. Check /api/screener/status for results."}


@router.get("/refresh/status")
def screener_refresh_status() -> dict:
    """Whether a Screener refresh is currently running."""
    return {"running": _refresh_running}
