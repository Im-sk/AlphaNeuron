"""Shared price-series math — one definition per indicator.

Plain-Python (list-based) helpers used by the scanners, regime detector,
sector rotation and canon score. Conventions:

- ``closes`` is oldest → newest.
- Functions return ``None`` when there is not enough clean data rather than
  silently averaging partial / invalid windows.
"""

from __future__ import annotations

import math
from typing import Optional, Sequence


def _clean(v: Optional[float]) -> bool:
    return v is not None and math.isfinite(v) and v > 0


def sma(closes: Sequence[Optional[float]], window: int, end_idx: Optional[int] = None) -> Optional[float]:
    """Simple moving average of ``window`` closes ending at ``end_idx`` (default: last).

    None if the window is incomplete or contains a missing / non-finite / non-positive price.
    """
    if window < 1:
        return None
    end = len(closes) - 1 if end_idx is None else end_idx
    start = end - window + 1
    if start < 0 or end >= len(closes):
        return None
    chunk = closes[start : end + 1]
    if not all(_clean(c) for c in chunk):
        return None
    return sum(chunk) / window  # type: ignore[arg-type]


def ema_series(closes: Sequence[float], period: int) -> list[Optional[float]]:
    """EMA aligned to ``closes`` (None until seeded). Seed = SMA of the first ``period`` closes."""
    n = len(closes)
    out: list[Optional[float]] = [None] * n
    if n < period or period < 1:
        return out
    seed = sum(closes[:period]) / period
    out[period - 1] = seed
    k = 2.0 / (period + 1)
    prev = seed
    for i in range(period, n):
        prev = closes[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def pct_return(closes: Sequence[float], bars: int) -> Optional[float]:
    """Fractional return of the last close vs the close ``bars`` sessions earlier.

    0.05 == +5%. None if fewer than ``bars + 1`` closes or the base is 0.
    """
    if bars < 1 or len(closes) < bars + 1:
        return None
    base = float(closes[-(bars + 1)])
    if base == 0:
        return None
    return (float(closes[-1]) - base) / base


def percentile_ranks(values: Sequence[tuple[str, float]]) -> dict[str, float]:
    """Ascending percentile 0..100 per key (higher value → higher rank).

    Ties share their average rank, so equal values always get equal percentiles
    (order of input no longer matters). Lowest = 0, highest = 100; a single
    value gets 50.
    """
    ordered = sorted(values, key=lambda kv: kv[1])
    n = len(ordered)
    if n == 0:
        return {}
    if n == 1:
        return {ordered[0][0]: 50.0}
    out: dict[str, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and ordered[j + 1][1] == ordered[i][1]:
            j += 1
        pct = ((i + j) / 2.0) / (n - 1) * 100.0
        for k in range(i, j + 1):
            out[ordered[k][0]] = pct
        i = j + 1
    return out


def rsi_wilder(closes: Sequence[float], period: int = 14) -> Optional[float]:
    """RSI with Wilder smoothing (same as Kite / TradingView charts).

    Seed = simple average of the first ``period`` gains/losses, then
    avg = (prev·(period−1) + current) / period. None if fewer than period+1 closes.
    """
    if period < 1 or len(closes) < period + 1:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for a, b in zip(closes[:-1], closes[1:]):
        d = float(b) - float(a)
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for g, l in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + g) / period
        avg_loss = (avg_loss * (period - 1) + l) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)
