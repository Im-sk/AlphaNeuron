"""Regression: concurrent writers must not abort an OHLCV refresh with a UNIQUE-constraint error."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import OhlcvDaily
from app.services import market_data as md

DAY = date(2026, 12, 22)


def _session():
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(e)
    return sessionmaker(bind=e, autoflush=False, autocommit=False, future=True)()


def _frame(close: float, vol: float = 100.0) -> pd.DataFrame:
    cols = pd.MultiIndex.from_product([["AAA.NS"], ["Open", "High", "Low", "Close", "Adj Close", "Volume"]])
    return pd.DataFrame([[close, close + 1, close - 1, close, close, vol]], columns=cols, index=pd.to_datetime([DAY]))


def test_stale_existence_check_does_not_cause_unique_violation(monkeypatch):
    """The candle already exists but the writer's existence check says it doesn't (the race window of the
    old SELECT-then-INSERT code). It must update the row, not abort with IntegrityError."""
    db = _session()
    db.add(OhlcvDaily(symbol="AAA", trade_date=DAY, open=1, high=1, low=1, close=1, adjusted_close=1,
                      volume=1, source="yahoo", corporate_action_adjusted=False,
                      fetched_at=datetime.now(timezone.utc)))
    db.commit()
    monkeypatch.setattr(db, "scalar", lambda *a, **k: None)  # every "does it exist?" lookup answers "no"
    md._upsert_downloaded(db, {"AAA": "AAA.NS"}, _frame(50.0))
    monkeypatch.undo()
    rows = db.scalars(select(OhlcvDaily)).all()
    assert len(rows) == 1 and rows[0].close == 50.0 and rows[0].corporate_action_adjusted is True


def test_repeat_upsert_updates_in_place_and_new_days_insert():
    db = _session()
    md._upsert_downloaded(db, {"AAA": "AAA.NS"}, _frame(10.0))
    md._upsert_downloaded(db, {"AAA": "AAA.NS"}, _frame(12.0, vol=555.0))
    r = db.scalars(select(OhlcvDaily)).one()
    assert (r.close, r.volume) == (12.0, 555.0)
    assert db.scalar(select(func.count()).select_from(OhlcvDaily)) == 1
