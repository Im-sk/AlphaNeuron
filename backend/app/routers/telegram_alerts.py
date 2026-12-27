"""Telegram alerts API (server-side; secrets never returned).

Lead integration:

    from .routers import telegram_alerts
    app.include_router(telegram_alerts.router)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import telegram_notifier as svc
from ..services.corporate_filings import notify_filings, preview_recent_filings
from ..services.scanner_digest import notify_scanner_digest

router = APIRouter(prefix="/api/telegram-alerts", tags=["telegram-alerts"])


@router.get("/status")
def telegram_status() -> dict:
    return svc.status()


@router.post("/notify")
def telegram_notify(
    dry_run: bool = Query(default=True),
    include_digest: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    return svc.notify_new_alerts(db, dry_run=dry_run, include_digest=include_digest)


@router.post("/send-now")
def telegram_send_now(db: Session = Depends(get_db)) -> dict:
    """Send the latest real scanner digest on demand."""
    # Manual send: never overwrite the scheduled digest's new/dropped baseline.
    return notify_scanner_digest(db, dry_run=False, mode="evening", save_baseline=False)


@router.get("/data-check")
def scanner_data_check(
    heal: bool = Query(default=False, description="Re-fetch stale/partial candles before checking"),
    db: Session = Depends(get_db),
) -> dict:
    """Automatic scanner input checks (also run every evening in eod_pipeline)."""
    from ..services.scanner_data_guard import run_scanner_data_guard

    return run_scanner_data_guard(db, heal=heal)


@router.post("/scanner-digest")
def telegram_scanner_digest(
    dry_run: bool = Query(default=True),
    mode: str = Query(default="evening", pattern="^(evening|morning)$"),
    db: Session = Depends(get_db),
) -> dict:
    return notify_scanner_digest(db, dry_run=dry_run, mode=mode)


@router.post("/filings")
def telegram_filings(
    dry_run: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict:
    """"Latest corporate movements" message (preview by default)."""
    return notify_filings(db, dry_run=dry_run)


@router.get("/filings/preview")
def telegram_filings_preview(
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict:
    """Fast read-only preview of pending & recently stored corporate filings."""
    return preview_recent_filings(db, limit=limit)


@router.post("/test")
def telegram_test() -> dict:
    res = svc.send_test_message()
    return {"ok": bool(res.get("ok")), "error": res.get("error"), "configured": svc.is_configured()}
