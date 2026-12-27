"""Regression: concurrent writers must not turn the delivery cache fill into an IntegrityError (HTTP 500)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import DeliveryDailyMetric
from app.services import delivery as dv


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)()


def _last_weekday() -> date:
    d = date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def test_concurrent_insert_of_same_row_is_ignored_not_a_500(monkeypatch):
    db = _session()
    day = _last_weekday()

    def fake_fetch(d, symbol_set):
        if d != day:
            return []
        # Simulate the other writer (a parallel request / the 15-min batch job) winning the race
        # AFTER we computed which rows are missing but BEFORE we insert ours.
        db.add(DeliveryDailyMetric(symbol="TCS", trade_date=day, traded_quantity=1, delivered_quantity=1,
                                   delivery_pct=50.0, fetched_at=datetime.now(timezone.utc)))
        db.commit()
        return [dv.DeliveryDay("TCS", day, 100.0, 60.0, 60.0), dv.DeliveryDay("INFY", day, 200.0, 90.0, 45.0)]

    monkeypatch.setattr(dv, "_fetch_mto_for_date", fake_fetch)
    dv._cache_missing_daily_rows(db, ["TCS", "INFY"], lookback_days=3)   # used to raise IntegrityError

    rows = {r.symbol: r for r in db.scalars(select(DeliveryDailyMetric).where(DeliveryDailyMetric.trade_date == day))}
    assert set(rows) == {"TCS", "INFY"}
    assert rows["TCS"].delivery_pct == 50.0  # the earlier writer's row is kept, ours ignored
    assert db.scalar(select(func.count()).select_from(DeliveryDailyMetric)) == 2
