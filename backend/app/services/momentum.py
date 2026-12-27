"""Momentum scoring — ranks, balanced composite, optional regime weight tilts.

===========================================================================
§12.5 Sector relative rank (``rank_sector``) — always on
===========================================================================
Ranks each focal symbol's 3M return against an **expanded sector peer set**
drawn from the DB (read-only peer discovery; does not persist peers):

  1. ``stock_momentum`` (sector + return_3m)
  2. ``stock_unified_snapshot`` (sector + return_3m) for symbols not in (1)
  3. ``price_cache`` sector map + ``ohlcv_daily`` 3M return for remaining
     symbols that have a known sector but no cached return_3m

Other percentile ranks (``rank_1m`` … ``rank_benchmark``) stay scoped to the
``stock_momentum`` universe only — only ``rank_sector`` uses the expanded
peer set.

``SECTOR_PEER_MIN`` (=5): when fewer than 5 peers in the sector have a
usable 3M return, ``rank_sector`` **falls back to ``rank_benchmark``**
(benchmark-relative 3M percentile). Lone / thin sectors therefore no longer
collapse to the trivial mid-rank 50 / coarse 0–100 ladders.

===========================================================================
§12.6 Regime-driven composite / price-factor weights — flag gated
===========================================================================
Env ``MOMENTUM_REGIME_WEIGHTS`` (default **false** / off). When off, live
scores use the static Balanced weights below (unchanged vs pre-regime).

When on, ``detect_regime(db)`` (Risk-On / Neutral / Risk-Off) tilts weights.
Tilts are absolute deltas applied to the base weights, then **renormalised**
over factors that still have data. Neutral applies zero deltas.

Base **price-factor** weights (sum 1.0):
  rank_1m 0.12 · rank_3m 0.22 · rank_6m 0.22 · rank_1y 0.16 ·
  rank_rvol 0.05 · rank_52w 0.05 · rank_ema 0.05 ·
  rank_benchmark 0.08 · rank_sector 0.05

Base **composite** channel weights (sum 1.0):
  price 0.35 · institutional 0.40 · delivery 0.15 · trend_volume 0.10

Risk-On deltas (favour short-horizon price / participation):
  price factors:  rank_1m +0.04, rank_3m +0.03, rank_rvol +0.02,
                  rank_1y −0.03, rank_6m −0.01, rank_benchmark −0.03,
                  rank_ema −0.02  (rank_52w / rank_sector unchanged)
  composite:      price +0.05, institutional −0.03, delivery −0.01,
                  trend_volume −0.01

Risk-Off deltas (favour benchmark-relative / quality / trend stability):
  price factors:  rank_1m −0.04, rank_3m −0.03, rank_rvol −0.02,
                  rank_1y +0.02, rank_benchmark +0.04, rank_ema +0.02,
                  rank_sector +0.01  (rank_6m / rank_52w unchanged)
  composite:      price −0.05, institutional +0.02, delivery +0.02,
                  trend_volume +0.01

Risk-Off / On rationale: institutional + delivery proxy quality/flow;
trend_volume embeds EMA/52W stability; benchmark + sector are relative
anchors; short-horizon 1M/3M/RVOL are de-emphasised in Risk-Off.
===========================================================================
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal

from ..models import (
    StockFundamentals,
    DeliveryDailyMetric,
    DeliveryMetric,
    Holding,
    InstitutionalMomentum,
    MomentumScoreHistory,
    OhlcvDaily,
    PriceCache,
    ReratingKpi,
    StockMomentum,
    StockUnifiedSnapshot,
    WatchlistItem,
)
from ..schemas.common import WatchlistMetric
from .fundamental_score import compute_fundamental_scores
from .fundamentals import get_fundamentals
from .institutional_momentum import parse_signals_payload, score_institutional
from .market_calendar import IST, current_session_date
from .market_data import get_daily_ohlcv
from .shareholding import get_shareholding
from .yfinance_client import get_quotes, to_yf_symbol
from .symbols import plain_symbol
from .price_math import ema_series, percentile_ranks, rsi_wilder
from .background_refresh import BackgroundRefresh

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

# §12.5 — minimum sector peers with a 3M return before rank_sector is trusted.
SECTOR_PEER_MIN = 5

# §12.6 — static Balanced weights (flag off) and documented regime tilts.
PRICE_FACTOR_WEIGHTS_BASE: dict[str, float] = {
    "rank_1m": 0.12,
    "rank_3m": 0.22,
    "rank_6m": 0.22,
    "rank_1y": 0.16,
    "rank_rvol": 0.05,
    "rank_52w": 0.05,
    "rank_ema": 0.05,
    "rank_benchmark": 0.08,
    "rank_sector": 0.05,
}
COMPOSITE_WEIGHTS_BASE: dict[str, float] = {
    "price": 0.35,
    "institutional": 0.40,
    "delivery": 0.15,
    "trend_volume": 0.10,
}
REGIME_PRICE_TILTS: dict[str, dict[str, float]] = {
    "Risk-On": {
        "rank_1m": 0.04,
        "rank_3m": 0.03,
        "rank_rvol": 0.02,
        "rank_1y": -0.03,
        "rank_6m": -0.01,
        "rank_benchmark": -0.03,
        "rank_ema": -0.02,
    },
    "Risk-Off": {
        "rank_1m": -0.04,
        "rank_3m": -0.03,
        "rank_rvol": -0.02,
        "rank_1y": 0.02,
        "rank_benchmark": 0.04,
        "rank_ema": 0.02,
        "rank_sector": 0.01,
    },
    "Neutral": {},
}
REGIME_COMPOSITE_TILTS: dict[str, dict[str, float]] = {
    "Risk-On": {
        "price": 0.05,
        "institutional": -0.03,
        "delivery": -0.01,
        "trend_volume": -0.01,
    },
    "Risk-Off": {
        "price": -0.05,
        "institutional": 0.02,
        "delivery": 0.02,
        "trend_volume": 0.01,
    },
    "Neutral": {},
}


def _regime_weights_enabled() -> bool:
    """Kill-switch for §12.6 — default OFF so live scores stay static."""
    raw = (os.getenv("MOMENTUM_REGIME_WEIGHTS") or "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _renorm_weights(weights: dict[str, float]) -> dict[str, float]:
    cleaned = {k: max(float(v), 0.0) for k, v in weights.items()}
    total = sum(cleaned.values())
    if total <= 0:
        n = len(cleaned) or 1
        return {k: 1.0 / n for k in cleaned}
    return {k: v / total for k, v in cleaned.items()}


def _weights_for_regime(regime: str) -> tuple[dict[str, float], dict[str, float]]:
    """Return (price_factor_weights, composite_weights) for a regime label."""
    price = dict(PRICE_FACTOR_WEIGHTS_BASE)
    for k, delta in REGIME_PRICE_TILTS.get(regime, {}).items():
        price[k] = price.get(k, 0.0) + delta
    comp = dict(COMPOSITE_WEIGHTS_BASE)
    for k, delta in REGIME_COMPOSITE_TILTS.get(regime, {}).items():
        comp[k] = comp.get(k, 0.0) + delta
    return _renorm_weights(price), _renorm_weights(comp)


@dataclass
class RawMomentum:
    symbol: str
    yahoo_symbol: str
    last_price: Optional[float]
    previous_close: Optional[float]
    day_change: Optional[float]
    day_change_pct: Optional[float]
    volume: Optional[float]
    volume_1w_avg: Optional[float]
    volume_1m_avg: Optional[float]
    volume_3m_avg: Optional[float]
    delivery_pct: Optional[float]
    rsi: Optional[float]
    return_1w_pct: Optional[float]
    return_1m_pct: Optional[float]
    return_3m_pct: Optional[float]
    return_6m_pct: Optional[float]
    return_1y_pct: Optional[float]
    relative_volume: Optional[float]
    benchmark_relative_3m: Optional[float]
    sector: Optional[str]
    delivery_participation: Optional[float]
    distance_from_52w_high: Optional[float]
    ema_alignment: Optional[float]
    breakout_strength: Optional[float]
    volatility_3m: Optional[float]
    drawdown_from_52w_high: Optional[float]
    # % gain from trailing ~1Y low close to last (recovery vs euphoria context).
    return_from_52w_low_pct: Optional[float]
    # % gain from trailing ~26W (126-session) low close to last.
    return_from_26w_low_pct: Optional[float]
    # Min of last 252 completed daily closes (symmetric to prior_52w_high_completed).
    prior_52w_low_completed: Optional[float]
    # Min of last 126 completed daily closes (26-week low display anchor).
    prior_26w_low_completed: Optional[float]
    # 52W breakout / continuation (see wiki §5 — user thesis; used by decision signal).
    sessions_near_52w_high: Optional[int]
    pullback_from_local_peak_60d_pct: Optional[float]
    max_drawdown_vs_trailing_52w_high_126d_pct: Optional[float]
    """Max of last 252 **completed** daily closes (excludes today’s in-progress bar)."""
    prior_52w_high_completed: Optional[float]
    avg_volume_1m: Optional[float]
    trend_3m: list[float]
    ema_220_price: Optional[float]
    high_vol_days_30d: Optional[int]
    high_vol_days_20d: Optional[int]
    high_vol_days_10d: Optional[int]
    ema_50_price: Optional[float]
    # Breakout pivot (see _pivot_features) — used by the Breakout scanner (scanner_rank.py).
    pct_vs_pivot: Optional[float] = None
    pivot_age_sessions: Optional[int] = None
    pivot_base_depth_pct: Optional[float] = None
    sessions_above_pivot: Optional[int] = None
    ema_20_price: Optional[float] = None  # In Trend "buy zone" anchor
    # Consolidation / long-term support (stock badges, In Trend zones)
    range_25d_pct: Optional[float] = None         # (max close / min close − 1) over 25 sessions
    ema_220_slope_20d_pct: Optional[float] = None  # EMA220 change over 20 sessions, %
    support_level: Optional[float] = None          # repeated-bounce level (_support_features)
    support_touches: Optional[int] = None
    pct_above_support: Optional[float] = None
    support_last_touch_sessions: Optional[int] = None


def _clean_symbols(symbols: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in symbols:
        s = (raw or "").strip().upper()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _fresh(dt: Optional[datetime]) -> bool:
    if dt is None:
        return False
    t = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() < settings.momentum_cache_ttl_seconds


def _reference_closes(close: pd.Series) -> pd.Series:
    """Historical closes used as reference points.

    Use actual trading-session rows returned by the data provider. If today's
    in-progress candle is present, exclude it because period return formulas use
    current LTP vs the Nth previous completed trading-session close.
    """
    if close.empty:
        return close
    s = close.dropna().sort_index()
    today_ist = pd.Timestamp(datetime.now(IST).date())
    return s[s.index < today_ist]


def _pct_return_from_current(
    close: pd.Series,
    current_price: Optional[float],
    lookback: int,
    *,
    symbol: str,
    label: str,
) -> Optional[float]:
    refs = _reference_closes(close)
    if current_price is None or len(refs) < lookback:
        logger.debug(
            "Momentum return unavailable: symbol=%s window=%s sessions=%d required=%d",
            symbol,
            label,
            len(refs),
            lookback,
        )
        return None
    base = float(refs.iloc[-lookback])
    last = float(current_price)
    if base == 0:
        return None
    return (last - base) / base


def _rsi(close: pd.Series, period: int = 14) -> Optional[float]:
    """Wilder RSI (matches Kite / TradingView) — see price_math.rsi_wilder."""
    return rsi_wilder(close.dropna().tolist(), period)


def _last_ema(closes: list[float], period: int) -> Optional[float]:
    """Latest EMA value (SMA-seeded, same as charts) — see price_math.ema_series."""
    return ema_series(closes, period)[-1] if closes else None


def _ema_alignment(close: pd.Series) -> Optional[float]:
    if len(close) < 50:
        return None
    closes = close.tolist()
    ema20 = _last_ema(closes, 20)
    ema50 = _last_ema(closes, 50)
    if len(close) >= 200:
        ema200 = _last_ema(closes, 200)
        if ema20 > ema50 > ema200:
            return 1.0
        if ema20 < ema50 < ema200:
            return 0.0
    if ema20 > ema50:
        return 0.7
    if ema20 < ema50:
        return 0.3
    return 0.0


def _streak_sessions_at_or_above_trailing_52w(
    closes: list[float], *, high_ratio: float = 0.998
) -> int:
    """Count consecutive sessions from the end where close >= high_ratio * trailing 252d high."""
    n = len(closes)
    if n < 2:
        return 0
    streak = 0
    for e in range(n - 1, -1, -1):
        start = max(0, e - 251)
        seg = closes[start : e + 1]
        hi = max(seg)
        if hi <= 0:
            break
        if closes[e] < high_ratio * hi - 1e-12:
            break
        streak += 1
    return streak


def _pullback_from_peak_last_window_pct(ref_vals: list[float], window: int = 60) -> Optional[float]:
    """(Peak − trough after peak) / peak in the last `window` completed closes, %."""
    if len(ref_vals) < 15:
        return None
    w = ref_vals[-window:] if len(ref_vals) >= window else ref_vals[-20:]
    if len(w) < 10:
        return None
    imax = max(range(len(w)), key=lambda k: w[k])
    peak = float(w[imax])
    trough = min(w[imax:])
    if peak <= 0:
        return None
    return (peak - trough) / peak * 100.0


def _max_drawdown_vs_trailing_52w_high_pct(
    closes: list[float], tail_sessions: int = 126
) -> Optional[float]:
    """Max over recent sessions of (1 − close / that day's trailing 252d high) × 100."""
    n = len(closes)
    if n < 252:
        return None
    worst = 0.0
    start_j = max(251, n - tail_sessions)
    for j in range(start_j, n):
        start = max(0, j - 251)
        hi = max(closes[start : j + 1])
        if hi <= 0:
            continue
        dd = (1.0 - closes[j] / hi) * 100.0
        if dd > worst:
            worst = dd
    return worst if worst > 0.5 else None


def _breakout_panel_features(
    reference_close: pd.Series, last: Optional[float]
) -> tuple[Optional[int], Optional[float], Optional[float]]:
    """Streak includes `last` as the final print; pullback / max-dd use completed bars only.

    Pullback excludes the recent high-streak tail so a multi-day pin at new highs
    does not collapse peak-to-trough to ~0%.
    """
    if reference_close.empty or last is None:
        return None, None, None
    ref_list = [float(x) for x in reference_close.tolist()]
    if len(ref_list) < 252:
        return None, None, None
    combined = ref_list + [float(last)]
    streak = _streak_sessions_at_or_above_trailing_52w(combined, high_ratio=0.998)
    trim_tail = max(0, min(len(ref_list), max(0, streak - 1)))
    trimmed = ref_list[: len(ref_list) - trim_tail] if trim_tail else ref_list
    pull = _pullback_from_peak_last_window_pct(trimmed, window=60)
    dd126 = _max_drawdown_vs_trailing_52w_high_pct(ref_list, tail_sessions=126)
    return streak, pull, dd126


PIVOT_EXCLUDE_RECENT = 10  # pivot = highest close of the prior year, excluding the last 2 weeks


def _pivot_features(
    reference_close: pd.Series, last: Optional[float]
) -> tuple[Optional[float], Optional[int], Optional[float], Optional[int]]:
    """Breakout pivot = highest completed close in sessions [-252, -10).

    Returns (pct_vs_pivot, pivot_age_sessions, base_depth_pct, sessions_above_pivot):
    - pct_vs_pivot: last vs pivot in % (negative = still below the old high)
    - pivot_age_sessions: sessions since the pivot close (≥ 10 by construction)
    - base_depth_pct: deepest pullback from the pivot since it was set (base / consolidation depth)
    - sessions_above_pivot: consecutive latest closes (incl. live) above the pivot; 0 if below
    """
    vals = [float(v) for v in reference_close.dropna().tolist()]
    if last is None or len(vals) < 60:
        return None, None, None, None
    win = vals[-252:-PIVOT_EXCLUDE_RECENT]
    if not win:
        return None, None, None, None
    pivot = max(win)
    if pivot <= 0:
        return None, None, None, None
    start = len(vals) - len(vals[-252:])
    idx = start + win.index(pivot)
    age = len(vals) - 1 - idx
    after = vals[idx + 1:] + [float(last)]
    depth = (1.0 - min(after) / pivot) * 100.0 if after else 0.0
    series = vals[idx + 1:] + ([float(last)] if abs(vals[-1] - float(last)) > 1e-9 else [])
    above = 0
    for x in reversed(series):
        if x > pivot:
            above += 1
        else:
            break
    return (float(last) / pivot - 1.0) * 100.0, age, max(0.0, depth), above


SUPPORT_LOOKBACK = 180   # sessions scanned for swing lows
SUPPORT_SWING = 5        # a swing low is the lowest close within ±5 sessions
SUPPORT_BAND = 3.0       # lows within ±3 % count as the same level
SUPPORT_MIN_GAP = 8      # touches at least 8 sessions apart


def _support_features(
    reference_close: pd.Series, last: Optional[float]
) -> tuple[Optional[float], Optional[int], Optional[float], Optional[int]]:
    """Repeated-bounce support ("multiple same-level lows").

    Returns (support_level, touches, pct_above_support, sessions_since_last_touch) for the
    best-tested level at or below the current price (within 12 %). A level counts as broken
    (ignored) if a later close went more than 3 % below it.
    """
    vals = [float(v) for v in reference_close.dropna().tolist()][-SUPPORT_LOOKBACK:]
    if last is None or len(vals) < 40:
        return None, None, None, None
    n, w = len(vals), SUPPORT_SWING
    swings = [i for i in range(w, n - w) if vals[i] == min(vals[i - w:i + w + 1])]
    # the current leg may be forming a low right now: include the latest local minimum
    tail = vals[-w:]
    j = n - w + tail.index(min(tail))
    if vals[j] <= min(vals[max(0, j - w):]) and j not in swings:
        swings.append(j)
    best: tuple[Optional[float], int, int] = (None, 0, 0)
    for i in swings:
        lvl = vals[i]
        if not (0 < lvl <= float(last) * 1.0 and (float(last) / lvl - 1) * 100 <= 12):
            continue
        touches = [k for k in swings if abs(vals[k] / lvl - 1) * 100 <= SUPPORT_BAND]
        spaced: list[int] = []
        for k in sorted(touches):
            if not spaced or k - spaced[-1] >= SUPPORT_MIN_GAP:
                spaced.append(k)
        if len(spaced) < 2:
            continue
        level = sum(vals[k] for k in spaced) / len(spaced)
        if min(vals[spaced[0]:]) < level * (1 - SUPPORT_BAND / 100):
            continue  # broken below
        if len(spaced) > best[1] or (len(spaced) == best[1] and best[0] is not None and level > best[0]):
            best = (level, len(spaced), spaced[-1])
    level, touches, last_idx = best
    if level is None:
        return None, None, None, None
    return level, touches, (float(last) / level - 1.0) * 100.0, n - 1 - last_idx


def _breakout_strength(close: pd.Series, high_52w: Optional[float]) -> Optional[float]:
    if close.empty or high_52w is None or high_52w <= 0:
        return None
    current = float(close.iloc[-1])
    last_30 = close.iloc[-30:] if len(close) >= 30 else close
    if float(last_30.max()) >= high_52w:
        return 1.0
    distance = current / high_52w
    if distance >= 0.95:
        return 0.7
    if len(close) >= 50 and current > float(close.iloc[-50]):
        return 0.3
    return 0.0


def _avg_volume(volume: pd.Series, lookback: int) -> Optional[float]:
    if len(volume) < lookback:
        return None
    return float(volume.iloc[-lookback:].mean())


def _normalize(values: list[Optional[float]], *, fallback_min: float, fallback_max: float) -> list[float]:
    numeric = [v for v in values if v is not None]
    if len(numeric) >= 2 and max(numeric) != min(numeric):
        lo = min(numeric)
        hi = max(numeric)
    else:
        lo = fallback_min
        hi = fallback_max
    span = hi - lo or 1.0
    out: list[float] = []
    for v in values:
        if v is None:
            out.append(0.0)
            continue
        out.append(max(min((v - lo) / span, 1.0), 0.0))
    return out


def _classify(score: Optional[float]) -> str:
    if score is None:
        return "Unknown"
    if score >= 90:
        return "Elite Momentum"
    if score >= 80:
        return "Strong Bullish"
    if score >= 65:
        return "Bullish"
    if score >= 50:
        return "Neutral"
    if score >= 35:
        return "Weak"
    return "Bearish"


def _ai_signal(classification: str, rsi: Optional[float]) -> str:
    if classification == "Elite Momentum":
        return "Leadership"
    if classification == "Strong Bullish" and (rsi is None or rsi < 75):
        return "Accumulation"
    if classification in {"Strong Bullish", "Bullish"}:
        return "Bullish"
    if classification == "Neutral":
        return "Watch"
    if classification == "Weak":
        return "Caution"
    if classification == "Bearish":
        return "Avoid"
    return "No Data"


def _annualized_volatility_pct(close: pd.Series, lookback: int = 63) -> Optional[float]:
    refs = _reference_closes(close)
    if len(refs) < lookback + 1:
        return None
    returns = refs.pct_change().dropna().iloc[-lookback:]
    if returns.empty:
        return None
    return float(returns.std() * (252**0.5) * 100.0)


_plain_symbol = plain_symbol


def _ohlcv_return_3m_map(db: Session, symbols: list[str]) -> dict[str, float]:
    """3M (~63 session) simple return from ``ohlcv_daily`` closes for plain symbols."""
    cleaned = [s for s in {_plain_symbol(s) for s in symbols} if s]
    if not cleaned:
        return {}
    cutoff = date.today() - timedelta(days=400)
    rows = db.execute(
        select(OhlcvDaily.symbol, OhlcvDaily.trade_date, OhlcvDaily.close)
        .where(OhlcvDaily.symbol.in_(cleaned))
        .where(OhlcvDaily.close.isnot(None))
        .where(OhlcvDaily.trade_date >= cutoff)
        .order_by(OhlcvDaily.symbol.asc(), OhlcvDaily.trade_date.asc())
    ).all()
    by_sym: dict[str, list[float]] = defaultdict(list)
    for sym, _dt, close in rows:
        try:
            by_sym[_plain_symbol(sym)].append(float(close))
        except (TypeError, ValueError):
            continue
    out: dict[str, float] = {}
    for sym, closes in by_sym.items():
        if len(closes) < 63:
            continue
        last = closes[-1]
        base = closes[-63]
        if base == 0:
            continue
        out[sym] = (last - base) / base
    return out


def _projected(today_vol: float, volume: "pd.Series", fetched_at: Optional[datetime] = None) -> float:
    """Today's in-progress volume projected to a full session.

    Uses the share of the session elapsed when the bar was saved (fetched_at, naive UTC),
    because a bar saved at 12:00 holds only the volume traded until 12:00.
    """
    from .market_calendar import projected_day_volume

    observed_at = None
    if fetched_at is not None:
        observed_at = fetched_at if fetched_at.tzinfo else fetched_at.replace(tzinfo=timezone.utc)

    try:
        idx = volume.index[-1]
        bar_date = idx.date() if hasattr(idx, "date") else None
    except Exception:  # noqa: BLE001
        bar_date = None
    return projected_day_volume(today_vol, bar_date, observed_at) or today_vol


def _resolve_sector_map(db: Session) -> dict[str, str]:
    """plain symbol → sector from momentum / unified / price_cache (first non-empty)."""
    sectors: dict[str, str] = {}
    for sym, sec in db.execute(select(StockMomentum.symbol, StockMomentum.sector)).all():
        if sec and str(sec).strip():
            sectors[_plain_symbol(sym)] = str(sec).strip()
    for sym, sec in db.execute(
        select(StockUnifiedSnapshot.symbol, StockUnifiedSnapshot.sector)
    ).all():
        plain = _plain_symbol(sym)
        if plain in sectors:
            continue
        if sec and str(sec).strip():
            sectors[plain] = str(sec).strip()
    for sym, sec in db.execute(select(PriceCache.symbol, PriceCache.sector)).all():
        plain = _plain_symbol(sym)
        if plain in sectors:
            continue
        if sec and str(sec).strip():
            sectors[plain] = str(sec).strip()
    return sectors


def _expanded_sector_peer_returns(db: Session) -> dict[str, tuple[str, float]]:
    """plain symbol → (sector, return_3m) across the wider tracked/NSE DB universe."""
    sector_map = _resolve_sector_map(db)
    peers: dict[str, tuple[str, float]] = {}

    for sym, sec, ret in db.execute(
        select(StockMomentum.symbol, StockMomentum.sector, StockMomentum.return_3m)
    ).all():
        plain = _plain_symbol(sym)
        sector = (sec or sector_map.get(plain) or "").strip()
        if not sector or ret is None:
            continue
        peers[plain] = (sector, float(ret))

    for sym, sec, ret in db.execute(
        select(
            StockUnifiedSnapshot.symbol,
            StockUnifiedSnapshot.sector,
            StockUnifiedSnapshot.return_3m,
        )
    ).all():
        plain = _plain_symbol(sym)
        if plain in peers or ret is None:
            continue
        sector = (sec or sector_map.get(plain) or "").strip()
        if not sector:
            continue
        peers[plain] = (sector, float(ret))

    need_ohlcv = [sym for sym, sec in sector_map.items() if sym not in peers and sec]
    if need_ohlcv:
        rets = _ohlcv_return_3m_map(db, need_ohlcv)
        for sym, ret in rets.items():
            sector = (sector_map.get(sym) or "").strip()
            if sector:
                peers[sym] = (sector, float(ret))
    return peers


# Tie-aware ascending percentile 0..100 (equal values → equal rank).
_percentile_rank = percentile_ranks


def _percentile_maps(
    db: Session, rows: list[StockMomentum]
) -> dict[str, dict[str, Optional[float]]]:
    factors: dict[str, list[tuple[str, Optional[float]]]] = {
        "rank_1m": [(r.symbol, r.return_1m) for r in rows],
        "rank_3m": [(r.symbol, r.return_3m) for r in rows],
        "rank_6m": [(r.symbol, r.return_6m) for r in rows],
        "rank_1y": [(r.symbol, r.return_1y) for r in rows],
        "rank_rvol": [(r.symbol, r.relative_volume) for r in rows],
        "rank_52w": [(r.symbol, r.distance_from_52w_high) for r in rows],
        "rank_ema": [(r.symbol, r.ema_alignment) for r in rows],
        "rank_benchmark": [(r.symbol, r.benchmark_relative_3m) for r in rows],
    }
    factor_names = list(factors) + ["rank_sector"]
    out: dict[str, dict[str, Optional[float]]] = {
        r.symbol: {name: None for name in factor_names} for r in rows
    }
    for factor, values in factors.items():
        numeric = [(sym, v) for sym, v in values if v is not None]
        for sym, rank in _percentile_rank(numeric).items():
            out[sym][factor] = rank

    # §12.5 — sector ranks vs expanded peer universe; thin sectors → benchmark.
    peers = _expanded_sector_peer_returns(db)
    sector_map = _resolve_sector_map(db)
    by_sector: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for plain, (sector, ret) in peers.items():
        by_sector[sector].append((plain, ret))

    for row in rows:
        plain = _plain_symbol(row.symbol)
        sector = (row.sector or sector_map.get(plain) or "").strip()
        if not sector:
            # No sector label → treat as thin; fallback applied below.
            continue
        group = by_sector.get(sector) or []
        if len(group) < SECTOR_PEER_MIN:
            continue
        ranks = _percentile_rank(group)
        if plain in ranks:
            out[row.symbol]["rank_sector"] = ranks[plain]

    for row in rows:
        if out[row.symbol]["rank_sector"] is None:
            # Graceful fallback: reuse benchmark-relative percentile when peers thin/missing.
            out[row.symbol]["rank_sector"] = out[row.symbol].get("rank_benchmark")
    return out


def _penalties(row: StockMomentum) -> tuple[float, list[str]]:
    penalties: list[tuple[str, float]] = []
    if row.volatility_3m is not None and row.volatility_3m > 70:
        penalties.append(("High Volatility", 10.0))
    if row.drawdown_from_52w_high is not None and row.drawdown_from_52w_high > 35:
        penalties.append(("Deep Drawdown", 15.0))
    if row.avg_volume_1m is not None and row.avg_volume_1m < 100_000:
        penalties.append(("Low Liquidity", 15.0))
    if row.return_1m is not None and row.return_1m > 0.5 and (row.relative_volume or 0) > 3:
        penalties.append(("Pump-and-dump Risk", 10.0))
    if row.delivery_participation is not None and row.delivery_participation < 40:
        penalties.append(("Weak Delivery Participation", 10.0))
    return min(sum(p for _, p in penalties), 35.0), [name for name, _ in penalties]


def _confidence(row: StockMomentum) -> float:
    fields = [
        row.return_1m,
        row.return_3m,
        row.return_6m,
        row.return_1y,
        row.relative_volume,
        row.distance_from_52w_high,
        row.ema_alignment,
    ]
    coverage = sum(v is not None for v in fields) / len(fields)
    if row.avg_volume_1m is not None and row.avg_volume_1m < 50_000:
        coverage -= 0.15
    return max(min(coverage, 1.0), 0.0)


def _raw_metrics(db: Session, symbols: list[str], serve_stale: bool = False) -> tuple[list[RawMomentum], dict[str, str]]:
    yahoo_by_plain = {sym: to_yf_symbol(sym) for sym in symbols}
    yahoo_symbols = list(yahoo_by_plain.values())
    quotes = get_quotes(db, yahoo_symbols, serve_stale=serve_stale)
    frames = get_daily_ohlcv(
        db, [*symbols, "^NSEI"], lookback_days=430, serve_stale=serve_stale
    )
    benchmark_close = (
        frames["^NSEI"]["Close"].dropna()
        if "^NSEI" in frames and not frames["^NSEI"].empty and "Close" in frames["^NSEI"].columns
        else pd.Series(dtype=float)
    )
    benchmark_ret_3m = _pct_return_from_current(
        benchmark_close,
        float(benchmark_close.iloc[-1]) if len(benchmark_close) else None,
        63,
        symbol="^NSEI",
        label="3M",
    )
    names = {
        plain: (quotes.get(yahoo_by_plain[plain]).long_name if quotes.get(yahoo_by_plain[plain]) else None)
        or plain
        for plain in symbols
    }
    out: list[RawMomentum] = []
    for plain in symbols:
        ysym = yahoo_by_plain[plain]
        frame = frames.get(plain, pd.DataFrame())
        close = frame["Close"].dropna() if not frame.empty and "Close" in frame.columns else pd.Series(dtype=float)
        volume = frame["Volume"].dropna() if not frame.empty and "Volume" in frame.columns else pd.Series(dtype=float)
        quote = quotes.get(ysym)
        sector = quote.sector if quote else None
        last = quote.price if quote and quote.price is not None else (float(close.iloc[-1]) if not close.empty else None)
        prev = quote.previous_close if quote and quote.previous_close is not None else (
            float(close.iloc[-2]) if len(close) >= 2 else None
        )
        day_change = (last - prev) if last is not None and prev is not None else None
        day_change_pct = (day_change / prev) if day_change is not None and prev else None

        reference_close = _reference_closes(close)
        price_for_indicators = last if last is not None else (
            float(close.iloc[-1]) if not close.empty else None
        )
        win = reference_close.iloc[-252:] if len(reference_close) >= 252 else reference_close
        high_52w = (
            max(float(win.max()), price_for_indicators)
            if len(reference_close) and price_for_indicators is not None
            else (float(win.max()) if len(reference_close) else None)
        )
        low_52w = float(win.min()) if len(win) else None
        ret_from_52w_low_pct = (
            (price_for_indicators / low_52w - 1.0) * 100.0
            if price_for_indicators is not None and low_52w and low_52w > 0
            else None
        )
        win_26w = reference_close.iloc[-126:] if len(reference_close) >= 126 else reference_close
        prior_52w_low_completed = (
            float(reference_close.iloc[-252:].min())
            if len(reference_close) >= 252
            else None
        )
        prior_26w_low_completed = (
            float(reference_close.iloc[-126:].min())
            if len(reference_close) >= 126
            else None
        )
        low_26w = float(win_26w.min()) if len(win_26w) else None
        ret_from_26w_low_pct = (
            (price_for_indicators / low_26w - 1.0) * 100.0
            if price_for_indicators is not None and low_26w and low_26w > 0
            else None
        )
        avg20_vol = float(volume.iloc[-21:-1].mean()) if len(volume) >= 21 else None
        today_vol = float(volume.iloc[-1]) if len(volume) else None
        ret_1w = _pct_return_from_current(
            close, last, 5, symbol=plain, label="1W"
        )
        ret_1m = _pct_return_from_current(
            close, last, 21, symbol=plain, label="1M"
        )
        ret_3m = _pct_return_from_current(
            close, last, 63, symbol=plain, label="3M"
        )
        ret_6m = _pct_return_from_current(
            close, last, 126, symbol=plain, label="6M"
        )
        ret_1y = _pct_return_from_current(
            close, last, 252, symbol=plain, label="1Y"
        )
        trend_values = [float(v) for v in reference_close.iloc[-63:].tolist()]
        if last is not None and (not trend_values or abs(trend_values[-1] - last) > 1e-9):
            trend_values.append(float(last))

        prior_52w_high_completed = (
            float(reference_close.iloc[-252:].max())
            if len(reference_close) >= 252
            else None
        )

        streak_b, pull_b, dd126_b = _breakout_panel_features(reference_close, last)
        pv_pct, pv_age, pv_depth, pv_above = _pivot_features(reference_close, last)
        ema_20_price = _last_ema(close.tolist(), 20) if len(close) >= 20 else None
        _c25 = [float(v) for v in close.iloc[-25:].dropna().tolist()]
        range_25d_pct = (max(_c25) / min(_c25) - 1.0) * 100.0 if len(_c25) >= 20 and min(_c25) > 0 else None
        sup_lvl, sup_n, sup_pct, sup_age = _support_features(reference_close, last)
        ema_220_slope = None
        if len(close) >= 240:
            _e_now, _e_prev = _last_ema(close.tolist(), 220), _last_ema(close.iloc[:-20].tolist(), 220)
            ema_220_slope = (_e_now / _e_prev - 1.0) * 100.0 if _e_prev else None

        # EMA 220 price level — stop-loss anchor for the Breakout Pause strategy.
        ema_220_price: Optional[float] = None
        if len(close) >= 220:
            ema_220_price = _last_ema(close.tolist(), 220)

        # EMA 50 price level — stop-loss anchor for the IPO Trading strategy.
        ema_50_price: Optional[float] = None
        if len(close) >= 50:
            ema_50_price = _last_ema(close.tolist(), 50)

        # Count trading days in the last 30 sessions where volume > 1.5× the 3M average.
        # Used by the Breakout Pause strategy to confirm a "volume-backed rally".
        _avg_vol_3m = float(volume.iloc[-63:].mean()) if len(volume) >= 20 else None
        high_vol_days_30d: Optional[int] = None
        high_vol_days_20d: Optional[int] = None
        high_vol_days_10d: Optional[int] = None
        if _avg_vol_3m and _avg_vol_3m > 0:
            if len(volume) >= 30:
                high_vol_days_30d = int((volume.iloc[-30:] > _avg_vol_3m * 1.5).sum())
            if len(volume) >= 20:
                high_vol_days_20d = int((volume.iloc[-20:] > _avg_vol_3m * 1.5).sum())
            if len(volume) >= 10:
                high_vol_days_10d = int((volume.iloc[-10:] > _avg_vol_3m * 1.5).sum())

        out.append(
            RawMomentum(
                symbol=plain,
                yahoo_symbol=ysym,
                last_price=last,
                previous_close=prev,
                day_change=day_change,
                day_change_pct=day_change_pct * 100 if day_change_pct is not None else None,
                volume=today_vol,
                volume_1w_avg=_avg_volume(volume, 5),
                volume_1m_avg=_avg_volume(volume, 21),
                volume_3m_avg=_avg_volume(volume, 63),
                # Delivery percentage needs exchange deliverable-volume data (NSE/BSE bhavcopy).
                # Yahoo/yfinance volume is traded volume only, so we intentionally do not fake it.
                delivery_pct=None,
                rsi=_rsi(close),
                return_1w_pct=ret_1w * 100 if ret_1w is not None else None,
                return_1m_pct=ret_1m * 100 if ret_1m is not None else None,
                return_3m_pct=ret_3m * 100 if ret_3m is not None else None,
                return_6m_pct=ret_6m * 100 if ret_6m is not None else None,
                return_1y_pct=ret_1y * 100 if ret_1y is not None else None,
                # intraday: project the partial day to a full-day estimate (market_calendar)
                relative_volume=(
                    _projected(today_vol, volume, frame.attrs.get("last_fetched_at")) / avg20_vol
                ) if today_vol is not None and avg20_vol else None,
                benchmark_relative_3m=(ret_3m - benchmark_ret_3m) if ret_3m is not None and benchmark_ret_3m is not None else None,
                sector=sector,
                delivery_participation=None,
                distance_from_52w_high=(last / high_52w) if last is not None and high_52w else None,
                ema_alignment=_ema_alignment(close),
                breakout_strength=_breakout_strength(close, high_52w),
                volatility_3m=_annualized_volatility_pct(close),
                drawdown_from_52w_high=(
                    (1.0 - (last / high_52w)) * 100.0
                    if last is not None and high_52w
                    else None
                ),
                return_from_52w_low_pct=ret_from_52w_low_pct,
                return_from_26w_low_pct=ret_from_26w_low_pct,
                prior_52w_low_completed=prior_52w_low_completed,
                prior_26w_low_completed=prior_26w_low_completed,
                sessions_near_52w_high=streak_b,
                pullback_from_local_peak_60d_pct=pull_b,
                max_drawdown_vs_trailing_52w_high_126d_pct=dd126_b,
                prior_52w_high_completed=prior_52w_high_completed,
                avg_volume_1m=_avg_volume(volume, 21),
                trend_3m=trend_values,
                ema_220_price=ema_220_price,
                high_vol_days_30d=high_vol_days_30d,
                high_vol_days_20d=high_vol_days_20d,
                high_vol_days_10d=high_vol_days_10d,
                ema_50_price=ema_50_price,
                pct_vs_pivot=pv_pct,
                pivot_age_sessions=pv_age,
                pivot_base_depth_pct=pv_depth,
                sessions_above_pivot=pv_above,
                ema_20_price=ema_20_price,
                range_25d_pct=range_25d_pct,
                ema_220_slope_20d_pct=ema_220_slope,
                support_level=sup_lvl,
                support_touches=sup_n,
                pct_above_support=sup_pct,
                support_last_touch_sessions=sup_age,
            )
        )
    return out, names


def _upsert_raw(db: Session, raw: list[RawMomentum]) -> None:
    existing = {
        row.symbol: row
        for row in db.scalars(
            select(StockMomentum).where(StockMomentum.symbol.in_([r.symbol for r in raw]))
        ).all()
    }
    now = datetime.now(timezone.utc)
    for r in raw:
        row = existing.get(r.symbol)
        if row is None:
            row = StockMomentum(symbol=r.symbol)
            db.add(row)
        row.return_1m = (r.return_1m_pct / 100) if r.return_1m_pct is not None else None
        row.return_3m = (r.return_3m_pct / 100) if r.return_3m_pct is not None else None
        row.return_6m = (r.return_6m_pct / 100) if r.return_6m_pct is not None else None
        row.return_1y = (r.return_1y_pct / 100) if r.return_1y_pct is not None else None
        row.relative_volume = r.relative_volume
        row.benchmark_relative_3m = r.benchmark_relative_3m
        row.sector = r.sector
        row.distance_from_52w_high = r.distance_from_52w_high
        row.ema_alignment = r.ema_alignment
        row.breakout_strength = r.breakout_strength
        row.volatility_3m = r.volatility_3m
        row.drawdown_from_52w_high = r.drawdown_from_52w_high
        row.avg_volume_1m = r.avg_volume_1m
        row.ema_220_price = r.ema_220_price
        row.high_vol_days_30d = r.high_vol_days_30d
        row.high_vol_days_20d = r.high_vol_days_20d
        row.high_vol_days_10d = r.high_vol_days_10d
        row.prior_52w_low_completed = r.prior_52w_low_completed
        row.prior_26w_low_completed = r.prior_26w_low_completed
        row.return_from_26w_low_pct = r.return_from_26w_low_pct
        row.ema_50_price = r.ema_50_price
        row.updated_at = now
    db.commit()


# Delivery-label bumps (points on the 0-100 delivery channel). Keys must be labels that
# delivery._ai_delivery_signal can actually produce (tests/test_delivery_score_bumps.py enforces this).
# Mirrored in frontend/src/lib/momentumModes.ts — change both together.
#  * "Strong Breakout" = Accumulation's conditions + avg delivery >= 55%, so it must never score LOWER than
#    Accumulation (it used to get 0). That consistency is the reason for the +10.
#  * Evidence is weak, not proof (scripts/backtest_delivery_labels.py, Apr-Dec 2026, one market regime): ~30 episodes
#    / 14 stocks, mean excess vs universe about +2% / +3% / +5% at 5/10/21 bars, but median episode ~0, 50-60% of
#    episodes positive, and it depends on a few names (dropping the top 3 stocks it is ~0). Independent validation: keep as
#    a consistency fix only; do NOT raise it above Accumulation without more data.
#  * "Weak Rally" stays unmapped: no evidence it underperforms.
DELIVERY_LABEL_BUMPS: dict[str, float] = {
    "Strong Breakout": 10.0,
    "Accumulation": 10.0,
    "Distribution": -10.0,
}


def _delivery_score(row: Optional[DeliveryMetric]) -> Optional[float]:
    """Map the delivery rollup into a 0–100 contribution.

    Combines raw 1M delivery participation with the qualitative AI signal so a
    weak average % can still benefit from a credible accumulation signal.
    """
    if row is None:
        return None
    base: Optional[float] = None
    if row.avg_delivery_1m is not None:
        # 30% delivery -> 0, 80% -> 100, linear.
        base = max(min((row.avg_delivery_1m - 30.0) / 50.0 * 100.0, 100.0), 0.0)
    bump = DELIVERY_LABEL_BUMPS.get(row.ai_delivery_signal or "", 0.0)
    if base is None:
        return None
    return max(min(base + bump, 100.0), 0.0)


def _trend_volume_score(row: StockMomentum) -> Optional[float]:
    """Volume + trend-quality channel (relative volume, EMA alignment, breakout)."""
    pieces: list[float] = []
    if row.rank_rvol is not None:
        pieces.append(row.rank_rvol)
    if row.rank_ema is not None:
        pieces.append(row.rank_ema)
    if row.breakout_strength is not None:
        # breakout_strength is 0..1 -> scale to 0..100
        pieces.append(max(min(row.breakout_strength * 100.0, 100.0), 0.0))
    if row.rank_52w is not None:
        pieces.append(row.rank_52w)
    if not pieces:
        return None
    return sum(pieces) / len(pieces)


def _score_symbols(db: Session, symbols: list[str]) -> None:
    universe = db.scalars(select(StockMomentum)).all()
    if not universe:
        return
    ranks = _percentile_maps(db, universe)
    delivery = {
        row.symbol: row
        for row in db.scalars(
            select(DeliveryMetric).where(DeliveryMetric.symbol.in_([r.symbol for r in universe]))
        ).all()
    }
    institutional = {
        row.symbol: row
        for row in db.scalars(
            select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(symbols))
        ).all()
    }

    regime_label = "Neutral"
    if _regime_weights_enabled():
        try:
            from .regime_detector import detect_regime

            detected = detect_regime(db) or {}
            regime_label = str(detected.get("regime") or "Neutral")
        except Exception as exc:  # noqa: BLE001 — never block scoring on regime
            logger.warning("Regime detect failed; using Neutral weights: %s", exc)
            regime_label = "Neutral"
        price_weights, composite_weights = _weights_for_regime(regime_label)
    else:
        price_weights = dict(PRICE_FACTOR_WEIGHTS_BASE)
        composite_weights = dict(COMPOSITE_WEIGHTS_BASE)

    now = datetime.now(timezone.utc)
    by_symbol = {r.symbol: r for r in universe}
    earlier_scores = _scores_before_session(db, symbols, current_session_date())
    for symbol in symbols:
        row = by_symbol.get(symbol)
        if row is None:
            continue
        r = ranks.get(symbol, {})
        row.rank_1m = r.get("rank_1m")
        row.rank_3m = r.get("rank_3m")
        row.rank_6m = r.get("rank_6m")
        row.rank_1y = r.get("rank_1y")
        row.rank_rvol = r.get("rank_rvol")
        row.rank_52w = r.get("rank_52w")
        row.rank_ema = r.get("rank_ema")
        row.rank_benchmark = r.get("rank_benchmark")
        row.rank_sector = r.get("rank_sector")
        d = delivery.get(row.symbol)
        row.delivery_participation = (
            d.avg_delivery_1m if d and d.avg_delivery_1m is not None else row.delivery_participation
        )

        # ── Channel 1: classical price-momentum percentile composite (0..100)
        price_factors = [
            (row.rank_1m, price_weights["rank_1m"]),
            (row.rank_3m, price_weights["rank_3m"]),
            (row.rank_6m, price_weights["rank_6m"]),
            (row.rank_1y, price_weights["rank_1y"]),
            (row.rank_rvol, price_weights["rank_rvol"]),
            (row.rank_52w, price_weights["rank_52w"]),
            (row.rank_ema, price_weights["rank_ema"]),
            (row.rank_benchmark, price_weights["rank_benchmark"]),
            (row.rank_sector, price_weights["rank_sector"]),
        ]
        used_price_weight = sum(w for v, w in price_factors if v is not None)
        price_score: Optional[float] = (
            (sum((v or 0) * w for v, w in price_factors if v is not None) / used_price_weight)
            if used_price_weight > 0
            else None
        )

        inst_row = institutional.get(symbol)
        # Prefer the smoothed institutional score if present (more stable across
        # the quarter); fall back to the raw score so newly-onboarded symbols
        # still get a contribution on the first refresh.
        inst_score = (
            inst_row.smoothed_score
            if inst_row and inst_row.smoothed_score is not None
            else (inst_row.institutional_score if inst_row else None)
        )

        delivery_score = _delivery_score(d)
        trend_volume_score = _trend_volume_score(row)

        # ── New composition: 35 / 40 / 15 / 10 (price / institutional / delivery / trend-volume)
        #     (or regime-tilted equivalents when MOMENTUM_REGIME_WEIGHTS is on)
        composite_factors = [
            (price_score, composite_weights["price"]),
            (inst_score, composite_weights["institutional"]),
            (delivery_score, composite_weights["delivery"]),
            (trend_volume_score, composite_weights["trend_volume"]),
        ]
        used_weight = sum(w for v, w in composite_factors if v is not None)
        if used_weight <= 0:
            row.raw_momentum_score = None
            row.previous_score = row.momentum_score
            row.momentum_score = None
            row.classification = "Unknown"
            row.confidence_score = 0.0
            continue
        raw_score = sum((v or 0) * w for v, w in composite_factors if v is not None) / used_weight
        penalty_total, penalties = _penalties(row)
        penalized = max(raw_score - penalty_total, 0.0)
        # One smoothing step per session: always from the last score of an earlier session.
        previous = earlier_scores.get(symbol)
        final = (previous * 0.7 + penalized * 0.3) if previous is not None else penalized
        row.raw_momentum_score = raw_score
        row.previous_score = previous
        row.momentum_score = max(min(final, 100.0), 0.0)
        row.penalty_total = penalty_total
        row.penalties_json = json.dumps(penalties)
        row.confidence_score = _confidence(row)
        row.classification = _classify(row.momentum_score)
        row.updated_at = now
        db.add(
            MomentumScoreHistory(
                symbol=row.symbol,
                raw_score=row.raw_momentum_score,
                smoothed_score=row.momentum_score,
                penalty_total=row.penalty_total,
                classification=row.classification,
            )
        )
    db.commit()


