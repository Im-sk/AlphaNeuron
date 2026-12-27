"""Untracked stock_momentum rows are only removed once nobody refreshed them for 14 days."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import select

from app.models import StockMomentum, WatchlistItem, WatchlistList
from app.services import momentum as mom
from tests.fixtures_pie import make_session


class _NoClose:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, *exc):
        return False


def _row(symbol, age_days):
    r = StockMomentum(symbol=symbol)
    r.updated_at = datetime.now(timezone.utc) - timedelta(days=age_days)
    return r


def test_only_old_untracked_rows_are_removed():
    db = make_session()
    lst = WatchlistList(name="L")
    db.add(lst)
    db.flush()
    db.add(WatchlistItem(symbol="TRACKED", list_id=lst.id))
    db.add_all([_row("TRACKED", 30), _row("IPOFRESH", 1), _row("OLDJUNK", 30)])
    db.commit()
    with patch.object(mom, "SessionLocal", lambda: _NoClose(db)), \
         patch.object(mom, "get_watchlist_metrics", lambda *a, **k: []):
        out = mom.refresh_cached_momentum_batch()
    assert out["stale_removed"] == 1
    assert sorted(db.scalars(select(StockMomentum.symbol)).all()) == ["IPOFRESH", "TRACKED"]
