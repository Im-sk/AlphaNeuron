"""Scheduled Kite holdings sync — complements manual Sync from Kite in the UI."""

from __future__ import annotations

import logging
from datetime import datetime, time
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select

from ..config import settings
from ..db import SessionLocal
from ..logging_setup import log_throttled
from ..models import Account
from . import kite_client as kc
from .kite_sync import execute_kite_sync
from .kite_client import KiteClientError

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")


def _in_auto_sync_window(now_ist: datetime) -> bool:
    """Return True when periodic auto-sync should run right now."""
    if not settings.kite_auto_sync_market_hours_only:
        return True
    # Monday=0 ... Sunday=6
    if now_ist.weekday() >= 5:
        return False
    start_t = time(
        hour=settings.kite_auto_sync_start_hour_ist,
        minute=settings.kite_auto_sync_start_minute_ist,
    )
    end_t = time(
        hour=settings.kite_auto_sync_end_hour_ist,
        minute=settings.kite_auto_sync_end_minute_ist,
    )
    current_t = now_ist.time().replace(tzinfo=None)
    if start_t <= end_t:
        return start_t <= current_t <= end_t
    # Safety for misconfigured wrap-around windows (e.g. 22:00 -> 02:00).
    return current_t >= start_t or current_t <= end_t


def _sync_all_kite_accounts(*, context: str) -> dict[str, int]:
    ok = 0
    failed = 0
    attempted = 0

    with SessionLocal() as db:
        accounts = db.scalars(select(Account)).all()
        for acc in accounts:
            if not (acc.kite_access_token or "").strip():
                continue
            if kc.resolve_credentials_for_account(acc) is None:
                continue
            attempted += 1
            try:
                execute_kite_sync(db, acc.id, include_trades=True, scheduled=True)
                from .portfolio import invalidate_summary_cache
                invalidate_summary_cache()
                ok += 1
            except (KiteClientError, ValueError) as e:
                failed += 1
                logger.info(
                    "%s Kite sync skipped/failed for account %s: %s",
                    context,
                    acc.id,
                    e,
                )

    if attempted:
        logger.info(
            "%s Kite sync finished: attempted=%s ok=%s failed=%s",
            context,
            attempted,
            ok,
            failed,
        )
    return {"attempted": attempted, "ok": ok, "failed": failed}


def _safe_sync(context: str) -> dict[str, int]:
    """Run the sync; a network outage (DNS / no connection) is an expected condition, not a crash."""
    try:
        return _sync_all_kite_accounts(context=context)
    except (httpx.TransportError, OSError) as e:
        log_throttled(
            logger, "kite-network", 900, logging.WARNING,
            "%s Kite sync skipped: cannot reach Kite (%s - no internet/DNS?). Will retry on the next run; "
            "this message repeats at most every 15 minutes.", context, type(e).__name__,
        )
        return {"attempted": 0, "ok": 0, "failed": 0, "network_error": 1}


def run_scheduled_kite_sync() -> dict[str, int]:
    """Sync all accounts that have a stored Kite token and app credentials. Best-effort."""
    if not settings.kite_auto_sync_enabled:
        return {"attempted": 0, "ok": 0, "failed": 0}
    if not _in_auto_sync_window(datetime.now(IST)):
        return {"attempted": 0, "ok": 0, "failed": 0}
    return _safe_sync("Scheduled")


def run_eod_kite_sync() -> dict[str, int]:
    """Holdings sync before EOD snapshot — ignores market-hours window."""
    if not settings.kite_auto_sync_enabled:
        return {"attempted": 0, "ok": 0, "failed": 0}
    return _safe_sync("EOD")
