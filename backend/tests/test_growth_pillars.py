"""Growth pillar scoring (no OHLC).

Run: cd backend && PYTHONPATH=. python -m unittest tests.test_growth_pillars -v
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.services.growth_pillars import (
    GrowthPillarScores,
    compute_growth_pillars,
    compute_capital_allocation_full,
    compute_growth_visibility,
    compute_growth_visibility_detailed,
    compute_mps,
    compute_mps_detailed,
    compute_nms_mb_score,
    NMS_MB_WEIGHTS,
    _score_balance_sheet,
)
from app.models import MultibaggerResearch
from app.services.pie_config import get_config
from app.services.units import normalize_pct


def _pillars(obs=None, **over) -> GrowthPillarScores:
    base = dict(
        revenue_scalability=5.0, earnings_visibility=5.0, margin_expansion=5.0,
        institutional_conviction=5.0, valuation_comfort=5.0, mgmt_execution=5.0,
        order_book=5.0, capex=5.0, moat=5.0, industry_tailwind=5.0, promoter_quality=5.0,
    )
    base.update(over)
    return GrowthPillarScores(observed=obs, **base)


def _alloc(valuation_comfort: float, **kw):
    """All inputs 50, weight == target so gap_norm = 0 -> score = 0.8*50 + 0.05*val."""
    args = dict(
        conviction=50.0, growth_visibility=50.0, mps=50.0, thesis_health=50.0,
        weight_pct=8.0, target_weight_pct=8.0,
        pillars=_pillars(valuation_comfort=valuation_comfort), fund=None,
    )
    args.update(kw)
    return compute_capital_allocation_full(**args)


class TestGrowthPillars(unittest.TestCase):
    def test_nms_mb_weights_sum_to_100(self) -> None:
        self.assertEqual(sum(NMS_MB_WEIGHTS.values()), 100)

    def test_scores_in_range(self) -> None:
        pillars = GrowthPillarScores(
            revenue_scalability=8.0,
            earnings_visibility=7.0,
            margin_expansion=6.0,
            institutional_conviction=6.5,
            valuation_comfort=5.0,
            mgmt_execution=5.0,
            order_book=5.0,
            capex=5.0,
            moat=5.0,
            industry_tailwind=5.0,
            promoter_quality=7.0,
        )
        nms = compute_nms_mb_score(pillars)
        self.assertGreaterEqual(nms, 0.0)
        self.assertLessEqual(nms, 100.0)
        gv, groups, conf = compute_growth_visibility(pillars, None, None)
        self.assertIn(conf, ("High", "Medium", "Low"))
        self.assertEqual(len(groups), 8)
        mps, mps_g, bands, mps_conf = compute_mps(pillars, None)
        self.assertIn("potential_3x_pct", bands)
        self.assertIn(mps_conf, ("High", "Medium", "Low"))

    def test_yahoo_style_dte_normalised_in_mps(self) -> None:
        """Yahoo debtToEquity 48.3 must score as ~0.48× (bonus), not 48 (penalty)."""
        fund = SimpleNamespace(
            sales_growth=20.0,
            profit_growth=25.0,
            roe=18.0,
            roce=20.0,
            operating_margin=12.0,
            net_profit_margin=8.0,
            pe=25.0,
            peg=1.1,
            debt_to_equity=48.3,
            source="screener+yahoo",
        )
        pillars = compute_growth_pillars(fund, None, None)
        raw = _score_balance_sheet(48.3, 20.0)
        normed = _score_balance_sheet(
            normalize_pct(48.3, "debt_to_equity", "screener+yahoo"), 20.0
        )
        self.assertLess(raw, normed)
        mps, _, _, _ = compute_mps(pillars, fund)
        self.assertGreater(mps, 40.0)


class TestCapitalAllocationValuation(unittest.TestCase):
    """Finding 1: valuation is a 5%-weight 0–100 channel (0..5 pts), not +/-7.5."""

    def test_valuation_channel_bounds_and_neutral(self) -> None:
        lo, _, _ = _alloc(0.0)
        mid, _, _ = _alloc(5.0)
        hi, _, _ = _alloc(10.0)
        self.assertEqual((lo, mid, hi), (40.0, 42.5, 45.0))
        self.assertAlmostEqual(hi - lo, 5.0)  # exactly 5% weight


class TestAccumulateGates(unittest.TestCase):
    """Finding 2: GV>=60, MPS>=60, thesis>=tier, gap>0.5 on every ACCUMULATE path."""

    KW = dict(
        conviction=90.0, thesis_health=80.0, weight_pct=2.0, target_weight_pct=8.0,
        allocation_tier=1,
    )

    def _rec(self, gv, mps, **over):
        kw = dict(self.KW); kw.update(over)
        return compute_capital_allocation_full(
            growth_visibility=gv, mps=mps,
            pillars=_pillars(valuation_comfort=9.0), fund=None, **kw,
        )[1]

    def test_config_defaults(self) -> None:
        cfg = get_config()
        self.assertEqual(cfg.accumulate_min_gv, 60.0)
        self.assertEqual(cfg.accumulate_min_mps, 60.0)
        self.assertEqual(cfg.min_coverage_for_accumulate, 0.2)

    def test_passes_with_60_60(self) -> None:
        self.assertEqual(self._rec(60.0, 60.0), "ACCUMULATE")

    def test_score_fallback_cannot_bypass_gv_gate(self) -> None:
        # High conviction/alloc score, but GV 53.6 (AEROFLEX-like) -> no ACCUMULATE
        self.assertNotEqual(self._rec(53.6, 80.0), "ACCUMULATE")

    def test_score_fallback_cannot_bypass_mps_gate(self) -> None:
        self.assertNotEqual(self._rec(80.0, 59.9), "ACCUMULATE")

    def test_thesis_and_gap_gates(self) -> None:
        self.assertNotEqual(self._rec(80.0, 80.0, thesis_health=55.0), "ACCUMULATE")
        self.assertNotEqual(self._rec(80.0, 80.0, weight_pct=7.8), "ACCUMULATE")  # gap 0.2

    def test_allocation_score_floor_is_advisory_not_a_gate(self) -> None:
        # Passes every hard gate but has a LOW allocation score (conviction 20):
        # still ACCUMULATE, with an advisory 'ranking only' reason.
        kw = dict(
            conviction=20.0, thesis_health=75.0, weight_pct=0.6, target_weight_pct=8.0,
            allocation_tier=3, growth_visibility=60.0, mps=60.0,
        )
        score, rec, reasons = compute_capital_allocation_full(
            pillars=_pillars(valuation_comfort=0.0), fund=None, **kw,
        )
        self.assertLess(score, get_config().tier_score_accumulate[3])
        self.assertEqual(rec, "ACCUMULATE")
        self.assertTrue(any("advisory floor" in r for r in reasons))

    def test_low_coverage_caps_at_hold(self) -> None:
        r = compute_capital_allocation_full(
            growth_visibility=80.0, mps=80.0,
            pillars=_pillars(valuation_comfort=9.0), fund=None,
            gv_coverage=0.15, mps_coverage=0.9, **self.KW,
        )
        self.assertEqual(r[1], "HOLD")
        self.assertTrue(any("low coverage" in x for x in r[2]))
        ok = compute_capital_allocation_full(
            growth_visibility=80.0, mps=80.0,
            pillars=_pillars(valuation_comfort=9.0), fund=None,
            gv_coverage=0.25, mps_coverage=0.9, **self.KW,
        )
        self.assertEqual(ok[1], "ACCUMULATE")

    def test_low_coverage_caps_core_hold(self) -> None:
        kw = dict(self.KW); kw.update(weight_pct=8.0)
        capped = compute_capital_allocation_full(
            growth_visibility=80.0, mps=80.0, pillars=_pillars(), fund=None,
            gv_coverage=0.1, mps_coverage=0.9, **kw,
        )
        self.assertEqual(capped[1], "HOLD")
        full = compute_capital_allocation_full(
            growth_visibility=80.0, mps=80.0, pillars=_pillars(), fund=None, **kw,
        )
        self.assertEqual(full[1], "CORE HOLD")  # CORE HOLD logic unchanged


class TestObservedChannels(unittest.TestCase):
    """Finding 3: explicit observed flag, coverage and renormalisation."""

    def test_explicit_five_is_observed_absent_is_not(self) -> None:
        # Row has a real 8 elsewhere -> the explicit 5 on mgmt is deliberate.
        m = MultibaggerResearch(
            symbol="A", score_mgmt_execution=5.0, score_order_book=8.0,
            score_capex=5.0, score_moat=5.0, score_industry_tailwind=5.0,
        )
        p = compute_growth_pillars(None, None, m)
        self.assertTrue(p.is_observed("mgmt_execution"))
        self.assertTrue(p.is_observed("order_book"))
        # No research row at all -> nothing observed, even though score == 5.
        p0 = compute_growth_pillars(None, None, None)
        self.assertFalse(p0.is_observed("mgmt_execution"))
        self.assertEqual(p0.mgmt_execution, 5.0)
        # Untouched all-5 row without notes -> not observed.
        blank = MultibaggerResearch(
            symbol="B", score_mgmt_execution=5.0, score_order_book=5.0,
            score_capex=5.0, score_moat=5.0, score_industry_tailwind=5.0,
        )
        self.assertFalse(compute_growth_pillars(None, None, blank).is_observed("moat"))
        # ...but a note on that channel makes the explicit 5 observed.
        noted = MultibaggerResearch(
            symbol="C", score_mgmt_execution=5.0, score_order_book=5.0,
            score_capex=5.0, score_moat=5.0, score_industry_tailwind=5.0,
            notes_moat="wide moat, priced in",
        )
        pn = compute_growth_pillars(None, None, noted)
        self.assertTrue(pn.is_observed("moat"))
        self.assertFalse(pn.is_observed("capex"))

    def test_explicit_five_fund_value_is_observed(self) -> None:
        # PE 25 -> valuation_comfort score exactly 5.0, but it is real data.
        fund = SimpleNamespace(
            sales_growth=None, profit_growth=None, roe=None, roce=None,
            operating_margin=None, net_profit_margin=None, pe=25.0, peg=None,
            debt_to_equity=None, source="screener",
        )
        p = compute_growth_pillars(fund, None, None)
        self.assertEqual(p.valuation_comfort, 5.0)
        self.assertTrue(p.is_observed("valuation_comfort"))
        self.assertFalse(p.is_observed("revenue_scalability"))

    def test_gv_coverage_math(self) -> None:
        # Only mgmt (10) + moat (5) observed -> 15% coverage.
        obs = {k: False for k in _pillars().as_dict()}
        obs["mgmt_execution"] = True
        obs["moat"] = True
        r = compute_growth_visibility_detailed(_pillars(obs, mgmt_execution=8.0, moat=6.0), None)
        self.assertAlmostEqual(r.coverage, 0.15, places=3)
        self.assertEqual(r.coverage_pct, 15.0)
        self.assertEqual(r.confidence, "Low")

    def test_gv_renormalises_over_observed(self) -> None:
        obs = {k: False for k in _pillars().as_dict()}
        obs["mgmt_execution"] = True  # weight 10
        obs["moat"] = True            # weight 5
        r = compute_growth_visibility_detailed(_pillars(obs, mgmt_execution=8.0, moat=5.0), None)
        # (8*10 + 5*5) / 15 * 10 = 70.0 ; unobserved 5s must not dilute it
        self.assertEqual(r.score, 70.0)

    def test_mps_renormalises_and_coverage(self) -> None:
        obs = {k: False for k in _pillars().as_dict()}
        obs["moat"] = True  # competitive_advantage weight 15
        obs["valuation_comfort"] = True  # 10
        r, _ = compute_mps_detailed(_pillars(obs, moat=9.0, valuation_comfort=3.0), None)
        self.assertAlmostEqual(r.coverage, 0.25, places=3)
        self.assertEqual(r.score, round((9 * 15 + 3 * 10) / 25 * 10, 1))  # 66.0

    def test_mps_partial_group_coverage(self) -> None:
        obs = {k: False for k in _pillars().as_dict()}
        obs["revenue_scalability"] = True  # 1 of 2 members in growth_runway (25) -> 12.5
        r, _ = compute_mps_detailed(_pillars(obs, revenue_scalability=8.0), None)
        self.assertAlmostEqual(r.coverage, 0.125, places=3)
        self.assertEqual(r.score, 80.0)

    def test_nothing_observed_is_neutral_zero_coverage(self) -> None:
        obs = {k: False for k in _pillars().as_dict()}
        g = compute_growth_visibility_detailed(_pillars(obs), None)
        m, _ = compute_mps_detailed(_pillars(obs), None)
        self.assertEqual((g.score, g.coverage), (50.0, 0.0))
        self.assertEqual((m.score, m.coverage), (50.0, 0.0))

    def test_legacy_tuple_shapes_unchanged(self) -> None:
        p = _pillars()
        self.assertEqual(len(compute_growth_visibility(p, None, None)), 3)
        self.assertEqual(len(compute_mps(p, None)), 4)

    def test_weights_are_config_independent_sums(self) -> None:
        self.assertEqual(sum(get_config().growth_visibility_weights.values()), 100)


if __name__ == "__main__":
    unittest.main()
