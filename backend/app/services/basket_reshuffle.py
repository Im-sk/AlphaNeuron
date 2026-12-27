"""Reshuffling KPI basket helpers.

`chain_curve_from_membership` builds a chained equal-weight NAV from an explicit
(date → symbols) timeline (actual KPI top-N snapshots from the membership log).

`reconstruct_kpi_baskets` is retained for offline/research only — production
curves use the membership log so we never imply a false pre-log history.

This module is intentionally dependency-light (pandas only) and must NOT import
`basket_service` to avoid an import cycle.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

import pandas as pd

# Reshuffle cadence -> approximate trading-day spacing.
CADENCE_TRADING_DAYS: dict[str, int] = {"W": 5, "2W": 10, "M": 21}
CADENCE_LABEL: dict[str, str] = {"W": "weekly", "2W": "bi-weekly", "M": "monthly"}

# Factor lookbacks in trading days.
_RET_WINDOWS = {"r1m": 21, "r3m": 63, "r6m": 126, "r1y": 252}
_RVOL_FAST = 5
_RVOL_SLOW = 63
_W52 = 252
_EMA_FAST = 20
_EMA_SLOW = 50
_BENCH_WIN = 63

# Trend factor weights (price-derivable subset of the 9-factor model; sector
# rank is omitted because it is not reconstructable from price alone).
_TREND_WEIGHTS = {
    "r1m": 0.12,
    "r3m": 0.22,
    "r6m": 0.22,
    "r1y": 0.16,
    "rvol": 0.05,
    "pos52w": 0.05,
    "ema": 0.05,
    "rs_bench": 0.08,
}
# Momentum = pure trailing-return strength, weighted toward the medium term.
_MOMENTUM_WEIGHTS = {"r1m": 0.20, "r3m": 0.35, "r6m": 0.30, "r1y": 0.15}

# Longest factor lookback callers should fetch before the chart window starts.
MAX_FACTOR_LOOKBACK_DAYS = _W52


def build_matrices(
    ohlcv_by: dict[str, pd.DataFrame],
    symbols: list[str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Aligned, forward-filled Close + Volume frames (cols = symbols)."""
    closes: dict[str, pd.Series] = {}
    vols: dict[str, pd.Series] = {}
    for sym in symbols:
        df = ohlcv_by.get(sym)
        if df is None or df.empty or "Close" not in df.columns:
            continue
        c = df["Close"].dropna()
        if c.empty:
            continue
        closes[sym] = c
        if "Volume" in df.columns:
            vols[sym] = df["Volume"]
    if not closes:
        return pd.DataFrame(), pd.DataFrame()
    close_df = pd.DataFrame(closes).sort_index()
    close_df.index = pd.to_datetime(close_df.index).tz_localize(None).normalize()
    close_df = close_df[~close_df.index.duplicated(keep="last")].sort_index().ffill()
    if vols:
        vol_df = pd.DataFrame(vols)
        vol_df.index = pd.to_datetime(vol_df.index).tz_localize(None).normalize()
        vol_df = vol_df[~vol_df.index.duplicated(keep="last")].reindex(close_df.index)
    else:
        vol_df = pd.DataFrame(index=close_df.index)
    return close_df, vol_df


def _pct_rank(s: pd.Series) -> pd.Series:
    """Cross-sectional percentile rank 0..100 (NaNs stay NaN)."""
    return s.rank(pct=True) * 100.0


def _raw_factors_at(
    closes: pd.DataFrame,
    vols: pd.DataFrame,
    ema_fast: pd.DataFrame,
    ema_slow: pd.DataFrame,
    bench: Optional[pd.Series],
    i0: int,
) -> dict[str, pd.Series]:
    """Raw (un-ranked) factor values for every symbol at position i0."""
    cur = closes.iloc[i0]
    factors: dict[str, pd.Series] = {}

    for name, w in _RET_WINDOWS.items():
        if i0 - w >= 0:
            base = closes.iloc[i0 - w]
            factors[name] = (cur / base) - 1.0
        else:
            factors[name] = pd.Series(index=closes.columns, dtype=float)

    if not vols.empty and i0 >= _RVOL_FAST:
        fast = vols.iloc[max(0, i0 - _RVOL_FAST + 1) : i0 + 1].mean()
        slow = vols.iloc[max(0, i0 - _RVOL_SLOW + 1) : i0 + 1].mean()
        factors["rvol"] = (fast / slow).replace([float("inf"), float("-inf")], pd.NA)
    else:
        factors["rvol"] = pd.Series(index=closes.columns, dtype=float)

    w = min(_W52, i0 + 1)
    win = closes.iloc[i0 - w + 1 : i0 + 1]
    lo = win.min()
    hi = win.max()
    span = (hi - lo).replace(0, pd.NA)
    factors["pos52w"] = (cur - lo) / span

    ef = ema_fast.iloc[i0]
    es = ema_slow.iloc[i0]
    factors["ema"] = (ef - es) / es.replace(0, pd.NA)

    if bench is not None and i0 - _BENCH_WIN >= 0:
        try:
            b_cur = float(bench.iloc[i0])
            b_base = float(bench.iloc[i0 - _BENCH_WIN])
            b_ret = (b_cur / b_base) - 1.0 if b_base else 0.0
        except (IndexError, ValueError, ZeroDivisionError):
            b_ret = 0.0
        factors["rs_bench"] = factors["r3m"] - b_ret
    else:
        factors["rs_bench"] = pd.Series(index=closes.columns, dtype=float)

    return factors


