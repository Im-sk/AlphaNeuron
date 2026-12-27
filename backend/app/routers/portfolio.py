from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas.common import DeliveryMetricRead, PerformanceSeries, PortfolioDataHealth, PortfolioSummary, WatchlistMetric
from ..services.rerating_service import refresh_rerating_kpis
from ..services.delivery import get_delivery_metrics
from ..services.momentum import get_momentum_for_symbol, get_watchlist_metrics
from ..services.performance import compute_performance
from ..services.portfolio import _resolve_account_ids, compute_summary
from ..services.tradebook import import_tradebook, tradebook_summary
from ..services.portfolio_health import check_portfolio_data_health
from ..services.report_pdf import ReportlabUnavailableError, build_portfolio_summary_pdf
from ..services.nav_daily import backfill_nav_history, rebuild_nav_history
from ..services.snapshot_job import run_nav_reconcile, write_snapshots_for_today

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/summary", response_model=PortfolioSummary)
def portfolio_summary(
    accounts: str | None = Query(default="all"),
    refresh_prices: bool = Query(
        default=False,
        description="Bypass Yahoo price cache and fetch live quotes (slower; uses rate limits).",
    ),
    risk_range: str = Query(
        default="1Y",
        description="Lookback for portfolio β and Jensen α vs NIFTY (1M | 3M | 6M | 1Y).",
    ),
    db: Session = Depends(get_db),
) -> PortfolioSummary:
    return compute_summary(db, accounts, force_price_refresh=refresh_prices, risk_range=risk_range)