def _scores_before_session(db: Session, symbols: list[str], session: date) -> dict[str, float]:
    """Each symbol's last smoothed momentum score from before ``session`` (an IST date)."""
    start = datetime(session.year, session.month, session.day, tzinfo=IST).astimezone(timezone.utc).replace(tzinfo=None)
    last_ids = (
        select(func.max(MomentumScoreHistory.id))
        .where(MomentumScoreHistory.symbol.in_(symbols), MomentumScoreHistory.created_at < start)
        .group_by(MomentumScoreHistory.symbol)
    )
    rows = db.execute(
        select(MomentumScoreHistory.symbol, MomentumScoreHistory.smoothed_score)
        .where(MomentumScoreHistory.id.in_(last_ids))
    ).all()
    return {symbol: score for symbol, score in rows if score is not None}


def _recompute_symbols(db: Session, symbols: list[str]) -> None:
    """Synchronously compute and cache momentum scores for the given symbols."""
    if not symbols:
        return
    raw_data, _ = _raw_metrics(db, symbols)
    _upsert_raw(db, raw_data)
    try:
        snapshots = get_shareholding(db, symbols, force_refresh=False)
        score_institutional(db, symbols, snapshots=snapshots)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Institutional shareholding refresh failed: %s", exc)
    _score_symbols(db, symbols)


