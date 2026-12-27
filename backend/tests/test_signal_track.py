"""Signal track record: episodes recorded once, judged from the next open, honest about thin data."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
import app.models_reco_log  # noqa: F401
import app.models_signal_track  # noqa: F401
from app.db import Base
from app.models import CorporateAction, OhlcvDaily
from app.models_reco_log import RecommendationLog
from app.models_signal_track import SignalEpisode
from app.services import signal_track as st

# 80 weekday sessions
DAYS = [d for d in (date(2026, 6, 1) + timedelta(days=i) for i in range(130)) if d.weekday() < 5][:80]


def _session():
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(e)
    return sessionmaker(bind=e, autoflush=False, autocommit=False, future=True)()


def _series(db, sym, closes, opens=None):
    for i, c in enumerate(closes):
        o = opens[i] if opens else c
        db.add(OhlcvDaily(symbol=sym, trade_date=DAYS[i], open=o, high=max(o, c), low=min(o, c), close=c,
                          adjusted_close=c, volume=1, source="yahoo", corporate_action_adjusted=True,
                          fetched_at=datetime.now(timezone.utc)))
    db.commit()


def _nifty(db, closes=None):
    _series(db, "^NSEI", closes or [100.0] * len(DAYS))


def _row(sym, stype="breakout", source="scanner", **kw):
    return {"source": source, "signal_type": stype, "symbol": sym, **kw}


def _episodes(db):
    return db.scalars(select(SignalEpisode).order_by(SignalEpisode.signal_date, SignalEpisode.id)).all()


def test_staying_on_a_list_is_one_signal_and_reentry_after_a_gap_is_new():
    db = _session(); _nifty(db)
    for d in DAYS[0:4]:
        st.record_rows(db, [_row("ABC")], d, DAYS)
    assert len(_episodes(db)) == 1
    st.record_rows(db, [_row("ABC")], DAYS[7], DAYS)          # off for 3 sessions: same episode
    assert len(_episodes(db)) == 1
    st.record_rows(db, [_row("ABC")], DAYS[20], DAYS)         # long gap: new signal
    assert len(_episodes(db)) == 2
    assert st.record_rows(db, [_row("ABC")], DAYS[20], DAYS) == 0   # re-run adds nothing


def test_holding_recommendation_counts_only_when_it_changes():
    db = _session(); _nifty(db)
    assert st.record_rows(db, [_row("ABC", "rec_hold", "holding")], DAYS[0], DAYS) == 1
    assert st.record_rows(db, [_row("ABC", "rec_hold", "holding")], DAYS[30], DAYS) == 0
    assert st.record_rows(db, [_row("ABC", "rec_accumulate", "holding")], DAYS[31], DAYS) == 1
    assert st.record_rows(db, [_row("ABC", "rec_hold", "holding")], DAYS[31], DAYS) == 0   # same day: first stands
    assert st.record_rows(db, [_row("ABC", "rec_hold", "holding")], DAYS[32], DAYS) == 1


def test_entry_is_next_open_and_results_compare_with_nifty():
    db = _session()
    _nifty(db, [100.0 + i for i in range(80)])
    closes = [100.0] * 80
    opens = [100.0] * 80
    opens[1], closes[5] = 110.0, 121.0                         # next open 110, 5th session close 121 = +10 %
    _series(db, "ABC", closes, opens)
    st.record_rows(db, [_row("ABC", "setup_pivot", entry_trigger=120.0, stop=90.0)], DAYS[0], DAYS)
    r = st.evaluate(db)[0]["results"]["5"]
    assert r["status"] == "ok" and round(r["ret"], 4) == 0.10
    assert round(r["vs_nifty"], 4) == round(0.10 - (105.0 / 101.0 - 1), 4)
    assert r["stop_hit"] is False and r["triggered"] is True


def test_future_horizon_is_pending_and_a_split_is_excluded():
    db = _session(); _nifty(db)
    _series(db, "SPLIT", [100.0] * 3 + [20.0] * 77)
    _series(db, "ABC", [100.0] * 80)
    st.record_rows(db, [_row("SPLIT"), _row("ABC")], DAYS[0], DAYS)
    st.record_rows(db, [_row("ABC", "recovery")], DAYS[70], DAYS)
    by = {(i["symbol"], i["signal_type"]): i["results"] for i in st.evaluate(db)}
    assert by[("SPLIT", "breakout")]["5"]["status"] == "split"
    assert by[("ABC", "recovery")]["5"]["status"] == "ok"
    assert by[("ABC", "recovery")]["20"]["status"] == "pending"


def _item(day, vs_list, stype="breakout"):
    res = {"status": "ok", "ret": vs_list, "vs_nifty": vs_list, "vs_list": vs_list, "max_up": 0, "max_down": 0,
           "stop_hit": None, "triggered": None}
    return {"signal_type": stype, "signal_date": str(day), "results": {str(n): res for n in st.HORIZONS}}


def test_no_verdict_on_thin_data_then_working_or_not():
    few = st.summarize([_item(DAYS[i], 0.05) for i in range(12)])
    assert few[0]["verdict"] == "Too few to judge"
    one_day = st.summarize([_item(DAYS[0], 0.05) for _ in range(60)])
    assert one_day[0]["verdict"] == "Too few to judge"          # 60 results but only one signal day
    good = st.summarize([_item(DAYS[i % 20], 0.05 if i % 10 else -0.01) for i in range(60)])
    assert good[0]["verdict"] == "Working" and good[0]["beat_list_pct"] == 90.0
    coin = st.summarize([_item(DAYS[i % 20], 0.05 if i % 2 else -0.05) for i in range(60)])
    assert coin[0]["verdict"] == "No clear edge"
    # for an "avoid" signal, lagging the list is the success
    avoid = st.summarize([_item(DAYS[i % 20], -0.05, "rec_exit_watch") for i in range(40)])
    assert avoid[0]["verdict"] == "Working" and avoid[0]["direction"] == "avoid"


def test_import_from_old_recommendation_log_is_idempotent():
    db = _session(); _nifty(db)
    for d, rec in ((DAYS[0], "HOLD"), (DAYS[10], "HOLD"), (DAYS[20], "CORE HOLD")):
        db.add(RecommendationLog(log_date=d, account_scope="all", symbol="ABC", score_version="v", rec_final=rec))
    db.commit()
    assert st.import_recommendation_log(db) == 2
    assert st.import_recommendation_log(db) == 0
    assert [e.signal_type for e in _episodes(db)] == ["rec_hold", "rec_core_hold"]


def test_scanner_rows_take_every_tab_and_the_setups():
    data = {"sections": {"breakout": {"rows": [{"symbol": "A"}, {"symbol": "B"}]},
                         "recovery": {"rows": [{"symbol": "C"}]}},
            "errors": {"recovery": "X"},
            "setups": [{"symbol": "A", "kind": "pivot", "entry": 10.0, "stop": 9.0, "score": 70, "why": "w"}]}
    rows = st.scanner_rows(data)
    assert [(r["signal_type"], r["symbol"]) for r in rows] == [("breakout", "A"), ("breakout", "B"), ("setup_pivot", "A")]


def test_a_split_after_the_signal_rescales_the_stored_stop_and_trigger():
    db = _session(); _nifty(db)
    _series(db, "ABC", [50.0] * 80)                            # history already re-downloaded at the new scale
    st.record_rows(db, [_row("ABC", "setup_pivot", entry_trigger=120.0, stop=90.0)], DAYS[0], DAYS)
    db.add(CorporateAction(symbol="ABC", action_date=DAYS[3], action_type="split", ratio=2, source="yahoo"))
    db.commit()
    r = st.evaluate(db)[0]["results"]["5"]
    assert r["stop_hit"] is False and r["triggered"] is False   # 50 against stop 45 and trigger 60
