"""D2: closed-day placeholder candles are skipped; a new split re-downloads that stock's history."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from app.models import CorporateAction, OhlcvDaily, WatchlistItem
from app.services import corporate_actions as ca
from app.services import market_calendar as mc
from app.services import market_data as md
from tests.fixtures_pie import make_session

HOLIDAY, SESSION, SUNDAY = date(2026, 9, 14), date(2026, 9, 15), date(2026, 9, 13)


@pytest.fixture(autouse=True)
def _calendar(monkeypatch):
    monkeypatch.setattr(mc, "holidays", lambda refresh=False: {HOLIDAY.isoformat()})


def _frame(ysym, bars):
    """bars: {date: (open, high, low, close, volume)}"""
    fields = ["Open", "High", "Low", "Close", "Volume"]
    cols = pd.MultiIndex.from_tuples([(f, ysym) for f in fields])
    return pd.DataFrame([list(v) for v in bars.values()], index=pd.to_datetime(list(bars)), columns=cols)


def _dates(db, symbol):
    return sorted(r.trade_date for r in db.query(OhlcvDaily).filter(OhlcvDaily.symbol == symbol))


def test_flat_zero_volume_bar_on_a_closed_day_is_not_stored():
    db = make_session()
    bars = {SUNDAY: (101, 103, 99, 100, 500),                       # weekend special session: real volume
            HOLIDAY: (2869, 2869, 2869, 2869, 0),                   # placeholder
            SESSION: (100, 100, 100, 100, 0)}                       # quiet session on an open day
    md._upsert_downloaded(db, {"ABC": "ABC.NS"}, _frame("ABC.NS", bars))
    assert _dates(db, "ABC") == [SUNDAY, SESSION]
    junk = {SESSION: (3500, 3600, 3400, 3500, 900), date(2026, 9, 16): (14.45, 14.45, 14.45, 14.45, 0)}
    md._upsert_downloaded(db, {"XYZ": "XYZ.NS"}, _frame("XYZ.NS", junk))
    assert _dates(db, "XYZ") == [SESSION]                            # open day, but no trade at 1/240th the price
    md._upsert_downloaded(db, {"^NSEI": "^NSEI"}, _frame("^NSEI", {HOLIDAY: (1, 1, 1, 1, 0)}))
    assert _dates(db, "^NSEI") == [HOLIDAY]                          # indices carry no volume


def test_holiday_cache_keeps_earlier_years(monkeypatch, tmp_path):
    monkeypatch.undo()
    path = tmp_path / "h.json"
    path.write_text('{"fetched_at": "2026-01-01T00:00:00", "dates": ["2026-09-14"]}')
    monkeypatch.setattr(mc, "_cache_path", lambda: path)
    monkeypatch.setattr(mc, "_fetch_holidays", lambda: ["2027-01-26"])
    assert mc.holidays(refresh=True) == {"2026-09-14", "2027-01-26"}


def test_recent_split_redownloads_history_from_the_first_stored_day(monkeypatch):
    db = make_session()
    db.add(WatchlistItem(symbol="ABC", list_id=1))
    db.add(OhlcvDaily(symbol="ABC", trade_date=date(2026, 9, 1), close=1000, source="yahoo",
                      fetched_at=datetime.now(timezone.utc)))
    db.add(CorporateAction(symbol="ABC", action_date=date(2026, 9, 10), action_type="split", ratio=2,
                           source="yahoo"))
    db.commit()
    monkeypatch.setattr(ca, "refresh_corporate_actions", lambda db, s: {"attempted": len(s), "written": 0})
    asked = []

    def download(symbols, start):
        asked.append((symbols, start))
        return _frame(symbols[0], {date(2026, 9, 1): (500, 505, 495, 500, 10)})

    monkeypatch.setattr(ca, "_download_daily", download)
    out = ca.refresh_and_repair(db, today=date(2026, 10, 1))
    assert out["repaired"] == ["ABC"] and asked == [(["ABC.NS"], date(2026, 9, 1))]
    assert db.query(OhlcvDaily).one().close == 500
    assert ca.refresh_and_repair(db, today=date(2027, 3, 1))["repaired"] == []      # old split: left alone
