#!/usr/bin/env python3
"""Backtest the growth-scenario model (bear/base/bull) against realized returns.

For each stock and each fiscal-year-end FY (with a prior year available):
  * origin date  = FY end + 75 days (results are public by then)
  * trailing profit/sales growth = YoY from annual statements at FY
  * PE at origin = (adj. close at origin * latest diluted shares) / net income FY
  * project price over horizon h = whole years from origin to the last price
  * compare with the REALIZED annualized price return over that same window

Two models are compared on identical observations:
  legacy  = original rule set (raw trailing growth, bull 1.5x, cap 50%, PE x1.1, no fade)
  current = production ``compute_scenarios`` (shrinkage + fade + PE reversion)

Reported per model: bear<=realized<=bull coverage, bull-overshoot rate,
median/mean error of the base case (annualized pts), and rank IC of base vs realized.

LIMITS (read before trusting): Yahoo exposes only ~4 annual statements, so the
horizon is 1-3y, not 5-10y; price-only returns (no dividends); EPS growth is
net-income growth (ignores dilution); origins overlap in time, so observations
are NOT independent; survivorship bias (current watchlist only).

Run:  cd backend && .venv/bin/python scripts/backtest_growth_scenarios.py
"""

from __future__ import annotations

import math
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.growth_scenarios import (  # noqa: E402
    PROFIT_GROWTH_CLAMP,
    SALES_GROWTH_CLAMP,
    compute_scenarios,
)

CACHE = Path("/tmp/gs_backtest_cache.pkl")
LAG_DAYS = 75


def _symbols() -> list[str]:
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import WatchlistItem

    with SessionLocal() as db:
        return sorted({s for s in db.scalars(select(WatchlistItem.symbol)).all() if s})


def _row(df: pd.DataFrame, names: tuple[str, ...]) -> pd.Series | None:
    for n in names:
        if n in df.index:
            return df.loc[n]
    return None


def _fetch(sym: str, cache: dict) -> dict | None:
    if cache.get(sym) and cache[sym].get("shares"):
        return cache[sym]
    import yfinance as yf

    out = None
    for attempt in range(3):
        try:
            t = yf.Ticker(f"{sym}.NS")
            inc = t.income_stmt
            px = t.history(period="max", auto_adjust=True)["Close"]
            if inc is None or inc.empty or px.empty:
                break
            px.index = px.index.tz_localize(None)
            sh = t.get_shares_full(start=(px.index[-1] - pd.Timedelta(days=20)).date())
            shares = float(sh.dropna().iloc[-1]) if sh is not None and len(sh.dropna()) else None
            out = {"inc": inc, "px": px, "shares": shares}
            break
        except Exception as exc:  # noqa: BLE001
            if "Rate" in type(exc).__name__ or "Too Many" in str(exc):
                time.sleep(15 * (attempt + 1))
            else:
                break
    if out is not None:  # never cache failures
        cache[sym] = out
    time.sleep(0.6)
    return out


def _legacy(inp: dict, years: int) -> dict[str, float] | None:
    """Original model: returns scenario -> projected price."""
    sg = inp.get("sales_growth")
    pg = inp.get("profit_growth")
    eps0, pe, price = inp["eps"], inp["pe"], inp["last_price"]
    if pg is None or eps0 is None or eps0 <= 0 or pe is None or pe <= 0:
        return None
    pg_c = max(PROFIT_GROWTH_CLAMP[0], min(PROFIT_GROWTH_CLAMP[1], pg)) / 100.0
    out = {}
    for scen, m, pf in (("bear", 0.5, 0.7), ("base", 1.0, 0.9), ("bull", 1.5, 1.1)):
        g = pg_c * m
        if scen == "bull":
            g = min(g, 0.50)
        out[scen] = eps0 * (1 + g) ** years * pe * pf
    return out


def _ann(p_end: float, p0: float, yrs: float) -> float:
    return ((p_end / p0) ** (1.0 / yrs) - 1.0) * 100.0


