"""Backtest the delivery labels (ai_delivery_signal) — do they predict forward returns?

Question: momentum._delivery_score adds a bump per label (Accumulation +10, Distribution -10).
"Strong Breakout" and "Weak Rally" get none. Would +X / -X for those two help?

Method (read-only; never writes to the DB):
  * For every symbol and date t, rebuild the label from data available AT t, using the production
    functions in app.services.delivery (_trend, _ai_delivery_signal, _delivery_divergence).
    price_1m = close_t / close_(t-21 bars) - 1; avg_1m = mean of the last 21 delivery %.
  * Forward return h bars ahead (close_t -> close_t+h), minus the average forward return of ALL symbols on the
    same date (market-neutral "excess" return).
  * Report per label: n, independent dates, mean / median excess, hit rate, t-stat computed on per-date means,
    and a within-date label-shuffle permutation p-value. Overlap is removed by sampling every h-th date.

Run from backend/:
  PYTHONPATH=. .venv/bin/python scripts/backtest_delivery_labels.py
"""

from __future__ import annotations

import sqlite3
import statistics
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
import random

import pandas as pd

from app.services.delivery import _ai_delivery_signal, _delivery_divergence

DB = Path(__file__).resolve().parent.parent / "data" / "portfolio.db"
HORIZONS = (5, 10, 21)
LABELS = ["Strong Breakout", "Accumulation", "Base Formation", "Neutral", "Distribution", "Weak Rally"]
MIN_DELIVERY_OBS = 21
SEED = 7


def _trend_from(vals: list[float]) -> str:
    # identical to delivery._trend, which takes row objects
    if len(vals) < 6:
        return "stable"
    recent = sum(vals[-5:]) / 5
    prior = sum(vals[-10:-5]) / 5 if len(vals) >= 10 else sum(vals[:-5]) / len(vals[:-5])
    if recent > prior + 3:
        return "increasing"
    if recent < prior - 3:
        return "decreasing"
    return "stable"


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    d = pd.read_sql_query(
        "select symbol, trade_date, delivery_pct from delivery_daily_metrics where delivery_pct is not null", con)
    syms = tuple(d["symbol"].unique())
    q = ",".join("?" * len(syms))
    p = pd.read_sql_query(
        f"select symbol, trade_date, close from ohlcv_daily where source='yahoo' and close is not null and symbol in ({q})",
        con, params=syms)
    con.close()
    d["trade_date"] = pd.to_datetime(d["trade_date"]).dt.date
    p["trade_date"] = pd.to_datetime(p["trade_date"]).dt.date
    return d, p


def build_observations(d: pd.DataFrame, p: pd.DataFrame) -> pd.DataFrame:
    rows = []
    closes = {s: g.sort_values("trade_date").drop_duplicates("trade_date").reset_index(drop=True) for s, g in p.groupby("symbol")}
    for sym, g in d.groupby("symbol"):
        if sym not in closes:
            continue
        g = g.sort_values("trade_date").drop_duplicates("trade_date").reset_index(drop=True)
        c = closes[sym]
        cdates = list(c["trade_date"])
        cvals = list(c["close"])
        idx = {dt: i for i, dt in enumerate(cdates)}
        ddates, dvals = list(g["trade_date"]), list(g["delivery_pct"])
        for j, t in enumerate(ddates):
            i = idx.get(t)
            if i is None or i < 21:
                continue
            lo = t - timedelta(days=60)  # production keeps a 60-calendar-day window
            win = [v for dt, v in zip(ddates[: j + 1], dvals[: j + 1]) if dt >= lo]
            if len(win) < MIN_DELIVERY_OBS:
                continue
            avg_1m = sum(win[-21:]) / len(win[-21:])
            trend = _trend_from(win)
            price_1m = (cvals[i] / cvals[i - 21] - 1.0) * 100.0
            label = _ai_delivery_signal(price_1m_pct=price_1m, avg_1m=avg_1m, trend=trend)
            if _delivery_divergence(price_1m, trend) == "base_formation":
                label = "Base Formation"
            rec = {"symbol": sym, "date": t, "label": label}
            for h in HORIZONS:
                rec[f"f{h}"] = (cvals[i + h] / cvals[i] - 1.0) * 100.0 if i + h < len(cvals) else None
            rows.append(rec)
    return pd.DataFrame(rows)


def add_excess(obs: pd.DataFrame) -> pd.DataFrame:
    for h in HORIZONS:
        col = f"f{h}"
        obs[f"x{h}"] = obs[col] - obs.groupby("date")[col].transform("mean")
    return obs


def tstat(vals: list[float]) -> float | None:
    if len(vals) < 3:
        return None
    sd = statistics.stdev(vals)
    return None if sd == 0 else statistics.fmean(vals) / (sd / len(vals) ** 0.5)


def perm_p(sub: pd.DataFrame, label: str, col: str, n: int = 2000) -> float | None:
    """Two-sided p: shuffle labels across symbols WITHIN each date, compare mean excess of `label`."""
    sub = sub.dropna(subset=[col])
    if (sub["label"] == label).sum() < 5:
        return None
    rnd = random.Random(SEED)
    groups = [(g["label"].tolist(), g[col].tolist()) for _, g in sub.groupby("date")]
    def stat(shuffle: bool) -> float:
        tot, k = 0.0, 0
        for labs, xs in groups:
            ls = labs[:]
            if shuffle:
                rnd.shuffle(ls)
            for l, x in zip(ls, xs):
                if l == label:
                    tot += x; k += 1
        return tot / k if k else 0.0
    real = stat(False)
    ge = sum(abs(stat(True)) >= abs(real) for _ in range(n))
    return (ge + 1) / (n + 1)


def main() -> int:
    d, p = load()
    obs = add_excess(build_observations(d, p))
    dates = sorted(obs["date"].unique())
    print(f"Observations: {len(obs):,} | symbols: {obs['symbol'].nunique()} | dates: {len(dates)} ({dates[0]} → {dates[-1]})")
    print("Label frequency (all days):", obs["label"].value_counts().to_dict())
    for h in HORIZONS:
        col = f"x{h}"
        # non-overlapping sampling: every h-th date
        pick = set(dates[::h])
        s = obs[obs["date"].isin(pick)].dropna(subset=[col])
        print(f"\n=== Forward {h} bars, excess vs same-day universe (dates sampled every {h}: {len(pick)}) ===")
        print(f"{'label':16} {'n':>6} {'dates':>6} {'mean%':>8} {'median%':>8} {'hit%':>6} {'t(date)':>8} {'perm p':>7}  | all-days mean% (n)")
        for lab in LABELS:
            g = s[s["label"] == lab]
            allg = obs[(obs["label"] == lab)].dropna(subset=[col])
            if g.empty:
                print(f"{lab:16} {'0':>6}")
                continue
            per_date = g.groupby("date")[col].mean().tolist()
            t = tstat(per_date)
            pp = perm_p(s, lab, col) if lab in ("Strong Breakout", "Weak Rally", "Accumulation", "Distribution") else None
            print(f"{lab:16} {len(g):6d} {g['date'].nunique():6d} {g[col].mean():8.2f} {g[col].median():8.2f} "
                  f"{(g[col] > 0).mean() * 100:6.1f} {('%.2f' % t) if t is not None else '  n/a':>8} "
                  f"{('%.3f' % pp) if pp is not None else '  n/a':>7}  | {allg[col].mean():6.2f} ({len(allg)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
