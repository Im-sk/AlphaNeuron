"""Sector rotation dashboard — deterministic rolling momentum by sector.

Computes equal-weighted / median session returns, relative strength vs NIFTY,
breadth, RRG-style quadrants, and RS time series. No AI narrative.

===========================================================================
METHODOLOGY (also echoed in API ``methodology``)
===========================================================================

Universe
  All distinct symbols in ``ohlcv_daily`` that resolve to a non-empty sector.
  Sector resolution order (per bare symbol, ``.NS`` / ``.BO`` stripped):
    1. ``stock_unified_snapshot.sector``
    2. ``price_cache.sector`` (SYMBOL.NS / SYMBOL.BO / bare)
  Coverage = (# ohlcv symbols with sector) / (# ohlcv symbols).
  Sectors with member_count < MIN_SECTOR_MEMBERS (3) are excluded from ranks
  but listed under ``thin_sectors``. Sectors with 3 ≤ n < THIN_FLAG (5) are
  included and flagged ``thin_coverage=true``.

Session calendar
  Trading dates = sorted unique dates present in loaded OHLCV for the universe.
  A "session" is one trading date (not a calendar day).

Member return over window W (sessions)
  ret_i(W) = close[t] / close[t−W] − 1
  Requires close[t] and close[t−W] > 0. Missing bars → member omitted for that W.

Sector return (equal-weight)
  mean of available member returns at tip date t.

Sector return (median)
  median of available member returns at tip date t.

NIFTY benchmark
  Daily closes from ``index_history_cache`` for ``^NSEI``, merging range keys
  1Y / 6M / 3M / 1M by date (same approach as regime_detector). Optional live
  ``index_cache`` tip overlay. Benchmark return uses the same W on the
  NIFTY series aligned to the latest overlapping tip date.

Relative strength (RS)
  RS(W) = sector_equal_weight_return(W) − nifty_return(W)
  (excess return over the window; units = fraction, e.g. 0.02 = +2 pp).

Breadth (at tip)
  pct_above_dma20  = share of members with close > SMA(20) of own closes
  pct_above_dma50  = share of members with close > SMA(50)
  pct_positive_W   = share of members with ret_i(W) > 0  (per window)

Ranks
  For each W in windows: rank sectors by RS(W) descending (1 = strongest).
  Rank change Δrank(W) = rank_prev(W) − rank_now(W)
    where rank_prev uses the window ending W sessions earlier
    (positive Δrank = improved / moved up the table).

RRG-style quadrant (primary window = max(windows), default 20)
  X = RS level = RS(primary)
  Y = RS change = RS(primary)_now − RS(primary)_prev
  Leading:    X > 0 and Y > 0
  Weakening:  X > 0 and Y ≤ 0
  Lagging:    X ≤ 0 and Y ≤ 0
  Improving:  X ≤ 0 and Y > 0

RS series (GET .../series)
  For each of the last ``days`` sessions ending at tip: rolling RS(primary)
  = sector_eq_ret(primary) − nifty_ret(primary) at that session.
  Also emits cumulative relative ratio
  (sector_eq_index / nifty_index) normalised to 1.0 at series start.

Optional sector index overlay
  When a known sector→index map hits ``index_history_cache``, the tip return
  of that index over primary W is attached as ``sector_index_return`` (info
  only; ranks still use equal-weight stock basket).
===========================================================================
"""

from __future__ import annotations

import json
import logging
import math
import statistics
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import IndexCache, IndexHistoryCache, OhlcvDaily, PriceCache, StockUnifiedSnapshot
from .symbols import plain_symbol
from .price_math import sma

logger = logging.getLogger(__name__)

NIFTY_SYMBOL = "^NSEI"
DAILY_RANGE_KEYS = ("1Y", "6M", "3M", "1M")

MIN_SECTOR_MEMBERS = 3
THIN_FLAG = 5  # included but flagged when member_count < THIN_FLAG
DEFAULT_WINDOWS: tuple[int, ...] = (5, 10, 20)
SERIES_DAYS_DEFAULT = 60
DMA_FAST = 20
DMA_SLOW = 50
PRIMARY_WINDOW = 20  # RRG / series default when 20 is among windows

# Optional Yahoo/NSE sector → index symbol (used only if history present).
SECTOR_INDEX_MAP: dict[str, str] = {
    "Technology": "^CNXIT",
    "Financial Services": "^NSEBANK",
}

