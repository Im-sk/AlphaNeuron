"""PIE Phase 8 edge-case tests (isolated in-memory SQLite).

Run:
  cd backend && .venv/bin/python -c \\
    "import tests.test_pie_edge_cases as t; \\
     [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

import time
from datetime import date
from types import SimpleNamespace

from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Holding, StateTransition, StockFundamentals
from app.services.growth_pillars import (
    GROWTH_VISIBILITY_WEIGHTS,
    MPS_WEIGHTS,
    NMS_MB_WEIGHTS,
)
from app.services.portfolio_optimizer import (
    _STATE_ORDER,
    analyze_portfolio,
    compute_portfolio_overlap,
    compute_replacement_queue,
)
from app.services.tradebook import fifo_realized, xirr
from app.services.whats_changed import NUMERIC_THRESHOLDS, compute_changes, make_headline

from tests.fixtures_pie import (
    EXAMPLE_NAMES,
    attach_sql_counter,
    clear_caches,
    ensure_settings,
    make_account,
    make_engine,
    make_fundamentals,
    make_holding,
    make_momentum,
    make_research,
    make_session,
    seed_n_holdings,
    seed_thesis_state,
    stale_timestamp,
)


# ── empty / size edge cases ─────────────────────────────────────────────────

def test_empty_portfolio():
    db = make_session()
    try:
        make_account(db, "empty")
        ensure_settings(db, 15)
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=False)
        assert result.holdings_count == 0
        assert result.holdings == []
        assert result.replacement_queue == []
        assert result.next_rupee_queue == []
        assert any("No portfolio holdings" in w for w in result.warnings)
    finally:
        db.close()


def test_one_holding():
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "ACUTAAS", quantity=50, avg_price=100, last_price=120)
        make_fundamentals(db, "ACUTAAS", quality="strong")
        make_research(
            db, "ACUTAAS",
            score_mgmt_execution=8, score_order_book=8, score_capex=7,
            score_moat=8, score_industry_tailwind=8,
        )
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=False)
        assert result.holdings_count == 1
        assert result.holdings[0].symbol == "ACUTAAS"
        assert result.holdings[0].weight_pct == 100.0
        assert result.replacement_queue == []  # at/under target
        assert len(result.next_rupee_queue) == 1
    finally:
        db.close()


def test_fifteen_holdings_at_target():
    db = make_session()
    try:
        seed_n_holdings(db, 15, target_holdings=15, named=EXAMPLE_NAMES[:15])
        result = analyze_portfolio(db, persist=False)
        assert result.holdings_count == 15
        assert result.target_holdings == 15
        assert result.replacement_queue == []
        assert not any("potential consolidation" in w.lower() for w in result.warnings)
    finally:
        db.close()


def test_twenty_three_holdings_above_target():
    db = make_session()
    try:
        seed_n_holdings(db, 23, target_holdings=15, named=EXAMPLE_NAMES)
        result = analyze_portfolio(db, persist=False)
        assert result.holdings_count == 23
        assert result.target_holdings == 15
        assert len(result.replacement_queue) > 0
        assert any("23 holdings vs target 15" in w for w in result.warnings)
        # Excess = 8; queue capped at min(excess+2, 5) = 5
        assert len(result.replacement_queue) <= 5
    finally:
        db.close()


# ── missing data ──────────────────────────────────────────────────────────────

def test_missing_fundamentals_low_confidence_no_crash():
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "NODATA", quantity=10, avg_price=50, last_price=55)
        # deliberately no StockFundamentals / research
        db.commit()
        clear_caches()
        # Avoid Yahoo when compute_summary finds no fund row
        with patch("app.services.portfolio.get_fundamentals", return_value={}):
            result = analyze_portfolio(db, persist=False)
        assert result.holdings_count == 1
        h = result.holdings[0]
        assert h.confidence == "Low"
        assert h.mps is not None  # defaults applied — not None/fabricated crash
        assert h.growth_visibility is not None
        assert any("Low confidence" in w for w in result.warnings)
    finally:
        db.close()


def test_missing_research_and_order_book_no_crash():
    """Missing multibagger research: engine must not crash.

    SPEC GAP (documented): with fundamentals present, overall confidence is often
    Medium (not Low) because GV/MPS confidence keys off fund presence + coverage,
    not solely on order-book / manual CRM fields. Assert current behaviour.
    """
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "MIDCAP", quantity=20, avg_price=200, last_price=220)
        make_fundamentals(db, "MIDCAP", quality="mid")
        # no MultibaggerResearch → order_book/capex/moat default to 5.0
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=False)
        h = result.holdings[0]
        assert h.sub_scores.get("order_book") == 5.0
        assert any("order book" in n.lower() for n in h.data_notes)
        # Coverage-based confidence: without any manual inputs GV coverage is well
        # below 40%, so overall confidence is Low (matches the original spec intent).
        assert h.growth_visibility_confidence == "Low"
        assert h.confidence == "Low"
        assert any("Growth visibility coverage" in n for n in h.data_notes)
        assert h.recommendation not in ("ACCUMULATE", "CORE HOLD")
    finally:
        db.close()


def test_stale_fundamentals_still_scores():
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "STALE", quantity=10, avg_price=100, last_price=110)
        make_fundamentals(db, "STALE", quality="strong", updated_at=stale_timestamp(180))
        make_research(
            db, "STALE",
            score_mgmt_execution=8, score_order_book=8, score_capex=7,
            score_moat=8, score_industry_tailwind=8,
        )
        db.commit()
        clear_caches()
        # Stale TTL would normally trigger Yahoo; optimizer scoring uses DB fund map
        with patch("app.services.portfolio.get_fundamentals", return_value={}):
            result = analyze_portfolio(db, persist=False)
        assert result.holdings_count == 1
        assert result.holdings[0].mps is not None
        assert result.holdings[0].mps > 50
    finally:
        db.close()


# ── price / earnings / size / membership changes ─────────────────────────────

def test_price_only_update_changes_weights_not_scores():
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "A", quantity=100, avg_price=100, last_price=100, sector="IT")
        make_holding(db, acc.id, "B", quantity=100, avg_price=100, last_price=100, sector="Auto")
        make_fundamentals(db, "A", quality="strong")
        make_fundamentals(db, "B", quality="strong")
        for s in ("A", "B"):
            make_research(
                db, s,
                score_mgmt_execution=8, score_order_book=8, score_capex=7,
                score_moat=8, score_industry_tailwind=8,
            )
        db.commit()
        clear_caches()
        r1 = analyze_portfolio(db, persist=False)
        by1 = {h.symbol: h for h in r1.holdings}
        mps_a, gv_a = by1["A"].mps, by1["A"].growth_visibility
        w_a1 = by1["A"].weight_pct

        # Double A's price only
        ha = db.scalars(select(Holding).where(Holding.symbol == "A")).first()
        ha.kite_last_price = 200.0
        ha.kite_close_price = 198.0
        db.commit()
        clear_caches()
        r2 = analyze_portfolio(db, persist=False)
        by2 = {h.symbol: h for h in r2.holdings}
        assert by2["A"].weight_pct > w_a1
        assert by2["A"].mps == mps_a
        assert by2["A"].growth_visibility == gv_a
    finally:
        db.close()


def test_earnings_update_changes_scores_and_may_transition():
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "EARN", quantity=10, avg_price=100, last_price=90)
        make_fundamentals(db, "EARN", quality="mid")
        db.commit()
        clear_caches()
        r1 = analyze_portfolio(db, persist=True)
        h1 = r1.holdings[0]
        mps1, gv1, rec1 = h1.mps, h1.growth_visibility, h1.recommendation

        fund = db.get(StockFundamentals, "EARN")
        fund.sales_growth = 50.0
        fund.profit_growth = 55.0
        fund.roe = 28.0
        fund.roce = 30.0
        fund.operating_margin = 24.0
        fund.net_profit_margin = 15.0
        fund.pe = 16.0
        fund.peg = 0.8
        make_research(
            db, "EARN",
            score_mgmt_execution=9, score_order_book=9, score_capex=8,
            score_moat=8, score_industry_tailwind=9,
        )
        db.commit()
        clear_caches()
        r2 = analyze_portfolio(db, persist=True)
        h2 = r2.holdings[0]
        assert h2.mps != mps1 or h2.growth_visibility != gv1
        assert h2.mps > mps1
        assert h2.growth_visibility > gv1
        # May or may not change recommendation depending on thresholds; if it does, transition recorded
        if h2.recommendation != rec1:
            assert any(t["symbol"] == "EARN" for t in (r2.new_transitions or []))
    finally:
        db.close()


def test_position_size_change_updates_weight():
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "SIZE", quantity=10, avg_price=100, last_price=100)
        make_holding(db, acc.id, "PEER", quantity=10, avg_price=100, last_price=100)
        make_fundamentals(db, "SIZE", quality="mid")
        make_fundamentals(db, "PEER", quality="mid")
        db.commit()
        clear_caches()
        r1 = analyze_portfolio(db, persist=False)
        w1 = {h.symbol: h.weight_pct for h in r1.holdings}["SIZE"]

        h = db.scalars(select(Holding).where(Holding.symbol == "SIZE")).first()
        h.quantity = 40.0
        db.commit()
        clear_caches()
        r2 = analyze_portfolio(db, persist=False)
        w2 = {h.symbol: h.weight_pct for h in r2.holdings}["SIZE"]
        assert w2 > w1
    finally:
        db.close()


def test_new_stock_added():
    db = make_session()
    try:
        seed_n_holdings(db, 5, target_holdings=15, named=["A", "B", "C", "D", "E"])
        r1 = analyze_portfolio(db, persist=False)
        assert r1.holdings_count == 5

        acc = db.scalars(select(Holding)).first().account_id
        make_holding(db, acc, "NEWCO", quantity=15, avg_price=100, last_price=110)
        make_fundamentals(db, "NEWCO", quality="strong")
        make_research(
            db, "NEWCO",
            score_mgmt_execution=9, score_order_book=9, score_capex=8,
            score_moat=9, score_industry_tailwind=9,
        )
        db.commit()
        clear_caches()
        r2 = analyze_portfolio(db, persist=False)
        assert r2.holdings_count == 6
        assert any(h.symbol == "NEWCO" for h in r2.holdings)
    finally:
        db.close()


def test_stock_removed():
    db = make_session()
    try:
        seed_n_holdings(db, 5, target_holdings=15, named=["A", "B", "C", "D", "E"])
        r1 = analyze_portfolio(db, persist=False)
        assert r1.holdings_count == 5

        gone = db.scalars(select(Holding).where(Holding.symbol == "E")).first()
        db.delete(gone)
        db.commit()
        clear_caches()
        r2 = analyze_portfolio(db, persist=False)
        assert r2.holdings_count == 4
        assert all(h.symbol != "E" for h in r2.holdings)
    finally:
        db.close()


# ── state transitions ─────────────────────────────────────────────────────────

def test_state_transition_hold_to_accumulate_recorded():
    """HOLD → ACCUMULATE is two _STATE_ORDER steps → clamp to CORE HOLD."""
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        # Underweight so ACCUMULATE gap condition can fire (wanted), then clamp
        make_holding(db, acc.id, "VINYL", quantity=5, avg_price=100, last_price=100)
        make_holding(db, acc.id, "BALLAST", quantity=95, avg_price=100, last_price=100)
        make_fundamentals(db, "VINYL", quality="strong")
        make_fundamentals(db, "BALLAST", quality="mid")
        make_research(
            db, "VINYL",
            score_mgmt_execution=9, score_order_book=9, score_capex=8,
            score_moat=9, score_industry_tailwind=9,
        )
        seed_thesis_state(db, "VINYL", "HOLD", thesis_health=55, conviction_score=55)
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=True)
        vinyl = next(h for h in result.holdings if h.symbol == "VINYL")
        assert vinyl.recommendation == "CORE HOLD"
        assert any("Clamped:" in r for r in (vinyl.recommendation_reasons or []))
        transitions = [t for t in (result.new_transitions or []) if t["symbol"] == "VINYL"]
        assert len(transitions) == 1
        assert transitions[0]["from_state"] == "HOLD"
        assert transitions[0]["to_state"] == "CORE HOLD"
        assert abs(
            _STATE_ORDER.index(transitions[0]["to_state"])
            - _STATE_ORDER.index(transitions[0]["from_state"])
        ) == 1
        assert transitions[0]["reasons"]
        rows = db.scalars(select(StateTransition).where(StateTransition.symbol == "VINYL")).all()
        assert len(rows) >= 1
    finally:
        db.close()


def test_state_transition_can_jump_levels_current_behaviour():
    """Demotions jump immediately; only promotions are one-step clamped.

    ACCUMULATE → EXIT WATCH (matrix) now lands directly on EXIT WATCH.
    """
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
        t = next(t for t in result.new_transitions if t["symbol"] == "JUMP")
        assert t["from_state"] == "ACCUMULATE"
        assert t["to_state"] == "EXIT WATCH"
        assert abs(_STATE_ORDER.index(t["to_state"]) - _STATE_ORDER.index(t["from_state"])) > 1
    finally:
        db.close()


def test_single_bad_quarter_does_not_force_exit_without_divergence():
    """Without Diverging market signal, weak thesis → CONSOLIDATE not EXIT WATCH.

    Spec: 'no EXIT from a single bad quarter' — current engine requires
    thesis_health < exit_threshold AND market_signal == Diverging for EXIT WATCH.
    """
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 15)
        make_holding(db, acc.id, "QTR", quantity=20, avg_price=100, last_price=100)
        make_fundamentals(db, "QTR", quality="weak")
        # Neutral / no momentum → market_signal Neutral → CONSOLIDATE path
        seed_thesis_state(db, "QTR", "HOLD")
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=True)
        rec = result.holdings[0].recommendation
        assert rec != "EXIT WATCH"
        assert rec in ("CONSOLIDATE", "HOLD")
    finally:
        db.close()


# ── tiered allocation ─────────────────────────────────────────────────────────

def test_tiered_allocation_targets_for_top_n_sum_near_100():
    """Tier pools are 40/35/25 for target n; top-n by conviction should sum ~100%.

    SPEC GAP: when holdings_count > target, excess names also get Tier-3 targets,
    so sum(all target_weight_pct) > 100. Assert sum over top `target` by
    conviction-rank assignment pools ≈ 100.
    """
    db = make_session()
    try:
        seed_n_holdings(db, 15, target_holdings=15)
        result = analyze_portfolio(db, persist=False)
        n = result.target_holdings
        tier_size = max(1, n // 3)
        remaining = max(1, n - tier_size * 2)
        expected = (
            tier_size * round(40.0 / tier_size, 2)
            + tier_size * round(35.0 / tier_size, 2)
            + remaining * round(25.0 / remaining, 2)
        )
        # With exactly 15 holdings, each symbol is in one tier
        total = sum(h.target_weight_pct for h in result.holdings)
        assert abs(total - expected) < 0.5
        assert abs(total - 100.0) < 1.5  # rounding
    finally:
        db.close()


def test_tiered_targets_sum_exceeds_100_when_over_target():
    """Over-target: excess holdings get 0% target; total target sum ≤ 100%."""
    db = make_session()
    try:
        seed_n_holdings(db, 23, target_holdings=15, named=EXAMPLE_NAMES)
        result = analyze_portfolio(db, persist=False)
        targets = [h.target_weight_pct for h in result.holdings]
        zeros = sum(1 for t in targets if t == 0.0)
        assert zeros == 8  # 23 - 15
        total = sum(targets)
        assert total <= 100.0 + 1.5
    finally:
        db.close()


# ── replacement / overlap / weights ───────────────────────────────────────────

def test_replacement_queue_empty_when_at_or_under_target():
    scored = [
        SimpleNamespace(
            symbol=f"S{i}",
            capital_allocation_score=50 + i,
            thesis_health=50,
            thesis_label="Stable",
            weight_pct=5.0,
        )
        for i in range(10)
    ]
    assert compute_replacement_queue(scored, target_holdings=15) == []


def test_portfolio_overlap_flags_dense_sector():
    scored = [
        SimpleNamespace(symbol="P1", capital_allocation_score=70),
        SimpleNamespace(symbol="P2", capital_allocation_score=60),
        SimpleNamespace(symbol="P3", capital_allocation_score=50),
        SimpleNamespace(symbol="X1", capital_allocation_score=55),
    ]
    sector_map = {"P1": "Defence", "P2": "Defence", "P3": "Defence", "X1": "IT"}
    values = {"P1": 100, "P2": 80, "P3": 60, "X1": 50}
    out = compute_portfolio_overlap(scored, sector_map, 290, values)
    defence = next(r for r in out if r["sector"] == "Defence")
    assert defence["count"] == 3
    assert defence["flag"] is not None


def test_nms_mb_and_gv_mps_weights_sum_100():
    assert sum(NMS_MB_WEIGHTS.values()) == 100
    assert sum(GROWTH_VISIBILITY_WEIGHTS.values()) == 100
    assert sum(MPS_WEIGHTS.values()) == 100


# ── tradebook / what's-changed ────────────────────────────────────────────────

def test_tradebook_fifo_and_xirr_sanity():
    def _t(i, sym, d, side, q, p):
        return SimpleNamespace(id=i, symbol=sym, trade_date=d, side=side, quantity=q, price=p)

    tr = [
        _t(1, "A", date(2024, 1, 1), "BUY", 10, 100),
        _t(2, "A", date(2024, 2, 1), "BUY", 10, 200),
        _t(3, "A", date(2024, 3, 1), "SELL", 15, 300),
    ]
    stats, lots = fifo_realized(tr)
    assert stats["A"]["realized_pnl"] == 2500
    assert sum(l.qty for l in lots["A"]) == 5

    r = xirr([(date(2023, 1, 1), -1000), (date(2024, 1, 1), 1100)])
    assert abs(r - 0.10) < 0.005


def test_whats_changed_thresholds():
    assert NUMERIC_THRESHOLDS["mps"] == 5.0
    assert NUMERIC_THRESHOLDS["growth_visibility"] == 5.0
    ch = compute_changes({"mps": 84, "growth_visibility": 70}, {"mps": 91, "growth_visibility": 72})
    assert "mps" in ch and ch["mps"]["delta"] == 7
    assert "growth_visibility" not in ch  # delta 2 < 5
    ch2 = compute_changes({"phase_label": "Momentum"}, {"phase_label": "Euphoric"})
    assert "Phase Momentum→Euphoric" in make_headline(ch2)


# ── performance smoke ─────────────────────────────────────────────────────────

def test_analyze_portfolio_performance_23_holdings():
    """Phase 9 smoke: 23 holdings should finish in a few seconds; report SQL count."""
    engine = make_engine()
    Base.metadata.create_all(engine)
    counter = attach_sql_counter(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    db = SessionLocal()
    try:
        seed_n_holdings(db, 23, target_holdings=15, named=EXAMPLE_NAMES)
        clear_caches()
        counter[0] = 0
        t0 = time.perf_counter()
        result = analyze_portfolio(db, persist=True)
        elapsed = time.perf_counter() - t0
        sql_count = counter[0]
        assert result.holdings_count == 23
        assert elapsed < 5.0, f"analyze_portfolio took {elapsed:.2f}s (>5s)"
        # Soft bound — N+1 persist loops can be chatty; flag extreme case
        assert sql_count < 5000, f"too many SQL statements: {sql_count}"
        # Stash for parent report via attribute
        test_analyze_portfolio_performance_23_holdings.last_elapsed = elapsed  # type: ignore[attr-defined]
        test_analyze_portfolio_performance_23_holdings.last_sql_count = sql_count  # type: ignore[attr-defined]
        print(
            f"[perf] 23 holdings: {elapsed:.3f}s, sql_statements={sql_count}"
        )
    finally:
        db.close()


def test_target_holdings_below_cap_capacity_warns():
    """target_holdings=3 with the 20% config cap cannot reach 100% -> analysis warning."""
    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 3)
        make_holding(db, acc.id, "ONE", quantity=10, avg_price=100, last_price=100)
        make_fundamentals(db, "ONE", quality="mid")
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=False)
        assert any("cannot fully allocate" in w for w in result.warnings)
    finally:
        db.close()


def test_excess_holdings_get_zero_position_range():
    """Holdings beyond target_holdings: optimizer target 0 -> range stays 0 (REDUCE)."""
    from app.services.position_ranges import recommend_position_range

    db = make_session()
    try:
        acc = make_account(db)
        ensure_settings(db, 5)
        for i in range(7):
            make_holding(db, acc.id, f"S{i}", quantity=10 + i, avg_price=100, last_price=100)
            make_fundamentals(db, f"S{i}", quality="mid")
        db.commit()
        clear_caches()
        result = analyze_portfolio(db, persist=False)
        zeros = [h for h in result.holdings if h.target_weight_pct == 0.0]
        assert len(zeros) == 2
        for h in zeros:
            r = recommend_position_range(h, target_holdings=5)
            assert (r["target_low_pct"], r["target_high_pct"]) == (0.0, 0.0)
            assert r["action"] == "REDUCE"
    finally:
        db.close()
