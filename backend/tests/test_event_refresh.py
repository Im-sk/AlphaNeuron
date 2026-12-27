"""Unit tests for event_refresh (no pytest — run via import + test_* call).

Uses an isolated in-memory SQLite DB — never the real portfolio.db.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Account, Holding, StockResultsCalendar, WatchlistItem, WatchlistList
from app.services.event_refresh import (
    classify_update,
    get_refresh_status,
    refresh_dirty_symbols,
)


def _mem_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        bind=engine,
        tables=[
            Account.__table__,
            Holding.__table__,
            WatchlistList.__table__,
            WatchlistItem.__table__,
            StockResultsCalendar.__table__,
        ],
    )
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _add_watchlist_symbol(db: Session, symbol: str, list_id: int = 1) -> None:
    if db.get(WatchlistList, list_id) is None:
        db.add(WatchlistList(id=list_id, name="Test List", position=0))
        db.flush()
    db.add(WatchlistItem(list_id=list_id, symbol=symbol, position=0))


def test_classify_update_none():
    assert classify_update({}, {}) == "none"
    assert classify_update({"last_price": 10}, {"last_price": 10}) == "none"
    assert classify_update(None, None) == "none"


def test_classify_update_price_only():
    before = {"last_price": 100.0, "day_change_pct": 1.0, "pe": 20.0, "market_cap": 1e5}
    after = {"last_price": 105.0, "day_change_pct": 5.0, "pe": 21.0, "market_cap": 1.05e5}
    assert classify_update(before, after) == "price_only"
    assert (
        classify_update(
            {"weight": 0.1, "slot_efficiency": 50, "pnl": 100},
            {"weight": 0.12, "slot_efficiency": 55, "pnl": 150},
        )
        == "price_only"
    )


def test_classify_update_fundamentals():
    assert (
        classify_update(
            {"last_price": 100, "roe": 0.15},
            {"last_price": 101, "roe": 0.18},
        )
        == "fundamentals"
    )
    assert (
        classify_update(
            {"sales_growth": 0.1, "profit_growth": 0.12},
            {"sales_growth": 0.2, "profit_growth": 0.25},
        )
        == "fundamentals"
    )
    # Unknown non-price key → fundamentals (safe default)
    assert classify_update({"mystery_score": 1}, {"mystery_score": 2}) == "fundamentals"


def test_dry_run_prefers_tracked_and_never_clears():
    db = _mem_session()
    try:
        _add_watchlist_symbol(db, "RELIANCE")
        db.add(
            StockResultsCalendar(
                symbol="RELIANCE",
                needs_refresh=True,
                results_date=date(2026, 7, 20),
                latest_quarter="Q1FY27",
            )
        )
        db.add(
            StockResultsCalendar(
                symbol="UNTRACKEDX",
                needs_refresh=True,
                results_date=date(2026, 7, 18),
                latest_quarter="Q1FY27",
            )
        )
        db.commit()

        out = refresh_dirty_symbols(db, max_symbols=10, dry_run=True)
        assert out["dry_run"] is True
        assert out["symbols"][0] == "RELIANCE"
        assert "UNTRACKEDX" in out["symbols"]
        assert db.get(StockResultsCalendar, "RELIANCE").needs_refresh is True
        assert db.get(StockResultsCalendar, "UNTRACKEDX").needs_refresh is True
    finally:
        db.close()


def test_get_refresh_status_counts():
    db = _mem_session()
    try:
        _add_watchlist_symbol(db, "INFY")
        db.add(
            StockResultsCalendar(
                symbol="INFY",
                needs_refresh=True,
                results_date=date(2026, 4, 15),
                latest_quarter="Q4FY26",
            )
        )
        db.add(
            StockResultsCalendar(
                symbol="TCS",
                needs_refresh=True,
                results_date=date(2026, 4, 10),
                latest_quarter="Q4FY26",
            )
        )
        db.add(
            StockResultsCalendar(
                symbol="CLEAN",
                needs_refresh=False,
                results_date=date(2026, 1, 1),
            )
        )
        db.commit()

        st = get_refresh_status(db)
        assert st["dirty_count"] == 2
        assert st["dirty_tracked_count"] == 1
        assert st["oldest_dirty_date"] == "2026-04-10"
        assert st["running"] is False
        assert any(x["symbol"] == "INFY" for x in st["pending_sample"])
    finally:
        db.close()


def test_max_symbols_cap():
    db = _mem_session()
    try:
        for i, sym in enumerate(["AAA", "BBB", "CCC"]):
            _add_watchlist_symbol(db, sym)
            db.add(
                StockResultsCalendar(
                    symbol=sym,
                    needs_refresh=True,
                    results_date=date(2026, 7, 1 + i),
                )
            )
        db.commit()
        out = refresh_dirty_symbols(db, max_symbols=2, dry_run=True)
        assert len(out["symbols"]) == 2
    finally:
        db.close()
