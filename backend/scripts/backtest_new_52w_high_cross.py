"""Backtest: **strict new 52-week high** (Fortis-style) on daily closes.

Rule (matches shipped `prior_52w_high_completed` + `evaluateNew52WeekHighCross` intent):
  At bar index i, let prior_max = max(close[i-252 : i]) — max over the 252 completed
  sessions *before* i (not including close[i]).
  Signal fires when close[i] > prior_max (+ tiny float epsilon).

Forward return: (close[i+FWD] / close[i] - 1) * 100.

Universe / window: same defaults as `backtest_breakout_thesis.py` (yahoo OHLCV in DB).

Run from `backend/`:
  PYTHONPATH=. .venv/bin/python scripts/backtest_new_52w_high_cross.py
"""

from __future__ import annotations

import sys
from statistics import mean

import numpy as np
import pandas as pd
from sqlalchemy import func, select

sys.path.insert(0, ".")

from app.db import SessionLocal  # noqa: E402
from app.models import OhlcvDaily  # noqa: E402

FWD = 63
EPS = 1e-9
MIN_ROWS = 252 + FWD + 5


def _load_close_frame(db, symbol: str) -> pd.Series:
    q = (
        select(OhlcvDaily.trade_date, OhlcvDaily.close)
        .where(OhlcvDaily.symbol == symbol, OhlcvDaily.source == "yahoo")
        .order_by(OhlcvDaily.trade_date)
    )
    pairs = list(db.execute(q).all())
    if not pairs:
        return pd.Series(dtype=float)
    dates = [r[0] for r in pairs]
    vals = [float(r[1]) for r in pairs if r[1] is not None]
    if len(vals) != len(dates):
        return pd.Series(dtype=float)
    return pd.Series(vals, index=pd.to_datetime(dates)).dropna().sort_index()


def collect_for_symbol(close: pd.Series) -> tuple[list[float], list[float]]:
    """Returns (baseline_fwd_63d, signal_fwd_63d) for each valid bar i."""
    cv = close.astype(float).to_numpy()
    n = len(cv)
    baseline: list[float] = []
    signal: list[float] = []
    if n < MIN_ROWS:
        return baseline, signal
    for i in range(252, n - FWD):
        fwd = (float(cv[i + FWD]) / float(cv[i]) - 1.0) * 100.0
        baseline.append(fwd)
        prior_max = float(np.max(cv[i - 252 : i]))
        if prior_max <= 0:
            continue
        if float(cv[i]) > prior_max + EPS:
            signal.append(fwd)
    return baseline, signal


def _print_block(title: str, fwd: list[float]) -> None:
    if not fwd:
        print(f"\n{title}\n  n=0")
        return
    wins = sum(1 for x in fwd if x > 0)
    xs = sorted(fwd)
    med = xs[len(xs) // 2]
    print(f"\n{title}")
    print(f"  n               = {len(fwd)}")
    print(f"  mean_fwd_63d    = {mean(fwd):.2f}%")
    print(f"  median_fwd_63d  = {med:.2f}%")
    print(f"  win_rate (>0)   = {100.0 * wins / len(fwd):.1f}%")


def main() -> None:
    with SessionLocal() as db:
        stmt = (
            select(OhlcvDaily.symbol, func.count().label("n"))
            .where(OhlcvDaily.source == "yahoo")
            .group_by(OhlcvDaily.symbol)
            .having(func.count() > 450)
        )
        symbols = [r[0] for r in db.execute(stmt).all()]
    symbols = sorted(symbols)[:150]

    baseline: list[float] = []
    sig: list[float] = []
    for sym in symbols:
        with SessionLocal() as db:
            s = _load_close_frame(db, sym)
        b, g = collect_for_symbol(s)
        baseline.extend(b)
        sig.extend(g)

    print("=" * 72)
    print("BACKTEST: New 52-week high (strict cross above prior 252d max close)")
    print("=" * 72)
    print(
        f"\nUniverse: up to 150 symbols with >450 yahoo OHLCV rows; "
        f"bar i requires i>=252 and i+{FWD}<len."
    )
    print(
        "\nSignal: close[i] > max(close[i-252:i])  "
        "(first print strictly above the trailing completed-year ceiling)."
    )
    print(
        "\n⚠  Live UI also skips Bearish/Weak momentum — not available in this OHLCV run."
    )

    _print_block("BASELINE (all valid bars in window)", baseline)
    _print_block("NEW_52W_CROSS (strict above prior 252d max)", sig)

    if sig and baseline:
        bmean = mean(baseline)
        smean = mean(sig)
        print(
            f"\n--- vs baseline (different n: signal is a subset of bars) ---\n"
            f"  mean_fwd_spread (signal − baseline) = {smean - bmean:+.2f} pp\n"
            f"  signal bars / baseline bars         = {len(sig)} / {len(baseline)} "
            f"({100.0 * len(sig) / len(baseline):.2f}% of bar-days)"
        )


if __name__ == "__main__":
    main()