@router.post("/tradebook/upload")
async def tradebook_upload(
    background: BackgroundTasks,
    account_id: int = Query(..., description="Account the tradebook belongs to"),
    rebuild: bool = Query(default=True, description="Also rebuild holdings/NAV history (single-account setups)"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Upload a Zerodha Console tradebook CSV (any date range; overlaps are fine).

    The file is saved to data/tradebooks/, then a background job validates every stored
    tradebook against live holdings, backs up the DB, imports the trades and rebuilds the
    holdings + NAV history — no restart or script needed. Poll ``/tradebook/rebuild-status``.
    Multi-account setups (or ``rebuild=false``) only import the trades.
    """
    from ..db import SessionLocal
    from ..models import Account
    from ..services import tradebook_rebuild as tr
    from ..services.tradebook import parse_tradebook_csv

    if db.get(Account, account_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "CSV too large (max 10MB)")
    rows, errors = parse_tradebook_csv(content)
    if not rows:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"message": "No valid trades found", "errors": errors[:5]})

    single_account = db.query(Account).count() == 1
    if not (rebuild and single_account):
        return {"mode": "import_only", **import_tradebook(db, account_id, content)}
    if tr.job_status().get("state") in ("validating", "applying"):
        raise HTTPException(status.HTTP_409_CONFLICT, "A tradebook update is already running")
    path, existed = tr.save_upload(content, file.filename or "tradebook.csv")
    background.add_task(tr.run_upload_job, SessionLocal, path, not existed)
    return {
        "mode": "rebuild", "state": "queued", "file": path.name, "already_uploaded": existed,
        "parsed": len(rows), "first_trade_date": min(r["trade_date"] for r in rows).isoformat(),
        "last_trade_date": max(r["trade_date"] for r in rows).isoformat(),
    }


@router.get("/tradebook/rebuild-status")
def tradebook_rebuild_status() -> dict:
    """State of the last upload job: idle | validating | applying | done | failed."""
    from ..services.tradebook_rebuild import job_status

    st = job_status()
    st.pop("log", None) if st.get("state") == "done" else None
    return st


@router.get("/tradebook/summary")
def tradebook_summary_endpoint(
    accounts: str | None = Query(default="all"),
    db: Session = Depends(get_db),
) -> dict:
    """A1 — lifetime realized P&L (FIFO) and XIRR from the trade ledger."""
    return tradebook_summary(db, _resolve_account_ids(db, accounts))


@router.get("/data-health", response_model=PortfolioDataHealth)
def portfolio_data_health(
    accounts: str | None = Query(default="all"),
    refresh: bool = Query(default=False, description="Bypass performance cache before checks."),
    db: Session = Depends(get_db),
) -> PortfolioDataHealth:
    """Sanity checks for NAV freshness, index continuity, and WTD plausibility."""
    return check_portfolio_data_health(db, accounts or "all", force_refresh=refresh)


@router.get("/performance", response_model=PerformanceSeries)
def portfolio_performance(
    accounts: str | None = Query(default="all"),
    range: str = Query(default="3M", alias="range"),
    db: Session = Depends(get_db),
) -> PerformanceSeries:
    return compute_performance(db, accounts, range)


@router.get("/report/pdf")
def portfolio_report_pdf(
    accounts: str | None = Query(default="all"),
    refresh_prices: bool = Query(
        default=False,
        description="Bypass Yahoo price cache when building the PDF snapshot.",
    ),
    db: Session = Depends(get_db),
) -> Response:
    """PDF built server-side from `compute_summary` via ReportLab.

    Swap `report_pdf.build_portfolio_summary_pdf` for WeasyPrint + Jinja2 if you need
    pixel-perfect HTML/CSS without ReportLab layout code.
    """
    summary = compute_summary(db, accounts, force_price_refresh=refresh_prices)
    try:
        data = build_portfolio_summary_pdf(summary)
    except ReportlabUnavailableError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from e
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="alphaneuron-portfolio-report.pdf"'
        },
    )


@router.post("/nav-reconcile", response_model=dict)
def trigger_nav_reconcile() -> dict:
    """Gap-fill missing EOD NAV rows (lightweight; no Kite sync or full snapshot)."""
    result = run_nav_reconcile()
    return {"status": "ok", **result}


@router.post("/snapshot", response_model=dict)
def trigger_snapshot(
    backfill_nav: bool = Query(
        default=False,
        description="Legacy: backfill old sessions. Not needed for daily tracking.",
    ),
    rebuild_nav: bool = Query(
        default=False,
        description="Legacy: wipe and rebuild NAV history. Use only to fix corrupt data.",
    ),
) -> dict:
    """Manually trigger EOD snapshot + today's daily NAV (same as post-close scheduler)."""
    result = write_snapshots_for_today()
    if rebuild_nav:
        result["nav_rebuilt"] = rebuild_nav_history(max_sessions=120)
    elif backfill_nav:
        result["nav_backfilled"] = backfill_nav_history(max_sessions=120)
    return result


@router.get("/watchlist/metrics", response_model=list[WatchlistMetric])
def watchlist_metrics(
    symbols: str = Query(
        ...,
        description="Comma-separated symbols (e.g. INFY,TCS,HDFCBANK).",
    ),
    refresh_prices: bool = Query(
        default=False,
        description="Bypass quote cache when true (slower; use sparingly).",
    ),
    db: Session = Depends(get_db),
) -> list[WatchlistMetric]:
    raw = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not raw:
        return []
    if len(raw) > 200:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Too many symbols (max 200 per request)."
        )
    return get_watchlist_metrics(db, raw, force_refresh=refresh_prices)


@router.post("/rerating/refresh")
def rerating_refresh(
    background_tasks: BackgroundTasks,
) -> dict:
    """Recompute NMS, EGR, FRGS, Phase, Risk for all watchlist symbols (B1/B2/B3)."""

    def _run_rerating_refresh() -> None:
        from ..db import SessionLocal

        with SessionLocal() as session:
            refresh_rerating_kpis(session)

    background_tasks.add_task(_run_rerating_refresh)
    return {"status": "queued"}


@router.get("/momentum/{symbol}", response_model=WatchlistMetric)
def momentum_for_symbol(
    symbol: str,
    refresh_prices: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> WatchlistMetric:
    try:
        return get_momentum_for_symbol(db, symbol, force_refresh=refresh_prices)
    except ValueError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e


@router.get("/watchlist/delivery-data", response_model=list[DeliveryMetricRead])
def watchlist_delivery_data(
    symbols: str = Query(
        ...,
        description="Comma-separated symbols (e.g. INFY,TCS,HDFCBANK).",
    ),
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[DeliveryMetricRead]:
    raw = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not raw:
        return []
    if len(raw) > 200:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Too many symbols (max 200 per request)."
        )
    return get_delivery_metrics(db, raw, force_refresh=refresh, wait=False)
