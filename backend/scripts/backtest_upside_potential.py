"""Backtest: Upside Potential scoring — Version A (naive) vs Version B (research-informed).

Universe: 50 mid-cap / small-cap Indian stocks (user's preference — this is
where the signal matters most because retail-heavy names are more prone to
both momentum exhaustion AND anchoring bias).

Forward horizons: 1M (21d) and 3M (63d).
Metric: top-quintile vs bottom-quintile spread on forward returns + hit rate.

Version A (naive):
  - Inverse 1Y return magnitude: 40%
  - Distance from 52W high (inverted — further = more room): 20%
  - RSI inverted (100 - RSI): 15%
  - Relative PE (lower = more room): 15%   [proxied by earnings yield rank]
  - Institutional flow: 10%                 [not available historically, skip]

Version B (research-informed):
  - Momentum deceleration: 30%  (1M return vs 3M avg monthly return)
  - Momentum age (consecutive positive months): 20%
  - Distance from 52W high (NOT inverted — near-high = good): 15%
  - RSI (light weight, inverted): 10%
  - Inverse 1Y return magnitude: 10%
  - Relative PE (sector-relative, inverted): 15%  [proxied by raw PE rank inverted]

Run:  ./.venv/bin/python -m scripts.backtest_upside_potential
"""

from __future__ import annotations

import sys
from typing import Optional

import numpy as np
import pandas as pd

sys.path.insert(0, ".")

from app.db import SessionLocal  # noqa: E402
from app.services.market_data import get_daily_ohlcv  # noqa: E402

# Mid-cap / small-cap universe — heavier on names < ₹50k cr market cap.
# Mix of momentum leaders, range-bound, and laggards for fair testing.
UNIVERSE = [
    # User's watchlist (mostly mid/small)
    "KIRLOSENG", "ACUTAAS", "AZAD", "DATAPATTNS", "GRANULES", "CGPOWER",
    "BSE", "POLYCAB", "IRCTC", "DMART",
    # Additional mid/small caps for breadth
    "DEEPAKFERT", "AFFLE", "ROUTE", "CLEAN", "MASTEK",
    "PERSISTENT", "COFORGE", "MPHASIS", "LTTS", "CAMS",
    "IIFL", "MANAPPURAM", "CROMPTON", "VOLTAS", "BLUESTARCO",
    "KPITTECH", "TATAELXSI", "TANLA", "HAPPSTMNDS", "ZENSAR",
    "AAVAS", "APLAPOLLO", "ASTRAL", "GRINDWELL", "RATNAMANI",
    "FINEORG", "NAVINFLUO", "ATUL", "SOLARINDS", "ELGIEQUIP",
    "METROPOLIS", "IPCALAB", "LALPATHLAB", "POLYMED", "RAJESHEXPO",
    "SCHAEFFLER", "TIMKEN", "KALYANKJIL", "MAPMYINDIA", "KAYNES",
]

LOOKBACK_DAYS = 730
REBALANCE_EVERY = 5
FWD_1M = 21
FWD_3M = 63


# ── Feature computation ─────────────────────────────────────────────


def _ret(close: pd.Series, i: int, lookback: int) -> Optional[float]:
    if i - lookback < 0:
        return None
    base = close.iloc[i - lookback]
    if pd.isna(base) or base == 0:
        return None
    return float(close.iloc[i] / base - 1.0)


def _rsi(close: pd.Series, i: int, period: int = 14) -> Optional[float]:
    if i < period + 1:
        return None
    diff = close.iloc[i - period: i + 1].diff().dropna()
    if len(diff) < period:
        return None
    gains = diff.clip(lower=0).mean()
    losses = (-diff.clip(upper=0)).mean()
    if losses == 0:
        return 100.0
    return float(100.0 - 100.0 / (1.0 + gains / losses))


def _dist_52w(close: pd.Series, i: int) -> Optional[float]:
    if i < 252:
        return None
    high = float(close.iloc[i - 252: i + 1].max())
    cur = float(close.iloc[i])
    return cur / high if high else None


def _momentum_deceleration(close: pd.Series, i: int) -> Optional[float]:
    """1M return minus (3M return / 3).  Positive = accelerating, negative = decelerating."""
    ret_1m = _ret(close, i, 21)
    ret_3m = _ret(close, i, 63)
    if ret_1m is None or ret_3m is None:
        return None
    avg_monthly_3m = ret_3m / 3.0
    return ret_1m - avg_monthly_3m


