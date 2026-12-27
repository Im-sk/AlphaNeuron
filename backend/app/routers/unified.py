"""Stock unified snapshot API.

GET  /api/stock/unified/{symbol}  — full unified row for one symbol
GET  /api/stock/unified           — all symbols (paginated, optional sector filter)
POST /api/stock/unified/refresh   — rebuild entire snapshot table (background)

This is the downstream table — the single source of truth for all features.
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import StockUnifiedSnapshot
from ..services.unified_snapshot import build_unified_snapshot, get_unified
from ..services.whats_changed import get_recent_changes

router = APIRouter(prefix="/api/stock/unified", tags=["unified"])

_rebuild_running = False


@router.get("/refresh/status")
def rebuild_status() -> dict:
    return {"running": _rebuild_running}


@router.post("/refresh")
def trigger_rebuild(background_tasks: BackgroundTasks, db: Session = Depends(get_db)) -> dict:
    """Rebuild stock_unified_snapshot for all symbols in background (~30s)."""
    global _rebuild_running
    if _rebuild_running:
        return {"status": "already_running"}

    def _run() -> None:
        global _rebuild_running
        _rebuild_running = True
        try:
            from ..db import SessionLocal
            with SessionLocal() as bg_db:
                build_unified_snapshot(bg_db)
        finally:
            _rebuild_running = False

    background_tasks.add_task(_run)
    return {"status": "queued", "message": "Rebuilding stock_unified_snapshot in background."}


@router.get("/changes/recent")
def recent_changes(
    days: int = Query(default=30, ge=1, le=365),
    symbols: str = Query(default=None, description="Comma-separated symbols"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    """D12 — What's Changed: material GV/MPS/NMS/Phase moves per stock."""
    syms = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    items = get_recent_changes(db, days=days, symbols=syms, limit=limit)
    return {"count": len(items), "items": items}


@router.get("/{symbol}")
def get_symbol_unified(symbol: str, db: Session = Depends(get_db)) -> dict:
    """Full unified data for one symbol."""
    row = get_unified(db, symbol)
    if row is None:
        return {"error": f"No unified data for {symbol.upper()} — run /api/stock/unified/refresh first."}
    return {
        col: getattr(row, col)
        for col in StockUnifiedSnapshot.__table__.columns.keys()
    }


@router.get("")
def list_unified(
    sector: str = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    """All unified snapshots, optionally filtered by sector."""
    q = select(StockUnifiedSnapshot)
    if sector:
        q = q.where(StockUnifiedSnapshot.sector == sector)
    rows = db.scalars(q.limit(limit)).all()
    return {
        "count": len(rows),
        "symbols": [
            {col: getattr(r, col) for col in StockUnifiedSnapshot.__table__.columns.keys()}
            for r in rows
        ],
    }
