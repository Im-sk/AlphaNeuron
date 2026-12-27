"""IPO/SME candle backfill from the NSE bhavcopy: additive only, stops at corporate actions."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import IPOListing, OhlcvDaily
from app.services.ipo_history_backfill import backfill_ipo_history

D1, D2, D3, D4 = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)


def _session():
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(e)
    return sessionmaker(bind=e, autoflush=False, autocommit=False, future=True)()


def _ipo(db, sym, listed):
    db.add(IPOListing(symbol=sym, company_name=sym, listing_date=listed, issue_price=100.0))
    db.commit()


def _file(rows):
    """rows: (symbol, series, prev, o, h, l, c, qty)"""
    return pd.DataFrame(rows, columns=["SYMBOL", "SERIES", "PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE",
                                       "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY"])


def _fetcher(files):
    def f(day):
        if day in files:
            return files[day], "ok"
        return None, "none"
    return f


def _closes(db, sym):
    return [(d, c) for d, c in db.execute(select(OhlcvDaily.trade_date, OhlcvDaily.close)
                                           .where(OhlcvDaily.symbol == sym).order_by(OhlcvDaily.trade_date)).all()]


def test_sme_series_backfilled_from_listing_day_and_dry_run_writes_nothing():
    db = _session()
    _ipo(db, "SMECO", D2)  # listed Tue: Monday's file must NOT create a candle
    files = {
        D1: _file([("SMECO", "SM", 100, 100, 101, 99, 100, 5000)]),
        D2: _file([("SMECO", "SM", 100, 105, 110, 104, 108, 9000)]),
        D3: _file([("SMECO", "ST", 108, 108, 112, 107, 111, 7000)]),
    }
    out = backfill_ipo_history(db, today=D3, dry_run=True, fetch=_fetcher(files), pause_s=0)
    assert out["inserted"] == 2 and out["symbols_filled"] == 1
    assert db.scalar(select(func.count()).select_from(OhlcvDaily)) == 0          # dry run wrote nothing
    out = backfill_ipo_history(db, today=D3, dry_run=False, fetch=_fetcher(files), pause_s=0)
    assert _closes(db, "SMECO") == [(D2, 108.0), (D3, 111.0)]
    row = db.scalars(select(OhlcvDaily)).first()
    assert row.source == "yahoo" and row.corporate_action_adjusted is False
    # idempotent + resumable: a re-run adds nothing
    again = backfill_ipo_history(db, today=D3, dry_run=False, fetch=_fetcher(files), pause_s=0)
    assert again["inserted"] == 0 and len(_closes(db, "SMECO")) == 2


def test_symbols_yahoo_already_serves_are_never_touched():
    db = _session()
    _ipo(db, "MAINCO", D1)
    db.add(OhlcvDaily(symbol="MAINCO", trade_date=D1, open=50, high=51, low=49, close=50, adjusted_close=50,
                      volume=1, source="yahoo", corporate_action_adjusted=True, fetched_at=datetime.now(timezone.utc)))
    db.commit()
    files = {D2: _file([("MAINCO", "EQ", 50, 50, 52, 49, 51, 1000)])}
    out = backfill_ipo_history(db, today=D2, dry_run=False, fetch=_fetcher(files), pause_s=0)
    assert out["targets"] == 0 and len(_closes(db, "MAINCO")) == 1


def test_stops_at_corporate_action_instead_of_creating_a_fake_jump():
    db = _session()
    _ipo(db, "BONUSCO", D1)
    files = {
        D1: _file([("BONUSCO", "SM", 100, 100, 101, 99, 100, 5000)]),
        D2: _file([("BONUSCO", "SM", 100, 100, 101, 99, 100, 5000)]),
        D3: _file([("BONUSCO", "SM", 50, 50, 52, 49, 51, 5000)]),   # 1:1 bonus: prev close is now 50, ours is 100
        D4: _file([("BONUSCO", "SM", 51, 51, 53, 50, 52, 5000)]),
    }
    out = backfill_ipo_history(db, today=D4, dry_run=False, fetch=_fetcher(files), pause_s=0)
    assert [c for _, c in _closes(db, "BONUSCO")] == [100.0, 100.0]          # nothing after the bonus
    assert out["stopped_corporate_action"] == [{"symbol": "BONUSCO", "date": D3.isoformat()}]


def test_download_failure_aborts_and_is_resumable():
    db = _session()
    _ipo(db, "RESUME", D1)
    ok = {D1: _file([("RESUME", "SM", 100, 100, 101, 99, 100, 10)]),
          D3: _file([("RESUME", "SM", 100, 101, 103, 100, 102, 10)])}

    def flaky(day):
        if day == D2:
            return None, "error"
        return ok.get(day), ("ok" if day in ok else "none")

    out = backfill_ipo_history(db, today=D3, dry_run=False, fetch=flaky, pause_s=0)
    assert out["error"] == "download_failed" and out["aborted_on"] == D2.isoformat()
    assert len(_closes(db, "RESUME")) == 1                                    # D3 must not be filled past the hole
    out = backfill_ipo_history(db, today=D3, dry_run=False, fetch=_fetcher({**ok, D2: _file(
        [("RESUME", "SM", 100, 100, 102, 99, 101, 10)])}), pause_s=0)
    assert [c for _, c in _closes(db, "RESUME")] == [100.0, 101.0, 102.0]


def test_nightly_window_skips_old_never_published_ipos():
    db = _session()
    _ipo(db, "OLDGHOST", date(2025, 1, 10))
    _ipo(db, "NEWIPO", D3)
    calls = []

    def fetch(day):
        calls.append(day)
        return None, "none"

    out = backfill_ipo_history(db, today=D4, lookback_days=15, dry_run=False, fetch=fetch, pause_s=0)
    assert out["targets"] == 1                      # only the new IPO is a nightly target
    assert min(calls) >= D3


def test_holiday_file_with_previous_sessions_date_is_rejected():
    from app.services.ipo_history_backfill import file_is_for_day
    df = _file([("X", "SM", 1, 1, 1, 1, 1, 1)]).assign(DATE1="24-Dec-2026")
    assert file_is_for_day(df, D4)                                # genuine Dec-24 file
    assert not file_is_for_day(df, date(2026, 12, 25))            # same content served under the holiday's date
    assert file_is_for_day(df.drop(columns=["DATE1"]), D4)        # no date column: unchanged behaviour


def test_gap_fill_ignores_a_stale_holiday_file(monkeypatch):
    from app.services import candle_gap_fill as cgf, nse_data
    df = _file([("X", "EQ", 1, 1, 1, 1, 1, 1)]).assign(DATE1="24-Dec-2026")
    monkeypatch.setattr(nse_data, "_fetch_bhavcopy", lambda d: df)
    assert cgf._default_fetch(D4) is df
    assert cgf._default_fetch(date(2026, 12, 25)) is None


def test_special_weekend_session_is_not_mistaken_for_a_price_jump():
    """Budget-day style Saturday session: skipping it would make Monday's PREV_CLOSE look like a bonus."""
    db = _session()
    fri, sat, mon = date(2026, 12, 18), date(2026, 12, 19), date(2026, 12, 21)
    _ipo(db, "BUDGETCO", fri)
    files = {
        fri: _file([("BUDGETCO", "SM", 100, 100, 101, 99, 100, 10)]),
        sat: _file([("BUDGETCO", "SM", 100, 100, 112, 99, 110, 10)]),   # special Saturday session: +10 %
        mon: _file([("BUDGETCO", "SM", 110, 110, 113, 109, 111, 10)]),
    }
    out = backfill_ipo_history(db, today=mon, dry_run=False, fetch=_fetcher(files), pause_s=0)
    assert out["stopped_corporate_action"] == []
    assert [c for _, c in _closes(db, "BUDGETCO")] == [100.0, 110.0, 111.0]


def test_stops_on_split_even_when_prev_close_is_unadjusted():
    """NSE's PREV_CLOSE stays at the old price on a split day; the >25 % one-day move is what gives it away."""
    db = _session()
    _ipo(db, "SPLITCO", D1)
    files = {
        D1: _file([("SPLITCO", "SM", 200, 200, 205, 195, 200, 100)]),
        D2: _file([("SPLITCO", "SM", 200, 200, 206, 198, 204, 100)]),
        D3: _file([("SPLITCO", "SM", 204, 35, 36, 33, 34, 100)]),     # 1:5 bonus, PREV_CLOSE still 204
        D4: _file([("SPLITCO", "SM", 34, 34, 36, 33, 35, 100)]),
    }
    out = backfill_ipo_history(db, today=D4, dry_run=False, fetch=_fetcher(files), pause_s=0)
    assert [c for _, c in _closes(db, "SPLITCO")] == [200.0, 204.0]
    assert out["stopped_corporate_action"] == [{"symbol": "SPLITCO", "date": D3.isoformat()}]
