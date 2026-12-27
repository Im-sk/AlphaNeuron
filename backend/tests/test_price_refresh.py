"""Tests for refresh_tracked_price_cache (in-memory SQLite, no network)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import PriceCache
from app.services import yfinance_client as yc


def _db():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def test_refreshes_only_stale_or_missing_in_batches():
    db = _db()
    now = datetime.now(timezone.utc)
    db.add(PriceCache(symbol="AAA.NS", price=1.0, fetched_at=now))
    db.add(PriceCache(symbol="BBB.NS", price=2.0, fetched_at=now - timedelta(days=12)))
    db.commit()
    calls = []

    def fake(db_, syms, force_refresh=False, serve_stale=False):
        calls.append((sorted(syms), force_refresh))
        return {}

    orig = yc.get_quotes
    yc.get_quotes = fake
    try:
        res = yc.refresh_tracked_price_cache(db, ["AAA", "BBB", "CCC", "DDD"], batch_size=2)
    finally:
        yc.get_quotes = orig
    assert res["tracked"] == 4 and res["stale"] == 3 and res["refreshed"] == 3
    assert [c[0] for c in calls] == [["BBB.NS", "CCC.NS"], ["DDD.NS"]]
    assert all(c[1] for c in calls)


def test_failed_batch_does_not_stop_others():
    db = _db()
    n = {"i": 0}

    def fake(db_, syms, force_refresh=False, serve_stale=False):
        n["i"] += 1
        if n["i"] == 1:
            raise RuntimeError("boom")
        return {}

    orig = yc.get_quotes
    yc.get_quotes = fake
    try:
        res = yc.refresh_tracked_price_cache(db, ["A", "B", "C"], batch_size=2)
    finally:
        yc.get_quotes = orig
    assert res["failed_batches"] == 1 and res["refreshed"] == 1


def test_empty():
    assert yc.refresh_tracked_price_cache(_db(), [])["tracked"] == 0
