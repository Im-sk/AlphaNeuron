"""ACCUMULATE vetoes + coverage note (Lane L1). In-memory only."""

from __future__ import annotations

from types import SimpleNamespace

import app.services.portfolio_optimizer as po
from app.services import exit_logic
from app.services.growth_pillars import apply_accumulate_vetoes
from app.services.pie_config import get_config


def test_config_defaults_documented() -> None:
    cfg = get_config()
    assert cfg.veto_drawdown_pct == 20.0
    assert cfg.veto_on_exit_state and cfg.veto_on_governance and cfg.veto_on_divergence_drawdown


def test_exit_state_vetoes() -> None:
    for st in ("Watch", "Approaching Exit"):
        rec, why = apply_accumulate_vetoes("ACCUMULATE", exit_state=st)
        assert rec == "HOLD" and any(st in w for w in why)
    assert apply_accumulate_vetoes("ACCUMULATE", exit_state="Healthy") == ("ACCUMULATE", [])


def test_governance_veto() -> None:
    rec, why = apply_accumulate_vetoes("ACCUMULATE", governance_triggered=True)
    assert rec == "HOLD" and "governance review" in why[0]


def test_divergence_drawdown_veto_needs_both() -> None:
    rec, why = apply_accumulate_vetoes("ACCUMULATE", market_signal="Diverging", drawdown_52w_pct=25.2)
    assert rec == "HOLD" and "25.2%" in why[0]
    assert apply_accumulate_vetoes("ACCUMULATE", market_signal="Diverging", drawdown_52w_pct=15.0)[0] == "ACCUMULATE"
    assert apply_accumulate_vetoes("ACCUMULATE", market_signal="Neutral", drawdown_52w_pct=40.0)[0] == "ACCUMULATE"
    assert apply_accumulate_vetoes("ACCUMULATE", market_signal="Diverging", drawdown_52w_pct=None)[0] == "ACCUMULATE"


def test_vetoes_never_upgrade() -> None:
    for rec in ("HOLD", "CORE HOLD", "CONSOLIDATE", "EXIT WATCH"):
        assert apply_accumulate_vetoes(
            rec, exit_state="Watch", governance_triggered=True,
            market_signal="Diverging", drawdown_52w_pct=50.0,
        ) == (rec, [])


def _force_accumulate(monkey: list) -> None:
    orig = po.compute_capital_allocation_full
    monkey.append(orig)
    po.compute_capital_allocation_full = lambda **kw: (80.0, "ACCUMULATE", ["forced"])


def _restore(monkey: list) -> None:
    po.compute_capital_allocation_full = monkey[0]


_DIVERGING = SimpleNamespace(
    momentum_score=10.0, rank_52w=10.0, ema_alignment=0.1, return_3m=-0.3, return_6m=-0.3,
    distance_from_52w_high=0.748, drawdown_from_52w_high=25.2,
)


def test_score_holding_applies_veto_and_echoes_reason() -> None:
    saved: list = []
    _force_accumulate(saved)
    try:
        ctx: dict = {}
        h = po._score_holding(
            "DIXON", weight_pct=1.0, target_weight_pct=8.0, fund=None, inst=None, manual=None,
            momentum=_DIVERGING, log_ctx=ctx,
        )
        assert h.recommendation == "HOLD"
        assert any("Diverging" in r for r in h.recommendation_reasons)
        assert any("Diverging" in n for n in h.data_notes)
        c = ctx["DIXON"]
        assert c["rec_raw"] == "ACCUMULATE" and c["rec_after_vetoes"] == "HOLD"
        assert c["market_validation"] == "Diverging" and abs(c["drawdown_52w_pct"] - 25.2) < 0.01
        assert c["momentum_classification"] == "Bearish"
    finally:
        _restore(saved)


def test_exit_logic_error_does_not_block_scoring() -> None:
    saved: list = []
    _force_accumulate(saved)
    orig = exit_logic.evaluate_symbol_exit

    def boom(*a, **k):
        raise RuntimeError("exit logic down")

    exit_logic.evaluate_symbol_exit = boom
    try:
        h = po._score_holding(
            "X", weight_pct=1.0, target_weight_pct=8.0, fund=None, inst=None, manual=None,
            db=object(), scope="all",
        )
        assert h.recommendation == "ACCUMULATE"  # no veto info -> not vetoed
    finally:
        exit_logic.evaluate_symbol_exit = orig
        _restore(saved)


def test_exit_state_and_governance_via_score_holding() -> None:
    saved: list = []
    _force_accumulate(saved)
    orig = exit_logic.evaluate_symbol_exit
    orig_r = exit_logic._replacement_set
    exit_logic._replacement_set = lambda *a, **k: {}
    try:
        exit_logic.evaluate_symbol_exit = lambda *a, **k: {
            "exit_state": "Watch",
            "signals_triggered": [{"name": "governance_concern"}, {"name": "x"}],
        }
        h = po._score_holding("X", weight_pct=1.0, target_weight_pct=8.0, fund=None, inst=None,
                              manual=None, db=object(), scope="all")
        assert h.recommendation == "HOLD"
        joined = " | ".join(h.recommendation_reasons)
        assert "Watch" in joined and "governance review" in joined
        exit_logic.evaluate_symbol_exit = lambda *a, **k: {"exit_state": "Healthy", "signals_triggered": []}
        h2 = po._score_holding("X", weight_pct=1.0, target_weight_pct=8.0, fund=None, inst=None,
                               manual=None, db=object(), scope="all")
        assert h2.recommendation == "ACCUMULATE"
    finally:
        exit_logic.evaluate_symbol_exit = orig
        exit_logic._replacement_set = orig_r
        _restore(saved)


def test_auto_data_note_when_low_gv_coverage() -> None:
    saved: list = []
    _force_accumulate(saved)
    try:
        h = po._score_holding("X", weight_pct=1.0, target_weight_pct=8.0, fund=None, inst=None, manual=None)
        assert h.recommendation == "ACCUMULATE"
        assert any(n.startswith("Based on automatic data only (GV coverage ") for n in h.data_notes)
    finally:
        _restore(saved)
    # not ACCUMULATE -> no note
    h = po._score_holding("X", weight_pct=1.0, target_weight_pct=8.0, fund=None, inst=None, manual=None)
    if h.recommendation != "ACCUMULATE":
        assert not any(n.startswith("Based on automatic data only") for n in h.data_notes)


def test_clamp_removes_note_when_promotion_clamped() -> None:
    from tests.fixtures_pie import make_session, seed_thesis_state

    db = make_session()
    seed_thesis_state(db, "X", "HOLD", thesis_health=55, conviction_score=55)
    db.commit()
    h = SimpleNamespace  # placeholder to keep import style simple
    from app.schemas.common import PortfolioOptimizerHoldingScore as S

    s = S(symbol="X", recommendation="ACCUMULATE",
          data_notes=["Based on automatic data only (GV coverage 20%)"])
    po._apply_stepwise_clamps(db, "all", [s])
    assert s.recommendation == "CORE HOLD"
    assert not s.data_notes
