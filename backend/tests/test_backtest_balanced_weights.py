"""Synthetic tests for institutional-weight backtest math (§12.4).

No pytest — run via:
  cd backend && .venv/bin/python -c "import tests.test_backtest_balanced_weights as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

# Ensure scripts/ is importable as a module path sibling
_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
_SCRIPTS = _BACKEND / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import backtest_balanced_weights as bt  # noqa: E402
from app.services.shareholding import QuarterRow  # noqa: E402


def test_filing_as_of_lags_quarter_end() -> None:
    qe = date(2024, 6, 30)
    assert bt.filing_as_of(qe, lag_days=45) == date(2024, 8, 14)
    # Must not equal period-end (look-ahead risk)
    assert bt.filing_as_of(qe) > qe


def test_no_lookahead_alignment() -> None:
    """Quarters whose filing_as_of is after as_of must be excluded."""
    rows = []
    for i, qe in enumerate(
        [date(2023, 6, 30), date(2023, 9, 30), date(2023, 12, 31), date(2024, 3, 31)]
    ):
        qr = QuarterRow(
            quarter=f"Q{i}",
            quarter_end=qe,
            fii_holding=10.0 + i,
            dii_holding=20.0,
            promoter_holding=40.0,
            retail_holding=30.0 - i,
        )
        rows.append((qe, bt.filing_as_of(qe, 45), qr))

    # Before Dec-2023 quarter filing: only Jun+Sep 2023 known
    as_of = date(2024, 2, 1)  # (2023-12-31)+45d = 2024-02-14 — not yet known
    pit = bt.available_shareholding_as_of(rows, as_of)
    assert len(pit) == 2
    assert pit[-1].quarter_end == date(2023, 9, 30)

    # On filing day the Dec-2023 quarter becomes available
    pit2 = bt.available_shareholding_as_of(rows, date(2024, 2, 14))
    assert len(pit2) == 3
    assert pit2[-1].quarter_end == date(2023, 12, 31)


def test_spearman_ic_perfect_positive() -> None:
    scores = {f"S{i}": float(i) for i in range(20)}
    fwd = {f"S{i}": float(i) for i in range(20)}
    ic = bt.spearman_ic(scores, fwd)
    assert ic is not None
    assert abs(ic - 1.0) < 1e-9


def test_spearman_ic_perfect_negative() -> None:
    scores = {f"S{i}": float(i) for i in range(20)}
    fwd = {f"S{i}": float(-i) for i in range(20)}
    ic = bt.spearman_ic(scores, fwd)
    assert ic is not None
    assert abs(ic + 1.0) < 1e-9


def test_quintile_spread_positive_when_top_wins() -> None:
    scores = {f"S{i}": float(i) for i in range(20)}
    fwd = {f"S{i}": float(i) * 0.01 for i in range(20)}
    sp = bt.quintile_spread(scores, fwd)
    assert sp is not None
    assert sp > 0


def test_quintile_spread_negative_when_top_loses() -> None:
    scores = {f"S{i}": float(i) for i in range(20)}
    fwd = {f"S{i}": float(-i) * 0.01 for i in range(20)}
    sp = bt.quintile_spread(scores, fwd)
    assert sp is not None
    assert sp < 0


def test_t_stat_known_series() -> None:
    xs = [1.0, 1.0, 1.0, 1.0]
    # mean=1, sd=0 → None
    assert bt.t_stat(xs) is None
    xs2 = [1.0, 2.0, 3.0, 4.0, 5.0]
    t = bt.t_stat(xs2)
    assert t is not None and t > 0


def test_direct_weight_composition_equals_target_weights() -> None:
    # price=100, inst=50, trend=0, w=40% -> 0.4*50 + 0.6*((.35/.45)*100 + (.10/.45)*0)
    c = bt.composite_direct(100.0, 50.0, 0.0, inst_weight=0.40)
    assert c is not None
    assert abs(c - (0.4 * 50 + 0.6 * (0.35 / 0.45) * 100)) < 1e-9
    # Decompose: effective shares are exactly w / (1-w)*(35/45) / (1-w)*(10/45)
    pure_inst = bt.composite_direct(0.0, 100.0, 0.0, inst_weight=0.40)
    pure_price = bt.composite_direct(100.0, 0.0, 0.0, inst_weight=0.40)
    pure_trend = bt.composite_direct(0.0, 0.0, 100.0, inst_weight=0.40)
    assert abs(pure_inst - 40.0) < 1e-9
    assert abs(pure_price - 60.0 * 35 / 45) < 1e-9
    assert abs(pure_trend - 60.0 * 10 / 45) < 1e-9


def test_direct_zero_weight_needs_no_institutional() -> None:
    c = bt.composite_direct(80.0, None, 40.0, inst_weight=0.0)
    assert c is not None
    assert abs(c - (80 * 0.35 + 40 * 0.10) / 0.45) < 1e-9
    assert bt.composite_direct(80.0, None, 40.0, inst_weight=0.2) is None


def test_effective_share_if_delivery_omitted() -> None:
    assert abs(bt.effective_inst_share_if_delivery_omitted(0.40) - 0.40 / 0.85) < 1e-9
    assert abs(bt.effective_inst_share_if_delivery_omitted(0.0)) < 1e-12


def test_row_composites_baselines() -> None:
    assert bt.row_composite(bt.BASELINE_PRICE_ONLY, 70.0, 10.0, 90.0) == 70.0
    assert bt.row_composite(bt.BASELINE_INST_ONLY, 70.0, 10.0, 90.0) == 10.0
    assert abs(bt.row_composite("20%", 70.0, 10.0, 90.0) - bt.composite_direct(70.0, 10.0, 90.0, inst_weight=0.2)) < 1e-12


def test_institutional_score_from_accumulation_history() -> None:
    hist = []
    for i, qe in enumerate(
        [
            date(2023, 6, 30),
            date(2023, 9, 30),
            date(2023, 12, 31),
            date(2024, 3, 31),
            date(2024, 6, 30),
        ]
    ):
        hist.append(
            QuarterRow(
                quarter=f"2023Q{i}" if i < 3 else f"2024Q{i-2}",
                quarter_end=qe,
                fii_holding=5.0 + i * 2.0,  # strong FII build
                dii_holding=15.0 + i * 0.5,
                promoter_holding=50.0,
                retail_holding=30.0 - i * 1.5,
                pledged_pct=5.0,
            )
        )
    score = bt.score_institutional_from_history(hist)
    assert score is not None
    assert score > 55.0  # accumulation should score above neutral


def test_institutional_score_insufficient_history() -> None:
    hist = [
        QuarterRow(
            quarter="2024Q1",
            quarter_end=date(2024, 3, 31),
            fii_holding=10.0,
            dii_holding=20.0,
            promoter_holding=40.0,
            retail_holding=30.0,
        )
    ]
    assert bt.score_institutional_from_history(hist) is None


def _ar1(n: int, phi: float) -> list[float]:
    import random
    rnd = random.Random(7)
    x, out = 0.0, []
    for _ in range(n):
        x = phi * x + rnd.gauss(0, 1)
        out.append(x + 0.3)
    return out


def test_newey_west_known_autocorrelated_series() -> None:
    xs = _ar1(400, 0.8)
    naive = bt.t_stat(xs)
    nw0 = bt.newey_west_tstat(xs, 0)
    nw = bt.newey_west_tstat(xs, 8)
    n = len(xs)
    # lag 0 == naive t up to the ddof factor
    assert abs(nw0 - naive * (n / (n - 1)) ** 0.5) < 1e-9
    # positive autocorrelation -> NW standard error larger -> |t| smaller
    assert abs(nw) < abs(naive)
    # iid alternating-sign series -> NW t larger than naive (negative autocorr)
    alt = [1.0 + (0.5 if i % 2 else -0.5) for i in range(60)]
    assert abs(bt.newey_west_tstat(alt, 2)) > abs(bt.t_stat(alt))


def test_overlap_lag_and_non_overlapping_subsample() -> None:
    assert bt.overlap_lag(20, 21) == 1
    assert bt.overlap_lag(40, 21) == 2
    assert bt.overlap_lag(60, 21) == 3
    idx = [i * 21 for i in range(10)]
    pos = bt.non_overlapping_indices(idx, 60)
    assert pos == [0, 3, 6, 9]  # 63-day gaps >= 60
    assert all(idx[b] - idx[a] >= 60 for a, b in zip(pos, pos[1:]))
    assert bt.non_overlapping_indices(idx, 20) == list(range(10))


def test_percentile_ranks_average_ties() -> None:
    r = bt.percentile_ranks({"a": 1.0, "b": 2.0, "c": 2.0, "d": 3.0})
    assert r["b"] == r["c"]
    assert abs(r["b"] - 62.5) < 1e-9  # avg rank 2.5 / 4
    # insertion order must not matter
    r2 = bt.percentile_ranks({"d": 3.0, "c": 2.0, "b": 2.0, "a": 1.0})
    assert r2 == r
    assert bt.percentile_ranks({"x": None, "y": 1.0}) == {"y": 50.0}


def test_quintile_spread_does_not_split_tied_boundary() -> None:
    # 20 names; top 6 tied at score 1 straddle the 80% boundary -> all or none.
    scores = {f"S{i}": 0.0 for i in range(14)}
    scores.update({f"T{i}": 1.0 for i in range(6)})
    fwd = {f"S{i}": 0.0 for i in range(14)}
    fwd.update({f"T{i}": (0.10 if i < 3 else 0.0) for i in range(6)})
    sp = bt.quintile_spread(scores, fwd)
    # tie block average rank 17.5/20 = .875 > .8 -> whole block is "top";
    # bottom block (ranks avg 7.5/20=.375) is not <= .2 -> no bottom -> None
    assert sp is None
    # order independence
    shuffled = dict(reversed(list(scores.items())))
    assert bt.quintile_spread(shuffled, fwd) is None


def test_spread_summary_stats() -> None:
    vals = [0.01] * 18 + [-0.30, 0.50]
    dates = [f"d{i}" for i in range(20)]
    s = bt.spread_summary(vals, dates)
    assert abs(s["mean"] - float(sum(vals) / 20)) < 1e-12
    assert abs(s["median"] - 0.01) < 1e-12
    assert abs(s["winsor_mean"] - 0.01) < 0.03  # tails clipped
    assert abs(s["winsor_mean"] - s["mean"]) > 1e-6
    assert s["worst3"][0] == {"date": "d18", "spread": -0.30}
    assert len(s["worst3"]) == 3
    assert bt.spread_summary([])["mean"] is None


def test_complete_case_common_universe() -> None:
    fields = {
        "inst": {"A": 1.0, "B": None, "C": 3.0, "D": 4.0},
        "fwd": {"A": 0.1, "B": 0.2, "C": float("nan"), "D": 0.3},
        "px": {"A": 1.0, "B": 2.0, "C": 3.0, "D": 4.0, "E": 5.0},
    }
    assert bt.complete_case(fields) == ["A", "D"]
    assert bt.complete_case({}) == []


def test_paired_delta_aligned_on_dates() -> None:
    ds, dv = bt.paired_delta({1: 0.2, 2: 0.3, 4: 0.1}, {1: 0.1, 2: 0.1, 3: 0.5})
    assert ds == [1, 2]
    assert all(abs(a - b) < 1e-12 for a, b in zip(dv, [0.1, 0.2]))


def test_decide_weight_none_when_paired_test_fails() -> None:
    rows = {
        "40%": {"delta_t_newey_west": -1.22, "delta_ic_mean": -0.0104, "spread_mean": -0.01},
        "20%": {"delta_t_newey_west": 1.5, "delta_ic_mean": 0.01, "spread_mean": 0.01},
        "30%": {"delta_t_newey_west": 2.5, "delta_ic_mean": 0.01, "spread_mean": -0.01},  # spread fails
    }
    d = bt.decide_weight(rows, ["20%", "30%", "40%"])
    assert d["recommended_weight"] is None and d["keep_40pct"] is None


def test_decide_weight_returns_weight_when_passes() -> None:
    rows = {
        "20%": {"delta_t_newey_west": 2.1, "delta_ic_mean": 0.01, "spread_mean": 0.02},
        "40%": {"delta_t_newey_west": 2.4, "delta_ic_mean": 0.02, "spread_mean": 0.03},
    }
    d = bt.decide_weight(rows, ["20%", "40%"])
    assert d["recommended_weight"] == "40%" and d["keep_40pct"] is True
    rows["40%"]["delta_t_newey_west"] = 1.0
    d2 = bt.decide_weight(rows, ["20%", "40%"])
    assert d2["recommended_weight"] == "20%" and d2["keep_40pct"] is None


def _fake_backtest(n_indep: int, t40: float, sp40: float) -> dict:
    h = f"fwd_{bt.PRIMARY_HORIZON}d"
    paired = {"40%": {h: {"delta_ic_mean": 0.02, "delta_t_newey_west": t40, "n_independent_dates": n_indep}}}
    results = {"40%": {h: {"rank_ic_mean": 0.08, "ic_t_newey_west": 1.0, "spread": {"mean": sp40}, "n_dates": 30}}}
    return {"insufficient": False, "n_rebalance_dates": 30, "results": results, "paired_vs_0pct": paired}


def test_conclude_insufficient_is_honest() -> None:
    c = bt.conclude(_fake_backtest(3, 3.0, 0.05), {})
    assert c["conclusive"] is False
    assert c["keep_40pct"] is None and c["recommended_weight"] is None
    assert "INSUFFICIENT" in c["summary"]
    assert c["extra_data_needed"]


def test_conclude_paired_fail_and_pass() -> None:
    fail = bt.conclude(_fake_backtest(12, -1.22, 0.05), {})
    assert fail["conclusive"] is True
    assert fail["keep_40pct"] is None and fail["recommended_weight"] is None
    assert "40% is not validated" in fail["summary"]
    ok = bt.conclude(_fake_backtest(12, 2.5, 0.05), {})
    assert ok["recommended_weight"] == "40%" and ok["keep_40pct"] is True
    neg_spread = bt.conclude(_fake_backtest(12, 2.5, -0.05), {})
    assert neg_spread["recommended_weight"] is None


def test_neutral_ic_removes_sector_effect() -> None:
    # Sector B has higher scores AND higher returns; within-sector order is reversed.
    scores, fwd, sec = {}, {}, {}
    for i in range(6):
        scores[f"A{i}"], fwd[f"A{i}"], sec[f"A{i}"] = float(i), -float(i), "A"
        scores[f"B{i}"], fwd[f"B{i}"], sec[f"B{i}"] = 100.0 + i, 100.0 - i, "B"
    raw = bt.spearman_ic(scores, fwd)
    neu = bt.neutral_ic(scores, fwd, sec)
    assert neu is not None and neu < -0.99
    assert raw is not None and raw > neu


def test_regime_summary_return_and_drawdown() -> None:
    pts = [(date(2024, 1, d), c) for d, c in zip(range(1, 6), [100, 120, 90, 100, 110])]
    r = bt.regime_summary(pts, date(2024, 1, 1), date(2024, 1, 5))
    assert abs(r["cumulative_return"] - 0.10) < 1e-12
    assert abs(r["max_drawdown"] - (90 / 120 - 1)) < 1e-12
    assert bt.regime_summary(pts, date(2025, 1, 1), date(2025, 2, 1))["available"] is False


def test_rank_values_handles_ties() -> None:
    ranks = bt.rank_values([1.0, 2.0, 2.0, 4.0])
    assert ranks[0] == 1.0
    assert abs(ranks[1] - 2.5) < 1e-9
    assert abs(ranks[2] - 2.5) < 1e-9
    assert ranks[3] == 4.0
