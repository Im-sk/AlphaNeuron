from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas.common import FundamentalsRead
from datetime import datetime, timezone
from ..services.fundamentals import get_fundamentals_read, refill_data_gaps, refresh_stale_fundamentals
from ..services.snapshot_job import trigger_data_refresh
from ..services.symbols import plain_symbol

router = APIRouter(prefix="/api/fundamentals", tags=["fundamentals"])

# This endpoint is the "hook" for future AI agents or NSE feed integrations.
# When a stock publishes new results → call this → marks it dirty → next refresh picks it up.
# No external API called here — purely DB state change.


@router.post("/mark-results/{symbol}")
def mark_results_published(
    symbol: str,
    quarter: str = Query(default=None, description="Quarter label e.g. Q1FY27"),
    db: Session = Depends(get_db),
) -> dict:
    """Mark a stock as having new results — triggers refresh on next scheduled run.

    This is the 'dirty flag' hook for event-driven refresh.
    Call this when:
    - A company publishes quarterly/annual results
    - An AI agent detects a new earnings announcement
    - You manually know results are out for a stock

    The next fundamentals refresh job (every 6h) will pick it up and refresh.
    No external API is called here — this is a pure DB state change.
    """
    from datetime import date as _date
    from ..models import StockResultsCalendar
    sym = plain_symbol(symbol)
    now = datetime.now(timezone.utc)
    row = db.get(StockResultsCalendar, sym)
    if row is None:
        row = StockResultsCalendar(symbol=sym)
        db.add(row)
    row.needs_refresh = True
    row.results_date = _date.today()
    row.latest_quarter = quarter
    row.results_type = "quarterly"
    row.updated_at = now
    db.commit()
    return {"status": "marked", "symbol": sym, "quarter": quarter, "will_refresh": "next 6h job"}


@router.post("/mark-results/bulk")
def mark_results_bulk(
    symbols: list[str],
    quarter: str = Query(default=None),
    db: Session = Depends(get_db),
) -> dict:
    """Mark multiple stocks dirty at once — for batch event processing."""
    from datetime import date as _date
    from ..models import StockResultsCalendar
    now = datetime.now(timezone.utc)
    marked = 0
    for symbol in symbols[:200]:
        sym = plain_symbol(symbol)
        row = db.get(StockResultsCalendar, sym)
        if row is None:
            row = StockResultsCalendar(symbol=sym)
            db.add(row)
        row.needs_refresh = True
        row.results_date = _date.today()
        row.latest_quarter = quarter
        row.results_type = "quarterly"
        row.updated_at = now
        marked += 1
    db.commit()
    return {"status": "marked", "count": marked, "quarter": quarter}


@router.get("", response_model=list[FundamentalsRead])
def fundamentals_batch(
    symbols: str = Query(..., description="Comma-separated symbols"),
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[FundamentalsRead]:
    raw = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not raw:
        return []
    if len(raw) > 200:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Too many symbols (max 200)")
    return get_fundamentals_read(db, raw, force_refresh=refresh)


@router.get("/{symbol}", response_model=FundamentalsRead)
def fundamentals_symbol(
    symbol: str,
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> FundamentalsRead:
    rows = get_fundamentals_read(db, [symbol], force_refresh=refresh)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fundamentals not found")
    return rows[0]


@router.post("/admin/refresh", summary="Manually trigger full fundamentals refresh + gap-fill")
def manual_data_refresh() -> dict:
    """Trigger an immediate refresh of all stale fundamentals and fill data gaps.

    Runs the same pipeline as the scheduled 6-hour job: tries all sources in
    quality order (Screener → Fincrux → Tickertape → Yahoo) and saves the best
    values per field to the database.

    Returns a summary of how many symbols were attempted and how many gaps were filled.
    """
    result = trigger_data_refresh()
    return result


@router.post("/results-calendar/sync")
def sync_results_calendar_now(
    lookback_days: int = Query(default=3, description="Mark results from meetings in the last N days as dirty"),
    db: Session = Depends(get_db),
) -> dict:
    """Sync NSE results calendar → mark recently-reported symbols dirty.

    Fetches NSE's board-meeting event calendar, identifies Financial Results meetings
    from the last `lookback_days` days, and sets needs_refresh=True in
    StockResultsCalendar so the next fundamentals job re-fetches those stocks.
    """
    from ..services.results_calendar import sync_results_calendar
    return sync_results_calendar(db, lookback_days=lookback_days)


@router.get("/results-calendar/upcoming")
def get_upcoming_results(
    watchlist_only: bool = Query(default=True, description="Only show watchlist + holdings symbols"),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Upcoming quarterly results for watchlist / all NSE-listed companies.

    Returns board meetings scheduled for the next 30 days where purpose = Financial Results.
    Use watchlist_only=true to filter to symbols you track.
    """
    from ..services.results_calendar import get_upcoming_results as _get
    return _get(db, watchlist_only=watchlist_only, wait=False)


@router.get("/results-calendar/status")
def results_calendar_status(db: Session = Depends(get_db)) -> dict:
    """How many symbols are currently marked needs_refresh + when they were last synced."""
    from ..models import StockResultsCalendar as SRC
    from sqlalchemy import func as sqlfunc
    total = db.scalar(select(sqlfunc.count()).select_from(SRC)) or 0
    needs_refresh = db.scalar(select(sqlfunc.count()).select_from(SRC).where(SRC.needs_refresh == True)) or 0
    last_sync = db.scalar(select(sqlfunc.max(SRC.last_checked_at)))
    recent = db.scalars(
        select(SRC)
        .where(SRC.needs_refresh == True)
        .order_by(SRC.results_date.desc())
        .limit(10)
    ).all()
    return {
        "total_tracked": total,
        "pending_refresh": needs_refresh,
        "last_synced": last_sync.isoformat() if last_sync else None,
        "pending_symbols": [
            {"symbol": r.symbol, "quarter": r.latest_quarter, "date": r.results_date.isoformat() if r.results_date else None}
            for r in recent
        ],
    }
@router.post("/admin/gap-fill")
def manual_gap_fill() -> dict:
    """Re-fetch fundamentals only for stocks with null ROCE / ROE / growth / OPM.

    Useful for targeted retries without running a full refresh of all symbols.
    """
    result = refill_data_gaps(limit=500)
    return {"status": "ok", "gap_fill": result}
