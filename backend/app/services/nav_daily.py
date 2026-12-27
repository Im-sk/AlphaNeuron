"""EOD NAV snapshots (mutual-fund style) — written after market close."""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import Account, Holding, PortfolioNavDaily
from .holdings_snapshot import (
    snapshot_invested,
    copy_holdings_snapshot_forward,
    holdings_snapshot_covers,
    latest_holdings_snapshot_date,
    load_frozen_holdings,
    seed_holdings_snapshots_from_live,
)
from .performance import (
    _aggregate_holdings_qty,
    compute_session_price_return,
    nav_scope_key,
)

logger = logging.getLogger(__name__)

# One NAV reconcile at a time (startup background run vs scheduled run).
_RECONCILE_LOCK = threading.Lock()
IST = ZoneInfo("Asia/Kolkata")

# Single-day portfolio return above this (e.g. bad holiday data) → ignore stored NAV.
MAX_SANE_DAILY_RETURN_PCT = 12.0


def _prev_session(d: date) -> date:
    p = d - timedelta(days=1)
    while p.weekday() >= 5:
        p -= timedelta(days=1)
    return p


def _next_session(d: date) -> date:
    n = d + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n


def _sessions_from_last_stored(last_date: date, through: date) -> list[date]:
    """Trading days after ``last_date`` through ``through`` (inclusive)."""
    out: list[date] = []
    d = last_date
    while True:
        nxt = _next_session(d)
        if nxt > through:
            break
        out.append(nxt)
        d = nxt
    return out


def _latest_nav_row(
    db: Session, scope_key: str, before: Optional[date] = None
) -> Optional[PortfolioNavDaily]:
    q = select(PortfolioNavDaily).where(PortfolioNavDaily.account_scope == scope_key)
    if before is not None:
        q = q.where(PortfolioNavDaily.nav_date < before)
    return db.scalar(q.order_by(PortfolioNavDaily.nav_date.desc()).limit(1))


def _scopes_to_write(db: Session) -> list[tuple[str, list[int]]]:
    """Every account alone plus combined ``all`` when multiple accounts exist."""
    all_ids = [a.id for a in db.scalars(select(Account)).all()]
    scopes: list[tuple[str, list[int]]] = []
    for aid in all_ids:
        scopes.append((str(aid), [aid]))
    if len(all_ids) > 1:
        scopes.append(("all", all_ids))
    elif len(all_ids) == 1:
        scopes.append(("all", all_ids))
    return scopes


def _eod_through_date() -> date:
    """Last session date we should have NAV for (yesterday until after snapshot time)."""
    today = date.today()
    if today.weekday() >= 5:
        return _prev_session(today)
    now_ist = datetime.now(IST)
    after_snapshot = now_ist.hour > settings.snapshot_hour_ist or (
        now_ist.hour == settings.snapshot_hour_ist
        and now_ist.minute >= settings.snapshot_minute_ist
    )
    if after_snapshot:
        return today
    return _prev_session(today)