def _recompute_symbols_background(symbols: list[str]) -> None:
    """Background thread: recompute stale momentum scores without blocking the HTTP response."""
    try:
        with SessionLocal() as db:
            _recompute_symbols(db, symbols)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Background momentum recompute failed for %s: %s", symbols, exc)


_momentum_refresh = BackgroundRefresh("momentum-refresh", _recompute_symbols_background, wait_seconds=5 * 60,
                                      batch=10)


# Rerating / score fields that StockUnifiedSnapshot materializes. Prefer these
# when non-NULL; fall back to ReratingKpi / live compute for missing values.
_UNIFIED_RERATING_FIELDS = (
    "nms",
    "nms_band",
    "egr_ratio",
    "egr_label",
    "frgs",
    "phase_label",
    "risk_label",
)
# Present only on ReratingKpi (not stored on the unified snapshot).
_RERATING_ONLY_FIELDS = (
    "egr_norm",
    "frgs_confidence",
    "phase_confidence",
    "lifecycle_x",
    "lifecycle_y",
)


def _prefer_unified(uni: Optional[StockUnifiedSnapshot], rr: Optional[ReratingKpi], field: str):
    """Return snapshot value when present; otherwise fall back to rerating_kpi."""
    if uni is not None:
        val = getattr(uni, field, None)
        if val is not None:
            return val
    if rr is not None:
        return getattr(rr, field, None)
    return None


