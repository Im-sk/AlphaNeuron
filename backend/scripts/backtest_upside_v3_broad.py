"""Broad-universe backtest: Upside Potential Version C tuning.

Universe: ~250 stocks spanning NIFTY 50 + NIFTY Next 50 + NIFTY Midcap 100
+ selected small-caps. This gives us the full large/mid/small spectrum the
user asked for.

We test Version C (current deployed) and 4 weight variations to see if we
can improve the 70.3% hit rate / 1.08 IR.

Run:  ./.venv/bin/python -m scripts.backtest_upside_v3_broad
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

sys.path.insert(0, ".")

from app.db import SessionLocal
from app.services.market_data import get_daily_ohlcv

# ── Universe: ~250 stocks across large / mid / small ────────────────

NIFTY_50 = [
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN",
    "BHARTIARTL", "ITC", "LT", "HINDUNILVR", "KOTAKBANK", "AXISBANK",
    "MARUTI", "BAJFINANCE", "ASIANPAINT", "TITAN", "WIPRO", "HCLTECH",
    "ULTRACEMCO", "SUNPHARMA", "NTPC", "POWERGRID", "ONGC", "COALINDIA",
    "ADANIENT", "DIVISLAB", "NESTLEIND", "TECHM", "TATASTEEL", "JSWSTEEL",
    "HEROMOTOCO", "BAJAJFINSV", "EICHERMOT", "GRASIM", "CIPLA",
    "INDUSINDBK", "BPCL", "TRENT", "APOLLOHOSP", "DRREDDY",
    "SBILIFE", "HDFCLIFE", "BAJAJ-AUTO", "BRITANNIA", "SHRIRAMFIN",
]

NIFTY_NEXT_50 = [
    "ADANIPORTS", "ADANIGREEN", "AMBUJACEM", "BANDHANBNK", "BANKBARODA",
    "BEL", "BERGEPAINT", "BOSCHLTD", "CANBK", "CHOLAFIN",
    "COLPAL", "CONCOR", "DABUR", "DLF", "GAIL",
    "GODREJCP", "HAVELLS", "HINDZINC", "ICICIPRULI", "ICICIGI",
    "IGL", "INDIGO", "IOC", "IRFC", "JINDALSTEL",
    "LUPIN", "MARICO", "MUTHOOTFIN", "NAUKRI", "NHPC",
    "OBEROIRLTY", "OFSS", "PAGEIND", "PFC", "PIDILITIND",
    "PNB", "POLYCAB", "RECLTD", "SAIL", "SBICARD",
    "SIEMENS", "SRF", "TORNTPHARM", "TVSMOTOR", "VEDL",
    "ZOMATO", "ZYDUSLIFE",
]

MIDCAP = [
    "AFFLE", "APLAPOLLO", "ASTRAL", "ATUL", "BSE",
    "BLUESTARCO", "CAMS", "CGPOWER", "CLEAN", "COFORGE",
    "CROMPTON", "DMART", "DATAPATTNS", "DEEPAKFERT", "ELGIEQUIP",
    "FINEORG", "GRANULES", "GRINDWELL", "HAPPSTMNDS", "IIFL",
    "IPCALAB", "IRCTC", "KALYANKJIL", "KAYNES", "KPITTECH",
    "LALPATHLAB", "LTTS", "MANAPPURAM", "MAPMYINDIA", "MASTEK",
    "METROPOLIS", "MPHASIS", "PERSISTENT", "POLYMED", "RAJESHEXPO",
    "RATNAMANI", "ROUTE", "SCHAEFFLER", "SOLARINDS", "TANLA",
    "TATAELXSI", "TIMKEN", "VOLTAS",
    "ABCAPITAL", "ABB", "ACC", "ALKEM", "ASHOKLEY",
    "AUROPHARMA", "BALKRISIND", "BATAINDIA", "BHARATFORG", "BIOCON",
    "CANFINHOME", "COROMANDEL", "CUMMINSIND", "DIXON", "ESCORTS",
    "EXIDEIND", "FEDERALBNK", "FORTIS", "GLAXO", "GMRAIRPORT",
    "GODREJPROP", "GUJGASLTD", "HAL", "HONAUT", "IDFCFIRSTB",
    "INDIANB", "INDUSTOWER", "JKCEMENT", "JUBLFOOD", "LICHSGFIN",
    "LTIM", "MAXHEALTH", "MCX", "MOTHERSON", "MRF",
    "NAM-INDIA", "NMDC", "PATANJALI", "PETRONET", "PIIND",
    "PRESTIGE", "PVRINOX", "RAMCOCEM", "SONACOMS", "STARHEALTH",
    "SUNTV", "SUPREMEIND", "SYNGENE", "TATACHEM", "TATACOMM",
    "TATAPOWER", "TORNTPOWER", "TRENT", "UBL", "UNIONBANK",
    "VOLTAS", "WHIRLPOOL", "ZEEL",
]

SMALLCAP = [
    "KIRLOSENG", "ACUTAAS", "AZAD", "AAVAS",
    "AIAENG", "ALOKINDS", "AMBER", "ANANTRAJ", "APLLTD",
    "BALAMINES", "BIKAJI", "BLS", "CAMPUS", "CENTURYTEX",
    "CERA", "CHAMBLFERT", "CHEMPLASTS", "CRAFTSMAN", "CYIENT",
    "DCMSHRIRAM", "ECLERX", "EMAMILTD", "EQUITASBNK", "GATEWAY",
    "GPPL", "HEG", "HFCL", "HUDCO", "IIFLWAM",
    "INTELLECT", "JBCHEPHARM", "JYOTHYLAB", "LATENTVIEW", "LXCHEM",
    "MAHLIFE", "MAZDOCK", "MOTILALOFS", "NEWGEN", "NIACL",
    "ORIENTELEC", "PNBHOUSING", "RADICO", "RITES", "SANOFI",
    "SOBHA", "SPARC", "TDPOWERSYS", "TEAMLEASE", "TRIDENT",
    "UTIAMC", "VAIBHAVGBL", "VGUARD", "WOCKPHARMA", "ZENSARTECH",
]

UNIVERSE = sorted(set(NIFTY_50 + NIFTY_NEXT_50 + MIDCAP + SMALLCAP))

LOOKBACK_DAYS = 730
REBALANCE_EVERY = 5
FWD_1M = 21
FWD_3M = 63


# ── Features ────────────────────────────────────────────────────────

def _ret(c, i, lb):
    if i - lb < 0: return None
    b = c.iloc[i - lb]
    return float(c.iloc[i] / b - 1.0) if b and not pd.isna(b) else None

def _rsi(c, i, p=14):
    if i < p + 1: return None
    d = c.iloc[i-p:i+1].diff().dropna()
    if len(d) < p: return None
    g = d.clip(lower=0).mean(); l = (-d.clip(upper=0)).mean()
    return float(100 - 100 / (1 + g / l)) if l else 100.0

def _dist52w(c, i):
    if i < 252: return None
    return float(c.iloc[i] / c.iloc[i-252:i+1].max())

def _decel(c, i):
    r1 = _ret(c, i, 21); r3 = _ret(c, i, 63)
    if r1 is None or r3 is None: return None
    return r1 - r3 / 3.0

def _age(c, i):
    s = 0
    for m in range(12):
        start = i - 21*(m+1); end = i - 21*m
        if start < 0: break
        if c.iloc[end] > c.iloc[start]: s += 1
        else: break
    return float(s)

def _features(c, i):
    return {
        "deceleration": _decel(c, i),
        "momentum_age": _age(c, i),
        "dist_52w": _dist52w(c, i),
        "rsi": _rsi(c, i),
        "ret_1y": _ret(c, i, 252),
        "ret_3m": _ret(c, i, 63),
        "ret_1m": _ret(c, i, 21),
        "ret_6m": _ret(c, i, 126),
    }


# ── Ranking + composite ────────────────────────────────────────────

def pct_rank(values):
    items = sorted(((s,v) for s,v in values.items() if v is not None and not np.isnan(v)), key=lambda kv: kv[1])
    n = len(items)
    if n <= 1: return {s: 50.0 for s, _ in items}
    return {s: (idx/(n-1))*100.0 for idx, (s, _) in enumerate(items)}


@dataclass
class Scheme:
    name: str
    weights: dict[str, float]
    invert: set[str]
    accel_dampened: set[str]
    accel_bonus: float = 0.0


SCHEMES = [
    # Current deployed (Version C)
    Scheme("C-deployed", 
           {"deceleration": 0.30, "momentum_age": 0.15, "dist_52w": 0.15, "rsi": 0.10, "ret_1y": 0.10, "ret_3m": 0.15},
           {"deceleration", "momentum_age", "rsi", "ret_1y", "ret_3m"},
           {"ret_1y", "ret_3m", "momentum_age"}, 0.05),
    # V1: Heavier on deceleration (35%), lighter age
    Scheme("V1-heavy-decel",
           {"deceleration": 0.35, "momentum_age": 0.10, "dist_52w": 0.15, "rsi": 0.10, "ret_1y": 0.10, "ret_3m": 0.15},
           {"deceleration", "momentum_age", "rsi", "ret_1y", "ret_3m"},
           {"ret_1y", "ret_3m", "momentum_age"}, 0.05),
    # V2: Add 6M return as extra stretch measure
    Scheme("V2-add-ret6m",
           {"deceleration": 0.25, "momentum_age": 0.12, "dist_52w": 0.15, "rsi": 0.08, "ret_1y": 0.08, "ret_3m": 0.12, "ret_6m": 0.10, "ret_1m": 0.05},
           {"deceleration", "momentum_age", "rsi", "ret_1y", "ret_3m", "ret_6m"},
           {"ret_1y", "ret_3m", "ret_6m", "momentum_age"}, 0.05),
    # V3: Stronger accel interaction (0.33 instead of 0.5 damping) + bigger bonus
    Scheme("V3-stronger-accel",
           {"deceleration": 0.30, "momentum_age": 0.15, "dist_52w": 0.15, "rsi": 0.10, "ret_1y": 0.10, "ret_3m": 0.15},
           {"deceleration", "momentum_age", "rsi", "ret_1y", "ret_3m"},
           {"ret_1y", "ret_3m", "momentum_age"}, 0.08),
    # V4: Drop RSI entirely (weakest evidence), redistribute to decel
    Scheme("V4-no-rsi",
           {"deceleration": 0.35, "momentum_age": 0.15, "dist_52w": 0.15, "ret_1y": 0.10, "ret_3m": 0.20},
           {"deceleration", "momentum_age", "ret_1y", "ret_3m"},
           {"ret_1y", "ret_3m", "momentum_age"}, 0.05),
    # V5: Equal weight everything except accel
    Scheme("V5-equal-weight",
           {"deceleration": 0.20, "momentum_age": 0.15, "dist_52w": 0.15, "rsi": 0.10, "ret_1y": 0.15, "ret_3m": 0.15, "ret_1m": 0.10},
           {"deceleration", "momentum_age", "rsi", "ret_1y", "ret_3m"},
           {"ret_1y", "ret_3m", "momentum_age"}, 0.05),
]


def run_composite(feats, scheme: Scheme):
    factors = list(scheme.weights.keys())
    ranks = {}
    for f in factors:
        raw = {s: fe.get(f) for s, fe in feats.items()}
        ranks[f] = pct_rank(raw)
    out = {}
    for s, fe in feats.items():
        dec = fe.get("deceleration")
        is_accel = dec is not None and dec > 0
        wsum = 0.0; used = 0.0
        for f in factors:
            r = ranks[f].get(s)
            if r is None: continue
            w = scheme.weights[f]
            if is_accel and f in scheme.accel_dampened:
                w *= 0.5
            if f in scheme.invert:
                r = 100 - r
            wsum += r * w; used += w
        if is_accel and scheme.accel_bonus > 0:
            wsum += 100 * scheme.accel_bonus
            used += scheme.accel_bonus
        out[s] = wsum / used if used > 0 else None
    return out


def main():
    print(f"Loading {len(UNIVERSE)} symbols…")
    with SessionLocal() as db:
        frames = get_daily_ohlcv(db, UNIVERSE, lookback_days=LOOKBACK_DAYS)

    closes = {}
    for sym, frame in frames.items():
        if not frame.empty and "Close" in frame.columns:
            c = frame["Close"].dropna().astype(float)
            if len(c) >= 300:
                closes[sym] = c
    print(f"  {len(closes)} symbols with sufficient history")

    all_dates = sorted({d for s in closes for d in closes[s].index})
    sym_idx = {sym: {d: i for i, d in enumerate(c.index)} for sym, c in closes.items()}
    last_safe = len(all_dates) - 1 - FWD_3M
    if last_safe < 252:
        print("Not enough history")
        return
    rebalance_dates = [all_dates[i] for i in range(252, last_safe, REBALANCE_EVERY)]
    print(f"  {len(rebalance_dates)} rebalances: {rebalance_dates[0].date()} → {rebalance_dates[-1].date()}")

    results: dict[str, list[tuple[float, float, float, float, float, float]]] = {s.name: [] for s in SCHEMES}

    for rdate in rebalance_dates:
        feats = {}; fwd1m = {}; fwd3m = {}
        for sym, c in closes.items():
            im = sym_idx[sym]
            if rdate not in im: continue
            i = im[rdate]
            if i < 252 or i + FWD_3M >= len(c): continue
            feats[sym] = _features(c, i)
            fwd1m[sym] = float(c.iloc[i+FWD_1M]/c.iloc[i]-1)
            fwd3m[sym] = float(c.iloc[i+FWD_3M]/c.iloc[i]-1)
        if len(feats) < 30: continue

        for scheme in SCHEMES:
            scores = run_composite(feats, scheme)
            ranked = sorted(scores.items(), key=lambda kv: (kv[1] or 0), reverse=True)
            n = len(ranked); q = max(1, n // 5)
            top = [s for s, _ in ranked[:q]]; bot = [s for s, _ in ranked[-q:]]
            t1 = float(np.mean([fwd1m[s] for s in top]))
            b1 = float(np.mean([fwd1m[s] for s in bot]))
            t3 = float(np.mean([fwd3m[s] for s in top]))
            b3 = float(np.mean([fwd3m[s] for s in bot]))
            u1 = float(np.mean(list(fwd1m.values())))
            u3 = float(np.mean(list(fwd3m.values())))
            results[scheme.name].append((t1, b1, t3, b3, u1, u3))

    print(f"\n{'='*80}")
    print(f"BROAD UNIVERSE BACKTEST — {len(closes)} stocks (large + mid + small)")
    print(f"{'='*80}")
    print(f"\n{'scheme':<22} {'1M spread':>10} {'1M excess':>10} {'3M spread':>10} {'3M hit':>8} {'3M IR':>8}")
    print("-" * 70)
    for scheme in SCHEMES:
        rows = results[scheme.name]
        if not rows: continue
        t1 = np.array([r[0] for r in rows]); b1 = np.array([r[1] for r in rows])
        t3 = np.array([r[2] for r in rows]); b3 = np.array([r[3] for r in rows])
        u1 = np.array([r[4] for r in rows]); u3 = np.array([r[5] for r in rows])
        sp1 = t1 - b1; sp3 = t3 - b3; ex1 = t1 - u1; ex3 = t3 - u3
        ir3 = (sp3.mean()/sp3.std())*np.sqrt(4) if sp3.std()>0 else 0
        h3 = np.mean(sp3>0)*100
        marker = " ←" if h3 == max(np.mean((np.array([r[2] for r in results[s.name]]) - np.array([r[3] for r in results[s.name]])) > 0)*100 for s in SCHEMES if results[s.name]) else ""
        print(f"  {scheme.name:<20} {sp1.mean()*100:>+9.2f}% {ex1.mean()*100:>+9.2f}% {sp3.mean()*100:>+9.2f}% {h3:>7.1f}% {ir3:>7.2f}")

    # Find best
    best_name = max(SCHEMES, key=lambda s: np.mean((np.array([r[2] for r in results[s.name]]) - np.array([r[3] for r in results[s.name]])) > 0) if results[s.name] else 0)
    rows_best = results[best_name.name]
    sp3_best = np.array([r[2] for r in rows_best]) - np.array([r[3] for r in rows_best])
    print(f"\n  BEST: {best_name.name} (3M hit = {np.mean(sp3_best>0)*100:.1f}%)")
    print(f"\n  Rebalances: {len(rows_best)}, universe: {len(closes)}")


if __name__ == "__main__":
    main()