METHODOLOGY: dict[str, Any] = {
    "universe": (
        "ohlcv_daily symbols with sector from stock_unified_snapshot, "
        "else price_cache; bare symbol match"
    ),
    "min_sector_members": MIN_SECTOR_MEMBERS,
    "thin_coverage_below": THIN_FLAG,
    "windows_sessions": list(DEFAULT_WINDOWS),
    "member_return": "close[t]/close[t-W]-1",
    "sector_equal_weight": "mean of member returns",
    "sector_median": "median of member returns",
    "relative_strength": "sector_eq_return(W) - nifty_return(W)",
    "benchmark": f"{NIFTY_SYMBOL} from index_history_cache (merged daily ranges)",
    "breadth": {
        "pct_above_dma20": "share close > SMA(20)",
        "pct_above_dma50": "share close > SMA(50)",
        "pct_positive": "share member return(W) > 0",
    },
    "rank": "by RS(W) descending; delta = rank_prev - rank_now (up = improvement)",
    "rank_prev_window": "RS computed on window ending W sessions earlier",
    "quadrant": {
        "style": "RRG-like",
        "x": "RS(primary_window)",
        "y": "RS_now - RS_prev (primary_window)",
        "Leading": "x>0 and y>0",
        "Weakening": "x>0 and y<=0",
        "Lagging": "x<=0 and y<=0",
        "Improving": "x<=0 and y>0",
    },
    "series": (
        "last N sessions: rolling RS(primary) and cumulative "
        "(sector_eq_index/nifty) normalised to 1 at start"
    ),
    "ai_narrative": False,
}


_plain = plain_symbol


def _safe_div_ret(end: float, start: float) -> Optional[float]:
    if start is None or end is None:
        return None
    if not (math.isfinite(start) and math.isfinite(end)) or start <= 0 or end <= 0:
        return None
    return (end / start) - 1.0


_sma = sma


def _median(vals: list[float]) -> Optional[float]:
    if not vals:
        return None
    return float(statistics.median(vals))


def _mean(vals: list[float]) -> Optional[float]:
    if not vals:
        return None
    return float(sum(vals) / len(vals))


def _parse_windows(windows: Optional[list[int] | tuple[int, ...] | str]) -> list[int]:
    if windows is None:
        return list(DEFAULT_WINDOWS)
    if isinstance(windows, str):
        parts = [p.strip() for p in windows.split(",") if p.strip()]
        out: list[int] = []
        for p in parts:
            try:
                w = int(p)
            except ValueError:
                continue
            if w > 0:
                out.append(w)
        return out or list(DEFAULT_WINDOWS)
    out = [int(w) for w in windows if int(w) > 0]
    return out or list(DEFAULT_WINDOWS)


def _primary_window(windows: list[int]) -> int:
    if PRIMARY_WINDOW in windows:
        return PRIMARY_WINDOW
    return max(windows)


def _quadrant(rs_level: Optional[float], rs_change: Optional[float]) -> Optional[str]:
    if rs_level is None or rs_change is None:
        return None
    pos_x = rs_level > 0
    pos_y = rs_change > 0
    if pos_x and pos_y:
        return "Leading"
    if pos_x and not pos_y:
        return "Weakening"
    if (not pos_x) and (not pos_y):
        return "Lagging"
    return "Improving"


# ---------------------------------------------------------------------------
# Data loaders (read-only)
# ---------------------------------------------------------------------------


def _load_nifty_by_date(db: Session) -> tuple[dict[str, float], list[str], Optional[date]]:
    """Merge NIFTY daily closes → {ISO date: close}. Returns gaps + tip date."""
    gaps: list[str] = []
    by_date: dict[str, float] = {}
    rows = db.scalars(
        select(IndexHistoryCache).where(
            IndexHistoryCache.symbol == NIFTY_SYMBOL,
            IndexHistoryCache.range_key.in_(DAILY_RANGE_KEYS),
        )
    ).all()
    if not rows:
        gaps.append("nifty_index_history_missing")
        return {}, gaps, None

    for row in rows:
        try:
            raw = json.loads(row.data_json or "[]")
        except (TypeError, ValueError):
            continue
        if not isinstance(raw, list):
            continue
        for p in raw:
            if not isinstance(p, dict):
                continue
            d = p.get("date")
            c = p.get("close")
            if d is None or c is None:
                continue
            try:
                by_date[str(d)[:10]] = float(c)
            except (TypeError, ValueError):
                continue

    if not by_date:
        gaps.append("nifty_index_history_empty")
        return {}, gaps, None

    tip = db.scalar(select(IndexCache).where(IndexCache.symbol == NIFTY_SYMBOL))
    if tip is not None and tip.last_price is not None and tip.last_price > 0:
        today_key = (
            tip.fetched_at.date().isoformat()
            if isinstance(tip.fetched_at, datetime)
            else max(by_date.keys())
        )
        if today_key >= max(by_date.keys()):
            by_date[today_key] = float(tip.last_price)

    ordered = sorted(by_date.keys())
    return by_date, gaps, date.fromisoformat(ordered[-1])


