"""INT-1 wiring tests — asserts NEW behaviour after intentional PIE fixes.

Uses in-memory SQLite via fixtures_pie builders only (never real portfolio.db).
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.models import PortfolioScoreSnapshot, StateTransition
from app.models_decisions import DecisionHistory
from app.services.portfolio_optimizer import (
    _MAX_POSITION_PCT,
    _STATE_ORDER,
    _clamp_state_step,
    analyze_portfolio,
)
from tests.fixtures_pie import (
    clear_caches,
    ensure_settings,
    make_account,
    make_fundamentals,
    make_holding,
    make_momentum,
    make_research,
    make_session,
    seed_thesis_state,
)


def test_clamp_state_step_promotions_limited_to_one_level():
    """Promotions (toward ACCUMULATE) are clamped to one step."""
    clamped, note = _clamp_state_step("HOLD", "ACCUMULATE")
    assert clamped == "CORE HOLD"
    assert note is not None and "Clamped:" in note
    assert "ACCUMULATE" in note and "CORE HOLD" in note
    clamped, note = _clamp_state_step("EXIT WATCH", "CORE HOLD")
    assert clamped == "CONSOLIDATE"
    # Adjacent moves are not clamped
    assert _clamp_state_step("HOLD", "CORE HOLD") == ("CORE HOLD", None)
    assert _clamp_state_step("HOLD", "HOLD") == ("HOLD", None)


def test_exit_watch_is_never_clamped_upward():
    """Deterioration is immediate: no demotion is ever clamped, esp. EXIT WATCH."""
    for prior in ("ACCUMULATE", "CORE HOLD", "HOLD", "CONSOLIDATE"):
        assert _clamp_state_step(prior, "EXIT WATCH") == ("EXIT WATCH", None)
    assert _clamp_state_step("ACCUMULATE", "CONSOLIDATE") == ("CONSOLIDATE", None)
    assert _clamp_state_step("CORE HOLD", "CONSOLIDATE") == ("CONSOLIDATE", None)


def test_state_transition_deterioration_is_immediate():
    """CHANGED: ACCUMULATE → EXIT WATCH is no longer clamped to CORE HOLD."""
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "JUMP", quantity=50, avg_price=100, last_price=100)
        make_fundamentals(db, "JUMP", quality="weak")
        make_momentum(
            db, "JUMP",
            momentum_score=15, rank_52w=5, ema_alignment=0,
            return_3m=-20, return_6m=-30,
        )
        seed_thesis_state(db, "JUMP", "ACCUMULATE", thesis_health=80, conviction_score=80)
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=True)
        h = result.holdings[0]
        assert h.recommendation == "EXIT WATCH"
        assert not any("Clamped:" in r for r in (h.recommendation_reasons or []))
        t = next(t for t in result.new_transitions if t["symbol"] == "JUMP")
        assert t["from_state"] == "ACCUMULATE"
        assert t["to_state"] == "EXIT WATCH"
        assert not any("Clamped:" in r for r in t["reasons"])
    finally:
        db.close()


def test_tiered_targets_cap_and_excess_get_zero():
    """NEW: over-target holdings get 0%; each target ≤ _MAX_POSITION_PCT; sum ≤ 100%."""
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        # 23 equal holdings → top 15 get tier weights, rest 0
        for i in range(23):
            sym = f"H{i:02d}"
            make_holding(db, acc.id, sym, quantity=10, avg_price=100, last_price=100)
            make_fundamentals(db, sym, quality="mid")
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=False)
        targets = [h.target_weight_pct for h in result.holdings]
        assert all(t <= _MAX_POSITION_PCT for t in targets)
        zeros = sum(1 for t in targets if t == 0.0)
        assert zeros == 8  # 23 - 15
        total = sum(targets)
        assert total <= 100.0 + 1.5
        assert total > 90.0  # still near full allocation for top-n
    finally:
        db.close()


def test_gv_mps_before_from_prior_score_snapshot():
    """NEW: gv_before/mps_before remap to prior PortfolioScoreSnapshot, not thesis scores."""
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "SNAP", quantity=10, avg_price=100, last_price=100)
        make_fundamentals(db, "SNAP", quality="strong")
        make_research(
            db, "SNAP",
            score_mgmt_execution=9, score_order_book=9, score_capex=8,
            score_moat=9, score_industry_tailwind=9,
        )
        # Prior thesis with misleading conviction/thesis_health
        seed_thesis_state(db, "SNAP", "HOLD", thesis_health=11, conviction_score=22)
        yesterday = date.today() - timedelta(days=1)
        db.add(
            PortfolioScoreSnapshot(
                account_scope="all",
                symbol="SNAP",
                score_date=yesterday,
                growth_visibility=70.0,
                mps=65.0,
                capital_allocation_score=50.0,
            )
        )
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=True)
        rows = db.scalars(
            select(StateTransition).where(StateTransition.symbol == "SNAP")
        ).all()
        assert rows
        tr = rows[0]
        assert tr.gv_before == 70.0
        assert tr.mps_before == 65.0
        # Must NOT have copied thesis conviction/health
        assert tr.gv_before != 22
        assert tr.mps_before != 11
        # DecisionHistory linked
        dh = db.scalars(
            select(DecisionHistory).where(DecisionHistory.symbol == "SNAP")
        ).first()
        assert dh is not None
        assert dh.gv_before == 70.0
        assert dh.mps_before == 65.0
        _ = result  # silence unused
    finally:
        db.close()


def test_same_day_update_preserves_from_state_and_upserts_decision():
    """NEW: same-day to_state edit keeps original from_state; DecisionHistory upserts."""
    from app.models import HoldingThesisState
    from app.services.portfolio_optimizer import _detect_and_record_transition

    db = make_session()
    try:
        seed_thesis_state(db, "SD", "HOLD", thesis_health=55, conviction_score=55)
        db.commit()

        t1 = _detect_and_record_transition(
            db, "all", "SD", "CORE HOLD", 60.0, 80.0, 75.0
        )
        assert t1 is not None
        assert t1["from_state"] == "HOLD"
        assert t1["to_state"] == "CORE HOLD"
        # Simulate persist updating thesis to intermediate
        state = db.scalars(
            select(HoldingThesisState).where(HoldingThesisState.symbol == "SD")
        ).first()
        state.recommendation = "CORE HOLD"
        db.flush()

        t2 = _detect_and_record_transition(
            db, "all", "SD", "ACCUMULATE", 70.0, 85.0, 80.0
        )
        assert t2 is not None
        assert t2["from_state"] == "HOLD"  # preserved: state before today's first change
        assert t2["to_state"] == "ACCUMULATE"

        rows = db.scalars(
            select(StateTransition).where(
                StateTransition.symbol == "SD",
                StateTransition.transition_date == date.today(),
            )
        ).all()
        assert len(rows) == 1
        assert rows[0].from_state == "HOLD"
        assert rows[0].to_state == "ACCUMULATE"

        dh_rows = db.scalars(
            select(DecisionHistory).where(
                DecisionHistory.symbol == "SD",
                DecisionHistory.decision_date == date.today(),
            )
        ).all()
        assert len(dh_rows) == 1
        assert dh_rows[0].previous_state == "HOLD"
        assert dh_rows[0].new_state == "ACCUMULATE"
        db.commit()
    finally:
        db.close()


def test_oscillation_deletes_decision_history():
    """NEW: flip back to today's from_state deletes StateTransition + DecisionHistory."""
    from app.models import HoldingThesisState
    from app.services.portfolio_optimizer import _detect_and_record_transition

    db = make_session()
    try:
        seed_thesis_state(db, "OSC", "HOLD", thesis_health=55, conviction_score=55)
        db.commit()
        t1 = _detect_and_record_transition(db, "all", "OSC", "CORE HOLD", 60.0, 80.0, 75.0)
        assert t1 is not None
        state = db.scalars(
            select(HoldingThesisState).where(HoldingThesisState.symbol == "OSC")
        ).first()
        state.recommendation = "CORE HOLD"
        db.flush()
        assert (
            db.scalars(select(DecisionHistory).where(DecisionHistory.symbol == "OSC")).first()
            is not None
        )

        back = _detect_and_record_transition(db, "all", "OSC", "HOLD", 55.0, 70.0, 70.0)
        assert back is None
        assert (
            db.scalars(
                select(StateTransition).where(StateTransition.symbol == "OSC")
            ).first()
            is None
        )
        assert (
            db.scalars(
                select(DecisionHistory).where(DecisionHistory.symbol == "OSC")
            ).first()
            is None
        )
        db.commit()
    finally:
        db.close()


def test_gap_fill_route_registered():
    from app.main import app

    paths = {
        (list(r.methods)[0] if r.methods else "GET", r.path)
        for r in app.routes
        if hasattr(r, "path") and hasattr(r, "methods") and r.methods
    }
    # Starlette may expand methods; check path presence
    gap_paths = [p for m, p in paths if p == "/api/fundamentals/admin/gap-fill"]
    assert gap_paths
    assert any(
        getattr(r, "path", None) == "/api/fundamentals/admin/gap-fill"
        and "POST" in (getattr(r, "methods", set()) or set())
        for r in app.routes
    )
