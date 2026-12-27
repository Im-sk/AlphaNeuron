"""EOD holdings basket snapshots — freeze qty/exchange for gap-fill without Kite."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date
from typing import Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import Holding, HoldingsSnapshotDaily, PortfolioNavDaily

logger = logging.getLogger(__name__)


def write_holdings_snapshot_for_account(
    db: Session, account_id: int, snapshot_date: date
) -> int:
    """Persist today's holdings rows for one account (replaces existing for that date)."""
    db.execute(
        delete(HoldingsSnapshotDaily).where(
            HoldingsSnapshotDaily.account_id == account_id,
            HoldingsSnapshotDaily.snapshot_date == snapshot_date,
        )
    )
    holdings = db.scalars(
        select(Holding).where(Holding.account_id == account_id)
    ).all()
    written = 0
    for h in holdings:
        q = float(h.quantity)
        if q <= 0:
            continue
        db.add(
            HoldingsSnapshotDaily(
                account_id=account_id,
                snapshot_date=snapshot_date,
                symbol=h.symbol,
                quantity=q,
                exchange=h.exchange or "NSE",
                avg_price=float(h.avg_price) if h.avg_price is not None else None,
            )
        )
        written += 1
    if written:
        db.flush()
    return written


def write_holdings_snapshots_for_accounts(
    db: Session, account_ids: list[int], snapshot_date: date
) -> int:
    total = 0
    for aid in account_ids:
        total += write_holdings_snapshot_for_account(db, aid, snapshot_date)
    return total


def holdings_snapshot_covers(
    db: Session, account_ids: list[int], snapshot_date: date
) -> bool:
    """True when every account has at least one holdings row for ``snapshot_date``."""
    if not account_ids:
        return False
    for aid in account_ids:
        has = db.scalar(
            select(func.count())
            .select_from(HoldingsSnapshotDaily)
            .where(
                HoldingsSnapshotDaily.account_id == aid,
                HoldingsSnapshotDaily.snapshot_date == snapshot_date,
            )
        )
        if not has:
            return False
    return True


def latest_holdings_snapshot_date(
    db: Session, account_ids: list[int], on_or_before: date
) -> Optional[date]:
    """Latest date on or before ``on_or_before`` with a snapshot for every account."""
    if not account_ids:
        return None
    dates: list[date] = []
    for aid in account_ids:
        d = db.scalar(
            select(func.max(HoldingsSnapshotDaily.snapshot_date)).where(
                HoldingsSnapshotDaily.account_id == aid,
                HoldingsSnapshotDaily.snapshot_date <= on_or_before,
            )
        )
        if d is None:
            return None
        dates.append(d)
    return min(dates)


def load_frozen_holdings(
    db: Session, account_ids: list[int], as_of: date
) -> tuple[dict[str, float], dict[str, str]]:
    """Aggregate frozen qty/exchange per symbol for ``account_ids`` at ``as_of``."""
    qty: dict[str, float] = defaultdict(float)
    exchange: dict[str, str] = {}
    snap_date = latest_holdings_snapshot_date(db, account_ids, as_of)
    if snap_date is None:
        return {}, {}

    rows = db.scalars(
        select(HoldingsSnapshotDaily).where(
            HoldingsSnapshotDaily.account_id.in_(account_ids),
            HoldingsSnapshotDaily.snapshot_date == snap_date,
        )
    ).all()
    for r in rows:
        qty[r.symbol] += float(r.quantity)
        if r.exchange:
            exchange[r.symbol] = str(r.exchange)
    return dict(qty), exchange


def copy_holdings_snapshot_forward(
    db: Session,
    account_ids: list[int],
    from_date: date,
    to_date: date,
) -> int:
    """Copy frozen basket to ``to_date`` (gap days assume no trades)."""
    if from_date == to_date:
        return 0
    total = 0
    for aid in account_ids:
        rows = db.scalars(
            select(HoldingsSnapshotDaily).where(
                HoldingsSnapshotDaily.account_id == aid,
                HoldingsSnapshotDaily.snapshot_date == from_date,
            )
        ).all()
        if not rows:
            continue
        db.execute(
            delete(HoldingsSnapshotDaily).where(
                HoldingsSnapshotDaily.account_id == aid,
                HoldingsSnapshotDaily.snapshot_date == to_date,
            )
        )
        for r in rows:
            db.add(
                HoldingsSnapshotDaily(
                    account_id=aid,
                    snapshot_date=to_date,
                    symbol=r.symbol,
                    quantity=r.quantity,
                    exchange=r.exchange,
                    avg_price=r.avg_price,
                )
            )
            total += 1
    if total:
        db.flush()
    return total


def seed_holdings_snapshots_from_live(db: Session, account_ids: list[int]) -> int:
    """Bootstrap frozen basket when NAV exists but no holdings snapshots yet."""
    if not account_ids:
        return 0
    seed_date = db.scalar(select(func.max(PortfolioNavDaily.nav_date)))
    if seed_date is None:
        seed_date = date.today()
    total = 0
    for aid in account_ids:
        existing = db.scalar(
            select(func.count())
            .select_from(HoldingsSnapshotDaily)
            .where(HoldingsSnapshotDaily.account_id == aid)
        )
        if existing:
            continue
        n = write_holdings_snapshot_for_account(db, aid, seed_date)
        if n:
            logger.info(
                "Seeded holdings snapshot for account %s on %s (%d symbols)",
                aid,
                seed_date,
                n,
            )
            total += n
    return total


def snapshot_invested(db: Session, account_ids: list[int], snapshot_date: date) -> Optional[float]:
    """Σ qty × avg_price of the basket on ``snapshot_date``; None if unknown (no rows / old rows)."""
    rows = db.scalars(
        select(HoldingsSnapshotDaily).where(
            HoldingsSnapshotDaily.account_id.in_(account_ids),
            HoldingsSnapshotDaily.snapshot_date == snapshot_date,
        )
    ).all()
    if not rows or any(r.avg_price is None for r in rows):
        return None
    return round(sum(float(r.quantity) * float(r.avg_price) for r in rows), 2)