def get_watchlist_metrics(
    db: Session,
    symbols: Iterable[str],
    *,
    force_refresh: bool = False,
    bg_refresh_stale: bool = False,
) -> list[WatchlistMetric]:
    """Return cached momentum metrics for the given symbols.

    force_refresh=True   — explicit "Refresh" button: compute all synchronously.
    bg_refresh_stale=False (default) — serve stale DB data immediately, no background
                          refresh on stale rows. The 15-min scheduler already refreshes
                          all symbols — UI calls should never trigger background network
                          fetches on their own.
    bg_refresh_stale=True — legacy behaviour (used by the scheduler itself).

    Rerating KPIs (nms/egr/frgs/phase/risk) prefer stock_unified_snapshot when the
    field is non-NULL there; ReratingKpi supplies lifecycle/confidence and NULLs.
    Price / return / rank / momentum scoring paths are unchanged.
    """
    cleaned = _clean_symbols(symbols)
    if not cleaned:
        return []

    cached = {
        row.symbol: row
        for row in db.scalars(
            select(StockMomentum).where(StockMomentum.symbol.in_(cleaned))
        ).all()
    }

    # Split into "never seen" (no row at all) vs "stale" (row exists but old).
    unknown = [s for s in cleaned if s not in cached]
    stale   = [s for s in cleaned if s in cached and (force_refresh or not _fresh(cached[s].updated_at))]

    # Refresh strategy:
    # * Unknown symbols (no row): compute synchronously up to 5, rest in background.
    #   These symbols have nothing to show — minimal blocking is acceptable.
    # * Stale symbols: serve DB immediately, DON'T background-refresh unless
    #   force_refresh=True or bg_refresh_stale=True (scheduler path only).
    #   The 15-min scheduler keeps all watchlist symbols fresh — UI calls must
    #   NOT trigger additional network fetches independently.
    if unknown:
        if force_refresh:
            _recompute_symbols(db, unknown)
        else:
            sync_now, bg_later = unknown[:5], unknown[5:]
            if sync_now:
                _recompute_symbols(db, sync_now)
            if bg_later:
                _momentum_refresh.add(bg_later)

    # Stale refresh — only when explicitly requested or called from scheduler
    if stale and (force_refresh or bg_refresh_stale):
        syms_to_bg = list(stale)
        if force_refresh:
            _recompute_symbols(db, syms_to_bg)
        else:
            t = threading.Thread(
                target=_recompute_symbols_background,
                args=(syms_to_bg,),
                daemon=True,
            )
            t.start()

    # Re-read cache after potential synchronous recompute for unknowns.
    cached = {
        row.symbol: row
        for row in db.scalars(
            select(StockMomentum).where(StockMomentum.symbol.in_(cleaned))
        ).all()
    }

    # Fetch chart/quote details — serve_stale=True skips blocking Yahoo for stale
    # price_cache and stale OHLCV; background threads refresh both.
    raw, names = _raw_metrics(db, cleaned, serve_stale=not force_refresh)

    # Unified snapshot first (bulk) — materializes rerating KPIs + fundamental_score.
    # ReratingKpi fills NULLs and columns the snapshot does not store
    # (lifecycle_*, *_confidence, egr_norm). Two bulk IN() queries replace the
    # prior single ReratingKpi read (+1 statement; VALUES-join is unsupported on
    # this SQLite build).
    unified_map: dict[str, StockUnifiedSnapshot] = {
        row.symbol: row
        for row in db.scalars(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(cleaned))
        ).all()
    }
    rerating_map: dict[str, ReratingKpi] = {
        row.symbol: row
        for row in db.scalars(
            select(ReratingKpi).where(ReratingKpi.symbol.in_(cleaned))
        ).all()
    }

    institutional = {
        row.symbol: row
        for row in db.scalars(
            select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(cleaned))
        ).all()
    }

    reported = {
        row.symbol: row
        for row in db.scalars(select(StockFundamentals).where(StockFundamentals.symbol.in_(cleaned))).all()
    }

    promoter_cumulative_4q_by_symbol: dict[str, float] = {}
    for r in raw:
        inst_row = institutional.get(r.symbol)
        if not inst_row:
            continue
        _, trend_payload = parse_signals_payload(inst_row.signals_json)
        promoter_trend = trend_payload.get("promoter") or {}
        cq = promoter_trend.get("cumulative_4q")
        if cq is not None:
            try:
                promoter_cumulative_4q_by_symbol[r.symbol] = float(cq)
            except (TypeError, ValueError):
                pass

    last_price_override = {r.symbol: r.last_price for r in raw if r.last_price is not None}

    # Fundamentals are NEVER force-refreshed from within get_watchlist_metrics.
    # They have a 90-day quarterly TTL managed by refresh_stale_fundamentals().
    # Refreshing them here on every 15-min momentum cycle created Tickertape/Screener
    # storms. The scheduled fundamentals job handles freshness independently.
    get_fundamentals(db, cleaned, force_refresh=False)

    # Build pledge maps from InstitutionalMomentum rows (already loaded above).
    pledged_pct_by_symbol: dict[str, Optional[float]] = {
        sym: getattr(institutional.get(sym), "pledged_pct", None) for sym in cleaned
    }
    pledged_change_by_symbol: dict[str, Optional[float]] = {
        sym: getattr(institutional.get(sym), "pledged_change", None) for sym in cleaned
    }

    # 1Y return per symbol for Business Delivery pillar — single bulk query.
    d_1y_ago = date.today() - timedelta(days=365)
    _start_dates_subq = (
        select(
            OhlcvDaily.symbol,
            func.min(OhlcvDaily.trade_date).label("start_date"),
        )
        .where(OhlcvDaily.symbol.in_(cleaned))
        .where(OhlcvDaily.trade_date >= d_1y_ago)
        .where(OhlcvDaily.close.isnot(None))
        .group_by(OhlcvDaily.symbol)
        .subquery()
    )
    _start_price_rows = db.execute(
        select(OhlcvDaily.symbol, OhlcvDaily.close)
        .join(
            _start_dates_subq,
            (OhlcvDaily.symbol == _start_dates_subq.c.symbol)
            & (OhlcvDaily.trade_date == _start_dates_subq.c.start_date),
        )
    ).all()
    _start_prices: dict[str, float] = {r[0]: float(r[1]) for r in _start_price_rows if r[1]}

    return_1y_by_symbol: dict[str, Optional[float]] = {}
    for sym in cleaned:
        sp = _start_prices.get(sym)
        lp = last_price_override.get(sym)
        if sp and lp and sp > 0:
            return_1y_by_symbol[sym] = (lp - sp) / sp * 100.0

    fs_by = compute_fundamental_scores(
        db,
        cleaned,
        promoter_cumulative_4q_by_symbol=promoter_cumulative_4q_by_symbol,
        pledged_pct_by_symbol=pledged_pct_by_symbol,
        pledged_change_by_symbol=pledged_change_by_symbol,
        return_1y_by_symbol=return_1y_by_symbol,
        last_price_override=last_price_override,
    )

    # Latest day's NSE delivery % per symbol — populates the standalone
    # "Delivery %" column on the watchlist (1W/1M columns use the rollup).
    latest_dates_subq = (
        select(
            DeliveryDailyMetric.symbol,
            func.max(DeliveryDailyMetric.trade_date).label("latest"),
        )
        .where(DeliveryDailyMetric.symbol.in_(cleaned))
        .group_by(DeliveryDailyMetric.symbol)
        .subquery()
    )
    latest_delivery = {
        row.symbol: row
        for row in db.scalars(
            select(DeliveryDailyMetric)
            .join(
                latest_dates_subq,
                (DeliveryDailyMetric.symbol == latest_dates_subq.c.symbol)
                & (DeliveryDailyMetric.trade_date == latest_dates_subq.c.latest),
            )
        ).all()
    }
    now = datetime.now(timezone.utc)
    metrics: list[WatchlistMetric] = []
    for r in raw:
        c = cached.get(r.symbol)
        i = institutional.get(r.symbol)
        classification = c.classification if c else "Unknown"
        score = c.momentum_score if c else None
        penalties: list[str] = []
        if c and c.penalties_json:
            try:
                loaded = json.loads(c.penalties_json)
                penalties = loaded if isinstance(loaded, list) else []
            except ValueError:
                penalties = []
        signal_tags, trend_payload = parse_signals_payload(i.signals_json if i else None)
        fii_trend = trend_payload.get("fii") or {}
        dii_trend = trend_payload.get("dii") or {}
        promoter_trend = trend_payload.get("promoter") or {}
        retail_trend = trend_payload.get("retail") or {}
        fs = fs_by.get(r.symbol)
        uni = unified_map.get(r.symbol)
        rr = rerating_map.get(r.symbol)
        kpi = {field: _prefer_unified(uni, rr, field) for field in _UNIFIED_RERATING_FIELDS}
        kpi.update({field: (getattr(rr, field, None) if rr else None) for field in _RERATING_ONLY_FIELDS})
        metrics.append(
            WatchlistMetric(
                symbol=r.symbol,
                display_name=names.get(r.symbol) or r.symbol,
                last_price=r.last_price,
                previous_close=r.previous_close,
                day_change=r.day_change,
                day_change_pct=r.day_change_pct,
                momentum_score=score,
                raw_momentum_score=c.raw_momentum_score if c else None,
                previous_momentum_score=c.previous_score if c else None,
                classification=classification,
                ai_signal=_ai_signal(classification or "Unknown", r.rsi),
                volume=r.volume,
                volume_1w_avg=r.volume_1w_avg,
                volume_1m_avg=r.volume_1m_avg,
                volume_3m_avg=r.volume_3m_avg,
                delivery_pct=(
                    latest_delivery[r.symbol].delivery_pct
                    if r.symbol in latest_delivery
                    else r.delivery_pct
                ),
                rsi=r.rsi,
                return_1w_pct=r.return_1w_pct,
                return_1m_pct=r.return_1m_pct,
                return_3m_pct=r.return_3m_pct,
                return_6m_pct=r.return_6m_pct,
                return_1y_pct=r.return_1y_pct,
                relative_volume=r.relative_volume,
                distance_from_52w_high=r.distance_from_52w_high,
                return_from_52w_low_pct=r.return_from_52w_low_pct,
                return_from_26w_low_pct=r.return_from_26w_low_pct,
                prior_52w_low_completed=r.prior_52w_low_completed,
                prior_26w_low_completed=r.prior_26w_low_completed,
                sessions_near_52w_high=r.sessions_near_52w_high,
                pullback_from_local_peak_60d_pct=r.pullback_from_local_peak_60d_pct,
                max_drawdown_vs_trailing_52w_high_126d_pct=r.max_drawdown_vs_trailing_52w_high_126d_pct,
                prior_52w_high_completed=r.prior_52w_high_completed,
                ema_alignment=r.ema_alignment,
                breakout_strength=r.breakout_strength,
                ema_220_price=r.ema_220_price,
                high_vol_days_30d=r.high_vol_days_30d,
                high_vol_days_20d=r.high_vol_days_20d,
                high_vol_days_10d=r.high_vol_days_10d,
                ema_50_price=r.ema_50_price,
                pct_vs_pivot=r.pct_vs_pivot,
                pivot_age_sessions=r.pivot_age_sessions,
                pivot_base_depth_pct=r.pivot_base_depth_pct,
                sessions_above_pivot=r.sessions_above_pivot,
                ema_20_price=r.ema_20_price,
                range_25d_pct=r.range_25d_pct,
                ema_220_slope_20d_pct=r.ema_220_slope_20d_pct,
                support_level=r.support_level,
                support_touches=r.support_touches,
                pct_above_support=r.pct_above_support,
                support_last_touch_sessions=r.support_last_touch_sessions,
                rank_1m=c.rank_1m if c else None,
                rank_3m=c.rank_3m if c else None,
                rank_6m=c.rank_6m if c else None,
                rank_1y=c.rank_1y if c else None,
                rank_rvol=c.rank_rvol if c else None,
                rank_52w=c.rank_52w if c else None,
                rank_ema=c.rank_ema if c else None,
                rank_benchmark=c.rank_benchmark if c else None,
                rank_sector=c.rank_sector if c else None,
                benchmark_relative_3m=c.benchmark_relative_3m if c else None,
                penalty_total=c.penalty_total if c else None,
                penalties=penalties,
                momentum_confidence=c.confidence_score if c else None,
                fundamental_score=(
                    uni.fundamental_score
                    if uni is not None and uni.fundamental_score is not None
                    else (fs.fundamental_score if fs else None)
                ),
                sales_growth=getattr(reported.get(r.symbol), "sales_growth", None),
                profit_growth=getattr(reported.get(r.symbol), "profit_growth", None),
                quality_score=fs.quality_score if fs else None,
                valuation_score=fs.valuation_score if fs else None,
                growth_score=fs.growth_score if fs else None,
                governance_score=fs.governance_score if fs else None,
                delivery_score=fs.delivery_score if fs else None,
                data_coverage=fs.data_coverage if fs else 0.0,
                institutional_score=i.institutional_score if i else None,
                institutional_smoothed_score=i.smoothed_score if i else None,
                institutional_signal=i.accumulation_signal if i else None,
                institutional_signal_tags=signal_tags,
                institutional_quarter=i.quarter if i else None,
                institutional_previous_quarter=i.previous_quarter if i else None,
                institutional_confidence=i.confidence_score if i else None,
                institutional_source=i.source if i else None,
                promoter_holding=i.promoter_holding if i else None,
                fii_holding=i.fii_holding if i else None,
                dii_holding=i.dii_holding if i else None,
                mutual_fund_holding=i.mutual_fund_holding if i else None,
                retail_holding=i.retail_holding if i else None,
                insurance_holding=i.insurance_holding if i else None,
                promoter_change=i.promoter_change if i else None,
                fii_change=i.fii_change if i else None,
                dii_change=i.dii_change if i else None,
                mutual_fund_change=i.mutual_fund_change if i else None,
                retail_change=i.retail_change if i else None,
                fii_score=i.fii_score if i else None,
                dii_score=i.dii_score if i else None,
                promoter_score=i.promoter_score if i else None,
                retail_score=i.retail_score if i else None,
                fii_cumulative_4q=fii_trend.get("cumulative_4q"),
                dii_cumulative_4q=dii_trend.get("cumulative_4q"),
                promoter_cumulative_4q=promoter_trend.get("cumulative_4q"),
                retail_cumulative_4q=retail_trend.get("cumulative_4q"),
                fii_pos_streak=int(fii_trend.get("pos_streak") or 0) if fii_trend else None,
                dii_pos_streak=int(dii_trend.get("pos_streak") or 0) if dii_trend else None,
                promoter_pos_streak=int(promoter_trend.get("pos_streak") or 0) if promoter_trend else None,
                retail_neg_streak=int(retail_trend.get("neg_streak") or 0) if retail_trend else None,
                fii_trend_direction=fii_trend.get("direction"),
                dii_trend_direction=dii_trend.get("direction"),
                promoter_trend_direction=promoter_trend.get("direction"),
                retail_trend_direction=retail_trend.get("direction"),
                trend_3m=r.trend_3m,
                fetched_at=(c.updated_at if c else now),
                # B2/B3 — Rerating KPIs (unified snapshot preferred)
                **kpi,
                rerating_confidence=(rr.confidence if rr is not None else None),
            )
        )
    return metrics