def _load_index_by_date(db: Session, symbol: str) -> dict[str, float]:
    by_date: dict[str, float] = {}
    rows = db.scalars(
        select(IndexHistoryCache).where(
            IndexHistoryCache.symbol == symbol,
            IndexHistoryCache.range_key.in_(DAILY_RANGE_KEYS),
        )
    ).all()
    for row in rows:
        try:
            raw = json.loads(row.data_json or "[]")
        except (TypeError, ValueError):
            continue
        if not isinstance(raw, list):
            continue
        for p in raw:
            if not isinstance(p, dict):
                continue
            d, c = p.get("date"), p.get("close")
            if d is None or c is None:
                continue
            try:
                by_date[str(d)[:10]] = float(c)
            except (TypeError, ValueError):
                continue
    return by_date


def resolve_sector_universe(db: Session) -> tuple[dict[str, str], dict[str, Any], list[str]]:
    """Map bare_symbol → sector for ohlcv symbols that have a sector.

    Returns (sector_by_symbol, coverage_meta, data_gaps).
    """
    gaps: list[str] = []

    ohlcv_syms = db.scalars(select(OhlcvDaily.symbol).distinct()).all()
    ohlcv_bare = sorted({_plain(s) for s in ohlcv_syms if s})
    total_ohlcv = len(ohlcv_bare)
    if total_ohlcv == 0:
        gaps.append("ohlcv_daily_empty")
        return {}, {"ohlcv_symbols": 0, "with_sector": 0, "coverage_pct": 0.0}, gaps

    # Prefer unified snapshot sector
    sector_by: dict[str, str] = {}
    source_by: dict[str, str] = {}
    for row in db.scalars(select(StockUnifiedSnapshot)).all():
        bare = _plain(row.symbol)
        sec = (row.sector or "").strip()
        if sec:
            sector_by[bare] = sec
            source_by[bare] = "stock_unified_snapshot"

    # Fallback price_cache
    for row in db.scalars(select(PriceCache)).all():
        bare = _plain(row.symbol)
        if bare in sector_by:
            continue
        sec = (row.sector or "").strip()
        if sec:
            sector_by[bare] = sec
            source_by[bare] = "price_cache"

    # Restrict to ohlcv universe
    out: dict[str, str] = {}
    for bare in ohlcv_bare:
        if bare in sector_by:
            out[bare] = sector_by[bare]

    with_sector = len(out)
    coverage_pct = round(100.0 * with_sector / total_ohlcv, 2) if total_ohlcv else 0.0
    meta = {
        "ohlcv_symbols": total_ohlcv,
        "with_sector": with_sector,
        "coverage_pct": coverage_pct,
        "sector_source_counts": {
            "stock_unified_snapshot": sum(
                1 for s in out if source_by.get(s) == "stock_unified_snapshot"
            ),
            "price_cache": sum(1 for s in out if source_by.get(s) == "price_cache"),
        },
    }
    if with_sector == 0:
        gaps.append("no_symbols_with_sector")
    if coverage_pct < 50:
        gaps.append(f"low_sector_coverage_{coverage_pct:.0f}pct")
    return out, meta, gaps


