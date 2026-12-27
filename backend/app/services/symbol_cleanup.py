"""Automatic cleanup of delisted / unavailable symbols across watchlist and cache tables.

Run on every startup and optionally on a weekly cron.
Principle: self-healing system — don't accumulate stale data, surface issues clearly.

Actions:
1. Load the live NSE equity master (authoritative source of truth)
2. Find watchlist symbols not in NSE master → confirmed delisted
3. Remove them from watchlist, cache tables (price_cache, stock_momentum etc.)
4. Log a clear summary so the user knows what was cleaned
5. Store cleanup history in audit log for transparency

The user sees in app logs: "Removed CIGNITITEC from watchlist — not in NSE master (delisted)"
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import (
    HoldingsSnapshotDaily,
    InstitutionalMomentum,
    PriceCache,
    ReratingKpi,
    StockFundamentals,
    StockMomentum,
    StockUnifiedSnapshot,
    WatchlistItem,
    WatchlistList,
)
from .nse_data import get_nse_listed_symbols
from .symbols import plain_symbol

logger = logging.getLogger(__name__)


def _get_nse_symbols() -> frozenset[str]:
    """Load the live NSE equity master — authoritative list of all listed symbols."""
    try:
        syms = get_nse_listed_symbols()
        if syms:
            return frozenset(syms)
        return frozenset()
    except Exception as exc:
        logger.warning("symbol_cleanup: could not load NSE master — skipping cleanup: %s", exc)
        return frozenset()


_plain = plain_symbol


def cleanup_delisted_symbols(db: Session) -> dict:
    """Remove confirmed-delisted symbols from watchlist and cache tables.

    A symbol is confirmed delisted when it's in the watchlist/cache BUT
    NOT in the live NSE equity master CSV. This is the authoritative check —
    no Yahoo API call needed.

    Returns a summary of what was cleaned.
    """
    nse_symbols = _get_nse_symbols()
    if not nse_symbols:
        return {"status": "skipped", "reason": "nse_master_unavailable"}

    # Find watchlist symbols not in NSE master
    wl_items = db.scalars(select(WatchlistItem)).all()
    lists = {l.id: l.name for l in db.scalars(select(WatchlistList)).all()}

    delisted_wl: list[WatchlistItem] = []
    for item in wl_items:
        plain = _plain(item.symbol)
        if plain not in nse_symbols:
            delisted_wl.append(item)

    # Find cache rows for symbols not in NSE master
    all_cache_syms = {
        _plain(r.symbol)
        for r in db.scalars(select(StockMomentum)).all()
    }
    delisted_cache = all_cache_syms - nse_symbols

    if not delisted_wl and not delisted_cache:
        logger.info("symbol_cleanup: all %d watchlist symbols are active NSE listings ✓", len(wl_items))
        return {"status": "clean", "checked": len(wl_items)}

    removed_wl: list[dict] = []
    removed_cache: list[str] = []

    # Remove from watchlist
    for item in delisted_wl:
        plain = _plain(item.symbol)
        list_name = lists.get(item.list_id, f"list_{item.list_id}")
        logger.info(
            "symbol_cleanup: removing %s from watchlist '%s' — not in NSE equity master (delisted/renamed)",
            plain, list_name,
        )
        db.delete(item)
        removed_wl.append({"symbol": plain, "list": list_name})

    # Remove stale cache rows for delisted symbols (cache only, not watchlist)
    cache_only_delisted = delisted_cache - {_plain(item.symbol) for item in delisted_wl}
    for plain in cache_only_delisted:
        for model in (StockMomentum, PriceCache, StockFundamentals, ReratingKpi, StockUnifiedSnapshot):
            db.execute(delete(model).where(model.symbol == plain))
            db.execute(delete(model).where(model.symbol == f"{plain}.NS"))
        logger.debug("symbol_cleanup: purged cache rows for %s (not in watchlist, not in NSE)", plain)
        removed_cache.append(plain)

    # Also purge cache rows for watchlist-removed symbols
    for sym_dict in removed_wl:
        plain = sym_dict["symbol"]
        for model in (StockMomentum, PriceCache, StockFundamentals, ReratingKpi, StockUnifiedSnapshot):
            db.execute(delete(model).where(model.symbol == plain))
            db.execute(delete(model).where(model.symbol == f"{plain}.NS"))

    db.commit()

    summary = {
        "status": "cleaned",
        "removed_from_watchlist": removed_wl,
        "removed_cache_only": removed_cache,
        "nse_master_size": len(nse_symbols),
        "watchlist_checked": len(wl_items),
    }
    if removed_wl:
        logger.warning(
            "symbol_cleanup: removed %d delisted symbols from watchlist: %s",
            len(removed_wl),
            [r["symbol"] for r in removed_wl],
        )
        # Pre-seed the Yahoo skip-set so no API calls are attempted for these symbols
        try:
            from .yfinance_client import seed_delisted_skipset
            seed_delisted_skipset([r["symbol"] for r in removed_wl])
        except Exception:
            pass  # skip-set seeding is best-effort

    return summary


def get_delisted_in_watchlist(db: Session) -> list[dict]:
    """Return watchlist symbols that are not in NSE master (for API/UI display)."""
    nse_symbols = _get_nse_symbols()
    if not nse_symbols:
        return []
    wl_items = db.scalars(select(WatchlistItem)).all()
    lists = {l.id: l.name for l in db.scalars(select(WatchlistList)).all()}
    return [
        {"symbol": _plain(item.symbol), "list": lists.get(item.list_id), "id": item.id}
        for item in wl_items
        if _plain(item.symbol) not in nse_symbols
    ]
