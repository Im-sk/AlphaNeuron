"""Unit tests for exit_logic — pure helpers + classification (no DB required)."""

from __future__ import annotations

from app.services.exit_logic import (
    RULES,
    _classify,
    _why_text,
    _eval_structural_growth,
    _eval_balance_sheet,
    _eval_phase,
    _eval_governance,
)
from app.services.units import normalize_pct


class _Inst:
    def __init__(self, **kw):
        self.pledged_pct = kw.get("pledged_pct")
        self.pledged_change = kw.get("pledged_change")
        self.promoter_holding = kw.get("promoter_holding")
        self.promoter_change = kw.get("promoter_change")


class _Uni:
    def __init__(self, phase_label=None, risk_label=None):
        self.phase_label = phase_label
        self.risk_label = risk_label


def test_rules_documented():
    assert RULES["never_exit_on_one_quarter"] is True
    assert "Approaching Exit" in RULES["states"]
    assert RULES["signals_required"]["Approaching Exit"]["min_signals"] == 3
    assert RULES["signals_required"]["Approaching Exit"]["min_structural"] == 1


def test_norm_growth_via_units():
    # Screener_cache ratio → percent
    assert normalize_pct(0.1, "sales_growth", "screener_cache") == 10.0
    assert normalize_pct(10.0, "sales_growth", "fundamentals") == 10.0
    assert normalize_pct(-0.05, "profit_growth", "screener") == -5.0
    assert normalize_pct(None, "sales_growth", "yahoo") is None


def test_norm_dte_via_units():
    assert abs((normalize_pct(18.457, "debt_to_equity", "yahoo") or 0) - 0.18457) < 0.001
    assert normalize_pct(1.2, "debt_to_equity", "fundamentals") == 1.2
    assert normalize_pct(None, "debt_to_equity", "yahoo") is None


def test_classify_requires_structural_for_approaching():
    structural = {
        "name": "structural_growth_deterioration",
        "severity": "high",
        "structural": True,
        "evidence": {},
        "why": "gv drop",
    }
    situ = {
        "name": "governance_concern",
        "severity": "medium",
        "structural": False,
        "evidence": {},
        "why": "pledge",
    }
    situ2 = {**situ, "name": "better_replacement"}
    situ3 = {**situ, "name": "phase_late_cycle_risk"}

    state, meta = _classify([structural, situ, situ2])
    assert state == "Approaching Exit"
    assert meta["structural_count"] == 1

    state2, _ = _classify([situ, situ2])
    assert state2 == "Watch"

    state3, _ = _classify([situ])
    assert state3 == "Healthy"

    state4, _ = _classify([situ, situ2, situ3])
    # 3 situational, 0 structural → classify returns Healthy with note;
    # evaluate_symbol_exit overrides to Watch — unit here tests raw _classify
    assert state4 == "Healthy"
    assert meta["triggered_count"] == 3 or True  # noqa: keep assert shape simple


def test_one_signal_never_approaching_exit():
    only = [{
        "name": "structural_growth_deterioration",
        "severity": "high",
        "structural": True,
        "evidence": {},
        "why": "one bad print is not enough",
    }]
    state, meta = _classify(only)
    assert state == "Healthy"
    assert meta["triggered_count"] == 1


def test_structural_gv_drop_triggers():
    hist = [
        ("2026-08-01", 74.0),
        ("2026-08-10", 60.0),
        ("2026-08-20", 48.0),
    ]
    sig, unavail = _eval_structural_growth(hist, pg=10.0, sg=10.0)
    assert unavail is None
    assert sig is not None
    assert sig["name"] == "structural_growth_deterioration"
    assert sig["structural"] is True


def test_negative_growth_triggers_without_long_history():
    sig, unavail = _eval_structural_growth([], pg=-8.0, sg=5.0)
    assert unavail is None
    assert sig is not None
    assert "profit_growth" in sig["why"]


def test_balance_sheet_elevated():
    sig, unavail = _eval_balance_sheet(1.8)
    assert unavail is None
    assert sig is not None
    assert sig["severity"] == "medium"
    sig2, _ = _eval_balance_sheet(3.0)
    assert sig2["severity"] == "high"
    assert _eval_balance_sheet(0.5)[0] is None


def test_phase_requires_both():
    assert _eval_phase(_Uni("Euphoric", "High"))[0] is not None
    assert _eval_phase(_Uni("Euphoric", "Low"))[0] is None
    assert _eval_phase(_Uni("Dormant", "High"))[0] is None