def _load_closes_by_symbol(
    db: Session,
    symbols: list[str],
    *,
    min_date: Optional[date] = None,
) -> dict[str, list[tuple[date, float]]]:
    """Load ascending (trade_date, close) series per bare symbol from ohlcv_daily."""
    if not symbols:
        return {}
    # ohlcv may store bare or .NS — match both
    keys: set[str] = set()
    for s in symbols:
        keys.add(s)
        keys.add(f"{s}.NS")
        keys.add(f"{s}.BO")

    q = select(
        OhlcvDaily.symbol,
        OhlcvDaily.trade_date,
        OhlcvDaily.close,
    ).where(
        OhlcvDaily.symbol.in_(list(keys)),
        OhlcvDaily.close.isnot(None),
    )
    if min_date is not None:
        q = q.where(OhlcvDaily.trade_date >= min_date)
    q = q.order_by(OhlcvDaily.trade_date.asc())

    by_bare: dict[str, dict[date, float]] = {s: {} for s in symbols}
    for sym, td, close in db.execute(q).all():
        if close is None:
            continue
        try:
            c = float(close)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(c) or c <= 0:
            continue
        bare = _plain(sym)
        if bare not in by_bare:
            continue
        # Prefer later source write if duplicate date: last wins (ordered asc)
        by_bare[bare][td] = c

    return {
        s: sorted(((d, c) for d, c in series.items()), key=lambda x: x[0])
        for s, series in by_bare.items()
        if series
    }


def _align_closes_on_calendar(
    series: list[tuple[date, float]],
    calendar: list[date],
) -> list[Optional[float]]:
    """Map a sparse series onto a shared calendar (None where missing)."""
    lookup = {d: c for d, c in series}
    return [lookup.get(d) for d in calendar]


def _ret_at(
    closes: list[Optional[float]],
    tip_idx: int,
    window: int,
) -> Optional[float]:
    if tip_idx < window:
        return None
    end = closes[tip_idx]
    start = closes[tip_idx - window]
    if end is None or start is None:
        return None
    return _safe_div_ret(end, start)


def _nifty_closes_on_calendar(
    nifty_by_date: dict[str, float],
    calendar: list[date],
) -> list[Optional[float]]:
    return [nifty_by_date.get(d.isoformat()) for d in calendar]


# ---------------------------------------------------------------------------
# Core computations
# ---------------------------------------------------------------------------


def _sector_member_returns(
    member_closes: dict[str, list[Optional[float]]],
    tip_idx: int,
    window: int,
) -> list[float]:
    out: list[float] = []
    for closes in member_closes.values():
        r = _ret_at(closes, tip_idx, window)
        if r is not None:
            out.append(r)
    return out


def _breadth_at(
    member_closes: dict[str, list[Optional[float]]],
    tip_idx: int,
    window: int,
) -> dict[str, Optional[float]]:
    above20 = above50 = pos = 0
    n20 = n50 = npos = 0
    for closes in member_closes.values():
        # densify trailing finite closes up to tip for SMA
        hist: list[float] = []
        for i in range(0, tip_idx + 1):
            v = closes[i]
            if v is not None and math.isfinite(v) and v > 0:
                hist.append(v)
        if not hist:
            continue
        last = hist[-1]
        sma20 = _sma(hist, DMA_FAST)
        if sma20 is not None:
            n20 += 1
            if last > sma20:
                above20 += 1
        sma50 = _sma(hist, DMA_SLOW)
        if sma50 is not None:
            n50 += 1
            if last > sma50:
                above50 += 1
        r = _ret_at(closes, tip_idx, window)
        if r is not None:
            npos += 1
            if r > 0:
                pos += 1

    def _pct(num: int, den: int) -> Optional[float]:
        if den <= 0:
            return None
        return round(100.0 * num / den, 2)

    return {
        "pct_above_dma20": _pct(above20, n20),
        "pct_above_dma50": _pct(above50, n50),
        "pct_positive": _pct(pos, npos),
        "members_with_dma20": n20,
        "members_with_dma50": n50,
        "members_with_return": npos,
    }


def _eq_index_at(
    member_closes: dict[str, list[Optional[float]]],
    tip_idx: int,
    base_idx: int,
) -> Optional[float]:
    """Equal-weight cumulative return index vs base_idx (base = 1.0)."""
    rets: list[float] = []
    for closes in member_closes.values():
        end = closes[tip_idx]
        start = closes[base_idx]
        if end is None or start is None or start <= 0 or end <= 0:
            continue
        rets.append(end / start)
    if not rets:
        return None
    return float(sum(rets) / len(rets))