def write_nav_for_scope(
    db: Session,
    account_ids: list[int],
    scope_key: str,
    nav_date: date,
    *,
    gap_fill: Optional[bool] = None,
) -> bool:
    """Chain one EOD NAV row from the prior session (MF-style compounding)."""
    if not account_ids:
        return False

    if gap_fill is None:
        gap_fill = not holdings_snapshot_covers(db, account_ids, nav_date)

    prev_date = _prev_session(nav_date)
    prev_row = db.scalar(
        select(PortfolioNavDaily)
        .where(
            PortfolioNavDaily.account_scope == scope_key,
            PortfolioNavDaily.nav_date == prev_date,
        )
        .limit(1)
    )
    anchor_date = prev_date
    if prev_row is None:
        last_row = _latest_nav_row(db, scope_key, before=nav_date)
        if last_row is not None:
            prev_row = last_row
            anchor_date = last_row.nav_date
            prev_date = last_row.nav_date

    frozen_qty: Optional[dict[str, float]] = None
    frozen_exchange: Optional[dict[str, str]] = None
    snap_anchor: Optional[date] = None
    if gap_fill:
        snap_anchor = latest_holdings_snapshot_date(db, account_ids, anchor_date)
        frozen_qty, frozen_exchange = load_frozen_holdings(
            db, account_ids, anchor_date
        )
        if not frozen_qty:
            frozen_qty = _aggregate_holdings_qty(db, account_ids)
            for h in db.scalars(
                select(Holding).where(Holding.account_id.in_(account_ids))
            ).all():
                if h.exchange:
                    frozen_exchange = frozen_exchange or {}
                    frozen_exchange[h.symbol] = str(h.exchange)

    port_r, nifty_r, mtm, method = compute_session_price_return(
        db,
        account_ids,
        nav_date,
        prev_date,
        frozen_qty=frozen_qty if gap_fill else None,
        frozen_exchange=frozen_exchange if gap_fill else None,
    )
    if port_r is None and mtm <= 0:
        return False

    base_port = float(prev_row.portfolio_nav) if prev_row else 100.0
    base_nifty = float(prev_row.nifty_nav) if prev_row else 100.0
    port_r = port_r if port_r is not None else 0.0
    nifty_r = nifty_r if nifty_r is not None else 0.0

    if abs(port_r * 100.0) > MAX_SANE_DAILY_RETURN_PCT:
        logger.warning(
            "Skip NAV %s scope=%s: daily return %.2f%% exceeds sanity cap",
            nav_date,
            scope_key,
            port_r * 100.0,
        )
        return False

    portfolio_nav = round(base_port * (1.0 + port_r), 6)
    nifty_nav = round(base_nifty * (1.0 + nifty_r), 6)

    existing = db.scalar(
        select(PortfolioNavDaily).where(
            PortfolioNavDaily.account_scope == scope_key,
            PortfolioNavDaily.nav_date == nav_date,
        )
    )
    if existing is None:
        existing = PortfolioNavDaily(account_scope=scope_key, nav_date=nav_date)
        db.add(existing)

    existing.portfolio_nav = portfolio_nav
    existing.nifty_nav = nifty_nav
    existing.daily_return_pct = round(port_r * 100.0, 4)
    existing.nifty_daily_return_pct = round(nifty_r * 100.0, 4)
    existing.holdings_mtm = round(mtm, 2)
    existing.return_method = method
    db.flush()

    if gap_fill and snap_anchor and snap_anchor != nav_date:
        copy_holdings_snapshot_forward(db, account_ids, snap_anchor, nav_date)

    invested = snapshot_invested(db, account_ids, nav_date)
    if invested is None and prev_row is not None:
        invested = prev_row.invested  # unknown basket cost → carry the last known one
    existing.invested = invested
    db.flush()

    return True


def catch_up_nav_for_scope(
    db: Session,
    account_ids: list[int],
    scope_key: str,
    through: date,
    *,
    gap_fill: Optional[bool] = None,
) -> int:
    """Forward-only: fill missing EOD NAV from last stored session through ``through``."""
    latest = db.scalar(
        select(PortfolioNavDaily)
        .where(PortfolioNavDaily.account_scope == scope_key)
        .order_by(PortfolioNavDaily.nav_date.desc())
        .limit(1)
    )
    if latest is None:
        gf = gap_fill if gap_fill is not None else True
        return 1 if write_nav_for_scope(
            db, account_ids, scope_key, through, gap_fill=gf
        ) else 0
    if latest.nav_date >= through:
        return 0

    written = 0
    for nav_date in _sessions_from_last_stored(latest.nav_date, through):
        try:
            gf = gap_fill
            if gf is None:
                gf = not holdings_snapshot_covers(db, account_ids, nav_date)
            if write_nav_for_scope(
                db, account_ids, scope_key, nav_date, gap_fill=gf
            ):
                written += 1
            else:
                logger.warning(
                    "NAV catch-up stopped at %s for scope %s", nav_date, scope_key
                )
                break
        except Exception:
            logger.exception(
                "NAV catch-up failed at %s for scope %s", nav_date, scope_key
            )
            break
    return written