def _weighted_score(ranks: dict[str, pd.Series], weights: dict[str, float]) -> pd.Series:
    """Weighted average of available factor ranks, renormalized per symbol."""
    num = pd.Series(0.0, index=next(iter(ranks.values())).index)
    den = pd.Series(0.0, index=num.index)
    for name, w in weights.items():
        r = ranks.get(name)
        if r is None:
            continue
        mask = r.notna()
        num = num.add((r.fillna(0.0) * w).where(mask, 0.0), fill_value=0.0)
        den = den.add(pd.Series(w, index=r.index).where(mask, 0.0), fill_value=0.0)
    score = num / den.replace(0, pd.NA)
    return score


def _scores_at(
    closes: pd.DataFrame,
    vols: pd.DataFrame,
    ema_fast: pd.DataFrame,
    ema_slow: pd.DataFrame,
    bench: Optional[pd.Series],
    i0: int,
) -> tuple[pd.Series, pd.Series]:
    raw = _raw_factors_at(closes, vols, ema_fast, ema_slow, bench, i0)
    ranks = {name: _pct_rank(s) for name, s in raw.items()}
    momentum = _weighted_score(ranks, _MOMENTUM_WEIGHTS)
    trend = _weighted_score(ranks, _TREND_WEIGHTS)
    return momentum, trend


def _top_symbols(score: pd.Series, top_n: int) -> list[str]:
    s = score.dropna()
    if s.empty:
        return []
    ordered = sorted(s.items(), key=lambda kv: (-float(kv[1]), str(kv[0])))
    return [sym for sym, _ in ordered[:top_n]]


def _rebalance_positions(start_i: int, end_i: int, step: int) -> list[int]:
    if step < 1:
        step = 1
    pos = list(range(start_i, end_i + 1, step))
    if not pos:
        pos = [start_i]
    return pos


def _chain_curve(
    closes: pd.DataFrame,
    basket_by_pos: dict[int, list[str]],
    reb_positions: list[int],
    end_i: int,
) -> list[tuple[date, float]]:
    """Chain segment returns into a base-100 daily NAV curve."""
    bounds = list(zip(reb_positions, reb_positions[1:] + [end_i]))
    out: list[tuple[date, float]] = []
    wealth = 1.0
    first = True
    for i0, i1 in bounds:
        basket = basket_by_pos.get(i0, [])
        base_row = closes.iloc[i0]
        valid = [s for s in basket if pd.notna(base_row.get(s)) and float(base_row.get(s)) > 0]
        base = base_row[valid] if valid else None
        start_t = i0 if first else i0 + 1
        last_val = wealth
        for t in range(start_t, i1 + 1):
            if valid:
                rel = (closes.iloc[t][valid] / base).dropna()
                seg = float(rel.mean()) if len(rel) else 1.0
            else:
                seg = 1.0
            last_val = wealth * seg
            out.append((closes.index[t].date(), last_val * 100.0))
        wealth = last_val
        first = False
    return out


