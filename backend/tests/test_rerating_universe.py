"""The rerating job covers held stocks as well as watched ones."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import Account, Holding, ReratingKpi, WatchlistItem, WatchlistList
from app.services.rerating_service import refresh_rerating_kpis


def test_a_holding_outside_every_watchlist_gets_a_row_and_nothing_is_counted_twice():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)()
    account, watchlist = Account(name="a"), WatchlistList(name="w")
    db.add_all([account, watchlist]); db.flush()
    db.add(WatchlistItem(list_id=watchlist.id, symbol="WATCHED"))
    for symbol in ("HELDONLY", "WATCHED.NS"):
        db.add(Holding(account_id=account.id, symbol=symbol, quantity=1, avg_price=1,
                       uploaded_at=datetime.now(timezone.utc)))
    db.commit()
    assert refresh_rerating_kpis(db) == {"computed": 2, "errors": 0}
    assert sorted(db.scalars(select(ReratingKpi.symbol)).all()) == ["HELDONLY", "WATCHED"]
