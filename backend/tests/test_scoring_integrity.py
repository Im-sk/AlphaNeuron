"""O1: one promotion step per day, no false moves across a recalibration, versioned track record."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from app.models import HoldingThesisState, PortfolioScoreSnapshot, StateTransition
from app.models_decisions import DecisionHistory
from app.services import decision_history as dh
from app.services import portfolio_optimizer as po
from app.services import score_explain
from app.services import signal_track as st
from tests.fixtures_pie import make_session


def _holding(rec):
    return SimpleNamespace(symbol="ABC", recommendation=rec, recommendation_reasons=[], data_notes=[])


def test_promotion_is_one_step_per_day_not_per_saved_run():
    db = make_session()
    today = date.today()
    low, mid, high = po._STATE_ORDER[-3], po._STATE_ORDER[-2], po._STATE_ORDER[-1]
    db.add(HoldingThesisState(account_scope="all", symbol="ABC", recommendation=low,
                              score_date=today - timedelta(days=1)))
    db.commit()
    h = _holding(high)
    po._apply_stepwise_clamps(db, "all", [h])
    assert h.recommendation == mid                                    # first run of the day: one step

    state = db.query(HoldingThesisState).one()                        # that run was saved
    state.recommendation, state.score_date = mid, today
    db.add(StateTransition(account_scope="all", symbol="ABC", transition_date=today, from_state=low, to_state=mid))
    db.commit()
    again = _holding(high)
    po._apply_stepwise_clamps(db, "all", [again])
    assert again.recommendation == mid                                # second run: still one step, not two


def _snapshot(db, day):
    db.add(PortfolioScoreSnapshot(account_scope="all", symbol="ABC", score_date=day, growth_visibility=50, mps=50))


def test_history_across_a_recalibration_shows_no_gv_move():
    db = make_session()
    dh.DecisionHistory.__table__.create(bind=db.get_bind(), checkfirst=True)
    before, after = date(2026, 9, 29), date(2026, 10, 1)             # straddles the 1-Oct recalibration
    _snapshot(db, before)
    _snapshot(db, after)
    db.add(DecisionHistory(account_scope="all", symbol="ABC", previous_state="HOLD", new_state="CORE HOLD",
                           decision_date=after, trigger="score change", reason="GV 40→70; MPS 50→60",
                           gv_before=40, gv_after=70, mps_before=50, mps_after=60, alloc_before=30, alloc_after=50))
    db.commit()
    assert dh.recalibration_crossed(db, "all", "ABC", after) == date(2026, 10, 1)
    row = dh.list_decision_history(db)[0]
    assert row["recalibrated_on"] == "2026-10-01" and row["gv_before"] is None and row["alloc_after"] is None
    assert row["mps_after"] == 60 and row["trigger"] == "scoring update" and "GV" not in (row["reason"] or "")


def test_history_on_one_side_of_the_boundary_is_untouched():
    db = make_session()
    _snapshot(db, date(2026, 10, 5))
    db.commit()
    assert dh.recalibration_crossed(db, "all", "ABC", date(2026, 10, 9)) is None
    assert dh.recalibration_crossed(db, "all", "NOHIST", date(2026, 10, 1)) is None
    assert dh.drop_gv_lines("MPS 50→60; + Capacity") == "MPS 50→60; + Capacity"


def test_track_record_can_keep_only_todays_rules(monkeypatch):
    now = st.current_versions()
    items = [{"source": "holding", "score_version": v, "signal_type": "rec_hold", "symbol": s,
              "signal_date": "2026-10-01", "results": {str(n): {"status": "pending"} for n in st.HORIZONS}}
             for s, v in (("OLD", "k3_v1"), ("NEW", now["holding"]))]
    monkeypatch.setattr(st, "evaluate", lambda db: items)
    everything = st.track_record(None)
    assert everything["total_signals"] == 2 and everything["older_rule_signals"] == 1
    current = st.track_record(None, current_only=True)
    assert [i["symbol"] for i in current["recent"]] == ["NEW"]


def test_explain_shows_no_gv_change_across_a_recalibration():
    def snap(day, gv):
        return PortfolioScoreSnapshot(symbol="ABC", score_date=day, growth_visibility=gv, capital_allocation_score=gv)

    across = [snap(date(2026, 10, 1), 70), snap(date(2026, 9, 29), 40)]
    assert score_explain._what_changed_for_score_type("capital_allocation", across, "capital_allocation_score") is None
    same_side = [snap(date(2026, 10, 9), 70), snap(date(2026, 10, 5), 40)]
    assert score_explain._what_changed_for_score_type("capital_allocation", same_side,
                                                      "capital_allocation_score")["net"] == 30
