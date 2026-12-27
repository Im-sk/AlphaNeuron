"""Automatic scanner data checks (scanner_data_guard)."""

from datetime import date, datetime
from types import SimpleNamespace as NS

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import OhlcvDaily, StockUnifiedSnapshot
from app.services import scanner_data_guard as g


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def _bar(db, sym, d, fetched):
    db.add(OhlcvDaily(symbol=sym, trade_date=d, close=100.0, volume=1000.0, source="yahoo",
                      corporate_action_adjusted=True, fetched_at=fetched))


def test_candles_stale_and_partial():
    db = _db()
    d18, d17 = date(2026, 12, 18), date(2026, 12, 17)
    _bar(db, "^NSEI", d18, datetime(2026, 12, 18, 12, 0))
    _bar(db, "GOOD", d18, datetime(2026, 12, 18, 11, 0))      # after 15:30 IST
    _bar(db, "PART", d18, datetime(2026, 12, 18, 4, 29))      # 09:59 IST -> partial
    _bar(db, "OLD", d17, datetime(2026, 12, 17, 12, 0))       # stale
    db.commit()
    stale, partial, expected = g.check_candles(db, ["GOOD", "PART", "OLD", "NOHIST"])
    assert stale == ["OLD"] and partial == ["PART"] and expected == d18


def test_relvol_and_fundamentals_and_summary():
    assert g.check_relvol([NS(relative_volume=0.1)] * 20)["severity"] == "error"
    assert g.check_relvol([NS(relative_volume=0.9)] * 20) is None
    db = _db()
    db.add(StockUnifiedSnapshot(symbol="OK", operating_margin=21.9, profit_growth=34.0, roe=18.0))
    db.add(StockUnifiedSnapshot(symbol="BAD", operating_margin=2191.0))
    db.commit()
    assert g.check_fundamentals(db)["examples"] == ["BAD"]
    ok = {"ok": True, "issues": [], "healed": {}}
    assert g.summary_line(ok) == "✅ Data check passed"
    bad = {"ok": False, "issues": [g._issue("units", "error", "unit bug", ["X 21.9->2191.0"])], "healed": {}}
    assert g.summary_line(bad) == "❌ Data check: unit bug [1: X 21.9->2191.0]"


def test_units_check_catches_double_scaling(monkeypatch):
    db = _db()
    db.add(StockUnifiedSnapshot(symbol="SCR", operating_margin=21.9, fundamentals_source="screener"))
    db.commit()
    assert g.check_units(db) is None  # fixed reader: evidence == stored value

    def buggy(db_, sym, snap=None):
        return {"all_criteria": [{"evidence": {"operating_margin_pct": snap.operating_margin * 100}}]}

    monkeypatch.setattr("app.services.turnaround_detector.evaluate_symbol", buggy)
    res = g.check_units(db)
    assert res["severity"] == "error" and res["examples"] == ["SCR 21.9->2190.0"]


def test_run_heals_partial_candles(monkeypatch):
    db = _db()
    d18 = date(2026, 12, 18)
    _bar(db, "^NSEI", d18, datetime(2026, 12, 18, 12, 0))
    _bar(db, "PART", d18, datetime(2026, 12, 18, 4, 29))
    db.commit()
    monkeypatch.setattr(g, "_universe", lambda db_: ["PART"])

    def heal(db_, syms):
        row = db_.query(OhlcvDaily).filter_by(symbol="PART").one()
        row.fetched_at = datetime(2026, 12, 18, 13, 0)
        db_.commit()
        return len(syms)

    monkeypatch.setattr(g, "_heal_candles", heal)
    res = g.run_scanner_data_guard(db, heal=True, metrics=[])
    assert res["healed"] == {"candles_refetched": 1}
    assert not [i for i in res["issues"] if i["check"] == "candles"]
    res2 = g.run_scanner_data_guard(db, heal=False, metrics=[])
    assert res2["ok"] and g.last_guard_result["checked_at"] == res2["checked_at"]


def test_in_progress_session_is_not_partial():
    db = _db()
    d21 = date(2026, 12, 21)
    _bar(db, "^NSEI", d21, datetime(2026, 12, 21, 8, 55))
    _bar(db, "LIVE", d21, datetime(2026, 12, 21, 8, 55))  # 14:25 IST, market open
    db.commit()
    during = datetime(2026, 12, 21, 9, 0)   # 14:30 IST
    after = datetime(2026, 12, 21, 11, 0)   # 16:30 IST
    assert g.check_candles(db, ["LIVE"], now=during)[1] == []
    assert g.check_candles(db, ["LIVE"], now=after)[1] == ["LIVE"]