def build_sector_rotation(
    db: Session,
    *,
    windows: Optional[list[int] | tuple[int, ...] | str] = None,
) -> dict[str, Any]:
    """Full sector rotation snapshot for the tip session.

    Never raises on missing data — returns gaps / empty sectors.
    """
    wins = _parse_windows(windows)
    primary = _primary_window(wins)
    max_w = max(wins)
    # Need tip + previous window + DMA lookback
    lookback_sessions = max(2 * max_w + 5, DMA_SLOW + max_w + 5, 80)

    data_gaps: list[str] = []
    sector_by_sym, coverage, cov_gaps = resolve_sector_universe(db)
    data_gaps.extend(cov_gaps)

    nifty_by_date, nifty_gaps, nifty_tip = _load_nifty_by_date(db)
    data_gaps.extend(nifty_gaps)

    # Group members
    members_by_sector: dict[str, list[str]] = {}
    for sym, sec in sector_by_sym.items():
        members_by_sector.setdefault(sec, []).append(sym)

    thin_excluded: list[dict[str, Any]] = []
    eligible: dict[str, list[str]] = {}
    for sec, mems in sorted(members_by_sector.items()):
        mems_sorted = sorted(mems)
        if len(mems_sorted) < MIN_SECTOR_MEMBERS:
            thin_excluded.append(
                {
                    "sector": sec,
                    "member_count": len(mems_sorted),
                    "members": mems_sorted,
                    "reason": f"below_min_{MIN_SECTOR_MEMBERS}",
                }
            )
        else:
            eligible[sec] = mems_sorted

    if not eligible:
        return {
            "as_of": None,
            "windows": wins,
            "primary_window": primary,
            "sectors": [],
            "thin_sectors": thin_excluded,
            "coverage": coverage,
            "methodology": METHODOLOGY,
            "data_gaps": data_gaps + ["no_eligible_sectors"],
            "meta": {
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "nifty_symbol": NIFTY_SYMBOL,
                "nifty_tip": nifty_tip.isoformat() if nifty_tip else None,
                "ai_narrative": False,
            },
        }

    all_syms = sorted({s for mems in eligible.values() for s in mems})
    closes_raw = _load_closes_by_symbol(db, all_syms)

    # Shared calendar from union of member dates (recent lookback)
    all_dates: set[date] = set()
    for series in closes_raw.values():
        for d, _ in series[-lookback_sessions * 2 :]:
            all_dates.add(d)
    calendar = sorted(all_dates)
    if len(calendar) < max_w + 2:
        data_gaps.append("insufficient_ohlcv_history")
        return {
            "as_of": calendar[-1].isoformat() if calendar else None,
            "windows": wins,
            "primary_window": primary,
            "sectors": [],
            "thin_sectors": thin_excluded,
            "coverage": coverage,
            "methodology": METHODOLOGY,
            "data_gaps": data_gaps,
            "meta": {
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "nifty_symbol": NIFTY_SYMBOL,
                "nifty_tip": nifty_tip.isoformat() if nifty_tip else None,
                "ai_narrative": False,
            },
        }

    # Trim to lookback
    calendar = calendar[-lookback_sessions:]
    tip_idx = len(calendar) - 1
    as_of = calendar[tip_idx]

    # Align member closes
    aligned: dict[str, list[Optional[float]]] = {
        s: _align_closes_on_calendar(closes_raw.get(s, []), calendar) for s in all_syms
    }
    nifty_aligned = _nifty_closes_on_calendar(nifty_by_date, calendar)

    # Optional sector index caches
    sector_index_cache: dict[str, dict[str, float]] = {}
    for sec, idx_sym in SECTOR_INDEX_MAP.items():
        if sec in eligible:
            sector_index_cache[sec] = _load_index_by_date(db, idx_sym)

    # Per sector / window metrics at tip and prev tip
    # sector -> window -> {eq, med, rs, n_members, breadth...}
    now_metrics: dict[str, dict[int, dict[str, Any]]] = {}
    prev_rs: dict[str, dict[int, Optional[float]]] = {}

    for sec, mems in eligible.items():
        mcloses = {s: aligned[s] for s in mems if s in aligned}
        now_metrics[sec] = {}
        prev_rs[sec] = {}
        for w in wins:
            rets = _sector_member_returns(mcloses, tip_idx, w)
            eq = _mean(rets)
            med = _median(rets)
            n_ret = len(rets)
            nifty_r = _ret_at(nifty_aligned, tip_idx, w)
            rs = None if eq is None or nifty_r is None else eq - nifty_r
            breadth = _breadth_at(mcloses, tip_idx, w)
            now_metrics[sec][w] = {
                "equal_weight_return": eq,
                "median_return": med,
                "nifty_return": nifty_r,
                "rs": rs,
                "n_members_returning": n_ret,
                "breadth": breadth,
            }
            # Previous window end = tip_idx - w
            prev_tip = tip_idx - w
            if prev_tip >= w:
                prets = _sector_member_returns(mcloses, prev_tip, w)
                peq = _mean(prets)
                pn = _ret_at(nifty_aligned, prev_tip, w)
                prev_rs[sec][w] = (
                    None if peq is None or pn is None else peq - pn
                )
            else:
                prev_rs[sec][w] = None

    # Ranks now and prev
    ranks_now: dict[int, dict[str, int]] = {}
    ranks_prev: dict[int, dict[str, int]] = {}
    for w in wins:
        scored = [
            (sec, now_metrics[sec][w]["rs"])
            for sec in eligible
            if now_metrics[sec][w]["rs"] is not None
        ]
        scored.sort(key=lambda x: x[1], reverse=True)
        ranks_now[w] = {sec: i + 1 for i, (sec, _) in enumerate(scored)}

        scored_p = [
            (sec, prev_rs[sec][w])
            for sec in eligible
            if prev_rs[sec].get(w) is not None
        ]
        scored_p.sort(key=lambda x: x[1], reverse=True)
        ranks_prev[w] = {sec: i + 1 for i, (sec, _) in enumerate(scored_p)}

    sectors_out: list[dict[str, Any]] = []
    for sec, mems in eligible.items():
        thin = len(mems) < THIN_FLAG
        window_rows: dict[str, Any] = {}
        for w in wins:
            m = now_metrics[sec][w]
            r_now = ranks_now[w].get(sec)
            r_prev = ranks_prev[w].get(sec)
            delta = None if r_now is None or r_prev is None else r_prev - r_now
            window_rows[str(w)] = {
                "equal_weight_return": _round(m["equal_weight_return"]),
                "median_return": _round(m["median_return"]),
                "nifty_return": _round(m["nifty_return"]),
                "rs": _round(m["rs"]),
                "rs_prev": _round(prev_rs[sec].get(w)),
                "rank": r_now,
                "rank_prev": r_prev,
                "rank_change": delta,
                "n_members_returning": m["n_members_returning"],
                "breadth": {
                    "pct_above_dma20": m["breadth"]["pct_above_dma20"],
                    "pct_above_dma50": m["breadth"]["pct_above_dma50"],
                    "pct_positive": m["breadth"]["pct_positive"],
                },
            }

        p_now = now_metrics[sec][primary]["rs"]
        p_prev = prev_rs[sec].get(primary)
        rs_change = None if p_now is None or p_prev is None else p_now - p_prev
        quad = _quadrant(p_now, rs_change)

        idx_ret = None
        idx_sym = SECTOR_INDEX_MAP.get(sec)
        if idx_sym and sec in sector_index_cache:
            idx_aligned = _nifty_closes_on_calendar(sector_index_cache[sec], calendar)
            idx_ret = _round(_ret_at(idx_aligned, tip_idx, primary))

        sectors_out.append(
            {
                "sector": sec,
                "member_count": len(mems),
                "members": mems,
                "thin_coverage": thin,
                "windows": window_rows,
                "rs_level": _round(p_now),
                "rs_change": _round(rs_change),
                "quadrant": quad,
                "primary_window": primary,
                "sector_index_symbol": idx_sym,
                "sector_index_return": idx_ret,
            }
        )

    # Sort by primary RS rank then name
    sectors_out.sort(
        key=lambda r: (
            r["windows"].get(str(primary), {}).get("rank") or 999,
            r["sector"],
        )
    )

    return {
        "as_of": as_of.isoformat(),
        "windows": wins,
        "primary_window": primary,
        "sectors": sectors_out,
        "thin_sectors": thin_excluded,
        "coverage": coverage,
        "methodology": METHODOLOGY,
        "data_gaps": data_gaps,
        "meta": {
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "nifty_symbol": NIFTY_SYMBOL,
            "nifty_tip": nifty_tip.isoformat() if nifty_tip else None,
            "calendar_sessions": len(calendar),
            "eligible_sectors": len(sectors_out),
            "ai_narrative": False,
        },
    }


