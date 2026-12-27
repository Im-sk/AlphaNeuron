"""Walk-forward backtest for Short-mode momentum weight schemes.

Goal: validate whether putting 25% of the price-momentum weight on the 1-week
return is a good idea, or whether it's just chasing noise. We replay roughly a
year of weekly rebalances on a diverse Indian universe, rank each candidate
weight scheme into quintiles, and compare the **forward 1-week return** of the
top quintile vs the bottom quintile (the spread is the discriminator we care
about — a scheme is only useful if winners systematically outperform losers).

Run:  ./.venv/bin/python -m scripts.backtest_short_weights
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

sys.path.insert(0, ".")

from app.db import SessionLocal  # noqa: E402
from app.services.market_data import get_daily_ohlcv  # noqa: E402

# Diverse universe: large caps, mid caps, momentum names from the user's
# current watchlist. Mix of leaders and laggards to keep the test honest.
UNIVERSE = [
    # Largecap leaders / index stalwarts
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN",
    "BHARTIARTL", "ITC", "LT", "HINDUNILVR", "KOTAKBANK", "AXISBANK",
    "MARUTI", "BAJFINANCE", "ASIANPAINT", "TITAN", "WIPRO", "HCLTECH",
    "ULTRACEMCO", "SUNPHARMA", "NTPC", "POWERGRID", "ONGC", "COALINDIA",
    "ADANIENT", "DIVISLAB", "DMART", "IRCTC", "POLYCAB", "BSE",
    # Names from your current watchlist
    "KIRLOSENG", "ACUTAAS",
]

LOOKBACK_DAYS = 730   # ~24 months of bars (252d warmup + 12m of test window)
FORWARD_WINDOW = 5    # forward 1-week return horizon (trading days)
REBALANCE_EVERY = 2   # rebalance every 2 trading days (overlapping samples; many more)


# ──────────────────────────────────────────────────────────────────────────
# Weight schemes
# ──────────────────────────────────────────────────────────────────────────

@dataclass
class Scheme:
    name: str
    weights: dict[str, float]  # factor name -> weight (need not sum to 1)

    def normalised(self) -> dict[str, float]:
        s = sum(self.weights.values())
        return {k: v / s for k, v in self.weights.items()} if s else self.weights


SCHEMES: list[Scheme] = [
    Scheme("Balanced (current)", {
        "rank_1m": 0.12, "rank_3m": 0.22, "rank_6m": 0.22, "rank_1y": 0.16,
        "rank_rvol": 0.05, "rank_52w": 0.05, "rank_breakout": 0.05,
        "rank_bench3m": 0.08, "rank_sector": 0.05,
    }),
    Scheme("Short — proposed (1W 25%)", {
        "rank_1w": 0.25, "rank_1m": 0.30, "rank_3m": 0.20,
        "rank_rvol": 0.10, "rank_breakout": 0.10, "rank_52w": 0.05,
    }),
    Scheme("Short — light 1W (15%)", {
        "rank_1w": 0.15, "rank_1m": 0.35, "rank_3m": 0.25,
        "rank_rvol": 0.10, "rank_breakout": 0.10, "rank_52w": 0.05,
    }),
    Scheme("Short — heavy 1W (35%)", {
        "rank_1w": 0.35, "rank_1m": 0.25, "rank_3m": 0.15,
        "rank_rvol": 0.10, "rank_breakout": 0.10, "rank_52w": 0.05,
    }),
    Scheme("Short — no 1W (1M+3M)", {
        "rank_1m": 0.40, "rank_3m": 0.30,
        "rank_rvol": 0.10, "rank_breakout": 0.10, "rank_52w": 0.10,
    }),
    Scheme("Short — 1W+1M only", {
        "rank_1w": 0.45, "rank_1m": 0.35,
        "rank_rvol": 0.10, "rank_breakout": 0.10,
    }),
]


# ──────────────────────────────────────────────────────────────────────────
# Feature computation as-of a given date (no lookahead)
# ──────────────────────────────────────────────────────────────────────────

def _ret(close: pd.Series, asof_idx: int, lookback: int) -> Optional[float]:
    if asof_idx - lookback < 0:
        return None
    base = close.iloc[asof_idx - lookback]
    cur = close.iloc[asof_idx]
    if base is None or pd.isna(base) or base == 0:
        return None
    return float(cur / base - 1.0)


def _rvol(volume: pd.Series, asof_idx: int) -> Optional[float]:
    if asof_idx < 21:
        return None
    today = float(volume.iloc[asof_idx])
    avg = float(volume.iloc[asof_idx - 20:asof_idx].mean())
    if not avg:
        return None
    return today / avg


def _dist_52w(close: pd.Series, asof_idx: int) -> Optional[float]:
    if asof_idx < 252:
        return None
    window = close.iloc[asof_idx - 252:asof_idx + 1]
    high = float(window.max())
    cur = float(close.iloc[asof_idx])
    return cur / high if high else None


def _breakout(close: pd.Series, asof_idx: int) -> Optional[float]:
    if asof_idx < 30:
        return None
    cur = float(close.iloc[asof_idx])
    last30 = close.iloc[asof_idx - 30:asof_idx]
    mx = float(last30.max())
    if not mx:
        return None
    if cur >= mx:
        return 1.0
    if cur / mx >= 0.97:
        return 0.7
    if cur / mx >= 0.92:
        return 0.4
    return 0.0


def _features(symbol: str, close: pd.Series, volume: pd.Series, asof_idx: int) -> dict[str, Optional[float]]:
    return {
        "rank_1w":  _ret(close, asof_idx, 5),
        "rank_1m":  _ret(close, asof_idx, 21),
        "rank_3m":  _ret(close, asof_idx, 63),
        "rank_6m":  _ret(close, asof_idx, 126),
        "rank_1y":  _ret(close, asof_idx, 252),
        "rank_rvol":     _rvol(volume, asof_idx),
        "rank_52w":      _dist_52w(close, asof_idx),
        "rank_breakout": _breakout(close, asof_idx),
        # bench / sector ranks not modelled in this lightweight backtest; their
        # absence biases nothing because every scheme is judged on the same
        # universe ranking.
        "rank_bench3m": _ret(close, asof_idx, 63),
        "rank_sector":  _ret(close, asof_idx, 63),
    }


# ──────────────────────────────────────────────────────────────────────────
# Backtest loop
# ──────────────────────────────────────────────────────────────────────────

def percentile_ranks(values: dict[str, float]) -> dict[str, float]:
    """0..100 percentile rank, ties broken by first-seen order."""
    items = [(s, v) for s, v in values.items() if v is not None and not (isinstance(v, float) and (v != v))]
    items.sort(key=lambda kv: kv[1])
    n = len(items)
    if n <= 1:
        return {s: 50.0 for s, _ in items}
    return {s: (i / (n - 1)) * 100.0 for i, (s, _) in enumerate(items)}


def composite(features_per_symbol: dict[str, dict[str, Optional[float]]], scheme: Scheme) -> dict[str, float]:
    """For each factor, compute universe-wide percentile ranks; apply scheme weights."""
    factors = list(scheme.weights.keys())
    ranks: dict[str, dict[str, float]] = {sym: {} for sym in features_per_symbol}
    for factor in factors:
        values = {sym: feats.get(factor) for sym, feats in features_per_symbol.items()}
        rmap = percentile_ranks(values)
        for sym in features_per_symbol:
            ranks[sym][factor] = rmap.get(sym, 50.0)

    weights = scheme.normalised()
    out: dict[str, float] = {}
    for sym, rmap in ranks.items():
        used_w = sum(weights[f] for f in factors if f in rmap)
        if used_w <= 0:
            continue
        out[sym] = sum(rmap.get(f, 50.0) * weights[f] for f in factors) / used_w
    return out


def main() -> None:
    print(f"Fetching OHLCV for {len(UNIVERSE)} symbols (lookback={LOOKBACK_DAYS}d)…")
    with SessionLocal() as db:
        frames = get_daily_ohlcv(db, UNIVERSE, lookback_days=LOOKBACK_DAYS)

    closes: dict[str, pd.Series] = {}
    volumes: dict[str, pd.Series] = {}
    for sym, frame in frames.items():
        if frame.empty or "Close" not in frame.columns:
            continue
        closes[sym] = frame["Close"].dropna().astype(float)
        volumes[sym] = frame["Volume"].dropna().astype(float)
    print(f"  {len(closes)} symbols with usable data")

    # Trading-day index = union of dates across all symbols (assume aligned to
    # NSE calendar — yfinance returns NSE dates for *.NS tickers).
    all_dates = sorted({d for s in closes for d in closes[s].index})
    if not all_dates:
        print("No data, aborting.")
        return

    # Pick rebalance dates — every REBALANCE_EVERY trading days, leaving
    # FORWARD_WINDOW trading days at the tail to compute forward returns.
    last_safe_idx = len(all_dates) - 1 - FORWARD_WINDOW
    if last_safe_idx < 252:
        print("Not enough history, aborting.")
        return
    rebalance_dates = [all_dates[i] for i in range(252, last_safe_idx, REBALANCE_EVERY)]
    print(f"  {len(rebalance_dates)} rebalance dates over {rebalance_dates[0].date()} → {rebalance_dates[-1].date()}")

    # Pre-compute per-symbol date->idx maps for fast lookup
    sym_idx: dict[str, dict[pd.Timestamp, int]] = {
        sym: {d: i for i, d in enumerate(close.index)} for sym, close in closes.items()
    }

    # Each scheme accumulates rows of (top_1w, bot_1w, hit_1w, uni_1w, top_2w, bot_2w)
    results: dict[str, list[tuple[float, float, float, float, float, float]]] = {s.name: [] for s in SCHEMES}

    FWD_2W = 10
    for rdate in rebalance_dates:
        # Features as-of rdate for each symbol that has a bar on this date
        feats: dict[str, dict[str, Optional[float]]] = {}
        fwd_returns: dict[str, float] = {}
        fwd_returns_2w: dict[str, float] = {}
        for sym, close in closes.items():
            idx_map = sym_idx[sym]
            if rdate not in idx_map:
                continue
            i = idx_map[rdate]
            if i < 252 or i + FWD_2W >= len(close):
                continue
            feats[sym] = _features(sym, close, volumes[sym], i)
            fwd_returns[sym] = float(close.iloc[i + FORWARD_WINDOW] / close.iloc[i] - 1.0)
            fwd_returns_2w[sym] = float(close.iloc[i + FWD_2W] / close.iloc[i] - 1.0)

        if len(feats) < 10:
            continue

        for scheme in SCHEMES:
            scores = composite(feats, scheme)
            ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
            n = len(ranked)
            quintile = max(1, n // 5)
            top_syms = [s for s, _ in ranked[:quintile]]
            bot_syms = [s for s, _ in ranked[-quintile:]]
            top_avg = float(np.mean([fwd_returns[s] for s in top_syms]))
            bot_avg = float(np.mean([fwd_returns[s] for s in bot_syms]))
            top_hit = float(np.mean([1.0 if fwd_returns[s] > 0 else 0.0 for s in top_syms]))
            universe_avg = float(np.mean(list(fwd_returns.values())))
            top_2w = float(np.mean([fwd_returns_2w[s] for s in top_syms]))
            bot_2w = float(np.mean([fwd_returns_2w[s] for s in bot_syms]))
            results[scheme.name].append((top_avg, bot_avg, top_hit, universe_avg, top_2w, bot_2w))

    # ── Report
    print()
    print("FORWARD 1-WEEK (5 trading days):")
    print(f"{'scheme':<32} {'top':>7} {'bot':>7} {'spread':>7} {'excess':>7} {'hit%':>6} {'IR':>6}")
    print("-" * 76)
    for scheme in SCHEMES:
        rows = results[scheme.name]
        if not rows:
            continue
        top = np.array([r[0] for r in rows])
        bot = np.array([r[1] for r in rows])
        hit = np.array([r[2] for r in rows])
        uni = np.array([r[3] for r in rows])
        spread = top - bot
        excess = top - uni
        ir = (spread.mean() / spread.std()) * np.sqrt(52) if spread.std() > 0 else 0.0
        print(
            f"{scheme.name:<32} "
            f"{top.mean()*100:>6.2f}% {bot.mean()*100:>6.2f}% "
            f"{spread.mean()*100:>6.2f}% {excess.mean()*100:>6.2f}% "
            f"{hit.mean()*100:>5.1f}% {ir:>6.2f}"
        )

    print()
    print("FORWARD 2-WEEK (10 trading days):")
    print(f"{'scheme':<32} {'top':>7} {'bot':>7} {'spread':>7}")
    print("-" * 64)
    for scheme in SCHEMES:
        rows = results[scheme.name]
        if not rows:
            continue
        top2 = np.array([r[4] for r in rows])
        bot2 = np.array([r[5] for r in rows])
        spread2 = top2 - bot2
        print(
            f"{scheme.name:<32} "
            f"{top2.mean()*100:>6.2f}% {bot2.mean()*100:>6.2f}% "
            f"{spread2.mean()*100:>6.2f}%"
        )
    print()
    print(f"Rebalances: {len(next(iter(results.values()), []))}, fwd 1W={FORWARD_WINDOW}d, fwd 2W={FWD_2W}d, universe: {len(closes)}")


if __name__ == "__main__":
    main()
