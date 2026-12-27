"""The app's rule: a screen shows what is saved at once; fresh data is downloaded behind it, several at a time."""

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, DeliveryMetric, IndexCache, IndexHistoryCache, StockFundamentals
from app.services import delivery, fundamentals, results_calendar, symbol_search_supplement, yfinance_client
from app.services.background_refresh import BackgroundRefresh

OLD = datetime.now(timezone.utc) - timedelta(days=30)


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False)() as session:
        yield session


@pytest.fixture
def asked(monkeypatch):
    """What was handed to the background; nothing may be downloaded while the screen waits."""
    seen: list[tuple] = []
    for module, name in ((yfinance_client, "_index_refresh"), (yfinance_client, "_index_history_refresh"),
                         (delivery, "_delivery_refresh"), (results_calendar, "_calendar_refresh"),
                         (symbol_search_supplement, "_equity_refresh")):
        monkeypatch.setattr(getattr(module, name), "add", lambda items, *extra, n=name: seen.append((n, list(items))))

    def waited(*a, **k):
        raise AssertionError("the screen waited for a download")

    monkeypatch.setattr(yfinance_client.yf, "Ticker", waited)
    monkeypatch.setattr(yfinance_client, "_fetch_history_points", waited)
    monkeypatch.setattr(delivery, "_cache_missing_daily_rows", waited)
    monkeypatch.setattr(results_calendar, "_fetch_nse_event_calendar", waited)
    monkeypatch.setattr(symbol_search_supplement, "_download_equity_master", waited)
    return seen


def test_downloads_run_side_by_side_up_to_the_limit_and_never_twice():
    release, running, most, done = threading.Event(), [], [], []

    def fetch(items):
        running.append(1)
        most.append(len(running))
        release.wait(10)
        running.pop()
        done.extend(items)

    refresh = BackgroundRefresh("t", fetch, workers=3, batch=2)
    for _ in range(20):  # twenty screen requests for the same twelve stocks
        refresh.add([f"S{i}" for i in range(12)])
    for _ in range(100):
        if len(running) == 3:
            break
        time.sleep(0.01)
    assert len(running) == 3
    release.set()
    refresh.jobs.join()

    assert max(most) == 3
    assert sorted(done) == sorted(f"S{i}" for i in range(12))


def test_index_screens_show_the_saved_value(db, asked):
    symbol, name = yfinance_client.INDEX_DEFINITIONS[0]
    db.add(IndexCache(symbol=symbol, display_name=name, last_price=100.0, fetched_at=OLD))
    db.add(IndexHistoryCache(symbol=symbol, range_key="3M", data_json='[{"date": "2026-01-01", "close": 90.0}]',
                             fetched_at=OLD))
    db.commit()

    assert [r.last_price for r in yfinance_client.get_indices(db, wait=False)] == [100.0]
    history = yfinance_client.get_indices_history(db, "3M", wait=False)

    assert history[0].end_value == 90.0
    assert {n for n, _ in asked} == {"_index_refresh", "_index_history_refresh"}


def test_a_failed_index_download_keeps_the_saved_value(db, monkeypatch):
    symbol, name = yfinance_client.INDEX_DEFINITIONS[0]
    db.add(IndexCache(symbol=symbol, display_name=name, last_price=100.0, fetched_at=OLD))
    db.add(IndexHistoryCache(symbol=symbol, range_key="3M", data_json='[{"date": "2026-01-01", "close": 90.0}]',
                             fetched_at=OLD))
    db.commit()
    monkeypatch.setattr(yfinance_client, "_safe_fast_info", lambda t: {})
    monkeypatch.setattr(yfinance_client, "_safe_info", lambda t: {})
    monkeypatch.setattr(yfinance_client.yf, "Ticker", lambda s: None)
    monkeypatch.setattr(yfinance_client, "_fetch_history_points", lambda *a: [])

    assert yfinance_client.get_indices(db)[0].last_price == 100.0
    assert yfinance_client.get_indices_history(db, "3M")[0].end_value == 90.0


def test_delivery_screen_shows_the_saved_figures(db, asked):
    db.add(DeliveryMetric(symbol="INFY", avg_delivery_1w=55.0, updated_at=OLD))
    db.commit()

    got = delivery.get_delivery_metrics(db, ["INFY", "TCS"], wait=False)

    assert [(m.symbol, m.avg_delivery_1w) for m in got] == [("INFY", 55.0), ("TCS", None)]
    assert asked == [("_delivery_refresh", ["INFY", "TCS"])]


def test_calendar_and_company_list_come_from_the_saved_copy(db, asked, tmp_path, monkeypatch):
    calendar, companies = tmp_path / "calendar.json", tmp_path / "companies.csv"
    calendar.write_text('[{"symbol": "INFY", "purpose": "Financial Results", "date": "01-Jan-2099"}]')
    companies.write_text("SYMBOL,NAME OF COMPANY\nINFY,Infosys Limited\n")
    monkeypatch.setattr(results_calendar, "_EVENTS_FILE", calendar)
    monkeypatch.setattr(symbol_search_supplement, "_EQUITY_FILE", companies)
    monkeypatch.setattr(symbol_search_supplement, "_equity_rows", None)

    assert [r["symbol"] for r in results_calendar.get_upcoming_results(db, wait=False)] == ["INFY"]
    assert symbol_search_supplement._load_nse_equity_master() == [("INFY", "Infosys Limited")]


def test_a_failed_company_data_download_keeps_the_saved_figures(db, monkeypatch):
    db.add(StockFundamentals(symbol="INFY", pe=21.0, updated_at=OLD))
    db.commit()
    for source in fundamentals.SOURCES:
        monkeypatch.setattr(type(source), "fetch", lambda self, symbols: {})

    fundamentals.get_fundamentals(db, ["INFY"], force_refresh=True)

    assert db.get(StockFundamentals, "INFY").pe == 21.0