def build_sector_rotation_series(
    db: Session,
    *,
    sector: str,
    days: int = SERIES_DAYS_DEFAULT,
    window: Optional[int] = None,
) -> dict[str, Any]:
    """RS time series for one sector over the last ``days`` sessions."""
    sector = (sector or "").strip()
    days = max(5, min(int(days or SERIES_DAYS_DEFAULT), 252))
    primary = int(window) if window and int(window) > 0 else PRIMARY_WINDOW
    data_gaps: list[str] = []

    sector_by_sym, coverage, cov_gaps = resolve_sector_universe(db)
    data_gaps.extend(cov_gaps)

    members = sorted(s for s, sec in sector_by_sym.items() if sec == sector)
    if len(members) < MIN_SECTOR_MEMBERS:
        data_gaps.append("sector_below_min_members")
        return {
            "sector": sector,
            "days": days,
            "window": primary,
            "points": [],
            "member_count": len(members),
            "members": members,
            "coverage": coverage,
            "methodology": METHODOLOGY,
            "data_gaps": data_gaps,
            "meta": {
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "ai_narrative": False,
            },
        }

    nifty_by_date, nifty_gaps, nifty_tip = _load_nifty_by_date(db)
    data_gaps.extend(nifty_gaps)

    lookback = days + primary + DMA_SLOW + 10
    closes_raw = _load_closes_by_symbol(db, members)
    all_dates: set[date] = set()
    for series in closes_raw.values():
        for d, _ in series:
            all_dates.add(d)
    calendar = sorted(all_dates)
    if len(calendar) < primary + 2:
        data_gaps.append("insufficient_ohlcv_history")
        return {
            "sector": sector,
            "days": days,
            "window": primary,
            "points": [],
            "member_count": len(members),
            "members": members,
            "coverage": coverage,
            "methodology": METHODOLOGY,
            "data_gaps": data_gaps,
            "meta": {
                "computed_at": datetime.now(timezone.utc).isoformat(),
                "nifty_tip": nifty_tip.isoformat() if nifty_tip else None,
                "ai_narrative": False,
            },
        }

    calendar = calendar[-(lookback):]
    aligned = {
        s: _align_closes_on_calendar(closes_raw.get(s, []), calendar) for s in members
    }
    nifty_aligned = _nifty_closes_on_calendar(nifty_by_date, calendar)

    tip_idx = len(calendar) - 1
    start_idx = max(primary, tip_idx - days + 1)
    base_idx = start_idx

    points: list[dict[str, Any]] = []
    for i in range(start_idx, tip_idx + 1):
        rets = _sector_member_returns(aligned, i, primary)
        eq = _mean(rets)
        nifty_r = _ret_at(nifty_aligned, i, primary)
        rs = None if eq is None or nifty_r is None else eq - nifty_r
        eq_idx = _eq_index_at(aligned, i, base_idx)
        n_end = nifty_aligned[i]
        n_base = nifty_aligned[base_idx]
        nifty_idx = _safe_div_ret(n_end, n_base)
        # convert ret to index level: 1 + ret
        nifty_level = None if nifty_idx is None else 1.0 + nifty_idx
        rel_ratio = None
        if eq_idx is not None and nifty_level is not None and nifty_level > 0:
            rel_ratio = eq_idx / nifty_level
        points.append(
            {
                "date": calendar[i].isoformat(),
                "rs": _round(rs),
                "sector_eq_return": _round(eq),
                "nifty_return": _round(nifty_r),
                "sector_index": _round(eq_idx),
                "nifty_index": _round(nifty_level),
                "relative_ratio": _round(rel_ratio),
            }
        )

    return {
        "sector": sector,
        "days": days,
        "window": primary,
        "as_of": calendar[tip_idx].isoformat(),
        "points": points,
        "member_count": len(members),
        "members": members,
        "thin_coverage": len(members) < THIN_FLAG,
        "coverage": coverage,
        "methodology": METHODOLOGY,
        "data_gaps": data_gaps,
        "meta": {
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "nifty_symbol": NIFTY_SYMBOL,
            "nifty_tip": nifty_tip.isoformat() if nifty_tip else None,
            "ai_narrative": False,
        },
    }


def _round(v: Optional[float], nd: int = 6) -> Optional[float]:
    if v is None or not math.isfinite(v):
        return None
    return round(float(v), nd)
