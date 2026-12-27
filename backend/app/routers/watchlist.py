from __future__ import annotations

import threading
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, SessionLocal
from ..models import WatchlistItem, WatchlistList
from ..schemas.common import (
    WatchlistItemAdd,
    WatchlistItemRead,
    WatchlistListCreate,
    WatchlistListRead,
    WatchlistListUpdate,
    WatchlistNoteUpdate,
    WatchlistReorderRequest,
)

logger = logging.getLogger(__name__)

def _warm_symbol_background(symbol: str) -> None:
    """Fire-and-forget background warm-up for a newly added watchlist symbol.

    On every new add we:
    1. Force-fetch fundamentals if the symbol has no row OR has a row where all
       critical fields are null (i.e. a previous fetch returned nothing).
       This fills the data immediately instead of waiting up to 6 hours.
    2. Pre-compute full momentum metrics so the watchlist table is populated
       instantly on next open.

    All other symbols' data is untouched.
    """
    def _run() -> None:
        try:
            from ..services.fundamentals import get_fundamentals, _CRITICAL_FIELDS
            from ..services.momentum import get_watchlist_metrics
            from ..models import StockFundamentals
            from sqlalchemy import select as sa_select

            with SessionLocal() as db:
                # Check whether this symbol already has usable fundamentals.
                row = db.scalars(
                    sa_select(StockFundamentals).where(StockFundamentals.symbol == symbol)
                ).first()
                needs_fundamentals = (
                    row is None
                    or all(getattr(row, f) is None for f in _CRITICAL_FIELDS)
                )
                if needs_fundamentals:
                    logger.info(
                        "New watchlist symbol %s has no/empty fundamentals — fetching now",
                        symbol,
                    )
                    get_fundamentals(db, [symbol], force_refresh=True)

                # Always pre-warm momentum (prices + score computation).
                get_watchlist_metrics(db, [symbol])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Background warm-up failed for %s: %s", symbol, exc)

    threading.Thread(target=_run, daemon=True).start()


router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


@router.get("/health/delisted")
def get_delisted_symbols(db: Session = Depends(get_db)) -> dict:
    """Return watchlist symbols that are no longer listed on NSE (delisted/renamed)."""
    from ..services.symbol_cleanup import get_delisted_in_watchlist
    delisted = get_delisted_in_watchlist(db)
    return {"delisted": delisted, "count": len(delisted)}


@router.post("/health/cleanup")
def run_cleanup(db: Session = Depends(get_db)) -> dict:
    """Remove delisted symbols from watchlist and stale cache rows. Safe to call anytime."""
    from ..services.symbol_cleanup import cleanup_delisted_symbols
    return cleanup_delisted_symbols(db)


def _norm(symbol: str) -> str:
    return symbol.strip().upper()


def _default_list_id(db: Session) -> int:
    lid = db.scalar(
        select(WatchlistList.id).order_by(
            WatchlistList.position.asc(), WatchlistList.id.asc()
        ).limit(1)
    )
    if lid is None:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "No watchlist list exists; restart the app to run database migration.",
        )
    return int(lid)