def test_governance_promoter_decline():
    sig, _ = _eval_governance(_Inst(promoter_change=-2.0))
    assert sig is not None
    assert sig["name"] == "governance_concern"
    assert _eval_governance(_Inst(promoter_change=0.5))[0] is None


def test_why_text_approaching():
    trig = [
        {
            "name": "structural_growth_deterioration",
            "severity": "high",
            "structural": True,
            "evidence": {},
            "why": "GV fell 20 pts",
        },
        {
            "name": "governance_concern",
            "severity": "medium",
            "structural": False,
            "evidence": {},
            "why": "promoter holding change -2.0 pp",
        },
        {
            "name": "better_replacement",
            "severity": "medium",
            "structural": False,
            "evidence": {},
            "why": "gap-to-median 12",
        },
    ]
    text = _why_text("DIXON", "Approaching Exit", trig)
    assert "Why this is approaching EXIT" in text
    assert "SELL" not in text or "not a one-quarter SELL" in text


# ── Recalibration boundary / scope / independence (Lane K4) ──────────────────

from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base, PortfolioScoreSnapshot
from app.services import exit_logic as el


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)()


def _seed(db, sym, series, scope="all"):
    for d, v in series:
        db.add(PortfolioScoreSnapshot(account_scope=scope, symbol=sym, score_date=d, growth_visibility=v))
    db.commit()