def build_observations(symbols: list[str]) -> pd.DataFrame:
    cache: dict = pickle.loads(CACHE.read_bytes()) if CACHE.exists() else {}
    rows = []
    for i, sym in enumerate(symbols, 1):
        d = _fetch(sym, cache)
        if i % 10 == 0:
            CACHE.write_bytes(pickle.dumps(cache))
            print(f"  fetched {i}/{len(symbols)}", file=sys.stderr)
        if not d:
            continue
        inc, px = d["inc"], d["px"]
        ni = _row(inc, ("Net Income", "Net Income Common Stockholders"))
        rev = _row(inc, ("Total Revenue", "Operating Revenue"))
        shares_now = d.get("shares")
        if ni is None or rev is None or not shares_now:
            continue
        cols = sorted(inc.columns)
        last_date, last_px = px.index[-1], float(px.iloc[-1])
        for prev, fy in zip(cols[:-1], cols[1:]):
            n0, n1 = ni.get(prev), ni.get(fy)
            r0, r1 = rev.get(prev), rev.get(fy)
            if any(pd.isna(x) for x in (n0, n1, r0, r1)) or n0 <= 0 or n1 <= 0 or r0 <= 0:
                continue
            origin = fy + pd.Timedelta(days=LAG_DAYS)
            yrs = (last_date - origin).days / 365.25
            if yrs < 1.0:
                continue
            idx = px.index.searchsorted(origin)
            if idx >= len(px):
                continue
            p0 = float(px.iloc[idx])
            mcap0 = p0 * shares_now
            pe0 = mcap0 / float(n1)
            eps0 = float(n1) / shares_now  # per-share at today's share count basis
            inp = {
                "sales_growth": (r1 / r0 - 1) * 100.0,
                "profit_growth": (n1 / n0 - 1) * 100.0,
                "eps": eps0,
                "pe": pe0,
                "roe": None,
                "last_price": p0,
                "growth_visibility": None,
            }
            h = max(1, round(yrs))
            _, scen, _, _ = compute_scenarios(dict(inp), [], (h,))
            cur = {s: scen[s][f"{h}y"]["price_implied"] for s in ("bear", "base", "bull")}
            leg = _legacy(inp, h)
            if leg is None or any(v is None for v in cur.values()):
                continue
            # compare at the horizon the model projected; realize over same h years
            end_idx = px.index.searchsorted(origin + pd.Timedelta(days=int(h * 365.25)))
            if end_idx >= len(px):
                end_idx = len(px) - 1
            p_end = float(px.iloc[end_idx])
            real_yrs = (px.index[end_idx] - px.index[idx]).days / 365.25
            if real_yrs < 0.75:
                continue
            row = {
                "sym": sym, "fy": fy.year, "h": h, "pe0": pe0,
                "profit_g": inp["profit_growth"],
                "realized": _ann(p_end, p0, real_yrs),
            }
            for tag, prices in (("cur", cur), ("leg", leg)):
                for s, v in prices.items():
                    row[f"{tag}_{s}"] = _ann(v, p0, h)
            rows.append(row)
    CACHE.write_bytes(pickle.dumps(cache))
    return pd.DataFrame(rows)


def report(df: pd.DataFrame, label: str) -> None:
    print(f"\n=== {label}  (n={len(df)}, stocks={df.sym.nunique()}) ===")
    print(f"realized ann. return: median {df.realized.median():.1f}%  mean {df.realized.mean():.1f}%")
    for tag, name in (("leg", "legacy "), ("cur", "current")):
        inside = ((df.realized >= df[f"{tag}_bear"]) & (df.realized <= df[f"{tag}_bull"])).mean()
        above = (df.realized > df[f"{tag}_bull"]).mean()
        below = (df.realized < df[f"{tag}_bear"]).mean()
        err = df[f"{tag}_base"] - df.realized
        ic = df[f"{tag}_base"].rank().corr(df.realized.rank())
        bull_over = (df[f"{tag}_bull"] - df.realized)
        print(
            f"{name}: in-range {inside:5.1%} | realized>bull {above:5.1%} | realized<bear {below:5.1%} "
            f"| base err median {err.median():6.1f} MAE {err.abs().mean():6.1f} "
            f"| rankIC {ic:5.2f} | bull-realized median {bull_over.median():6.1f}  "
            f"| bull ann. p90 {df[f'{tag}_bull'].quantile(.9):6.1f}%"
        )


def main() -> None:
    syms = _symbols()
    print(f"{len(syms)} watchlist symbols", file=sys.stderr)
    df = build_observations(syms)
    if df.empty:
        print("no observations (Yahoo rate-limited or no data) — re-run later; cache is kept")
        return
    df.to_csv("/tmp/gs_backtest_obs.csv", index=False)
    report(df, "ALL observations")
    hi = df[df.profit_g >= 30]
    if len(hi) >= 10:
        report(hi, "High trailing profit growth (>=30%) — the case that blew up")
    rich = df[df.pe0 >= 40]
    if len(rich) >= 10:
        report(rich, "Rich valuation (PE>=40)")


if __name__ == "__main__":
    main()
