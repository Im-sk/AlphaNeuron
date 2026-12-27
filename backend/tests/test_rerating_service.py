"""Unit tests for rerating_service (plain test_* functions, no DB).

Run:
  cd backend && .venv/bin/python -c \\
    "import tests.test_rerating_service as t; \\
     [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from app.models import StockFundamentals, StockMomentum
from app.services import rerating_service as rs


def _mom(**kw) -> StockMomentum:
    return StockMomentum(symbol="T", **kw)


def _closeness(dist) -> float:
    """Isolate the 52w-closeness term of crowding (rvol rank None, no high-vol days)."""
    nc = rs._narrative_crowding(_mom(distance_from_52w_high=dist, high_vol_days_30d=0))
    # parts: (0, .35) and (closeness, .25) → nc = closeness*.25/.60
    return nc * 0.60 / 0.25


def _approx(a, b, tol=0.05):
    assert abs(a - b) <= tol, (a, b)


def test_closeness_ratio_scale():
    _approx(_closeness(0.50), 50.0)
    _approx(_closeness(0.95), 95.0)
    _approx(_closeness(1.00), 100.0)


def test_closeness_percent_scale_defensive():
    _approx(_closeness(72.83), 72.83)
    _approx(_closeness(100.0), 100.0)


def test_closeness_clamped():
    _approx(_closeness(1.2), 100.0)  # slightly >1 ratio (stale high) still ratio
    _approx(_closeness(0.0), 0.0)


def test_clean_example_crowding():
    nc = rs._narrative_crowding(
        _mom(distance_from_52w_high=0.7283, rank_rvol=None, high_vol_days_30d=6)
    )
    # (6/15*100=40)*.35 + 72.83*.25 over .60
    _approx(nc, (40 * 0.35 + 72.83 * 0.25) / 0.60, 0.01)


def test_price_rerating_index_matches_egr_input():
    mom = _mom(rank_3m=80.0, rank_6m=60.0)
    fund = StockFundamentals(symbol="T", profit_growth=25.0, sales_growth=20.0, roe=15.0, pe=60.0)
    ratio, _norm, eg, pr, _conf = rs._egr(fund, mom)
    # PE=60 → stretch 10; parts = 8, 6, 10 → 8.0 (old persisted value would be 7.0)
    _approx(pr, 8.0, 0.001)
    _approx(ratio, round(eg / pr, 3), 0.001)
    k = rs.compute_rerating("T", mom, fund, None, None)
    _approx(k.price_rerating_index, 8.0, 0.001)
    _approx(k.egr_ratio, round(k.expected_growth_index / k.price_rerating_index, 3), 0.002)


def test_price_rerating_index_none_without_mom():
    k = rs.compute_rerating("T", None, StockFundamentals(symbol="T", profit_growth=10.0), None, None)
    assert k.price_rerating_index is None