def _momentum_age(close: pd.Series, i: int) -> Optional[float]:
    """Count consecutive positive months (each 21 bars) ending at i. Higher = older trend."""
    streak = 0
    for m in range(0, 12):  # check up to 12 months back
        start = i - 21 * (m + 1)
        end = i - 21 * m
        if start < 0:
            break
        if close.iloc[end] > close.iloc[start]:
            streak += 1
        else:
            break
    return float(streak)


def _features(close: pd.Series, i: int) -> dict[str, Optional[float]]:
    return {
        "ret_1y": _ret(close, i, 252),
        "ret_6m": _ret(close, i, 126),
        "ret_3m": _ret(close, i, 63),
        "ret_1m": _ret(close, i, 21),
        "rsi": _rsi(close, i),
        "dist_52w": _dist_52w(close, i),
        "deceleration": _momentum_deceleration(close, i),
        "momentum_age": _momentum_age(close, i),
    }


# ── Percentile ranking ──────────────────────────────────────────────


def pct_rank(values: dict[str, Optional[float]]) -> dict[str, float]:
    items = sorted(
        ((s, v) for s, v in values.items() if v is not None and not np.isnan(v)),
        key=lambda kv: kv[1],
    )
    n = len(items)
    if n <= 1:
        return {s: 50.0 for s, _ in items}
    return {s: (idx / (n - 1)) * 100.0 for idx, (s, _) in enumerate(items)}


def composite(
    features_per_sym: dict[str, dict[str, Optional[float]]],
    factor_weights: dict[str, float],
    invert: set[str],
) -> dict[str, float]:
    """Compute composite score per symbol.  Factors in `invert` are scored
    as (100 - rank) so higher raw values get lower composite scores."""
    factors = list(factor_weights.keys())
    ranks: dict[str, dict[str, float]] = {s: {} for s in features_per_sym}
    for factor in factors:
        raw = {s: feats.get(factor) for s, feats in features_per_sym.items()}
        rmap = pct_rank(raw)
        for s in features_per_sym:
            r = rmap.get(s, 50.0)
            ranks[s][factor] = (100.0 - r) if factor in invert else r

    total_w = sum(factor_weights.values())
    out: dict[str, float] = {}
    for s, rmap in ranks.items():
        used_w = sum(factor_weights[f] for f in factors if f in rmap)
        if used_w <= 0:
            continue
        out[s] = sum(rmap.get(f, 50.0) * factor_weights[f] for f in factors) / used_w
    return out


# ── Scheme definitions ──────────────────────────────────────────────

# Version A: naive — penalize big rallies
VERSION_A_WEIGHTS = {
    "ret_1y": 0.40,       # bigger rally = less upside → INVERTED
    "dist_52w": 0.20,     # further from 52W high = more room → INVERTED
    "rsi": 0.20,          # higher RSI = less room → INVERTED
    "ret_1m": 0.20,       # bigger recent rally = less room → INVERTED
}
VERSION_A_INVERT = {"ret_1y", "dist_52w", "rsi", "ret_1m"}

# Version B: research-informed
VERSION_B_WEIGHTS = {
    "deceleration": 0.30,    # decelerating = losing steam → INVERTED (lower decel = less upside)
    "momentum_age": 0.20,    # older streak = higher reversal prob → INVERTED
    "dist_52w": 0.15,        # near 52W high = anchoring underreaction → NOT inverted (higher = more upside)
    "rsi": 0.10,             # light weight, inverted
    "ret_1y": 0.10,          # light weight, inverted
    "ret_3m": 0.15,          # proxy for relative cheapness vs recent move → INVERTED
}
VERSION_B_INVERT = {"deceleration", "momentum_age", "rsi", "ret_1y", "ret_3m"}
# Note: dist_52w is NOT in invert — near-high = good (research finding)


# ── Backtest loop ───────────────────────────────────────────────────


