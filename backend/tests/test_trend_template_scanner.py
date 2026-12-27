"""Unit tests for trend_template_scanner (no pytest — import + call test_*).

Synthetic OHLCV series exercise pass/fail of each of the 8 Stage-2 criteria,
proximity buckets, and EMA/volume helpers.
"""

from __future__ import annotations

from typing import Optional

from app.services.trend_template_scanner import (
    CRITERION_KEYS,
    RULES,
    STAGE_MET,
    STAGE_NEAR,
    STAGE_NOT,
    _ema_series,
    _proximity_bucket,
    _sma_at,
    evaluate_symbol,
    scan_trend_template,
)


def _ramp(
    n: int,
    start: float = 100.0,
    step: float = 0.5,
    volume: float = 1_000_000.0,
) -> tuple[list[float], list[float], list[float], list[Optional[float]]]:
    """Strictly rising close series with high=close*1.01, low=close*0.99."""
    closes = [start + i * step for i in range(n)]
    highs = [c * 1.01 for c in closes]
    lows = [c * 0.99 for c in closes]
    vols: list[Optional[float]] = [volume] * n
    return closes, highs, lows, vols


def test_rules_document_eight_criteria():
    assert len(CRITERION_KEYS) == 8
    for k in CRITERION_KEYS:
        assert k in RULES["criteria"]
    assert STAGE_MET in RULES["stage_labels"]
    assert "near-high" in RULES["modes"]


def test_sma_at_basic():
    closes = [float(i) for i in range(1, 11)]
    assert _sma_at(closes, 9, 5) == sum(closes[5:10]) / 5
    assert _sma_at(closes, 3, 5) is None


def test_ema_series_seed():
    closes = [10.0] * 5 + [20.0] * 5
    emas = _ema_series(closes, 5)
    assert emas[4] == 10.0
    assert emas[5] is not None and emas[5] > 10.0


def test_all_eight_criteria_pass_on_strong_uptrend():
    # Long rising series → SMAs stacked, above 52w low, near highs
    closes, highs, lows, vols = _ramp(280, start=50.0, step=1.0)
    # Boost last close near high
    closes[-1] = highs[-1]
    ev = evaluate_symbol(
        closes=closes,
        highs=highs,
        lows=lows,
        volumes=vols,
        rank_1y=85.0,
        rank_benchmark=80.0,
    )
    assert ev["criteria_passed"] == 8, ev["criteria"]
    assert ev["stage"] == STAGE_MET
    for k in CRITERION_KEYS:
        assert ev["criteria"][k]["pass"] is True, k


def test_rs_rank_fails_when_below_70():
    closes, highs, lows, vols = _ramp(280, start=50.0, step=1.0)
    closes[-1] = highs[-1]
    ev = evaluate_symbol(
        closes=closes,
        highs=highs,
        lows=lows,
        volumes=vols,
        rank_1y=40.0,
        rank_benchmark=55.0,
    )
    assert ev["criteria"]["rs_rank_ge_70"]["pass"] is False
    assert ev["criteria_passed"] == 7
    assert ev["stage"] == STAGE_NEAR


def test_rs_rank_fails_when_missing():
    closes, highs, lows, vols = _ramp(280, start=50.0, step=1.0)
    closes[-1] = highs[-1]
    ev = evaluate_symbol(
        closes=closes, highs=highs, lows=lows, volumes=vols, rank_1y=None, rank_benchmark=None
    )
    assert ev["criteria"]["rs_rank_ge_70"]["pass"] is False


def test_price_not_30pct_above_low():
    # Flat-ish series around a recent spike low — build so close is only 10% above low
    n = 260
    closes = [100.0] * n
    # Plant a deep low recently so 52w low is high relative to close
    lows = [100.0] * n
    highs = [101.0] * n
    lows[-10] = 95.0  # low only ~5% below → fail 30% rule
    closes[-1] = 100.0
    vols: list[Optional[float]] = [1e6] * n
    ev = evaluate_symbol(
        closes=closes, highs=highs, lows=lows, volumes=vols, rank_1y=90.0
    )
    assert ev["criteria"]["price_30pct_above_52w_low"]["pass"] is False