def _resolve_list_id(db: Session, list_id: int | None) -> int:
    if list_id is None:
        return _default_list_id(db)
    row = db.get(WatchlistList, list_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Watchlist not found")
    return int(row.id)


@router.get("/lists", response_model=list[WatchlistListRead])
def list_watchlists(db: Session = Depends(get_db)) -> list[WatchlistList]:
    return db.scalars(
        select(WatchlistList).order_by(
            WatchlistList.position.asc(), WatchlistList.id.asc()
        )
    ).all()


@router.post(
    "/lists",
    response_model=WatchlistListRead,
    status_code=status.HTTP_201_CREATED,
)
def create_watchlist_list(
    payload: WatchlistListCreate, db: Session = Depends(get_db)
) -> WatchlistList:
    name = (payload.name or "").strip() or "New list"
    max_pos = db.scalar(select(func.max(WatchlistList.position))) or 0
    row = WatchlistList(name=name[:120], position=int(max_pos) + 1)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.patch("/lists/{list_id}", response_model=WatchlistListRead)
def rename_watchlist_list(
    list_id: int, payload: WatchlistListUpdate, db: Session = Depends(get_db)
) -> WatchlistList:
    row = db.get(WatchlistList, list_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Watchlist not found")
    row.name = (payload.name or "").strip()[:120] or row.name
    db.commit()
    db.refresh(row)
    return row


@router.delete("/lists/{list_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_watchlist_list(list_id: int, db: Session = Depends(get_db)) -> None:
    all_ids = db.scalars(select(WatchlistList.id)).all()
    if len(all_ids) <= 1:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Cannot delete the last watchlist; create another first.",
        )
    row = db.get(WatchlistList, list_id)
    if row is None:
        return None
    db.delete(row)
    db.commit()
    return None


@router.get("", response_model=list[WatchlistItemRead])
def list_watchlist(
    list_id: int | None = Query(None, description="Watchlist list id; defaults to first list"),
    db: Session = Depends(get_db),
) -> list[WatchlistItem]:
    lid = _resolve_list_id(db, list_id)
    return db.scalars(
        select(WatchlistItem)
        .where(WatchlistItem.list_id == lid)
        .order_by(WatchlistItem.position.asc(), WatchlistItem.symbol.asc())
    ).all()


@router.post("/add", response_model=WatchlistItemRead, status_code=status.HTTP_201_CREATED)
def add_watchlist_item(payload: WatchlistItemAdd, db: Session = Depends(get_db)) -> WatchlistItem:
    symbol = _norm(payload.symbol)
    if not symbol:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Symbol is required")

    lid = _resolve_list_id(db, payload.list_id)

    existing = db.scalar(
        select(WatchlistItem).where(
            WatchlistItem.list_id == lid, WatchlistItem.symbol == symbol
        )
    )
    if existing is not None:
        existing.company_name = payload.company_name or existing.company_name
        existing.note = payload.note if payload.note is not None else existing.note
        db.commit()
        db.refresh(existing)
        return existing

    max_pos = (
        db.scalar(
            select(func.max(WatchlistItem.position)).where(WatchlistItem.list_id == lid)
        )
        or 0
    )
    item = WatchlistItem(
        list_id=lid,
        symbol=symbol,
        company_name=(payload.company_name or "").strip() or None,
        note=(payload.note or "").strip() or None,
        position=int(max_pos) + 1,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    # Option 1 — pre-warm momentum scores for the newly added symbol so the
    # watchlist table loads instantly on next open instead of computing on-demand.
    _warm_symbol_background(symbol)
    return item


@router.delete("/remove/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
def remove_watchlist_item(
    symbol: str,
    list_id: int | None = Query(None),
    db: Session = Depends(get_db),
) -> None:
    lid = _resolve_list_id(db, list_id)
    item = db.scalar(
        select(WatchlistItem).where(
            WatchlistItem.list_id == lid, WatchlistItem.symbol == _norm(symbol)
        )
    )
    if item is None:
        return None
    db.delete(item)
    db.commit()
    return None


@router.put("/reorder", response_model=list[WatchlistItemRead])
def reorder_watchlist(
    payload: WatchlistReorderRequest, db: Session = Depends(get_db)
) -> list[WatchlistItem]:
    lid = _resolve_list_id(db, payload.list_id)
    ordered = [_norm(s) for s in payload.symbols if _norm(s)]
    if len(ordered) != len(set(ordered)):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Duplicate symbols in reorder payload"
        )

    items = {
        row.symbol: row
        for row in db.scalars(
            select(WatchlistItem).where(WatchlistItem.list_id == lid)
        ).all()
    }
    for idx, sym in enumerate(ordered):
        if sym in items:
            items[sym].position = idx
    tail = [row for sym, row in items.items() if sym not in set(ordered)]
    for offset, row in enumerate(sorted(tail, key=lambda x: (x.position, x.symbol)), start=len(ordered)):
        row.position = offset
    db.commit()
    return list_watchlist(list_id=lid, db=db)


@router.put("/note", response_model=WatchlistItemRead)
def update_watchlist_note(
    payload: WatchlistNoteUpdate, db: Session = Depends(get_db)
) -> WatchlistItem:
    lid = _resolve_list_id(db, payload.list_id)
    item = db.scalar(
        select(WatchlistItem).where(
            WatchlistItem.list_id == lid, WatchlistItem.symbol == _norm(payload.symbol)
        )
    )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Watchlist item not found")
    item.note = (payload.note or "").strip() or None
    db.commit()
    db.refresh(item)
    return item
