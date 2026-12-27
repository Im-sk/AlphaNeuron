from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas.common import (
    DeliveryMetricRead,
    IndexHistory,
    IndexTile,
    MmiRead,
    SymbolSearchResult,
    WatchlistMetric,
)
from ..services.delivery import get_delivery_metric_for_symbol
from ..services.mmi_scraper import fetch_mmi
from ..services.momentum import get_momentum_for_symbol
from ..services.yfinance_client import get_indices, get_indices_history, search_symbols

router = APIRouter(prefix="/api", tags=["market"])


@router.get("/indices", response_model=list[IndexTile])
def indices(
    refresh_prices: bool = Query(
        default=False,
        description="Bypass index quote cache and fetch fresh Yahoo data.",
    ),
    db: Session = Depends(get_db),
) -> list[IndexTile]:
    rows = get_indices(db, force_refresh=refresh_prices, wait=False)
    return [
        IndexTile(
            symbol=r.symbol,
            display_name=r.display_name,
            last_price=r.last_price,
            previous_close=r.previous_close,
            day_change=r.day_change,
            day_change_pct=r.day_change_pct,
            fetched_at=r.fetched_at,
        )
        for r in rows
    ]


@router.get("/indices/history", response_model=list[IndexHistory])
def indices_history(
    range: str = Query(default="3M", alias="range"),
    db: Session = Depends(get_db),
) -> list[IndexHistory]:
    return get_indices_history(db, range, wait=False)


@router.get("/mmi", response_model=MmiRead)
def mmi(db: Session = Depends(get_db)) -> MmiRead:
    row = fetch_mmi(db)
    return MmiRead(value=row.value, zone=row.zone, fetched_at=row.fetched_at)


@router.get("/symbols/search", response_model=list[SymbolSearchResult])
def symbols_search(
    q: str = Query(..., min_length=2, max_length=80),
    limit: int = Query(default=10, ge=1, le=25),
) -> list[SymbolSearchResult]:
    return search_symbols(q, limit=limit)


@router.get("/momentum/{symbol}", response_model=WatchlistMetric)
def momentum_symbol(
    symbol: str,
    refresh_prices: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> WatchlistMetric:
    try:
        return get_momentum_for_symbol(db, symbol, force_refresh=refresh_prices)
    except ValueError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e


@router.get("/delivery-metrics/{symbol}", response_model=DeliveryMetricRead)
def delivery_metric_symbol(
    symbol: str,
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> DeliveryMetricRead:
    try:
        return get_delivery_metric_for_symbol(db, symbol, force_refresh=refresh, wait=False)
    except ValueError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e




@router.get("/circuit-breakers")
def get_circuit_breakers() -> dict:
    """Status of all external API circuit breakers.

    Shows which sources are currently blocked (OPEN) and when they will retry.
    Sources trip after 3 consecutive failures and auto-retry after 30 minutes.
    """
    from ..errors import all_breaker_statuses
    statuses = all_breaker_statuses()
    open_count = sum(1 for s in statuses if s["state"] in ("open", "half-open"))
    return {
        "ok": open_count == 0,
        "open_count": open_count,
        "breakers": statuses,
    }


@router.post("/circuit-breakers/{name}/reset")
def reset_circuit_breaker(name: str) -> dict:
    """Manually reset a tripped circuit breaker.

    Use when you know the external source is back online and don't want to wait for
    the 30-minute cooldown to expire.
    """
    # Only create if it already exists — don't create phantom breakers
    from ..errors import _BREAKERS, _BREAKERS_LOCK
    with _BREAKERS_LOCK:
        if name not in _BREAKERS:
            from fastapi import HTTPException, status as http_status
            raise HTTPException(http_status.HTTP_404_NOT_FOUND, f"No breaker named '{name}' — known: {list(_BREAKERS.keys())}")
        _BREAKERS[name].reset()
    return {"status": "reset", "name": name}