def reconstruct_kpi_baskets(
    closes: pd.DataFrame,
    vols: pd.DataFrame,
    bench: Optional[pd.Series],
    *,
    top_n: int,
    range_days: int,
    cadence: str,
) -> dict[str, dict]:
    """Return {"momentum": {...}, "trend": {...}} chained curves + holdings.

    Each value: {"points": [(date, index)], "holdings": [(date, [syms])],
    "latest": [syms]}.
    """
    result: dict[str, dict] = {
        "momentum": {"points": [], "holdings": [], "latest": []},
        "trend": {"points": [], "holdings": [], "latest": []},
    }
    if closes.empty or closes.shape[0] < 5:
        return result

    n = closes.shape[0]
    end_i = n - 1
    start_ts = closes.index[-1] - pd.Timedelta(days=range_days)
    start_i = int((closes.index >= start_ts).argmax())
    if closes.index[start_i] < start_ts:
        start_i = end_i
    if start_i >= end_i:
        start_i = max(0, end_i - 1)

    step = CADENCE_TRADING_DAYS.get(cadence, 5)
    reb_positions = _rebalance_positions(start_i, end_i, step)

    ema_fast = closes.ewm(span=_EMA_FAST, adjust=False).mean()
    ema_slow = closes.ewm(span=_EMA_SLOW, adjust=False).mean()
    bench_aligned = None
    if bench is not None and not bench.empty:
        bench_aligned = bench.reindex(closes.index).ffill()

    mom_by_pos: dict[int, list[str]] = {}
    trend_by_pos: dict[int, list[str]] = {}
    mom_holdings: list[tuple[date, list[str]]] = []
    trend_holdings: list[tuple[date, list[str]]] = []

    for i0 in reb_positions:
        mom_score, trend_score = _scores_at(closes, vols, ema_fast, ema_slow, bench_aligned, i0)
        mom_top = _top_symbols(mom_score, top_n)
        trend_top = _top_symbols(trend_score, top_n)
        mom_by_pos[i0] = mom_top
        trend_by_pos[i0] = trend_top
        d = closes.index[i0].date()
        mom_holdings.append((d, mom_top))
        trend_holdings.append((d, trend_top))

    result["momentum"]["points"] = _chain_curve(closes, mom_by_pos, reb_positions, end_i)
    result["momentum"]["holdings"] = mom_holdings
    result["momentum"]["latest"] = mom_holdings[-1][1] if mom_holdings else []
    result["trend"]["points"] = _chain_curve(closes, trend_by_pos, reb_positions, end_i)
    result["trend"]["holdings"] = trend_holdings
    result["trend"]["latest"] = trend_holdings[-1][1] if trend_holdings else []
    return result


def subsample_membership_timeline(
    timeline: list[tuple[date, list[str]]],
    closes: pd.DataFrame,
    cadence: str,
) -> list[tuple[date, list[str]]]:
    """Pick log rows spaced by at least `cadence` trading days on ``closes.index``.

    If subsampling would drop below two rows, returns the full sorted timeline.
    """
    if not timeline or closes.empty:
        return sorted(timeline, key=lambda x: x[0])
    sorted_tl = sorted(timeline, key=lambda x: x[0])
    if len(sorted_tl) < 2:
        return sorted_tl
    step = CADENCE_TRADING_DAYS.get(cadence, 5)

    def idx(d: date) -> int:
        locs = closes.index.get_indexer([pd.Timestamp(d)], method="ffill")
        i = int(locs[0])
        return max(0, i)

    out: list[tuple[date, list[str]]] = [sorted_tl[0]]
    last_i = idx(sorted_tl[0][0])
    for d, syms in sorted_tl[1:-1]:
        cur = idx(d)
        if cur - last_i >= step:
            out.append((d, syms))
            last_i = cur
    if sorted_tl[-1][0] != out[-1][0]:
        out.append(sorted_tl[-1])
    if len(out) < 2:
        return sorted_tl
    return out


def chain_curve_from_membership(
    closes: pd.DataFrame,
    timeline: list[tuple[date, list[str]]],
) -> list[tuple[date, float]]:
    """Build a chained equal-weight NAV from an explicit (date → basket) timeline.

    Caller supplies rows from the KPI membership log (actual saved top-N). Prices
    come from ``closes`` for linking segment returns.
    """
    if closes.empty or len(timeline) < 1:
        return []
    pos_baskets: dict[int, list[str]] = {}
    reb_positions: list[int] = []
    for d, syms in sorted(timeline, key=lambda x: x[0]):
        ts = pd.Timestamp(d)
        locs = closes.index.get_indexer([ts], method="ffill")
        i = int(locs[0])
        if i < 0:
            i = int((closes.index >= ts).argmax())
        if reb_positions and i <= reb_positions[-1]:
            continue
        reb_positions.append(i)
        pos_baskets[i] = syms
    if not reb_positions:
        return []
    return _chain_curve(closes, pos_baskets, reb_positions, closes.shape[0] - 1)