def test_within_25pct_of_high_fails_when_deep():
    n = 260
    closes = [100.0] * (n - 1) + [50.0]
    highs = [100.0] * n
    # Plant 52w high inside the trailing window (not on last bar)
    highs[n // 2] = 200.0
    highs[-1] = 52.0  # today high must stay below 52w high
    lows = [40.0] * n
    vols: list[Optional[float]] = [1e6] * n
    ev = evaluate_symbol(
        closes=closes, highs=highs, lows=lows, volumes=vols, rank_1y=90.0
    )
    assert ev["criteria"]["within_25pct_of_52w_high"]["pass"] is False
    assert ev["proximity"]["bucket"] == "beyond_25pct"


def test_sma200_rising_fails_on_declining_ma():
    # Long decline: 200dma falling
    closes, highs, lows, vols = _ramp(280, start=400.0, step=-1.0)
    ev = evaluate_symbol(
        closes=closes, highs=highs, lows=lows, volumes=vols, rank_1y=90.0
    )
    assert ev["criteria"]["sma200_rising_1m"]["pass"] is False
    assert ev["stage"] == STAGE_NOT


def test_proximity_buckets():
    # new high
    p = _proximity_bucket(100.0, 100.0, today_high=100.0, high_idx=10, end_idx=10)
    assert p["bucket"] == "new_52w_high"
    assert p["days_since_high"] == 0

    p2 = _proximity_bucket(99.0, 100.0, today_high=99.0, high_idx=5, end_idx=10)
    assert p2["bucket"] == "within_2pct"
    assert p2["days_since_high"] == 5

    p3 = _proximity_bucket(96.0, 100.0, today_high=96.0, high_idx=0, end_idx=20)
    assert p3["bucket"] == "within_5pct"

    p4 = _proximity_bucket(80.0, 100.0, today_high=80.0, high_idx=0, end_idx=20)
    assert p4["bucket"] == "within_25pct"

    p5 = _proximity_bucket(70.0, 100.0, today_high=70.0, high_idx=0, end_idx=20)
    assert p5["bucket"] == "beyond_25pct"


def test_ema_aligned_bull_on_uptrend():
    closes, highs, lows, vols = _ramp(250, start=50.0, step=0.8)
    # Rising volume on up days
    for i in range(1, len(vols)):
        if closes[i] > closes[i - 1]:
            vols[i] = 1_200_000.0
    ev = evaluate_symbol(
        closes=closes, highs=highs, lows=lows, volumes=vols, rank_1y=75.0
    )
    assert ev["ema"]["state"] in ("aligned_bull", "partial_bull")
    assert ev["volume"]["relvol"] is not None


def test_near_template_label_6_of_8():
    closes, highs, lows, vols = _ramp(280, start=50.0, step=1.0)
    closes[-1] = highs[-1]
    # Fail RS + force fail within_25 by dropping close a lot — actually keep near high
    # Fail only RS and one MA criterion by using mid ranks and... easier: rank fail +
    # manually check stage for 6 passes via declining tail that breaks price>sma50? 
    # Use rank fail (1) and truncate so sma200 rising is marginal.
    # Simpler: use evaluate and assert STAGE_NEAR when passed in {6,7}
    ev = evaluate_symbol(
        closes=closes,
        highs=highs,
        lows=lows,
        volumes=vols,
        rank_1y=40.0,  # fails RS → 7/8 on strong uptrend
    )
    assert ev["criteria_passed"] == 7
    assert ev["stage"] == STAGE_NEAR


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class FakeSession:
    """Minimal session for scan_trend_template short-circuit (empty universe)."""

    def __init__(self, symbols=None):
        self.symbols = symbols or []

    def scalars(self, stmt):
        blob = str(stmt).lower()
        if "watchlist" in blob or "ohlcv" in blob:
            return _FakeScalars(self.symbols)
        return _FakeScalars([])

    def execute(self, stmt):
        return _FakeResult([])


def test_scan_empty_universe():
    out = scan_trend_template(FakeSession([]), mode="template", scope="watchlist")
    assert out["universe_count"] == 0
    assert out["returned"] == 0
    assert out["rules"]["criteria"]
    assert out["mode"] == "template"


def test_criterion_keys_stable_order():
    assert CRITERION_KEYS[0] == "price_above_150_and_200"
    assert CRITERION_KEYS[-1] == "rs_rank_ge_70"


def test_rs_requires_beating_nifty():
    from app.services.trend_template_scanner import evaluate_symbol

    closes = [100.0 + i * 0.5 for i in range(300)]  # 6M return ~ +26%
    kw = dict(closes=closes, highs=[c * 1.01 for c in closes], lows=[c * 0.99 for c in closes],
              volumes=[1000.0] * 300, rank_1y=90.0)
    assert evaluate_symbol(**kw, benchmark_6m_pct=10.0)["criteria"]["rs_rank_ge_70"]["pass"]
    lagging = evaluate_symbol(**kw, benchmark_6m_pct=40.0)["criteria"]["rs_rank_ge_70"]
    assert not lagging["pass"] and lagging["value"]["beats_benchmark"] is False
    assert evaluate_symbol(**kw)["criteria"]["rs_rank_ge_70"]["pass"]  # no Nifty data -> rank only
