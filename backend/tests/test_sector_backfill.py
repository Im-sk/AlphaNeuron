from datetime import date

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import OhlcvDaily, PriceCache
from app.services import sector_backfill as sb
from app.services import yfinance_client as yc


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def _seed(db, syms):
    for s in syms:
        db.add(OhlcvDaily(symbol=s, trade_date=date(2026, 9, 30), close=100.0))
    db.commit()


def _q(sym, sector="Technology", price=10.0):
    return yc.QuoteInfo(symbol=sym, price=price, previous_close=9.0, pe=None, peg=None, beta=None,
                        roe=None, roce=None, sector=sector, industry="Software", market_cap=None,
                        long_name="X Ltd")


def test_normalize():
    assert sb.normalize_sector("Technology") == "Technology"
    assert sb.normalize_sector("financials") == "Financial Services"
    assert sb.normalize_sector("Weird") is None


def test_backfill_and_idempotent():
    db = _db(); _seed(db, ["AAA", "BBB"])
    orig = yc._fetch_quote_single
    yc._fetch_quote_single = lambda s: _q(s, "Healthcare" if s.startswith("AAA") else "Weird")
    try:
        r = sb.backfill_sectors(db, pause_s=0)
        assert r["updated"] == 1 and r["created_rows"] == 1 and "BBB" in r["unmapped"]
        row = db.scalars(select(PriceCache)).one()
        assert row.symbol == "AAA.NS" and row.sector == "Healthcare" and row.price == 10.0
        r2 = sb.backfill_sectors(db, pause_s=0)
        assert r2["attempted"] == 1 and r2["updated"] == 0  # only BBB retried
    finally:
        yc._fetch_quote_single = orig


def test_stub_uses_ohlcv_close_and_stale():
    db = _db(); _seed(db, ["CCC"])
    orig = yc._fetch_quote_single
    yc._fetch_quote_single = lambda s: _q(s, price=None)
    try:
        sb.backfill_sectors(db, pause_s=0)
        row = db.scalars(select(PriceCache)).one()
        assert row.price == 100.0 and row.fetched_at.year == 2000
    finally:
        yc._fetch_quote_single = orig


def test_existing_row_only_sector_filled():
    db = _db(); _seed(db, ["DDD"])
    db.add(PriceCache(symbol="DDD.NS", price=5.0)); db.commit()
    orig = yc._fetch_quote_single
    yc._fetch_quote_single = lambda s: _q(s, "Energy", price=99.0)
    try:
        sb.backfill_sectors(db, pause_s=0)
        row = db.scalars(select(PriceCache)).one()
        assert row.sector == "Energy" and row.price == 5.0
    finally:
        yc._fetch_quote_single = orig


def test_failure_stop():
    db = _db(); _seed(db, [f"S{i}" for i in range(10)])
    orig = yc._fetch_quote_single
    calls = []
    def boom(s):
        calls.append(s); raise RuntimeError("down")
    yc._fetch_quote_single = boom
    try:
        r = sb.backfill_sectors(db, pause_s=0)
        assert r["stopped_early"] and r["attempted"] == 5 and len(r["failed"]) == 5
    finally:
        yc._fetch_quote_single = orig