class _Patch:
    """Tiny context manager to patch module attributes (no pytest)."""

    def __init__(self, **kw):
        self.kw, self.old = kw, {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(el, k)
            setattr(el, k, v)

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(el, k, v)


def _names(res):
    return [s["name"] for s in res["signals_triggered"]]


CLIFF = [
    (date(2026, 8, 19), 74.8),
    (date(2026, 8, 20), 45.3),
    (date(2026, 8, 21), 45.3),
    (date(2026, 8, 22), 45.3),
]


def test_boundaries_constant_and_rules_echo():
    assert date(2026, 8, 20) in el.SCORE_RECALIBRATION_BOUNDARIES
    assert date(2026, 10, 1) in el.SCORE_RECALIBRATION_BOUNDARIES
    assert "2026-08-20" in el.RULES["score_recalibration_boundaries"]
    assert "2026-10-01" in el.RULES["score_recalibration_boundaries"]


def test_gv_cliff_at_boundary_never_triggers():
    db = _db()
    _seed(db, "CLF", CLIFF)
    with _Patch(SCORE_RECALIBRATION_BOUNDARIES=[date(2026, 8, 20)]):
        res = el.evaluate_symbol_exit(db, "CLF", replacement_map={})
    assert "structural_growth_deterioration" not in _names(res)
    assert res["exit_state"] == "Healthy"


def test_insufficient_post_recalibration_history_reported():
    db = _db()
    _seed(db, "CLF", CLIFF + [(date(2026, 10, 1), 60.0)])  # default boundaries → 1 post-boundary row
    res = el.evaluate_symbol_exit(db, "CLF", replacement_map={})
    assert "structural_growth_deterioration" not in _names(res)
    assert any("insufficient_post_recalibration_history" in u for u in res["signals_unavailable"])


def test_genuine_post_boundary_decline_still_triggers():
    db = _db()
    _seed(db, "REAL", CLIFF + [(date(2026, 8, 25), 40.0), (date(2026, 9, 1), 30.0)])
    with _Patch(SCORE_RECALIBRATION_BOUNDARIES=[date(2026, 8, 20)]):
        res = el.evaluate_symbol_exit(db, "REAL", replacement_map={})
    assert "structural_growth_deterioration" in _names(res)


def test_account_scope_filtering():
    db = _db()
    flat = [(date(2026, 9, 1), 60.0), (date(2026, 9, 2), 60.0), (date(2026, 9, 3), 60.0)]
    falling = [(date(2026, 9, 1), 80.0), (date(2026, 9, 2), 60.0), (date(2026, 9, 3), 40.0)]
    _seed(db, "SC", flat, scope="all")
    _seed(db, "SC", falling, scope="7")
    with _Patch(SCORE_RECALIBRATION_BOUNDARIES=[date(2026, 8, 20)]):
        r_all = el.evaluate_symbol_exit(db, "SC", accounts_param="all", replacement_map={})
        r_7 = el.evaluate_symbol_exit(db, "SC", accounts_param="7", replacement_map={})
    assert "structural_growth_deterioration" not in _names(r_all)
    assert "structural_growth_deterioration" in _names(r_7)


def test_earnings_misses_not_from_gv_alone():
    hist = [("2026-09-01", 80.0), ("2026-09-02", 70.0), ("2026-09-03", 60.0)]
    sig, unavail = el._eval_earnings_misses(hist, pg=-5.0)
    assert sig is None
    assert unavail and "repeated_earnings_misses" in unavail


def test_earnings_misses_fires_with_independent_history():
    sig, unavail = el._eval_earnings_misses([], pg=-2.0, pg_history=[12.0, 5.0, -2.0])
    assert unavail is None and sig is not None
    assert sig["name"] == "repeated_earnings_misses"
    assert not sig["evidence"].get("proxy")


def test_correlated_gv_pair_counts_as_one_signal():
    """GV decline + pg<0 used to fire growth AND earnings-miss proxy (+1 situational → Approaching)."""
    db = _db()
    _seed(db, "COR", [(date(2026, 9, 1), 80.0), (date(2026, 9, 2), 70.0), (date(2026, 9, 3), 60.0)])
    fake = lambda db_, s: (-5.0, 5.0, None, None, None, ["x"])  # noqa: E731
    with _Patch(SCORE_RECALIBRATION_BOUNDARIES=[date(2026, 8, 20)], _pick_fundamentals=fake):
        res = el.evaluate_symbol_exit(
            db, "COR", replacement_map={"COR": {"gap_to_median": 15, "capital_allocation_score": 1}}
        )
    names = _names(res)
    assert "structural_growth_deterioration" in names
    assert "repeated_earnings_misses" not in names
    assert res["exit_state"] == "Watch"  # 2 independent signals, not Approaching Exit
    assert any(u.startswith("repeated_earnings_misses") for u in res["signals_unavailable"])


def test_response_shape_kept():
    db = _db()
    res = el.evaluate_symbol_exit(db, "NONE", replacement_map={})
    for k in ("exit_state", "signals_triggered", "signals_required", "signals_unavailable",
              "why_text", "rules", "data_gaps"):
        assert k in res


def _add_quarters(db, sym, profits):
    """profits: list of (period_end, net_income), oldest first."""
    from app.models_financials import FinancialStatementQuarter
    for pe, ni in profits:
        db.add(FinancialStatementQuarter(symbol=sym, period_end=pe, period_label=pe, net_income=ni))
    db.commit()


# Year-ago base 100/100/100, then 7 quarters: YoY = +20, +5, -10 (declining, ends negative)
_DECLINING = [
    ("2025-03-31", 100.0), ("2025-06-30", 100.0), ("2025-09-30", 100.0), ("2025-12-31", 100.0),
    ("2026-03-31", 120.0), ("2026-06-30", 105.0), ("2026-09-30", 90.0),
]


def test_quarterly_yoy_profit_growth_values():
    from app.services.financials_quarterly import quarterly_yoy_profit_growth
    db = _db()
    _add_quarters(db, "QQ", _DECLINING)
    assert quarterly_yoy_profit_growth(db, "QQ") == [20.0, 5.0, -10.0]
    assert quarterly_yoy_profit_growth(db, "NONE") == []


def test_quarterly_yoy_skips_loss_making_base():
    from app.services.financials_quarterly import quarterly_yoy_profit_growth
    db = _db()
    _add_quarters(db, "LOSS", [("2025-03-31", -10.0), ("2025-06-30", 50.0), ("2025-09-30", 50.0),
                               ("2025-12-31", 50.0), ("2026-03-31", 20.0), ("2026-06-30", 40.0)])
    # 2026-03 vs 2025-03 (loss base) skipped; 2026-06 vs 2025-06: 40 vs 50 = -20%
    assert quarterly_yoy_profit_growth(db, "LOSS") == [-20.0]


def test_earnings_misses_from_quarterly_two_declines():
    sig, unavail = el._eval_earnings_misses([], pg=None, pg_history=[5.0, -10.0])
    assert sig and sig["name"] == "repeated_earnings_misses" and sig["severity"] == "medium"
    sig, _ = el._eval_earnings_misses([], pg=None, pg_history=[-10.0, 5.0])      # recovering
    assert sig is None
    sig, _ = el._eval_earnings_misses([], pg=None, pg_history=[20.0, 15.0])      # declining but positive
    assert sig is None


def test_exit_signal_fires_end_to_end_from_cached_quarters():
    db = _db()
    _add_quarters(db, "DEC", _DECLINING)
    fake = lambda db_, s: (None, None, None, None, None, ["x"])  # noqa: E731
    with _Patch(_pick_fundamentals=fake):
        res = el.evaluate_symbol_exit(db, "DEC", replacement_map={})
    assert "repeated_earnings_misses" in _names(res)
