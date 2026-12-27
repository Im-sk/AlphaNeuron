#!/usr/bin/env python3
"""Historical institutional-weight backtest for a *reconstructed* Balanced composite (§12.4).

NOT a production-composite backtest.  The reconstruction OMITS the delivery
channel, EWMA smoothing, penalties, and benchmark-/sector-relative factors, and
the trend/volume channel is included in the "0%" baseline row.  It asks one
narrow question: does adding a point-in-time institutional (shareholding)
channel improve cross-sectional forward-return ranking over a price+trend
baseline?

Composite (DIRECT target weights, delivery omitted):
    non_inst  = (0.35/0.45) * price + (0.10/0.45) * trend
    composite = w * institutional + (1 - w) * non_inst
for w in {0,10,20,30,40,50,60}%.  Baselines: institutional-only (w=100%) and
price-only (trend weight 0, inst 0).

Inference: the unit is the rebalance DATE (not stock observations).  For every
row we report naive t, Newey-West t (lag = ceil(horizon / rebalance gap)) and a
non-overlapping-date t.  A weight is "supported" only if the paired per-date IC
improvement over the 0% baseline has NW t > 1.96 AND mean quintile spread > 0.

Does NOT change production weights.  Opens the DB read-only.

Run:
  cd backend && .venv/bin/python scripts/backtest_balanced_weights.py
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

# Allow `cd backend && python scripts/...`
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.services.institutional_momentum import (  # noqa: E402
    _blend_bucket_score,
    _compute_bucket_trend,
    _long_term_fii_dominance,
    _persistence_bonus,
    _pledged_penalty,
    _score_change_increase_bullish,
    _score_cumulative_increase_bullish,
    _score_promoter_change,
    _score_promoter_cumulative,
    _score_retail_change,
    _score_retail_cumulative,
    InstitutionalScore,
)
from app.services.shareholding import QuarterRow  # noqa: E402

# ── Tunables ──────────────────────────────────────────────────────────────

FILING_LAG_DAYS = 45  # SEBI Reg 31 is ~21d; use conservative lag (no filing dates)
INST_WEIGHTS = (0.0, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60)
BASE_PRICE_W = 0.35
BASE_DELIVERY_W = 0.15  # omitted in this run — flagged
BASE_TREND_W = 0.10
FWD_HORIZONS = (20, 40, 60)  # trading days on the common trading calendar
PRIMARY_HORIZON = 60
REBALANCE_EVERY = 21  # ~monthly (calendar trading days)
MIN_PRICE_BARS = 63
MIN_SYMBOLS_PER_DATE = 20
MIN_QUARTERS_FOR_INST = 2
REPORT_PATH = _BACKEND_ROOT / "data" / "backtest_institutional_report.json"

T_CRIT = 1.96
WINSOR_PCT = 5.0
MIN_INDEP_DATES = 8  # non-overlapping dates at primary horizon needed to conclude
MIN_NAMES_SEGMENT = 8

BASELINE_INST_ONLY = "inst_only_100%"
BASELINE_PRICE_ONLY = "price_only"

CAVEATS = [
    "RECONSTRUCTION, not the production composite: omits delivery (15%), EWMA smoothing, "
    "penalties, and benchmark-/sector-relative factors; trend/volume is included in the 0% row.",
    f"Filing as-of = quarter_end + {FILING_LAG_DAYS}d proxy (no filing_date column).",
    "Universe is the currently tracked symbol list (survivorship bias).",
    "Segments (sector / market-cap) use CURRENT classifications: exploratory, look-ahead.",
    "Overlapping forward windows: date-level NW / non-overlapping t-stats are the valid ones.",
    "Forward returns use COALESCE(adjusted_close, close) on a common trading calendar.",
]

# ── Math helpers (imported by tests) ───────────────────────────────────────


def pearson(x: list[float], y: list[float]) -> Optional[float]:
    n = len(x)
    if n < 3 or n != len(y):
        return None
    ax = np.asarray(x, dtype=float)
    ay = np.asarray(y, dtype=float)
    if np.std(ax) == 0 or np.std(ay) == 0:
        return None
    return float(np.corrcoef(ax, ay)[0, 1])


def rank_values(values: list[float]) -> list[float]:
    """Average ranks for ties (1..n)."""
    arr = np.asarray(values, dtype=float)
    order = arr.argsort(kind="mergesort")
    ranks = np.empty(len(arr), dtype=float)
    i = 0
    while i < len(arr):
        j = i
        while j + 1 < len(arr) and arr[order[j + 1]] == arr[order[i]]:
            j += 1
        avg = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks.tolist()


def spearman_ic(scores: dict[str, float], fwd: dict[str, float]) -> Optional[float]:
    keys = sorted(set(scores) & set(fwd))
    if len(keys) < 5:
        return None
    s = [scores[k] for k in keys]
    r = [fwd[k] for k in keys]
    return pearson(rank_values(s), rank_values(r))


def quintile_spread(scores: dict[str, float], fwd: dict[str, float]) -> Optional[float]:
    """Top-minus-bottom quintile mean forward return, tie-aware.

    Membership is decided by the AVERAGE rank of each score's tie block
    (r = avg_rank / n): top if r > 0.8, bottom if r <= 0.2.  A tie block that
    straddles a boundary is therefore treated identically for all its members
    (no arbitrary split by insertion order).
    """
    keys = sorted(k for k in scores if k in fwd)
    n = len(keys)
    if n < 10:
        return None
    ranks = rank_values([scores[k] for k in keys])
    top = [fwd[k] for k, r in zip(keys, ranks) if r / n > 0.8]
    bot = [fwd[k] for k, r in zip(keys, ranks) if r / n <= 0.2]
    if not top or not bot:
        return None
    return float(np.mean(top) - np.mean(bot))


def t_stat(xs: list[float]) -> Optional[float]:
    n = len(xs)
    if n < 2:
        return None
    arr = np.asarray(xs, dtype=float)
    sd = float(arr.std(ddof=1))
    if sd == 0:
        return None
    return float(arr.mean() / (sd / math.sqrt(n)))


def newey_west_tstat(xs: list[float], lag: int) -> Optional[float]:
    """t-stat of the mean with Bartlett-kernel Newey-West long-run variance."""
    n = len(xs)
    if n < 3:
        return None
    arr = np.asarray(xs, dtype=float)
    m = float(arr.mean())
    x = arr - m
    lrv = float(np.dot(x, x)) / n
    for l in range(1, min(int(lag), n - 1) + 1):
        w = 1.0 - l / (lag + 1.0)
        lrv += 2.0 * w * float(np.dot(x[l:], x[:-l])) / n
    if lrv <= 0:
        return None
    return float(m / math.sqrt(lrv / n))


def overlap_lag(horizon_days: int, rebalance_gap_days: float) -> int:
    """NW lag = ceil(horizon / rebalance gap) (>=1)."""
    gap = max(float(rebalance_gap_days), 1.0)
    return max(1, int(math.ceil(horizon_days / gap - 1e-9)))


def non_overlapping_indices(cal_idx: list[int], horizon_days: int) -> list[int]:
    """Greedy subsample of positions so consecutive picks are >= horizon apart.

    cal_idx: trading-calendar index of each (sorted) rebalance date.
    Returns positions into cal_idx.  Deterministic (starts at the first date).
    """
    picked: list[int] = []
    last: Optional[int] = None
    for pos, ci in enumerate(cal_idx):
        if last is None or ci - last >= horizon_days:
            picked.append(pos)
            last = ci
    return picked


def winsorised_mean(xs: list[float], pct: float = WINSOR_PCT) -> Optional[float]:
    if not xs:
        return None
    arr = np.asarray(xs, dtype=float)
    lo, hi = np.percentile(arr, [pct, 100.0 - pct])
    return float(np.clip(arr, lo, hi).mean())


def spread_summary(
    values: list[float], dates: Optional[list[Any]] = None
) -> dict[str, Any]:
    """mean / median / 5%-winsorised mean / worst-3 dates for a spread series."""
    if not values:
        return {"mean": None, "median": None, "winsor_mean": None, "worst3": []}
    ds = dates if dates is not None else list(range(len(values)))
    worst = sorted(zip(values, ds), key=lambda vd: vd[0])[:3]
    return {
        "mean": float(np.mean(values)),
        "median": float(np.median(values)),
        "winsor_mean": winsorised_mean(values),
        "worst3": [{"date": str(d), "spread": float(v)} for v, d in worst],
    }


def paired_delta(
    a_by_date: dict[Any, float], base_by_date: dict[Any, float]
) -> tuple[list[Any], list[float]]:
    """Per-date a - base over the dates both have (sorted)."""
    ds = sorted(set(a_by_date) & set(base_by_date))
    return ds, [a_by_date[d] - base_by_date[d] for d in ds]


def composite_direct(
    price: Optional[float],
    institutional: Optional[float],
    trend: Optional[float],
    *,
    inst_weight: float,
) -> Optional[float]:
    """DIRECT-weight composite (delivery omitted).

    non_inst = (0.35/0.45)*price + (0.10/0.45)*trend
    composite = w*institutional + (1-w)*non_inst
    """
    if price is None or trend is None:
        return None
    if inst_weight > 0 and institutional is None:
        return None
    nb = BASE_PRICE_W + BASE_TREND_W
    non_inst = (BASE_PRICE_W / nb) * price + (BASE_TREND_W / nb) * trend
    if inst_weight <= 0:
        return non_inst
    return inst_weight * institutional + (1.0 - inst_weight) * non_inst  # type: ignore[operator]


def effective_inst_share_if_delivery_omitted(inst_weight: float) -> float:
    """Institutional share of production-style weights after dropping delivery.

    Production: inst=w, remaining (1-w) split price/delivery/trend 35:15:10.
    Dropping delivery and renormalising gives w / (w + (1-w)*45/60).
    """
    other = 1.0 - inst_weight
    nb = BASE_PRICE_W + BASE_TREND_W
    non_deliv = other * nb / (nb + BASE_DELIVERY_W)
    den = inst_weight + non_deliv
    return inst_weight / den if den else 0.0


def complete_case(fields: dict[str, dict[str, Optional[float]]]) -> list[str]:
    """Symbols present with a finite value in EVERY field (the common universe)."""
    if not fields:
        return []
    sets = []
    for d in fields.values():
        sets.append(
            {
                s
                for s, v in d.items()
                if v is not None and not (isinstance(v, float) and math.isnan(v))
            }
        )
    return sorted(set.intersection(*sets))


def neutral_ic(
    scores: dict[str, float], fwd: dict[str, float], sector: dict[str, str]
) -> Optional[float]:
    """Sector-neutral rank IC: demean score and return within sector, then Spearman."""
    keys = [k for k in scores if k in fwd and sector.get(k)]
    groups: dict[str, list[str]] = {}
    for k in keys:
        groups.setdefault(sector[k], []).append(k)
    ds: dict[str, float] = {}
    dr: dict[str, float] = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        ms = float(np.mean([scores[k] for k in members]))
        mr = float(np.mean([fwd[k] for k in members]))
        for k in members:
            ds[k] = scores[k] - ms
            dr[k] = fwd[k] - mr
    return spearman_ic(ds, dr)


def regime_summary(
    series: list[tuple[date, float]], start: date, end: date
) -> dict[str, Any]:
    """Cumulative return and max drawdown of an index over [start, end]."""
    pts = sorted((d, c) for d, c in series if start <= d <= end and c and c > 0)
    if len(pts) < 2:
        return {"available": False}
    closes = np.asarray([c for _, c in pts], dtype=float)
    peak = np.maximum.accumulate(closes)
    dd = closes / peak - 1.0
    return {
        "available": True,
        "start": str(pts[0][0]),
        "end": str(pts[-1][0]),
        "n_points": len(pts),
        "cumulative_return": float(closes[-1] / closes[0] - 1.0),
        "max_drawdown": float(dd.min()),
    }


def filing_as_of(quarter_end: date, lag_days: int = FILING_LAG_DAYS) -> date:
    """Proxy as-of date when a quarter's shareholding is assumed known.

    Real filing dates are not stored; using period-end alone would look ahead.
    """
    return quarter_end + timedelta(days=lag_days)


def available_shareholding_as_of(
    history: list[tuple[date, date, Any]],
    as_of: date,
) -> list[Any]:
    """Return QuarterRow-like rows with filing_as_of <= as_of, oldest→newest.

    history items: (quarter_end, filing_as_of, row)
    """
    return [row for qe, fa, row in history if fa <= as_of]



# ── Channel reconstruction ─────────────────────────────────────────────────


def _ret(close: pd.Series, i: int, lookback: int) -> Optional[float]:
    if i - lookback < 0:
        return None
    base = float(close.iloc[i - lookback])
    if not base or math.isnan(base):
        return None
    return float(close.iloc[i]) / base - 1.0


def _rvol(volume: pd.Series, i: int) -> Optional[float]:
    if i < 21 or volume.empty:
        return None
    today = float(volume.iloc[i])
    avg = float(volume.iloc[i - 20 : i].mean())
    return today / avg if avg else None


def _dist_52w(close: pd.Series, i: int) -> Optional[float]:
    look = min(i, 252)
    if look < 60:
        return None
    window = close.iloc[i - look : i + 1]
    high = float(window.max())
    cur = float(close.iloc[i])
    return cur / high if high else None


def _ema_alignment(close: pd.Series, i: int) -> Optional[float]:
    if i < 50:
        return None
    sub = close.iloc[: i + 1]
    ema20 = float(sub.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(sub.ewm(span=50, adjust=False).mean().iloc[-1])
    if i >= 200:
        ema200 = float(sub.ewm(span=200, adjust=False).mean().iloc[-1])
        if ema20 > ema50 > ema200:
            return 1.0
        if ema20 < ema50 < ema200:
            return 0.0
    if ema20 > ema50:
        return 0.7
    return 0.3


def _breakout(close: pd.Series, i: int) -> Optional[float]:
    if i < 30:
        return None
    cur = float(close.iloc[i])
    last30 = close.iloc[i - 30 : i]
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


def price_and_trend_features(
    close: pd.Series, volume: pd.Series, i: int
) -> dict[str, Optional[float]]:
    return {
        "ret_1m": _ret(close, i, 21),
        "ret_3m": _ret(close, i, 63),
        "ret_6m": _ret(close, i, min(126, i)),
        "ret_1y": _ret(close, i, min(252, i)) if i >= 120 else None,
        "rvol": _rvol(volume, i),
        "dist_52w": _dist_52w(close, i),
        "ema": _ema_alignment(close, i),
        "breakout": _breakout(close, i),
    }


def score_institutional_from_history(
    history_rows: list[QuarterRow],
) -> Optional[float]:
    """Mirror production institutional composite from a PIT history slice."""
    if len(history_rows) < MIN_QUARTERS_FOR_INST:
        return None
    score = InstitutionalScore(symbol="PIT")
    score.fii_trend = _compute_bucket_trend(history_rows, "fii_holding")
    score.dii_trend = _compute_bucket_trend(history_rows, "dii_holding")
    score.promoter_trend = _compute_bucket_trend(history_rows, "promoter_holding")
    score.retail_trend = _compute_bucket_trend(history_rows, "retail_holding")

    score.fii_score = _blend_bucket_score(
        latest_score=_score_change_increase_bullish(score.fii_trend.latest_change),
        cumulative_score=_score_cumulative_increase_bullish(score.fii_trend.cumulative_4q),
        persistence_pts=_persistence_bonus(score.fii_trend.pos_streak, score.fii_trend.neg_streak),
    )
    score.dii_score = _blend_bucket_score(
        latest_score=_score_change_increase_bullish(score.dii_trend.latest_change),
        cumulative_score=_score_cumulative_increase_bullish(score.dii_trend.cumulative_4q),
        persistence_pts=_persistence_bonus(score.dii_trend.pos_streak, score.dii_trend.neg_streak),
    )
    score.promoter_score = _blend_bucket_score(
        latest_score=_score_promoter_change(score.promoter_trend.latest_change),
        cumulative_score=_score_promoter_cumulative(score.promoter_trend.cumulative_4q),
        persistence_pts=_persistence_bonus(
            score.promoter_trend.pos_streak, score.promoter_trend.neg_streak
        ),
    )
    retail_persistence = _persistence_bonus(
        score.retail_trend.neg_streak,
        score.retail_trend.pos_streak,
    )
    score.retail_score = _blend_bucket_score(
        latest_score=_score_retail_change(score.retail_trend.latest_change),
        cumulative_score=_score_retail_cumulative(score.retail_trend.cumulative_4q),
        persistence_pts=retail_persistence,
    )

    from app.services.institutional_momentum import _composite as _inst_composite

    score.institutional_score = _inst_composite(score)
    score.institutional_score = _long_term_fii_dominance(score)
    current = history_rows[-1]
    penalty = _pledged_penalty(
        getattr(current, "pledged_pct", None),
        getattr(current, "pledged_change", None),
    )
    if penalty > 0 and score.institutional_score is not None:
        score.institutional_score = max(0.0, score.institutional_score - penalty)
    return score.institutional_score



# ── Data loading (read-only) ───────────────────────────────────────────────


def _ro_engine(db_path: Path) -> Engine:
    """Open the live SQLite file in true read-only URI mode (no writes)."""
    import sqlite3

    abs_path = db_path.resolve()

    def _creator() -> sqlite3.Connection:
        # mode=ro refuses writes; immutable=1 avoids creating -wal/-shm beside the DB
        return sqlite3.connect(
            f"file:{abs_path}?mode=ro&immutable=1",
            uri=True,
            check_same_thread=False,
        )

    return create_engine(
        "sqlite://",
        creator=_creator,
        future=True,
    )


def _resolve_db_path() -> Path:
    primary = _BACKEND_ROOT / "data" / "portfolio.db"
    fallback = _BACKEND_ROOT / "portfolio.db"
    if primary.exists():
        return primary
    if fallback.exists():
        return fallback
    raise FileNotFoundError(f"No portfolio.db at {primary} or {fallback}")


def load_shareholding(engine: Engine) -> dict[str, list[tuple[date, date, QuarterRow]]]:
    """symbol -> [(quarter_end, filing_as_of, QuarterRow), ...] oldest first."""
    sql = text(
        """
        SELECT symbol, quarter, quarter_end, quarter_label,
               promoter_holding, fii_holding, dii_holding, mutual_fund_holding,
               insurance_holding, government_holding, retail_holding, others_holding,
               pledged_pct, promoter_change, fii_change, dii_change,
               mutual_fund_change, retail_change, insurance_change, pledged_change,
               source, confidence_score
        FROM shareholding_history
        WHERE quarter_end IS NOT NULL
        ORDER BY symbol, quarter_end ASC
        """
    )
    out: dict[str, list[tuple[date, date, QuarterRow]]] = {}
    with engine.connect() as conn:
        for row in conn.execute(sql):
            qe = row.quarter_end
            if isinstance(qe, str):
                qe = date.fromisoformat(qe)
            fa = filing_as_of(qe)
            qr = QuarterRow(
                quarter=row.quarter,
                quarter_label=row.quarter_label,
                quarter_end=qe,
                promoter_holding=row.promoter_holding,
                fii_holding=row.fii_holding,
                dii_holding=row.dii_holding,
                mutual_fund_holding=row.mutual_fund_holding,
                insurance_holding=row.insurance_holding,
                government_holding=row.government_holding,
                retail_holding=row.retail_holding,
                others_holding=row.others_holding,
                pledged_pct=row.pledged_pct,
                source=row.source or "screener",
                confidence_score=float(row.confidence_score or 0.0),
            )
            # pledged_change is not on QuarterRow; stash for penalty via attribute
            setattr(qr, "pledged_change", row.pledged_change)
            out.setdefault(row.symbol.upper(), []).append((qe, fa, qr))
    return out


def load_ohlcv(engine: Engine, symbols: list[str]) -> dict[str, pd.DataFrame]:
    """Adjusted prices: COALESCE(adjusted_close, close) exposed as `close`.

    Non-positive / NULL prices are dropped (counted in LOAD_STATS).
    """
    if not symbols:
        return {}
    frames: dict[str, pd.DataFrame] = {}
    chunk = 200
    with engine.connect() as conn:
        for i in range(0, len(symbols), chunk):
            batch = symbols[i : i + chunk]
            placeholders = ", ".join(f":s{j}" for j in range(len(batch)))
            params = {f"s{j}": s for j, s in enumerate(batch)}
            sql = text(
                f"""
                SELECT symbol, trade_date, COALESCE(adjusted_close, close) AS px, volume
                FROM ohlcv_daily
                WHERE symbol IN ({placeholders})
                ORDER BY symbol, trade_date
                """
            )
            by_sym: dict[str, list] = {}
            for r in conn.execute(sql, params).fetchall():
                LOAD_STATS["rows_seen"] += 1
                if r.px is None or float(r.px) <= 0:
                    LOAD_STATS["dropped_nonpositive_or_null"] += 1
                    continue
                by_sym.setdefault(r.symbol.upper(), []).append(
                    {
                        "trade_date": (
                            date.fromisoformat(r.trade_date)
                            if isinstance(r.trade_date, str)
                            else r.trade_date
                        ),
                        "close": float(r.px),
                        "volume": float(r.volume) if r.volume is not None else 0.0,
                    }
                )
            for sym, recs in by_sym.items():
                df = pd.DataFrame(recs).drop_duplicates("trade_date").sort_values("trade_date")
                frames[sym] = df.set_index("trade_date")
    return frames


LOAD_STATS: dict[str, int] = {"rows_seen": 0, "dropped_nonpositive_or_null": 0}


def audit_data(engine: Engine, sh: dict, ohlcv: dict) -> dict[str, Any]:
    with engine.connect() as conn:
        msh = conn.execute(
            text(
                "SELECT COUNT(*), COUNT(DISTINCT symbol), "
                "MIN(date(created_at)), MAX(date(created_at)) "
                "FROM momentum_score_history"
            )
        ).one()
        deliv = conn.execute(
            text(
                "SELECT COUNT(*), COUNT(DISTINCT symbol), "
                "MIN(trade_date), MAX(trade_date) FROM delivery_daily_metrics"
            )
        ).one()
        ohlcv_span = conn.execute(
            text("SELECT COUNT(DISTINCT symbol), MIN(trade_date), MAX(trade_date) FROM ohlcv_daily")
        ).one()
        sh_span = conn.execute(
            text(
                "SELECT COUNT(*), COUNT(DISTINCT symbol), COUNT(DISTINCT quarter), "
                "MIN(quarter), MAX(quarter), MIN(quarter_end), MAX(quarter_end) "
                "FROM shareholding_history"
            )
        ).one()

    q_per_sym = [len(v) for v in sh.values()]
    usable_inst = sum(1 for v in sh.values() if len(v) >= MIN_QUARTERS_FOR_INST)
    overlap = sorted(set(sh) & set(ohlcv))
    return {
        "shareholding_history": {
            "rows": sh_span[0],
            "symbols": sh_span[1],
            "quarters": sh_span[2],
            "min_quarter": sh_span[3],
            "max_quarter": sh_span[4],
            "min_quarter_end": str(sh_span[5]),
            "max_quarter_end": str(sh_span[6]),
            "median_quarters_per_symbol": float(np.median(q_per_sym)) if q_per_sym else 0,
            "symbols_with_ge_2_quarters": usable_inst,
            "filing_date_column": False,
            "filing_as_of_proxy": f"quarter_end + {FILING_LAG_DAYS}d",
            "fetched_at_note": "Bulk-ingested 2026; NOT usable as PIT as-of",
        },
        "ohlcv_daily": {
            "symbols": ohlcv_span[0],
            "min_trade_date": str(ohlcv_span[1]),
            "max_trade_date": str(ohlcv_span[2]),
            "overlap_with_shareholding": len(overlap),
        },
        "momentum_score_history": {
            "rows": msh[0],
            "symbols": msh[1],
            "min_date": str(msh[2]),
            "max_date": str(msh[3]),
            "usable_for_pit_channels": False,
            "reason": "Only ~May–Sep 2026 snapshots of composite — no historical channel split",
        },
        "delivery_daily_metrics": {
            "rows": deliv[0],
            "symbols": deliv[1],
            "min_trade_date": str(deliv[2]),
            "max_trade_date": str(deliv[3]),
            "usable_for_pit": False,
            "reason": "History starts 2026-03; too short vs institutional quarterly series",
        },
        "components": {
            "price_score": "RECONSTRUCTED from ohlcv_daily cross-sectional percentile ranks",
            "trend_volume_score": "RECONSTRUCTED from ohlcv_daily (rvol/ema/breakout/52w)",
            "institutional_score": "RECONSTRUCTED from shareholding_history with filing lag",
            "delivery_score": "OMITTED — insufficient PIT history",
            "ewma_smoothing_penalties": "OMITTED — no prior score series PIT",
            "benchmark_sector_relative": "OMITTED",
            "prices": "COALESCE(adjusted_close, close); non-positive dropped",
            "load_stats": dict(LOAD_STATS),
        },
    }


# ── Backtest core ──────────────────────────────────────────────────────────


def weight_key(w: float) -> str:
    return f"{int(round(w * 100))}%"


def row_keys(inst_weights: tuple[float, ...]) -> list[str]:
    return [weight_key(w) for w in inst_weights] + [BASELINE_INST_ONLY, BASELINE_PRICE_ONLY]


def row_composite(
    key: str,
    price: Optional[float],
    inst: Optional[float],
    trend: Optional[float],
) -> Optional[float]:
    if key == BASELINE_PRICE_ONLY:
        return price
    if key == BASELINE_INST_ONLY:
        return inst
    return composite_direct(price, inst, trend, inst_weight=float(key.rstrip("%")) / 100.0)


def percentile_ranks(values: dict[str, Optional[float]]) -> dict[str, float]:
    """Cross-sectional percentile (0-100) with AVERAGE ranks for ties."""
    items = {
        s: v
        for s, v in values.items()
        if v is not None and not (isinstance(v, float) and math.isnan(v))
    }
    if not items:
        return {}
    if len(items) == 1:
        return {s: 50.0 for s in items}
    ser = pd.Series(items, dtype=float)
    pct = ser.rank(method="average", pct=True) * 100.0
    return {str(s): float(v) for s, v in pct.items()}


def _bucket_market_caps(mcap: dict[str, float], symbols: list[str]) -> dict[str, str]:
    vals = sorted((mcap[s], s) for s in symbols if mcap.get(s))
    n = len(vals)
    out: dict[str, str] = {}
    for i, (_, s) in enumerate(vals):
        out[s] = "small" if i < n / 3 else ("mid" if i < 2 * n / 3 else "large")
    return out


def run_backtest(
    sh: dict[str, list[tuple[date, date, QuarterRow]]],
    ohlcv: dict[str, pd.DataFrame],
    *,
    inst_weights: tuple[float, ...] = INST_WEIGHTS,
    fwd_horizons: tuple[int, ...] = FWD_HORIZONS,
    rebalance_every: int = REBALANCE_EVERY,
    sector_map: Optional[dict[str, str]] = None,
    mcap_map: Optional[dict[str, float]] = None,
) -> dict[str, Any]:
    symbols = sorted(set(sh) & set(ohlcv))
    sector_map = sector_map or {}
    mcap_map = mcap_map or {}

    # Common trading calendar: dates where enough symbols traded.
    date_counts: dict[date, int] = {}
    for sym in symbols:
        for d in ohlcv[sym].index:
            dd = d.date() if isinstance(d, datetime) else d
            date_counts[dd] = date_counts.get(dd, 0) + 1
    cal = sorted(d for d, c in date_counts.items() if c >= MIN_SYMBOLS_PER_DATE)
    cal_pos = {d: i for i, d in enumerate(cal)}
    max_fwd = max(fwd_horizons)
    if len(cal) < MIN_PRICE_BARS + max_fwd + 5:
        return {
            "insufficient": True,
            "reason": "Not enough overlapping OHLCV calendar for forward horizons",
            "n_calendar_dates": len(cal),
            "results": {},
        }

    last_safe = len(cal) - 1 - max_fwd
    sched_idx = list(range(MIN_PRICE_BARS, last_safe, rebalance_every))
    scheduled = [cal[i] for i in sched_idx]

    # Per-symbol price lookup (adjusted close) + positional index for features.
    sym_idx: dict[str, dict[date, int]] = {}
    px: dict[str, dict[date, float]] = {}
    for sym in symbols:
        idx_dates = [d.date() if isinstance(d, datetime) else d for d in ohlcv[sym].index]
        sym_idx[sym] = {d: i for i, d in enumerate(idx_dates)}
        px[sym] = dict(zip(idx_dates, (float(v) for v in ohlcv[sym]["close"].values)))

    keys = row_keys(inst_weights)
    ic_d: dict[str, dict[int, dict[date, float]]] = {k: {h: {} for h in fwd_horizons} for k in keys}
    sp_d: dict[str, dict[int, dict[date, float]]] = {k: {h: {} for h in fwd_horizons} for k in keys}
    obs: dict[str, dict[int, int]] = {k: {h: 0 for h in fwd_horizons} for k in keys}
    seg_sector: dict[str, dict[date, float]] = {k: {} for k in keys}
    seg_bucket: dict[str, dict[str, dict[date, float]]] = {
        k: {b: {} for b in ("small", "mid", "large")} for k in keys
    }
    bucket_of = _bucket_market_caps(mcap_map, symbols) if mcap_map else {}

    used: list[dict[str, Any]] = []
    used_cal_idx: list[int] = []

    price_w = {"ret_1m": 0.12, "ret_3m": 0.22, "ret_6m": 0.22, "ret_1y": 0.16,
               "rvol": 0.05, "dist_52w": 0.05, "ema": 0.05, "breakout": 0.05}
    pw_sum = sum(price_w.values())
    price_w = {k: v / pw_sum for k, v in price_w.items()}
    trend_keys = ["rvol", "ema", "breakout", "dist_52w"]

    for ci in sched_idx:
        rdate = cal[ci]
        raw_feats: dict[str, dict[str, Optional[float]]] = {}
        inst_scores: dict[str, Optional[float]] = {}
        fwd_map: dict[int, dict[str, Optional[float]]] = {h: {} for h in fwd_horizons}

        for sym in symbols:
            imap = sym_idx[sym]
            i = imap.get(rdate)
            if i is None or i < MIN_PRICE_BARS:
                continue
            df = ohlcv[sym]
            feats = price_and_trend_features(df["close"], df["volume"], i)
            if feats.get("ret_3m") is None:
                continue
            raw_feats[sym] = feats
            inst_scores[sym] = score_institutional_from_history(
                available_shareholding_as_of(sh[sym], rdate)
            )
            c0 = px[sym].get(rdate)
            for h in fwd_horizons:
                c1 = px[sym].get(cal[ci + h])  # actual trading-calendar horizon
                fwd_map[h][sym] = (c1 / c0 - 1.0) if (c0 and c1 and c0 > 0 and c1 > 0) else None

        # Common complete-case universe: same symbols for EVERY weight & horizon.
        fields: dict[str, dict[str, Optional[float]]] = {
            "inst": inst_scores,
            "ret_3m": {s: f["ret_3m"] for s, f in raw_feats.items()},
        }
        for h in fwd_horizons:
            fields[f"fwd{h}"] = fwd_map[h]
        for k in ("ret_1m", "ret_6m", "rvol", "dist_52w", "ema", "breakout"):
            fields[k] = {s: f[k] for s, f in raw_feats.items()}
        universe = complete_case(fields)
        if len(universe) < MIN_SYMBOLS_PER_DATE:
            continue

        ranks = {
            k: percentile_ranks({s: raw_feats[s][k] for s in universe})
            for k in ("ret_1m", "ret_3m", "ret_6m", "ret_1y", "rvol", "dist_52w", "ema", "breakout")
        }
        price_scores: dict[str, Optional[float]] = {}
        trend_scores: dict[str, Optional[float]] = {}
        for sym in universe:
            num = den = 0.0
            for k, w in price_w.items():
                if sym in ranks[k]:
                    num += ranks[k][sym] * w
                    den += w
            price_scores[sym] = num / den if den else None
            tv = [ranks[k][sym] for k in trend_keys if sym in ranks[k]]
            trend_scores[sym] = float(np.mean(tv)) if tv else None

        used.append({"date": str(rdate), "n_symbols": len(universe)})
        used_cal_idx.append(ci)

        sectors_here = {s: sector_map[s] for s in universe if sector_map.get(s)}
        for key in keys:
            comp: dict[str, float] = {}
            for sym in universe:
                c = row_composite(key, price_scores.get(sym), inst_scores.get(sym), trend_scores.get(sym))
                if c is not None:
                    comp[sym] = c
            for h in fwd_horizons:
                fwd = {s: fwd_map[h][s] for s in comp if fwd_map[h].get(s) is not None}
                ic = spearman_ic(comp, fwd)
                sp = quintile_spread(comp, fwd)
                if ic is not None:
                    ic_d[key][h][rdate] = ic
                if sp is not None:
                    sp_d[key][h][rdate] = sp
                obs[key][h] += len(fwd)
            # Segments at the primary horizon (exploratory).
            hp = PRIMARY_HORIZON if PRIMARY_HORIZON in fwd_horizons else max(fwd_horizons)
            fwd_p = {s: fwd_map[hp][s] for s in comp if fwd_map[hp].get(s) is not None}
            if sectors_here:
                nic = neutral_ic(comp, fwd_p, sectors_here)
                if nic is not None:
                    seg_sector[key][rdate] = nic
            if bucket_of:
                for b in ("small", "mid", "large"):
                    bs = {s: comp[s] for s in comp if bucket_of.get(s) == b and s in fwd_p}
                    if len(bs) >= MIN_NAMES_SEGMENT:
                        bic = spearman_ic(bs, {s: fwd_p[s] for s in bs})
                        if bic is not None:
                            seg_bucket[key][b][rdate] = bic

    n_used = len(used)
    gap_td = float(np.median(np.diff(used_cal_idx))) if n_used >= 2 else float(rebalance_every)
    used_dates = [date.fromisoformat(u["date"]) for u in used]

    results: dict[str, Any] = {}
    paired: dict[str, Any] = {}
    base_key = weight_key(0.0)
    for key in keys:
        results[key] = {}
        paired[key] = {}
        for h in fwd_horizons:
            ics_map, sp_map = ic_d[key][h], sp_d[key][h]
            ds = sorted(ics_map)
            ics = [ics_map[d] for d in ds]
            lag = overlap_lag(h, gap_td)
            pos = non_overlapping_indices([cal_pos[d] for d in ds], h)
            no_ics = [ics[p] for p in pos]
            sp_ds = sorted(sp_map)
            sps = [sp_map[d] for d in sp_ds]
            hits = [1.0 if s > 0 else 0.0 for s in sps]
            results[key][f"fwd_{h}d"] = {
                "n_dates": len(ics),
                "n_independent_dates": len(pos),
                "n_obs": obs[key][h],
                "nw_lag": lag,
                "rank_ic_mean": float(np.mean(ics)) if ics else None,
                "ic_t_naive": t_stat(ics),
                "ic_t_newey_west": newey_west_tstat(ics, lag),
                "ic_mean_nonoverlap": float(np.mean(no_ics)) if no_ics else None,
                "ic_t_nonoverlap": t_stat(no_ics),
                "spread": spread_summary(sps, sp_ds),
                "hit_rate": float(np.mean(hits)) if hits else None,
            }
            # Paired improvement vs 0% baseline (per-date IC differences).
            dds, dic = paired_delta(ics_map, ic_d[base_key][h])
            plag = max(2, lag)
            dpos = non_overlapping_indices([cal_pos[d] for d in dds], h)
            dno = [dic[p] for p in dpos]
            paired[key][f"fwd_{h}d"] = {
                "n_dates": len(dic),
                "delta_ic_mean": float(np.mean(dic)) if dic else None,
                "nw_lag": plag,
                "delta_t_newey_west": newey_west_tstat(dic, plag),
                "delta_t_naive": t_stat(dic),
                "delta_t_nonoverlap": t_stat(dno),
                "n_independent_dates": len(dpos),
            }

    # Regime over the usable window (window end includes the longest forward leg).
    window = None
    if used_dates:
        end_idx = min(used_cal_idx[-1] + max_fwd, len(cal) - 1)
        window = (used_dates[0], cal[end_idx])

    seg_out: dict[str, Any] = {
        "label": "exploratory: current classifications introduce look-ahead",
        "horizon": f"fwd_{PRIMARY_HORIZON if PRIMARY_HORIZON in fwd_horizons else max(fwd_horizons)}d",
        "sector_neutral_ic": {},
        "market_cap_bucket_ic": {},
    }
    hp = PRIMARY_HORIZON if PRIMARY_HORIZON in fwd_horizons else max(fwd_horizons)
    lag_p = overlap_lag(hp, gap_td)

    def _seg(m: dict[date, float]) -> dict[str, Any]:
        ds = sorted(m)
        xs = [m[d] for d in ds]
        return {
            "n_dates": len(xs),
            "ic_mean": float(np.mean(xs)) if xs else None,
            "t_newey_west": newey_west_tstat(xs, lag_p),
        }

    for key in keys:
        seg_out["sector_neutral_ic"][key] = _seg(seg_sector[key])
        seg_out["market_cap_bucket_ic"][key] = {b: _seg(seg_bucket[key][b]) for b in ("small", "mid", "large")}

    return {
        "insufficient": n_used < 3,
        "n_calendar_dates": len(cal),
        "n_scheduled_rebalances": len(scheduled),
        "first_scheduled_rebalance": str(scheduled[0]) if scheduled else None,
        "n_rebalance_dates": n_used,
        "n_symbols": len(symbols),
        "used_dates": used,
        "first_rebalance": used[0]["date"] if used else None,
        "last_rebalance": used[-1]["date"] if used else None,
        "rebalance_every_td": rebalance_every,
        "rebalance_gap_td_median": gap_td,
        "filing_lag_days": FILING_LAG_DAYS,
        "inst_weights": keys,
        "common_universe": "complete-case per date: same symbols for all weights/baselines/horizons",
        "effective_inst_share_if_delivery_omitted": {
            weight_key(w): effective_inst_share_if_delivery_omitted(w) for w in inst_weights
        },
        "results": results,
        "paired_vs_0pct": paired,
        "segments": seg_out,
        "regime_window": [str(window[0]), str(window[1])] if window else None,
        "caveats": CAVEATS,
    }


def decide_weight(
    paired_rows: dict[str, dict[str, Any]],
    candidates: list[str],
    *,
    t_crit: float = T_CRIT,
) -> dict[str, Any]:
    """Paired-test decision.

    paired_rows[w] = {"delta_t_newey_west", "delta_ic_mean", "spread_mean"}.
    A weight is supported only if NW t > t_crit AND mean spread > 0.
    recommended_weight = best supported weight (largest delta IC) else None.
    keep_40pct = True only if 40% is supported, else None (inconclusive).
    """
    supported = []
    for w in candidates:
        r = paired_rows.get(w) or {}
        t = r.get("delta_t_newey_west")
        sp = r.get("spread_mean")
        ok = t is not None and sp is not None and t > t_crit and sp > 0
        if ok:
            supported.append((r.get("delta_ic_mean") or 0.0, w))
    recommended = max(supported)[1] if supported else None
    keep_40 = True if any(w == "40%" for _, w in supported) else None
    return {"supported": [w for _, w in sorted(supported, reverse=True)],
            "recommended_weight": recommended, "keep_40pct": keep_40}


def _fmt(v: Optional[float], nd: int = 4) -> str:
    return "n/a" if v is None else f"{v:.{nd}f}"


def conclude(backtest: dict[str, Any], audit: dict[str, Any]) -> dict[str, Any]:
    """Honest conclusion on the live 40% institutional weight (paired test vs 0%)."""
    results = backtest.get("results") or {}
    paired = backtest.get("paired_vs_0pct") or {}
    n_dates = int(backtest.get("n_rebalance_dates") or 0)
    hkey = f"fwd_{PRIMARY_HORIZON}d"
    extra_data_needed = [
        "True shareholding filing/as-of dates (not quarter_end proxies)",
        "Longer shareholding history (>=12 quarters/name) so PIT inst scores exist pre-2023",
        f">=24 independent (non-overlapping) rebalances with forward {hkey} realised, across regimes",
        "Point-in-time delivery_daily_metrics spanning the same window (to restore the 15% channel)",
        "Delisted/merged symbols (survivorship-free universe) and historical sector / market-cap",
        "Persisted production channel splits + EWMA state for a true production-composite backtest",
    ]
    cands = [weight_key(w) for w in INST_WEIGHTS if w > 0]
    n_indep = 0
    for k in ("0%",) + tuple(cands):
        n_indep = max(n_indep, int((paired.get(k, {}).get(hkey) or {}).get("n_independent_dates") or 0))
    # Merge spread means into paired rows for the decision.
    merged: dict[str, dict[str, Any]] = {}
    for k in cands:
        p = dict(paired.get(k, {}).get(hkey) or {})
        p["spread_mean"] = ((results.get(k, {}).get(hkey) or {}).get("spread") or {}).get("mean")
        merged[k] = p
    rows = []
    for k in list(results):
        h = results[k].get(hkey) or {}
        rows.append({"weight": k, "ic_mean": h.get("rank_ic_mean"), "ic_t_newey_west": h.get("ic_t_newey_west"),
                     "spread_mean": (h.get("spread") or {}).get("mean"), "n_dates": h.get("n_dates")})

    if backtest.get("insufficient") or n_indep < MIN_INDEP_DATES or not merged:
        return {
            "conclusive": False,
            "keep_40pct": None,
            "recommended_weight": None,
            "primary_horizon": hkey,
            "summary": (
                "INSUFFICIENT DATA to validate or reject the live 40% institutional weight: "
                f"{n_dates} rebalance dates ({n_indep} independent at {hkey}; need >= {MIN_INDEP_DATES}). "
                "Do NOT change production weights."
            ),
            "paired_rows": merged,
            "extra_data_needed": extra_data_needed,
            "caveats": CAVEATS,
        }

    dec = decide_weight(merged, cands)
    f = merged.get("40%", {})
    if dec["recommended_weight"] is None:
        summary = (
            f"No tested weight beats 0% institutional with statistical support at {hkey} "
            f"(paired NW t > {T_CRIT} and spread > 0 required). "
            f"40%: delta IC {_fmt(f.get('delta_ic_mean'))}, NW t {_fmt(f.get('delta_t_newey_west'), 2)}, "
            f"spread {_fmt(f.get('spread_mean'))}; {n_dates} dates ({n_indep} independent). "
            "40% is not validated; keep_40pct is inconclusive (None). Production weights unchanged."
        )
    else:
        r = merged[dec["recommended_weight"]]
        summary = (
            f"{dec['recommended_weight']} beats the 0% baseline at {hkey} with support "
            f"(delta IC {_fmt(r.get('delta_ic_mean'))}, NW t {_fmt(r.get('delta_t_newey_west'), 2)}, "
            f"spread {_fmt(r.get('spread_mean'))}); "
            + ("40% is supported." if dec["keep_40pct"] else "40% itself is not validated.")
            + f" {n_dates} dates ({n_indep} independent). Still subject to listed caveats."
        )
    return {
        "conclusive": True,
        "keep_40pct": dec["keep_40pct"],
        "recommended_weight": dec["recommended_weight"],
        "supported_weights": dec["supported"],
        "primary_horizon": hkey,
        "summary": summary,
        "paired_rows": merged,
        "rows": rows,
        "extra_data_needed": extra_data_needed,
        "caveats": CAVEATS,
    }


def format_table(backtest: dict[str, Any]) -> str:
    lines = []
    results = backtest.get("results") or {}
    paired = backtest.get("paired_vs_0pct") or {}
    hdr = (
        f"{'row':>15} {'hz':>7} {'IC':>8} {'t_naive':>8} {'t_NW':>7} {'t_nonov':>8} "
        f"{'nInd':>5} {'spr_mean':>9} {'spr_med':>8} {'spr_win':>8} {'hit%':>6} "
        f"{'dIC':>8} {'dt_NW':>7}"
    )
    lines.append(hdr)
    lines.append("-" * len(hdr))
    for wkey in backtest.get("inst_weights") or results.keys():
        for hkey, h in (results.get(wkey) or {}).items():
            sp = h.get("spread") or {}
            p = (paired.get(wkey) or {}).get(hkey) or {}
            hit = h.get("hit_rate")
            lines.append(
                f"{wkey:>15} {hkey:>7} {_fmt(h.get('rank_ic_mean')):>8} "
                f"{_fmt(h.get('ic_t_naive'), 2):>8} {_fmt(h.get('ic_t_newey_west'), 2):>7} "
                f"{_fmt(h.get('ic_t_nonoverlap'), 2):>8} {h.get('n_independent_dates') or 0:>5} "
                f"{_fmt(sp.get('mean')):>9} {_fmt(sp.get('median')):>8} {_fmt(sp.get('winsor_mean')):>8} "
                f"{(_fmt(100 * hit, 1) if hit is not None else 'n/a'):>6} "
                f"{_fmt(p.get('delta_ic_mean')):>8} {_fmt(p.get('delta_t_newey_west'), 2):>7}"
            )
    return "\n".join(lines)


def format_segments(backtest: dict[str, Any]) -> str:
    seg = backtest.get("segments") or {}
    out = [f"SEGMENTS ({seg.get('horizon')}) — {seg.get('label')}"]
    out.append(f"{'row':>15} {'sectorNeutralIC':>16} {'t_NW':>6} {'small':>8} {'mid':>8} {'large':>8}")
    for k, s in (seg.get("sector_neutral_ic") or {}).items():
        b = (seg.get("market_cap_bucket_ic") or {}).get(k) or {}
        out.append(
            f"{k:>15} {_fmt(s.get('ic_mean')):>16} {_fmt(s.get('t_newey_west'), 2):>6} "
            f"{_fmt((b.get('small') or {}).get('ic_mean')):>8} {_fmt((b.get('mid') or {}).get('ic_mean')):>8} "
            f"{_fmt((b.get('large') or {}).get('ic_mean')):>8}"
        )
    return "\n".join(out)


def load_index_series(engine: Engine, symbol: str = "^NSEI") -> list[tuple[date, float]]:
    """Merge every cached range for an index (finer/newer ranges override)."""
    merged: dict[date, float] = {}
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT range_key, data_json, fetched_at FROM index_history_cache WHERE symbol = :s"),
            {"s": symbol},
        ).fetchall()
    for r in sorted(rows, key=lambda r: (str(r.fetched_at), r.range_key)):
        try:
            for p in json.loads(r.data_json):
                merged[date.fromisoformat(p["date"])] = float(p["close"])
        except Exception:
            continue
    return sorted(merged.items())


def load_segment_maps(engine: Engine) -> tuple[dict[str, str], dict[str, float]]:
    """Current sector and market cap (price_cache, overridden by unified snapshot)."""
    sector: dict[str, str] = {}
    mcap: dict[str, float] = {}
    with engine.connect() as conn:
        for tbl in ("price_cache", "stock_unified_snapshot"):
            for r in conn.execute(text(f"SELECT symbol, sector, market_cap FROM {tbl}")):
                s = str(r.symbol).upper()
                if r.sector:
                    sector[s] = str(r.sector)
                if r.market_cap:
                    mcap[s] = float(r.market_cap)
    return sector, mcap


def main() -> int:
    db_path = _resolve_db_path()
    print(f"Opening DB read-only: {db_path}")
    engine = _ro_engine(db_path)
    sh = load_shareholding(engine)
    symbols = sorted(sh.keys())
    ohlcv = load_ohlcv(engine, symbols)
    audit = audit_data(engine, sh, ohlcv)
    sector_map, mcap_map = load_segment_maps(engine)
    print(
        f"Shareholding: {audit['shareholding_history']['symbols']} symbols, "
        f"{audit['shareholding_history']['quarters']} quarters; "
        f"OHLCV overlap: {audit['ohlcv_daily']['overlap_with_shareholding']}"
    )

    backtest = run_backtest(sh, ohlcv, sector_map=sector_map, mcap_map=mcap_map)
    conclusion = conclude(backtest, audit)
    regime = {"available": False}
    if backtest.get("regime_window"):
        a, b = (date.fromisoformat(x) for x in backtest["regime_window"])
        regime = regime_summary(load_index_series(engine), a, b)
        regime["note"] = "^NSEI from index_history_cache (older ranges are weekly-sampled)"
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "spec": "KPI_CALCULATIONS.md §12.4 / Phase 1 gate",
        "production_weights_unchanged": True,
        "live_institutional_weight": 0.40,
        "caveats": CAVEATS,
        "data_audit": audit,
        "methodology": {
            "filing_as_of": f"quarter_end + {FILING_LAG_DAYS} calendar days",
            "candidate_weights": list(INST_WEIGHTS),
            "baselines": [BASELINE_INST_ONLY, BASELINE_PRICE_ONLY],
            "forward_horizons_td": list(FWD_HORIZONS),
            "rebalance_every_td": REBALANCE_EVERY,
            "composite": "w*inst + (1-w)*[(0.35/0.45)*price + (0.10/0.45)*trend]; delivery omitted",
            "prices": "COALESCE(adjusted_close, close); trading-calendar horizons",
            "ties": "average ranks; tie blocks not split at quintile boundaries",
            "universe": "common complete-case symbols per date for all weights",
            "inference": "unit = date; naive t, Newey-West (lag=ceil(h/gap)), non-overlapping t",
            "decision": f"paired delta IC vs 0%, NW t > {T_CRIT} AND mean spread > 0",
        },
        "backtest": {k: v for k, v in backtest.items() if k not in ("results", "caveats")},
        "results": backtest.get("results"),
        "regime_nifty": regime,
        "conclusion": conclusion,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, default=str) + "\n")
    print()
    print("RECONSTRUCTED composite (NOT production): delivery, EWMA smoothing, penalties, and")
    print("benchmark/sector-relative factors omitted; trend included in the 0% row. Direct weights:")
    print("composite = w*inst + (1-w)*[(0.35/0.45)*price + (0.10/0.45)*trend].")
    print(
        f"Used rebalance dates: {backtest.get('n_rebalance_dates')} of "
        f"{backtest.get('n_scheduled_rebalances')} scheduled "
        f"(scheduled first {backtest.get('first_scheduled_rebalance')}, "
        f"used {backtest.get('first_rebalance')} .. {backtest.get('last_rebalance')}); "
        f"common-universe symbols/date: "
        f"{[u['n_symbols'] for u in backtest.get('used_dates', [])]}"
    )
    print()
    print(format_table(backtest))
    print()
    if backtest.get("segments"):
        print(format_segments(backtest))
        print()
    print(f"NIFTY regime over usable window: {regime}")
    print()
    print("CONCLUSION:", conclusion["summary"])
    print(f"Wrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
