"""Regression: background price refreshes used up every database connection (weekend / holiday, when the newest
price is always "old"), so /api/accounts failed and the screens came up empty."""

import threading
import time
from datetime import date, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models import Base, OhlcvDaily
from app.services import market_data


@pytest.fixture
def slow_network(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False},
                           pool_size=5, max_overflow=10, pool_timeout=2)  # SQLAlchemy's defaults
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    symbols = [f"SLOW{i}" for i in range(30)]
    with Session() as db:
        for symbol in symbols:
            for age in (29, 5):
                db.add(OhlcvDaily(symbol=symbol, trade_date=date.today() - timedelta(days=age),
                                  close=1.0, source="yahoo"))
        db.commit()

    answer = threading.Event()
    asked: list[str] = []

    def download(tickers, start):
        asked.extend(tickers)
        answer.wait(20)
        return pd.DataFrame()

    market_data._price_refresh.forget()
    monkeypatch.setattr(market_data, "SessionLocal", Session)
    monkeypatch.setattr(market_data, "_download_daily", download)
    yield Session, symbols, asked, answer

    answer.set()  # let the background work finish before the real database and network come back
    market_data._price_refresh.jobs.join()


def _screen_asks(Session, symbols):
    with Session() as db:
        return market_data.get_daily_ohlcv(db, symbols, lookback_days=30, serve_stale=True)


def test_many_screen_requests_leave_database_connections_free(slow_network):
    Session, symbols, _, _ = slow_network
    for symbol in symbols:
        assert not _screen_asks(Session, [symbol])[symbol].empty  # saved prices are shown at once
    time.sleep(1.5)  # the background downloads are now waiting on the network

    with Session() as db:
        assert db.execute(text("select 1")).scalar() == 1  # raised "QueuePool limit ... reached" before


def test_the_same_stock_is_downloaded_once_not_on_every_request(slow_network):
    Session, _, asked, answer = slow_network
    with Session() as db:
        for age in (29, 5):
            db.add(OhlcvDaily(symbol="SAME", trade_date=date.today() - timedelta(days=age), close=1.0,
                              source="yahoo"))
        db.commit()
    for _ in range(5):
        _screen_asks(Session, ["SAME"])
    answer.set()
    market_data._price_refresh.jobs.join()

    assert asked.count("SAME.NS") == 1
