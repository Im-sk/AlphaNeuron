"""Compare KPI-style basket rebalance cadences (research / offline).

Uses trailing ~3M return as a simple momentum proxy at each rebalance date,
equal-weight top-N among symbols with sufficient OHLCV in SQLite.

Run from backend directory:
  PYTHONPATH=. ./.venv/bin/python scripts/backtest_basket_cadence.py

No API server required.
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

sys.path.insert(0, ".")

from app.db import SessionLocal  # noqa: E402
from app.services.market_data import get_daily_ohlcv  # noqa: E402

UNIVERSE = [
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN",
    "BHARTIARTL", "ITC", "LT", "HINDUNILVR", "KOTAKBANK", "AXISBANK",
    "MARUTI", "BAJFINANCE", "ASIANPAINT", "TITAN", "WIPRO", "HCLTECH",
    "ULTRACEMCO", "SUNPHARMA", "NTPC", "POWERGRID", "ONGC", "COALINDIA",
    "ADANIENT", "DIVISLAB", "DMART", "IRCTC", "POLYCAB",
]

LOOKBACK_DAYS = 550
TOP_N = 7
LOOKBACK_RET = 63  # trading days for cross-sectional momentum score


def _close_matrix(ohlcv: dict[str, pd.DataFrame]) -> pd.DataFrame:
    cols = {}
    for sym, df in ohlcv.items():
        if df is None or df.empty or "Close" not in df.columns:
            continue
        s = df["Close"].dropna()
        if len(s) < LOOKBACK_RET + 5:
            continue
        cols[sym] = s
    if not cols:
        return pd.DataFrame()
    return pd.DataFrame(cols).sort_index().ffill()


def _momentum_score_at(closes: pd.DataFrame, i: int) -> pd.Series:
    if i < LOOKBACK_RET:
        return pd.Series(dtype=float)
    base = closes.iloc[i - LOOKBACK_RET]
    cur = closes.iloc[i]
    with np.errstate(divide="ignore", invalid="ignore"):
        r = (cur / base) - 1.0
    return r


def simulate_equal_weight(
    closes: pd.DataFrame,
    *,
    rebalance_every: int,
    top_n: int,
) -> tuple[float, float] | None:
    """Return (strategy_total_return, equal_weight_all_universe_total_return)."""
    n = len(closes)
    if n < LOOKBACK_RET + rebalance_every + 5:
        return None

    reb_indices = [i for i in range(LOOKBACK_RET, n) if (i - LOOKBACK_RET) % rebalance_every == 0]
    if len(reb_indices) < 2:
        return None

    wealth = 1.0
    for j in range(len(reb_indices) - 1):
        i0, i1 = reb_indices[j], reb_indices[j + 1]
        scores = _momentum_score_at(closes, i0)
        basket = list(scores.dropna().sort_values(ascending=False).head(top_n).index)
        if len(basket) < 2:
            continue
        p0 = closes.iloc[i0][basket].astype(float)
        p1 = closes.iloc[i1][basket].astype(float)
        if p0.isna().any() or p1.isna().any():
            continue
        seg = float((p1 / p0).mean())
        if seg > 0 and np.isfinite(seg):
            wealth *= seg

    syms = list(closes.columns)
    i_start, i_end = LOOKBACK_RET, n - 1
    p0a = closes.iloc[i_start][syms].astype(float)
    p1a = closes.iloc[i_end][syms].astype(float)
    mask = p0a.notna() & p1a.notna() & (p0a > 0)
    ew_bh = float((p1a[mask] / p0a[mask]).mean()) if mask.any() else 1.0

    return wealth - 1.0, ew_bh - 1.0


def main() -> None:
    with SessionLocal() as db:
        ohlcv = get_daily_ohlcv(db, UNIVERSE, lookback_days=LOOKBACK_DAYS, serve_stale=True)
    closes = _close_matrix(ohlcv)
    if closes.empty:
        print("No OHLCV — run the app once to populate ohlcv_daily.")
        return

    print(f"Symbols with data: {len(closes.columns)} / {len(UNIVERSE)}")
    print(f"Trading days: {len(closes)}  top_n={TOP_N}  momentum_lookback={LOOKBACK_RET}d\n")

    for label, every in [("Weekly (~5d)", 5), ("Bi-weekly (~10d)", 10), ("Monthly (~21d)", 21)]:
        out = simulate_equal_weight(closes, rebalance_every=every, top_n=TOP_N)
        if out is None:
            print(f"{label}: insufficient data")
            continue
        strat_ret, bh_ret = out
        print(
            f"{label:22}  strategy_total_return={strat_ret * 100:+.2f}%  "
            f"equal_weight_universe={bh_ret * 100:+.2f}%"
        )


if __name__ == "__main__":
    main()
