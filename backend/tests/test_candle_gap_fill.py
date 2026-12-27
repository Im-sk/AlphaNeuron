"""Bhavcopy candle gap-fill: only adds missing candles, never disturbs existing ones."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import OhlcvDaily
from app.services.candle_gap_fill import fill_candle_gaps_from_bhavcopy, fill_index_candle_gaps

MON, TUE, WED = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)


def _session():
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(e)
    return sessionmaker(bind=e, autoflush=False, autocommit=False, future=True)()


def _bar(db, sym, day, close, source="yahoo"):
    db.add(OhlcvDaily(symbol=sym, trade_date=day, open=close, high=close, low=close, close=close,
                      adjusted_close=close, volume=1, source=source, corporate_action_adjusted=True,
                      fetched_at=datetime.now(timezone.utc)))
    db.commit()


def _bhav(*rows):
    return pd.DataFrame([dict(SYMBOL=s, PREV_CLOSE=pc, OPEN_PRICE=o, HIGH_PRICE=h, LOW_PRICE=l, CLOSE_PRICE=c, TTL_TRD_QNTY=v)
                         for s, pc, o, h, l, c, v in rows])


def _fetcher(by_day):
    return lambda d: by_day.get(d)


def _run(db, by_day, symbols=("AAA",), today=WED, max_days=3):
    return fill_candle_gaps_from_bhavcopy(db, list(symbols), today=today, max_days=max_days, fetch=_fetcher(by_day))


def _count(db):
    return db.scalar(select(func.count()).select_from(OhlcvDaily))


def test_fills_missing_day_with_expected_fields():
    db = _session(); _bar(db, "AAA", MON, 100.0)
    s = _run(db, {TUE: _bhav(("AAA", 100.0, 101, 105, 99, 103, 5000))})
    assert s["inserted"] == 1 and s["dates_filled"] == ["2026-12-22"] and s["error"] is None
    r = db.scalar(select(OhlcvDaily).where(OhlcvDaily.trade_date == TUE))
    assert (r.open, r.high, r.low, r.close, r.volume) == (101, 105, 99, 103, 5000)
    assert r.source == "yahoo" and r.corporate_action_adjusted is False and r.fetched_at is not None


def test_never_touches_or_duplicates_existing_rows_any_source():
    db = _session(); _bar(db, "AAA", MON, 100.0); _bar(db, "AAA", TUE, 50.0, source="other")
    s = _run(db, {TUE: _bhav(("AAA", 100.0, 1, 2, 1, 2, 9))})
    assert s["inserted"] == 0 and _count(db) == 2
    assert db.scalar(select(OhlcvDaily.close).where(OhlcvDaily.trade_date == TUE)) == 50.0


def test_skips_price_mismatch_and_no_history():
    db = _session(); _bar(db, "AAA", MON, 100.0)
    s = _run(db, {TUE: _bhav(("AAA", 50.0, 51, 52, 49, 50, 1), ("BBB", 10, 10, 11, 9, 10, 1))}, symbols=("AAA", "BBB"))
    assert s["inserted"] == 0 and s["skipped_mismatch"] == 1 and s["skipped_no_history"] == 1


def test_skips_invalid_bar():
    db = _session(); _bar(db, "AAA", MON, 100.0)
    s = _run(db, {TUE: _bhav(("AAA", 100.0, 100, 90, 95, 100, 1))})  # high < low
    assert s["inserted"] == 0 and s["skipped_invalid"] == 1


def test_holiday_does_nothing_and_rerun_is_idempotent():
    db = _session(); _bar(db, "AAA", MON, 100.0)
    assert _run(db, {})["inserted"] == 0
    data = {TUE: _bhav(("AAA", 100.0, 100, 102, 99, 101, 1))}
    assert _run(db, data)["inserted"] == 1
    assert _run(db, data)["inserted"] == 0 and _count(db) == 2


def test_consecutive_missing_days_chain():
    db = _session(); _bar(db, "AAA", MON, 100.0)
    s = _run(db, {TUE: _bhav(("AAA", 100.0, 100, 103, 99, 102, 1)), WED: _bhav(("AAA", 102.0, 102, 104, 101, 103, 1))})
    assert s["inserted"] == 2 and _count(db) == 3


def test_index_symbols_ignored():
    db = _session(); _bar(db, "^NSEI", MON, 100.0)
    assert _run(db, {TUE: _bhav(("^NSEI", 100, 1, 2, 1, 2, 1))}, symbols=("^NSEI",))["inserted"] == 0


def test_conflicting_concurrent_insert_is_ignored(monkeypatch):
    db = _session(); _bar(db, "AAA", MON, 100.0)

    def fetch(d):
        if d == TUE:
            _bar(db, "AAA", TUE, 77.0)  # another writer lands the row after our existence check would run
        return _bhav(("AAA", 100.0, 100, 102, 99, 101, 1)) if d == TUE else None
    s = fill_candle_gaps_from_bhavcopy(db, ["AAA"], today=TUE, max_days=1, fetch=fetch)
    assert s["error"] is None and _count(db) == 2


def test_yahoo_upsert_later_overwrites_filled_row_in_place():
    from app.services.market_data import _upsert_downloaded
    db = _session(); _bar(db, "AAA", MON, 100.0)
    _run(db, {TUE: _bhav(("AAA", 100.0, 100, 102, 99, 101, 1))})
    cols = pd.MultiIndex.from_product([["AAA.NS"], ["Open", "High", "Low", "Close", "Adj Close", "Volume"]])
    df = pd.DataFrame([[100.5, 102.5, 99.5, 101.5, 101.5, 123]], columns=cols, index=pd.to_datetime([TUE]))
    _upsert_downloaded(db, {"AAA": "AAA.NS"}, df)
    db.commit()
    rows = db.scalars(select(OhlcvDaily).where(OhlcvDaily.trade_date == TUE)).all()
    assert len(rows) == 1 and rows[0].close == 101.5 and rows[0].corporate_action_adjusted is True


def test_never_raises_on_bad_fetch():
    db = _session()
    def boom(d): raise RuntimeError("x")
    s = fill_candle_gaps_from_bhavcopy(db, ["AAA"], today=TUE, fetch=boom)
    assert s["error"] == "RuntimeError"


def _index_file(day, close, change, name="Nifty 50"):
    return pd.DataFrame([{"Index Name": name, "Index Date": day.strftime("%d-%m-%Y"), "Open Index Value": close - 5,
                          "High Index Value": close + 10, "Low Index Value": close - 10,
                          "Closing Index Value": close, "Points Change": change}])


def test_index_candle_is_added_from_the_index_file_only_when_missing():
    db = _session(); _bar(db, "^NSEI", MON, 25000.0)
    asked = []

    def fetch(day):
        asked.append(day)
        return _index_file(TUE, 25100.0, 100.0) if day == TUE else None

    s = fill_index_candle_gaps(db, today=TUE, max_days=1, fetch=fetch)
    assert s["inserted"] == 1 and s["error"] is None
    assert db.scalar(select(OhlcvDaily.close).where(OhlcvDaily.symbol == "^NSEI", OhlcvDaily.trade_date == TUE)) == 25100.0
    asked.clear()
    assert fill_index_candle_gaps(db, today=TUE, max_days=1, fetch=fetch)["inserted"] == 0
    assert asked == []  # nothing missing: no download


def test_index_candle_is_skipped_for_another_days_file_or_a_gap_in_history():
    db = _session(); _bar(db, "^NSEI", MON, 25000.0)
    stale = fill_index_candle_gaps(db, today=TUE, max_days=0, fetch=lambda d: _index_file(MON, 25100.0, 100.0))
    jump = fill_index_candle_gaps(db, today=TUE, max_days=0, fetch=lambda d: _index_file(TUE, 30000.0, 100.0))
    assert stale["inserted"] == 0 and jump["inserted"] == 0 and jump["skipped_mismatch"] == 1
    assert _count(db) == 1
