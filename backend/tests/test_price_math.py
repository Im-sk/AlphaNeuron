import math

from app.services.price_math import ema_series, pct_return, percentile_ranks, rsi_wilder, sma


def test_percentile_ties_equal_regardless_of_order():
    a = percentile_ranks([("A", 1.0), ("B", 0.7), ("C", 1.0), ("D", 0.3), ("E", 1.0)])
    b = percentile_ranks([("E", 1.0), ("C", 1.0), ("D", 0.3), ("A", 1.0), ("B", 0.7)])
    assert a == b
    assert a["A"] == a["C"] == a["E"] == 75.0  # average of positions 2,3,4 of 0..4
    assert a["D"] == 0.0 and a["B"] == 25.0


def test_percentile_edges():
    assert percentile_ranks([]) == {}
    assert percentile_ranks([("X", 5.0)]) == {"X": 50.0}
    assert percentile_ranks([("L", 1.0), ("H", 2.0)]) == {"L": 0.0, "H": 100.0}


def test_sma_rejects_bad_windows():
    assert sma([1.0, 2.0, 3.0], 3) == 2.0
    assert sma([1.0, 2.0, 3.0, 4.0], 2, end_idx=1) == 1.5
    assert sma([1.0, 2.0], 3) is None
    assert sma([1.0, 0.0, 3.0], 3) is None
    assert sma([1.0, float("nan"), 3.0], 3) is None


def test_ema_seeded_with_sma():
    out = ema_series([1.0, 2.0, 3.0, 4.0], 2)
    assert out[0] is None and out[1] == 1.5
    assert math.isclose(out[2], 3 * (2 / 3) + 1.5 * (1 / 3))


def test_pct_return():
    assert pct_return([100.0, 110.0], 1) == 0.1
    assert pct_return([100.0], 1) is None


def test_rsi_wilder():
    assert rsi_wilder([float(i) for i in range(1, 30)]) == 100.0  # only gains
    assert rsi_wilder([1.0] * 5, period=14) is None
    # Hand-checked: period 2 on 1,2,1,2 → gains [1,0,1], losses [0,1,0]
    # seed g=0.5 l=0.5; then g=(0.5+1)/2=0.75, l=(0.5+0)/2=0.25 → RS=3 → RSI=75
    assert math.isclose(rsi_wilder([1.0, 2.0, 1.0, 2.0], period=2), 75.0)