def reconcile_missed_eod() -> dict[str, int]:
    """Gap-fill NAV for missing trading days (one run at a time).

    Startup runs this in a background thread (long gaps can take minutes because each
    missed session needs Yahoo history). The scheduled 09:00 reconcile calls it too, so
    a non-blocking lock makes overlapping runs skip instead of writing NAV concurrently.
    """
    if not _RECONCILE_LOCK.acquire(blocking=False):
        logger.info("NAV reconcile already running; skipping this call")
        return {"nav_filled": 0, "holdings_seeded": 0, "skipped_running": 1}
    try:
        return _reconcile_missed_eod_impl()
    finally:
        _RECONCILE_LOCK.release()


def _reconcile_missed_eod_impl() -> dict[str, int]:
    """Gap-fill NAV for missing trading days using Yahoo + last frozen holdings basket."""
    through = _eod_through_date()
    if through.weekday() >= 5:
        logger.info("NAV reconcile: skip weekend (through=%s)", through)
        return {"nav_filled": 0, "holdings_seeded": 0}

    nav_filled = 0
    holdings_seeded = 0
    with SessionLocal() as db:
        all_ids = [a.id for a in db.scalars(select(Account)).all()]
        if all_ids:
            holdings_seeded = seed_holdings_snapshots_from_live(db, all_ids)
        for scope_key, account_ids in _scopes_to_write(db):
            try:
                nav_filled += catch_up_nav_for_scope(
                    db, account_ids, scope_key, through, gap_fill=True
                )
            except Exception:
                logger.exception(
                    "Startup NAV reconcile failed for scope %s", scope_key
                )
        db.commit()

    if nav_filled or holdings_seeded:
        logger.info(
            "NAV reconcile through %s: filled %d session(s), seeded %d holding rows",
            through,
            nav_filled,
            holdings_seeded,
        )
    return {"nav_filled": nav_filled, "holdings_seeded": holdings_seeded}


def reconcile_missed_eod_on_startup() -> dict[str, int]:
    """Alias kept for startup hook in main.py."""
    return reconcile_missed_eod()


def write_nav_snapshots_for_today() -> int:
    """Persist EOD NAV for each account scope. Run after market close (Mon–Fri)."""
    today = date.today()
    if today.weekday() >= 5:
        logger.info("Skipping NAV write on weekend (%s)", today)
        return 0

    written = 0
    with SessionLocal() as db:
        for scope_key, account_ids in _scopes_to_write(db):
            try:
                written += catch_up_nav_for_scope(db, account_ids, scope_key, today)
            except Exception:
                logger.exception("NAV write failed for scope %s", scope_key)
        db.commit()
    logger.info("Wrote %d EOD NAV row(s) for %s", written, today)
    return written


def trusted_nav_start_date() -> date:
    """First date we treat portfolio EOD NAV as user-trusted (excludes bulk backfill)."""
    from ..config import settings

    raw = settings.portfolio_trusted_nav_start
    if isinstance(raw, date):
        return raw
    return date.fromisoformat(str(raw))


def clip_start_to_trusted_nav(range_start: date) -> date:
    """Effective chart/API start: later of UI range start and trusted NAV inception."""
    return max(range_start, trusted_nav_start_date())


