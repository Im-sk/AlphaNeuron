"""Walk-forward backtest: Over-Extended decision rule vs forward ~1M return.

Uses cached `ohlcv_daily` (Yahoo) closes only — no live API.

Run from `backend/`:
  PYTHONPATH=. .venv/bin/python scripts/backtest_overextended_rule.py

Mirrors `frontend/src/lib/decisionSignal.ts` (keep in sync when tuning).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from statistics import mean
from typing import Optional

import pandas as pd
from sqlalchemy import func, select

sys.path.insert(0, ".")

from app.db import SessionLocal  # noqa: E402
from app.models import OhlcvDaily  # noqa: E402
from app.services.momentum import _rsi  # noqa: E402

FWD_1M = 21
NEAR_FOR_MILD_LEGACY = 0.85
RECOVERY_DD_PCT = 17.0
RALLY_FROM_LOW_PCT = 85.0
PARABOLIC_DIST = 0.97


@dataclass
class Row:
    ret_1m_pct: float
    rsi: Optional[float]
    dist_high: float
    dd_pct: float
    rally_low_pct: float
    fwd_1m_pct: float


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
    s = pd.Series(vals, index=pd.to_datetime(dates))
    return s.dropna().sort_index()


def _features_at(close: pd.Series, i: int) -> Optional[Row]:
    if i < 252 or i + FWD_1M >= len(close):
        return None
    c = float(close.iloc[i])
    win = close.iloc[i - 252 : i + 1]
    high_52 = float(win.max())
    low_52 = float(win.min())
    if high_52 <= 0 or low_52 <= 0:
        return None
    dist = c / high_52
    dd_pct = (1.0 - dist) * 100.0
    rally_low = (c / low_52 - 1.0) * 100.0
    base_1m = float(close.iloc[i - 21])
    if base_1m <= 0:
        return None
    ret_1m = (c / base_1m - 1.0) * 100.0
    rsi_val = _rsi(close.iloc[: i + 1])
    fwd = (float(close.iloc[i + FWD_1M]) / c - 1.0) * 100.0
    return Row(
        ret_1m_pct=ret_1m,
        rsi=rsi_val,
        dist_high=dist,
        dd_pct=dd_pct,
        rally_low_pct=rally_low,
        fwd_1m_pct=fwd,
    )


def rule_legacy(f: Row) -> bool:
    r, rsi = f.ret_1m_pct, f.rsi
    if rsi is None:
        return r > 35
    return (r > 20 and rsi > 70) or r > 35


def rule_new(f: Row) -> bool:
    if f.ret_1m_pct > 35:
        return True
    if f.dist_high >= PARABOLIC_DIST and f.ret_1m_pct > 22:
        return True
    if (
        f.rally_low_pct >= RALLY_FROM_LOW_PCT
        and f.dist_high >= 0.9
        and f.ret_1m_pct > 12
        and f.rsi is not None
        and f.rsi > 65
    ):
        return True
    if f.dd_pct > RECOVERY_DD_PCT:
        return False
    if (
        f.rsi is not None
        and f.ret_1m_pct > 20
        and f.rsi > 70
        and f.dist_high >= NEAR_FOR_MILD_LEGACY
    ):
        return True
    return False


def _summarize(name: str, fwd: list[float]) -> None:
    if not fwd:
        print(f"{name:22} n=0")
        return
    wins = sum(1 for x in fwd if x > 0)
    print(
        f"{name:22} n={len(fwd):5}  mean_fwd_1M={mean(fwd):6.2f}%  "
        f"win={100.0 * wins / len(fwd):5.1f}%"
    )


def main() -> None:
    with SessionLocal() as db:
        stmt = (
            select(OhlcvDaily.symbol, func.count().label("n"))
            .where(OhlcvDaily.source == "yahoo")
            .group_by(OhlcvDaily.symbol)
            .having(func.count() > 450)
        )
        symbols = [r[0] for r in db.execute(stmt).all()]
    symbols = sorted(symbols)[:200]

    old_hits: list[float] = []
    new_hits: list[float] = []
    only_old: list[float] = []
    only_new: list[float] = []
    universe_fwd: list[float] = []

    for sym in symbols:
        with SessionLocal() as db:
            close = _load_close_frame(db, sym)
        if len(close) < 300:
            continue
        for i in range(252, len(close) - FWD_1M):
            f = _features_at(close, i)
            if f is None:
                continue
            universe_fwd.append(f.fwd_1m_pct)
            o, n = rule_legacy(f), rule_new(f)
            if o:
                old_hits.append(f.fwd_1m_pct)
            if n:
                new_hits.append(f.fwd_1m_pct)
            if o and not n:
                only_old.append(f.fwd_1m_pct)
            if n and not o:
                only_new.append(f.fwd_1m_pct)

    print("=== Over-Extended rule backtest (forward 21d return, %, close-only) ===\n")
    _summarize("Universe (all obs)", universe_fwd)
    _summarize("Legacy rule fires", old_hits)
    _summarize("New rule fires", new_hits)
    print()
    _summarize("Legacy only (removed by new)", only_old)
    _summarize("New only (added)", only_new)


if __name__ == "__main__":
    main()
