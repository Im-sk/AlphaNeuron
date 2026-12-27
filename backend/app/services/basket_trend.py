"""9-factor trend score — mirrors frontend `TREND_SCORE_WEIGHTS` in momentumModes.ts."""

from __future__ import annotations

from typing import Optional

from ..schemas.common import WatchlistMetric

# Must stay aligned with frontend/src/lib/momentumModes.ts TREND_SCORE_WEIGHTS
TREND_SCORE_WEIGHTS: dict[str, float] = {
    "rank_1m": 0.12,
    "rank_3m": 0.22,
    "rank_6m": 0.22,
    "rank_1y": 0.16,
    "rank_rvol": 0.05,
    "rank_52w": 0.05,
    "rank_ema": 0.05,
    "rank_benchmark": 0.08,
    "rank_sector": 0.05,
}


def trend_score_from_metric(m: Optional[WatchlistMetric]) -> Optional[float]:
    if m is None:
        return None
    factor_map = {
        "rank_1m": m.rank_1m,
        "rank_3m": m.rank_3m,
        "rank_6m": m.rank_6m,
        "rank_1y": m.rank_1y,
        "rank_rvol": m.rank_rvol,
        "rank_52w": m.rank_52w,
        "rank_ema": m.rank_ema,
        "rank_benchmark": m.rank_benchmark,
        "rank_sector": m.rank_sector,
    }
    used: list[tuple[float, float]] = []
    for factor, weight in TREND_SCORE_WEIGHTS.items():
        v = factor_map.get(factor)
        if v is not None and isinstance(v, (int, float)) and not (v != v):  # not NaN
            used.append((float(v), weight))
    if not used:
        return None
    total_w = sum(w for _, w in used)
    if total_w <= 0:
        return None
    return sum(v * w for v, w in used) / total_w
