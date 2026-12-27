from __future__ import annotations

import logging
import threading
import traceback
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

# Make backend/.env visible to os.getenv (services such as telegram_notifier read
# os.environ directly; pydantic-settings only populates the Settings object).
# Absolute path so it does not depend on the process cwd; real env wins.
from pathlib import Path as _Path  # noqa: E402

from dotenv import load_dotenv as _load_dotenv  # noqa: E402

_load_dotenv(_Path(__file__).resolve().parent.parent / ".env", override=False)

from .auth_middleware import AppAuthMiddleware
from .config import settings
from .db import get_db, init_db
from .routers import (
    accounts,
    ai,
    audit,
    auth,
    basket_aggregates,
    baskets,
    canon_score,
    chart,
    decision_history,
    earnings_thesis,
    event_refresh,
    exit_logic,
    explain,
    financials,
    fundamentals,
    ipo,
    ipo_uturn,
    kite,
    market,
    multibagger,
    ohlcv_backfill,
    pie_config,
    portfolio,
    portfolio_alerts,
    portfolio_fundamentals,
    portfolio_optimizer,
    signal_track,
    analyst_view,
    quality_scores,
    realized_pnl,
    recommendation_log,
    regime,
    scenarios,
    screener,
    sector_backfill,
    sector_rotation,
    shareholding,
    system,
    signal_alerts,
    signal_timeline,
    similar_stocks,
    tax_report,
    telegram_alerts,
    filings,
    trade_plans,
    trend_template,
    turnaround,
    unified,
    watchlist,
    watchlist_health,
)
from .services.nav_daily import reconcile_missed_eod_on_startup
from .services.snapshot_job import start_scheduler, stop_scheduler

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Maintenance middleware
# ---------------------------------------------------------------------------

class MaintenanceMiddleware(BaseHTTPMiddleware):
    """Return HTTP 503 for all routes except /api/health when MAINTENANCE_MODE=true.

    Toggle via env var:  MAINTENANCE_MODE=true uvicorn ...
    or at runtime by mutating settings.maintenance_mode.
    """

    _EXEMPT = {"/api/health"}

    async def dispatch(self, request: Request, call_next):
        if settings.maintenance_mode and request.url.path not in self._EXEMPT:
            return JSONResponse(
                status_code=503,
                content={
                    "maintenance": True,
                    "message": settings.maintenance_message,
                    "detail": "Service temporarily unavailable — maintenance in progress.",
                },
            )
        return await call_next(request)


def _startup_nav_reconcile() -> None:
    """Fill missed EOD NAV sessions in the background (never blocks startup)."""
    try:
        result = reconcile_missed_eod_on_startup()
        logger.info("Startup NAV reconcile finished: %s", result)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Startup NAV reconcile failed (non-fatal): %s", exc)