def main() -> None:
    print(f"Fetching OHLCV for {len(UNIVERSE)} mid/small-cap symbols…")
    with SessionLocal() as db:
        frames = get_daily_ohlcv(db, UNIVERSE, lookback_days=LOOKBACK_DAYS)

    closes: dict[str, pd.Series] = {}
    for sym, frame in frames.items():
        if frame.empty or "Close" not in frame.columns:
            continue
        closes[sym] = frame["Close"].dropna().astype(float)
    print(f"  {len(closes)} symbols with usable data")

    all_dates = sorted({d for s in closes for d in closes[s].index})
    last_safe = len(all_dates) - 1 - FWD_3M
    if last_safe < 252:
        print("Not enough history.")
        return
    rebalance_dates = [all_dates[i] for i in range(252, last_safe, REBALANCE_EVERY)]
    print(f"  {len(rebalance_dates)} rebalance dates: {rebalance_dates[0].date()} → {rebalance_dates[-1].date()}")

    sym_idx = {
        sym: {d: i for i, d in enumerate(close.index)} for sym, close in closes.items()
    }

    results_a: list[tuple[float, float, float, float, float, float]] = []
    results_b: list[tuple[float, float, float, float, float, float]] = []

    for rdate in rebalance_dates:
        feats: dict[str, dict[str, Optional[float]]] = {}
        fwd_1m: dict[str, float] = {}
        fwd_3m: dict[str, float] = {}
        for sym, close in closes.items():
            idx_map = sym_idx[sym]
            if rdate not in idx_map:
                continue
            i = idx_map[rdate]
            if i < 252 or i + FWD_3M >= len(close):
                continue
            feats[sym] = _features(close, i)
            fwd_1m[sym] = float(close.iloc[i + FWD_1M] / close.iloc[i] - 1.0)
            fwd_3m[sym] = float(close.iloc[i + FWD_3M] / close.iloc[i] - 1.0)

        if len(feats) < 12:
            continue

        for version, weights, invert_set, bucket in [
            ("A", VERSION_A_WEIGHTS, VERSION_A_INVERT, results_a),
            ("B", VERSION_B_WEIGHTS, VERSION_B_INVERT, results_b),
        ]:
            scores = composite(feats, weights, invert_set)
            ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
            n = len(ranked)
            q = max(1, n // 5)
            top = [s for s, _ in ranked[:q]]
            bot = [s for s, _ in ranked[-q:]]
            t1 = float(np.mean([fwd_1m[s] for s in top]))
            b1 = float(np.mean([fwd_1m[s] for s in bot]))
            t3 = float(np.mean([fwd_3m[s] for s in top]))
            b3 = float(np.mean([fwd_3m[s] for s in bot]))
            u1 = float(np.mean(list(fwd_1m.values())))
            u3 = float(np.mean(list(fwd_3m.values())))
            bucket.append((t1, b1, t3, b3, u1, u3))

    # ── Report
    def report(label: str, rows: list[tuple[float, float, float, float, float, float]]) -> None:
        if not rows:
            print(f"  {label}: no data")
            return
        t1 = np.array([r[0] for r in rows])
        b1 = np.array([r[1] for r in rows])
        t3 = np.array([r[2] for r in rows])
        b3 = np.array([r[3] for r in rows])
        u1 = np.array([r[4] for r in rows])
        u3 = np.array([r[5] for r in rows])
        sp1 = t1 - b1
        sp3 = t3 - b3
        ex1 = t1 - u1
        ex3 = t3 - u3
        ir1 = (sp1.mean() / sp1.std()) * np.sqrt(12) if sp1.std() > 0 else 0.0
        ir3 = (sp3.mean() / sp3.std()) * np.sqrt(4) if sp3.std() > 0 else 0.0
        hit1 = float(np.mean(sp1 > 0) * 100)
        hit3 = float(np.mean(sp3 > 0) * 100)
        print(f"\n  {label}")
        print(f"  Forward 1M: top={t1.mean()*100:>+6.2f}%  bot={b1.mean()*100:>+6.2f}%  spread={sp1.mean()*100:>+6.2f}%  excess={ex1.mean()*100:>+6.2f}%  IR={ir1:>6.2f}  hit={hit1:>5.1f}%")
        print(f"  Forward 3M: top={t3.mean()*100:>+6.2f}%  bot={b3.mean()*100:>+6.2f}%  spread={sp3.mean()*100:>+6.2f}%  excess={ex3.mean()*100:>+6.2f}%  IR={ir3:>6.2f}  hit={hit3:>5.1f}%")

    print(f"\n{'=' * 70}")
    print("UPSIDE POTENTIAL BACKTEST — Mid/Small Cap Universe")
    print(f"{'=' * 70}")
    report("Version A — Naive (penalize big rallies)", results_a)
    report("Version B — Research-informed (deceleration + age + near-high)", results_b)
    print(f"\nRebalances: {len(results_a)}, Universe: {len(closes)} symbols")
    print(f"Fwd 1M = {FWD_1M}d, Fwd 3M = {FWD_3M}d")


if __name__ == "__main__":
    main()
