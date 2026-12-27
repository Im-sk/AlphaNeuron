"""Backtest for **52W Breakout / Continuation** (price/structure arm).

**Production thresholds** — keep in sync with `frontend/src/lib/decisionSignal.ts`:
  BREAKOUT_AT_HIGH_RATIO, BREAKOUT_MIN_STREAK,
  BREAKOUT_PULLBACK_MIN_PCT, BREAKOUT_PULLBACK_MAX_PCT,
  BREAKOUT_RECOVERY_MAX_DD_MIN_PCT

The script always prints a **Production rule** section (same boolean logic as the UI
price arm). The UI also requires momentum ∉ {Bearish, Weak}; that filter is
**not** in this OHLCV-only backtest — say so in the output.

Optional grid search (appendix) uses a coarser subsample for speed.

Run from `backend/`:
  PYTHONPATH=. .venv/bin/python scripts/backtest_breakout_thesis.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from itertools import product
from statistics import mean

import numpy as np
import pandas as pd
from sqlalchemy import func, select

sys.path.insert(0, ".")

from app.db import SessionLocal  # noqa: E402
from app.models import OhlcvDaily  # noqa: E402

FWD = 63

# ── Must match frontend/src/lib/decisionSignal.ts (price arm only) ─────────
PROD_AT_HIGH = 0.997
PROD_MIN_STREAK = 4
PROD_PULL_MIN = 8.0
PROD_PULL_MAX = 48.0
PROD_REC_DD_MIN = 20.0

# Streak uses same 0.998 bar as backend momentum._streak_sessions_at_or_above_trailing_52w
STREAK_HIGH_RATIO = 0.998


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


def streak_at(ratio: np.ndarray, i: int) -> int:
    st = 0
    for j in range(i, -1, -1):
        v = ratio[j]
        if np.isnan(v) or v < STREAK_HIGH_RATIO:
            break
        st += 1
    return st


def pullback_prior(
    cv: np.ndarray, i: int, window: int = 60, streak: int = 1
) -> float | None:
    """Peak-to-trough % on completed bars **before** the current high-streak tail."""
    st = max(1, streak)
    last_out = i - st
    if last_out < 10:
        return None
    lo = max(0, last_out - window + 1)
    seg = cv[lo : last_out + 1]
    if len(seg) < 10:
        return None
    imax = int(np.argmax(seg))
    peak = float(seg[imax])
    trough = float(np.min(seg[imax:]))
    if peak <= 0:
        return None
    return (peak - trough) / peak * 100.0


def max_dd_tail(dd_pt: np.ndarray, i: int, tail: int = 126) -> float | None:
    lo = max(0, i - tail)
    seg = dd_pt[lo:i]
    if seg.size == 0 or np.all(np.isnan(seg)):
        return None
    m = float(np.nanmax(seg))
    return m if m > 0.5 else None


def build_obs_for_symbol(close: pd.Series, *, step: int = 1) -> list[tuple[float, int, float | None, float | None, float]]:
    s = close.astype(float).reset_index(drop=True)
    cv = s.to_numpy()
    n = len(cv)
    if n < 252 + FWD + 5:
        return []
    rm = pd.Series(cv).rolling(252, min_periods=252).max().to_numpy()
    ratio = np.where(rm > 0, cv / rm, np.nan)
    dd_pt = np.where(rm > 0, (1.0 - cv / rm) * 100.0, np.nan)

    out: list[tuple[float, int, float | None, float | None, float]] = []
    for i in range(252, n - FWD, step):
        if np.isnan(ratio[i]):
            continue
        dist = float(ratio[i])
        st = streak_at(ratio, i)
        pull = pullback_prior(cv, i, 60, streak=st)
        dd126 = max_dd_tail(dd_pt, i, 126)
        fwd = (float(cv[i + FWD]) / float(cv[i]) - 1.0) * 100.0
        out.append((dist, st, pull, dd126, fwd))
    return out


def production_rule_price_only(
    dist: float,
    streak: int,
    pull: float | None,
    dd126: float | None,
) -> tuple[bool, bool, bool]:
    """Returns (hit, path_pull_used, path_recovery_used)."""
    if dist < PROD_AT_HIGH or streak < PROD_MIN_STREAK:
        return False, False, False
    path_pull = pull is not None and PROD_PULL_MIN <= pull <= PROD_PULL_MAX
    path_rec = dd126 is not None and dd126 >= PROD_REC_DD_MIN
    if not path_pull and not path_rec:
        return False, False, False
    return True, path_pull, path_rec


def _print_block(title: str, fwd: list[float]) -> None:
    if not fwd:
        print(f"\n{title}\n  n=0  (no events in this universe/window)")
        return
    wins = sum(1 for x in fwd if x > 0)
    xs = sorted(fwd)
    med = xs[len(xs) // 2]
    print(f"\n{title}")
    print(f"  n               = {len(fwd)}")
    print(f"  mean_fwd_63d    = {mean(fwd):.2f}%")
    print(f"  median_fwd_63d  = {med:.2f}%")
    print(f"  win_rate (>0)   = {100.0 * wins / len(fwd):.1f}%")


@dataclass
class RowStat:
    name: str
    n: int
    mean: float
    win: float


def rule_hit(
    dist: float,
    streak: int,
    pull: float | None,
    dd126: float | None,
    *,
    at_high: float,
    min_streak: int,
    pull_min: float,
    pull_max: float,
    rec_dd_min: float,
) -> bool:
    if dist < at_high or streak < min_streak:
        return False
    path_pull = pull is not None and pull_min <= pull <= pull_max
    path_rec = dd126 is not None and dd126 >= rec_dd_min
    return path_pull or path_rec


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

    obs: list[tuple[float, int, float | None, float | None, float]] = []
    for sym in symbols:
        with SessionLocal() as db:
            s = _load_close_frame(db, sym)
        obs.extend(build_obs_for_symbol(s, step=1))

    baseline = [o[4] for o in obs]

    print("=" * 72)
    print("BACKTEST: 52W Breakout / Continuation (PRICE ARM = shipped UI logic)")
    print("=" * 72)
    print(
        "\nUniverse: up to 150 symbols with >450 yahoo OHLCV rows; "
        f"each bar i with i>=252 and i+{FWD}<len; forward return = "
        f"(close[i+{FWD}]/close[i]-1)*100."
    )
    print(
        "\n⚠  The live pill ALSO requires momentum ∉ {Bearish, Weak}. "
        "This backtest does NOT have historical momentum scores — "
        "counts below are an upper bound on how often the pill could fire."
    )
    print(
        "\nProduction constants (sync with frontend/src/lib/decisionSignal.ts):\n"
        f"  AT_HIGH={PROD_AT_HIGH}  MIN_STREAK={PROD_MIN_STREAK}  "
        f"PULL[{PROD_PULL_MIN},{PROD_PULL_MAX}]%  REC_DD>={PROD_REC_DD_MIN}%"
    )

    prod_fwd: list[float] = []
    prod_pull_only: list[float] = []
    prod_rec_only: list[float] = []
    prod_both: list[float] = []
    for o in obs:
        dist, streak, pull, dd126, fwd = o
        hit, u_pull, u_rec = production_rule_price_only(dist, streak, pull, dd126)
        if not hit:
            continue
        prod_fwd.append(fwd)
        if u_pull and u_rec:
            prod_both.append(fwd)
        elif u_pull:
            prod_pull_only.append(fwd)
        elif u_rec:
            prod_rec_only.append(fwd)

    _print_block("BASELINE (all bars in window)", baseline)
    _print_block("PRODUCTION RULE — any path (pullback OR recovery)", prod_fwd)
    _print_block("  └─ pullback path only (8–48% local peak drawdown)", prod_pull_only)
    _print_block("  └─ recovery path only (max DD vs trailing 52W ≥ 20%)", prod_rec_only)
    _print_block("  └─ both paths true same day", prod_both)

    if prod_fwd and baseline:
        bmean = mean(baseline)
        pmean = mean(prod_fwd)
        print(
            f"\n--- vs baseline (same observation pool) ---\n"
            f"  mean_fwd_spread (production − baseline) = {pmean - bmean:+.2f} pp"
        )

    # Why pullback path may be empty: need simultaneous streak+dist + pull band
    cand = [o for o in obs if o[0] >= PROD_AT_HIGH and o[1] >= PROD_MIN_STREAK]
    with_pull_band = [
        o
        for o in cand
        if o[2] is not None and PROD_PULL_MIN <= o[2] <= PROD_PULL_MAX
    ]
    with_rec = [o for o in cand if o[3] is not None and o[3] >= PROD_REC_DD_MIN]
    print("\n--- diagnostics (bars meeting dist + streak only) ---")
    print(f"  n(dist>={PROD_AT_HIGH} & streak>={PROD_MIN_STREAK}) = {len(cand)}")
    print(
        f"  …also pullback in [{PROD_PULL_MIN},{PROD_PULL_MAX}]%: n={len(with_pull_band)}"
    )
    print(f"  …also recovery dd>={PROD_REC_DD_MIN}%: n={len(with_rec)}")
    if cand and len(with_pull_band) == 0:
        pulls = [o[2] for o in cand if o[2] is not None]
        if pulls:
            print(
                f"  pullback % among cand (min/median/max): "
                f"{min(pulls):.1f} / {sorted(pulls)[len(pulls)//2]:.1f} / {max(pulls):.1f}"
            )
    obs2: list[tuple[float, int, float | None, float | None, float]] = []
    for sym in symbols:
        with SessionLocal() as db:
            s = _load_close_frame(db, sym)
        obs2.extend(build_obs_for_symbol(s, step=2))
    base2 = [o[4] for o in obs2]

    at_highs = (0.992, 0.995, 0.997, 0.998)
    streaks = (3, 4, 5)
    pull_mins = (8.0, 10.0)
    pull_max = 48.0
    rec_dds = (18.0, 20.0, 22.0)

    results: list[RowStat] = []
    for ah, st, pm, rd in product(at_highs, streaks, pull_mins, rec_dds):
        fwd = [
            o[4]
            for o in obs2
            if rule_hit(
                o[0],
                o[1],
                o[2],
                o[3],
                at_high=ah,
                min_streak=st,
                pull_min=pm,
                pull_max=pull_max,
                rec_dd_min=rd,
            )
        ]
        if len(fwd) < 25:
            continue
        wins = sum(1 for x in fwd if x > 0)
        results.append(
            RowStat(
                name=f"ah={ah} streak>={st} pull[{pm},{pull_max}] OR dd>={rd}",
                n=len(fwd),
                mean=mean(fwd),
                win=100.0 * wins / len(fwd),
            )
        )

    results.sort(key=lambda r: r.mean, reverse=True)
    print("\n" + "=" * 72)
    print("APPENDIX: coarse grid (every 2nd bar) — exploratory only")
    print("=" * 72)
    for r in results[:8]:
        print(f"n={r.n:5}  mean={r.mean:6.2f}%  win={r.win:5.1f}%  |  {r.name}")
    print(
        f"\nBaseline (2d subsample): n={len(base2)}  mean={mean(base2):6.2f}%  "
        f"win={100*sum(1 for x in base2 if x>0)/len(base2):.1f}%"
    )


if __name__ == "__main__":
    main()