def _startup_warmup() -> None:
    """Pre-warm momentum scores + prices for all watchlist/holding symbols.

    Runs once in a background thread on server start so the first page load
    hits a warm cache instead of triggering on-demand computation.
    """
    try:
        from .services.momentum import refresh_cached_momentum_batch
        result = refresh_cached_momentum_batch()
        logger.info(
            "Startup warm-up complete: %d symbols refreshed.",
            result.get("updated", 0),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Startup warm-up failed (non-fatal): %s", exc)


from .logging_setup import setup_logging  # noqa: E402

setup_logging()  # console (concise) + backend/logs/alphaneuron.log (full tracebacks)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # Missed-day NAV catch-up can take minutes after a long gap (one Yahoo history call per
    # session), so it must not block the server from listening: run it in the background.
    threading.Thread(
        target=_startup_nav_reconcile, daemon=True, name="startup-nav-reconcile"
    ).start()
    start_scheduler()
    threading.Thread(target=_startup_warmup, daemon=True, name="startup-warmup").start()
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

# ── Global error handlers (structured JSON, slow-request logging) ────────────
from .errors import register_handlers  # noqa: E402
register_handlers(app)

# ── Middleware stack (last-added = outermost) ────────────────────────────────
# 1. CORS — must be outermost so pre-flight OPTIONS get CORS headers even on 503
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# 2. Maintenance — intercepts before auth so 503 is returned cleanly
app.add_middleware(MaintenanceMiddleware)
# 3. Auth — runs last (innermost), only reached when not in maintenance
app.add_middleware(AppAuthMiddleware)


# ── Global exception handler ─────────────────────────────────────────────────
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch any unhandled server error so clients always receive structured JSON.

    Returns HTTP 500 with a machine-readable body instead of an empty/HTML response.
    The full traceback is logged server-side only (never leaked to clients).
    """
    tb = traceback.format_exc()
    logger.error(
        "Unhandled exception on %s %s\n%s",
        request.method,
        request.url.path,
        tb,
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "internal_server_error",
            "message": "An unexpected error occurred. Please try again or contact support.",
            "path": request.url.path,
        },
    )


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "maintenance" if settings.maintenance_mode else "ok",
        "app": settings.app_name,
        "maintenance": settings.maintenance_mode,
        "message": settings.maintenance_message if settings.maintenance_mode else None,
    }


@app.get("/api/health/detailed")
def health_detailed(db=Depends(get_db)) -> dict:
    """Detailed health check — shows which data sources are live and data coverage stats."""
    from .services.nse_data import get_nse_listed_symbols
    from .services.symbol_cleanup import get_delisted_in_watchlist
    from .models import (
        WatchlistItem, StockFundamentals, StockMomentum, StockUnifiedSnapshot, ReratingKpi
    )
    from sqlalchemy import func, select as sa_select

    checks: dict = {}

    # NSE master reachability
    try:
        nse = get_nse_listed_symbols()
        checks["nse_master"] = {"ok": bool(nse), "count": len(nse) if nse else 0}
    except Exception as e:
        checks["nse_master"] = {"ok": False, "error": str(e)}

    # DB coverage
    for label, model in (
        ("watchlist", WatchlistItem),
        ("fundamentals", StockFundamentals),
        ("momentum", StockMomentum),
        ("unified_snapshot", StockUnifiedSnapshot),
        ("rerating_kpi", ReratingKpi),
    ):
        try:
            count = db.scalar(sa_select(func.count()).select_from(model))
            checks[label] = {"ok": True, "rows": count}
        except Exception as e:
            checks[label] = {"ok": False, "error": str(e)}

    # Delisted in watchlist
    try:
        delisted = get_delisted_in_watchlist(db)
        checks["delisted_in_watchlist"] = {"count": len(delisted), "symbols": [d["symbol"] for d in delisted]}
    except Exception as e:
        checks["delisted_in_watchlist"] = {"error": str(e)}

    overall = all(v.get("ok", True) for v in checks.values() if isinstance(v, dict))

    # Circuit breaker statuses — shows which external sources are currently blocked
    from .errors import all_breaker_statuses
    breakers = all_breaker_statuses()
    open_breakers = [b for b in breakers if b["state"] in ("open", "half-open")]
    checks["circuit_breakers"] = {
        "all": breakers,
        "open_count": len(open_breakers),
        "open": [b["name"] for b in open_breakers],
    }
    if open_breakers:
        overall = False  # degraded when any source is tripped

    return {"status": "ok" if overall else "degraded", "checks": checks}


app.include_router(auth.router)
app.include_router(filings.router)
app.include_router(audit.router)
app.include_router(accounts.router)
app.include_router(kite.router)
app.include_router(fundamentals.router)
app.include_router(financials.router)
app.include_router(portfolio.router)
app.include_router(baskets.router)
app.include_router(market.router)
app.include_router(chart.router)
app.include_router(shareholding.router)
app.include_router(watchlist.router)
app.include_router(ipo.router)
app.include_router(multibagger.router)
app.include_router(trade_plans.router)
app.include_router(portfolio_optimizer.router)
app.include_router(screener.router)
app.include_router(unified.router)
app.include_router(scenarios.router)
app.include_router(regime.router)
app.include_router(decision_history.router)
app.include_router(exit_logic.router)
app.include_router(explain.router)
app.include_router(event_refresh.router)
app.include_router(pie_config.router)
app.include_router(signal_timeline.router)
app.include_router(signal_alerts.router)
app.include_router(portfolio_fundamentals.router)
app.include_router(ipo_uturn.router)
app.include_router(quality_scores.router)
app.include_router(basket_aggregates.router)
app.include_router(watchlist_health.router)
app.include_router(similar_stocks.router)
app.include_router(sector_rotation.router)
app.include_router(realized_pnl.router)
app.include_router(tax_report.router)
app.include_router(canon_score.router)
app.include_router(portfolio_alerts.router)
app.include_router(trend_template.router)
app.include_router(turnaround.router)
app.include_router(recommendation_log.router)
app.include_router(ohlcv_backfill.router)
app.include_router(sector_backfill.router)
app.include_router(telegram_alerts.router)
app.include_router(earnings_thesis.router)
app.include_router(ai.router)
app.include_router(system.router)
app.include_router(signal_track.router)
app.include_router(analyst_view.router)