def load_nav_indices_for_range(
    db: Session,
    account_ids: list[int],
    start: date,
    end: date,
) -> tuple[dict[date, float], dict[date, float], int]:
    """Load stored NAV re-based to 100 at the first row inside ``start..end``.

    Returns (portfolio_index, nifty_index, row_count).
    """
    start = clip_start_to_trusted_nav(start)
    scope = nav_scope_key(db, account_ids)
    rows = db.scalars(
        select(PortfolioNavDaily)
        .where(
            PortfolioNavDaily.account_scope == scope,
            PortfolioNavDaily.nav_date >= start,
            PortfolioNavDaily.nav_date <= end,
        )
        .order_by(PortfolioNavDaily.nav_date.asc())
    ).all()
    if len(rows) < 1:
        return {}, {}, 0

    base_p = float(rows[0].portfolio_nav)
    base_n = float(rows[0].nifty_nav)
    if base_p <= 0 or base_n <= 0:
        return {}, {}, 0

    port: dict[date, float] = {}
    nifty: dict[date, float] = {}
    for r in rows:
        port[r.nav_date] = round(100.0 * float(r.portfolio_nav) / base_p, 4)
        nifty[r.nav_date] = round(100.0 * float(r.nifty_nav) / base_n, 4)
    return port, nifty, len(rows)


def nav_rows_sane(rows: list[PortfolioNavDaily]) -> bool:
    """Reject stored NAV corrupted by holiday gaps, partial quotes, or broken chains."""
    if not rows:
        return False
    prev: Optional[PortfolioNavDaily] = None
    for r in rows:
        if abs(float(r.daily_return_pct)) > MAX_SANE_DAILY_RETURN_PCT:
            return False
        if prev is not None:
            expected = float(prev.portfolio_nav) * (
                1.0 + float(r.daily_return_pct) / 100.0
            )
            actual = float(r.portfolio_nav)
            if float(prev.portfolio_nav) > 0:
                drift = abs(actual - expected) / float(prev.portfolio_nav)
                if drift > 0.002:
                    return False
        prev = r
    return True


def nav_data_sane(
    db: Session,
    account_ids: list[int],
    start: date,
    end: date,
) -> bool:
    start = clip_start_to_trusted_nav(start)
    scope = nav_scope_key(db, account_ids)
    rows = db.scalars(
        select(PortfolioNavDaily)
        .where(
            PortfolioNavDaily.account_scope == scope,
            PortfolioNavDaily.nav_date >= start,
            PortfolioNavDaily.nav_date <= end,
        )
        .order_by(PortfolioNavDaily.nav_date.asc())
    ).all()
    return nav_rows_sane(rows)


def rebuild_nav_history(through: Optional[date] = None, max_sessions: int = 120) -> int:
    """Delete all EOD NAV rows and rebuild from fixed price-return logic."""
    with SessionLocal() as db:
        db.execute(delete(PortfolioNavDaily))
        db.commit()
    logger.info("Cleared portfolio_nav_daily; rebuilding…")
    return backfill_nav_history(through=through, max_sessions=max_sessions)


def backfill_nav_for_scope(
    db: Session,
    account_ids: list[int],
    scope_key: str,
    through: date,
    *,
    max_sessions: int = 400,
) -> int:
    """Bootstrap NAV history session-by-session (e.g. after first enable)."""
    written = 0
    d = through
    sessions: list[date] = []
    while len(sessions) < max_sessions:
        if d.weekday() < 5:
            sessions.append(d)
        d -= timedelta(days=1)
        if d < through - timedelta(days=max_sessions * 2):
            break
    sessions.reverse()
    for nav_date in sessions:
        if write_nav_for_scope(db, account_ids, scope_key, nav_date):
            written += 1
    return written


def backfill_nav_history(through: Optional[date] = None, max_sessions: int = 120) -> int:
    """Backfill recent EOD NAV for all scopes (manual / one-time)."""
    end = through or date.today()
    total = 0
    with SessionLocal() as db:
        for scope_key, account_ids in _scopes_to_write(db):
            try:
                total += backfill_nav_for_scope(
                    db, account_ids, scope_key, end, max_sessions=max_sessions
                )
            except Exception:
                logger.exception("NAV backfill failed for scope %s", scope_key)
        db.commit()
    logger.info("NAV backfill wrote %d row(s) through %s", total, end)
    return total
