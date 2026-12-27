from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Holding, IPOListing, OhlcvDaily, WatchlistItem, WatchlistList, Account
from app.services import ohlcv_backfill as ob

TODAY = date(2026, 9, 30)


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def _bar(db, sym, d):
    db.add(OhlcvDaily(symbol=sym, trade_date=d, close=1.0, adjusted_close=1.0, source="yahoo"))


def _frame(ysyms, start, end=None, first=None):
    days = pd.bdate_range(first or start, TODAY)
    cols = {}
    for f in ("Open", "High", "Low", "Close", "Adj Close", "Volume"):
        for s in ysyms:
            cols[(f, s)] = [10.0 if f != "Adj Close" else 9.5] * len(days)
    df = pd.DataFrame(cols, index=days)
    df.columns = pd.MultiIndex.from_tuples(df.columns)
    return df


def _good_dl(ysyms, start, end=None):
    return _frame(ysyms, start)


def _seed_ipos(db, n=3, listed=date(2026, 6, 1)):
    for i in range(n):
        db.add(IPOListing(symbol=f"IPO{i}", listing_date=listed))
    db.commit()


def test_plan_ipos_ranges():
    db = _db()
    _seed_ipos(db, 2)
    _bar(db, "IPO1", date(2026, 7, 15))  # partial: head gap
    _bar(db, "IPO1", TODAY)
    db.add(IPOListing(symbol="OLD", listing_date=date(2020, 1, 1)))
    db.commit()
    p = ob.plan_backfill(db, scope="ipos", today=TODAY)
    assert p["symbols"] == ["IPO0", "IPO1"]
    it = {i["symbol"]: i for i in p["items"]}
    assert it["IPO0"]["ranges"][0] == {"start": date(2026, 6, 1), "end": None, "kind": "no_history"}
    r = it["IPO1"]["ranges"][0]
    assert r["kind"] == "head" and r["end"] == date(2026, 7, 14)


def test_plan_tracked_history():
    db = _db()
    acc = Account(name="a")
    db.add(acc)
    db.flush()
    db.add(Holding(account_id=acc.id, symbol="AAA", quantity=1, avg_price=1))
    wl = WatchlistList(name="w")
    db.add(wl)
    db.flush()
    db.add(WatchlistItem(list_id=wl.id, symbol="BBB"))
    _bar(db, "AAA", date(2024, 5, 7))
    _bar(db, "BBB", date(2020, 12, 31))  # covered
    db.commit()
    p = ob.plan_backfill(db, scope="tracked_history", today=TODAY)
    assert p["symbols"] == ["AAA"]
    assert p["items"][0]["ranges"][0]["start"] == date(2021, 1, 1)
    assert p["items"][0]["ranges"][0]["end"] == date(2024, 5, 6)


def test_run_idempotent_and_convention():
    db = _db()
    _seed_ipos(db, 2)
    s1 = ob.run_backfill(db, scope="ipos", downloader=_good_dl, state_path=None, pause_s=0, today=TODAY)
    assert s1["ok"] == 2 and s1["failed"] == 0 and s1["rows_inserted"] > 100
    n = db.scalar(select(func.count()).select_from(OhlcvDaily))
    assert n == s1["rows_inserted"]
    row = db.scalars(select(OhlcvDaily).where(OhlcvDaily.symbol == "IPO0")).first()
    assert row.source == "yahoo" and row.corporate_action_adjusted is True
    assert row.close == 10.0 and row.adjusted_close == 9.5 and row.volume == 10.0
    s2 = ob.run_backfill(db, scope="ipos", downloader=_good_dl, state_path=None, pause_s=0, today=TODAY)
    assert s2["symbols_planned"] == 0 and s2["rows_inserted"] == 0
    assert db.scalar(select(func.count()).select_from(OhlcvDaily)) == n


def test_no_duplicates_when_partial():
    db = _db()
    _seed_ipos(db, 1)
    _bar(db, "IPO0", date(2026, 7, 15))
    db.commit()
    s = ob.run_backfill(db, scope="ipos", downloader=_good_dl, state_path=None, pause_s=0, today=TODAY)
    assert s["ok"] == 1
    dates = [r[0] for r in db.execute(select(OhlcvDaily.trade_date).where(OhlcvDaily.symbol == "IPO0"))]
    assert len(dates) == len(set(dates))
    assert date(2026, 7, 15) in dates and date(2026, 6, 1) in dates


def test_resumable_after_stop():
    db = _db()
    _seed_ipos(db, 4)
    calls = {"n": 0}

    def dl(ysyms, start, end=None):
        calls["n"] += 1
        return _frame(ysyms, start)

    s = ob.run_backfill(db, scope="ipos", max_symbols=2, batch_size=1, downloader=dl, state_path=None, pause_s=0, today=TODAY)
    assert s["ok"] == 2 and s["skipped"] == 2
    s = ob.run_backfill(db, scope="ipos", downloader=dl, state_path=None, pause_s=0, today=TODAY)
    assert s["symbols_planned"] == 2 and s["ok"] == 2


def test_failure_stop_after_5_errors():
    db = _db()
    _seed_ipos(db, 12)

    def bad(ysyms, start, end=None):
        raise RuntimeError("boom")

    s = ob.run_backfill(db, scope="ipos", batch_size=3, downloader=bad, state_path=None, pause_s=0, today=TODAY)
    assert s["failed"] == 5 and s["ok"] == 0 and s["stopped_early"]
    assert len(s["failures"]) == 5


def test_no_data_recorded_and_never_raises():
    db = _db()
    _seed_ipos(db, 2)
    s = ob.run_backfill(db, scope="ipos", downloader=lambda y, st, e=None: pd.DataFrame(), state_path=None, pause_s=0, today=TODAY)
    assert s["failed"] == 2 and "no_data" in s["failures"][0]["reason"]
    s = ob.run_backfill(db, scope="nope", state_path=None)  # unknown scope -> summary, no raise
    assert s["stopped_early"]


def test_state_yahoo_first_bar_suppresses_retry():
    db = _db()
    _seed_ipos(db, 1)
    state = {"IPO0": {"yahoo_first_bar": "2026-06-20"}}
    _bar(db, "IPO0", date(2026, 6, 20))
    _bar(db, "IPO0", TODAY)
    db.commit()
    assert ob.plan_backfill(db, scope="ipos", today=TODAY, state=state)["total"] == 0


def test_status():
    db = _db()
    _seed_ipos(db, 2)
    _bar(db, "IPO0", date(2026, 6, 1))
    db.commit()
    st = ob.backfill_status(db, today=TODAY)
    assert st["ipos_last_12m"]["total"] == 2 and st["ipos_last_12m"]["without_history"] == 1