def get_momentum_for_symbol(db: Session, symbol: str, *, force_refresh: bool = False) -> WatchlistMetric:
    metrics = get_watchlist_metrics(db, [symbol], force_refresh=force_refresh)
    if not metrics:
        raise ValueError("No momentum data")
    return metrics[0]


STALE_UNTRACKED_DAYS = 14


def refresh_cached_momentum_batch(limit: int = 500) -> dict[str, int]:
    """Scheduled refresh for watchlist + holdings symbols only.

    Intentionally excludes symbols that are only in stock_momentum but not
    in the active watchlist or holdings — those are stale rows from previous
    sessions and should not trigger live API calls.
    """
    with SessionLocal() as db:
        holding_symbols = set(db.scalars(select(Holding.symbol)).all())
        watchlist_symbols = set(db.scalars(select(WatchlistItem.symbol)).all())
        # Only symbols you actively track — watchlist OR holdings
        active = watchlist_symbols | holding_symbols
        symbols = sorted(active)[: max(1, min(limit, 1000))]
        if not symbols:
            return {"attempted": 0, "updated": 0}

        # Clean up rows for symbols no longer tracked — but only once nobody has refreshed
        # them for STALE_UNTRACKED_DAYS. IPO / scanner pages compute momentum for their own
        # (untracked) symbols; deleting those every 15 min made the pages recompute them and
        # could delete rows mid-request (ObjectDeletedError on /watchlist/metrics).
        cutoff = datetime.now(timezone.utc) - timedelta(days=STALE_UNTRACKED_DAYS)
        stale = set(
            db.scalars(
                select(StockMomentum.symbol).where(StockMomentum.updated_at < cutoff)
            ).all()
        ) - {plain_symbol(s) for s in active} - active
        if stale:
            from sqlalchemy import delete as sa_delete
            db.execute(sa_delete(StockMomentum).where(StockMomentum.symbol.in_(stale)))
            db.commit()
            logger.info("Removed %d stale stock_momentum rows: %s", len(stale), sorted(stale))

        get_watchlist_metrics(db, symbols, force_refresh=True)
        return {"attempted": len(symbols), "updated": len(symbols), "stale_removed": len(stale)}
