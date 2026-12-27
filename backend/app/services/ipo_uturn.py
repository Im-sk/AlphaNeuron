"""IPO U-Turn Strategy Scanner — post-listing correction + recovery trigger.

Complements the existing client-side IPO Trading scanner (IpoStrategyScanner),
which filters watchlist metrics by distance-from-52w-high + price > EMA50.
This service computes ATH **since listing** from OHLCV and classifies stages.

---------------------------------------------------------------------------
Definition (refined)
---------------------------------------------------------------------------
Universe
  IPOListing rows with listing_date within ``lookback_days`` (default 365).

ATH
  Max high since listing_date from ``ohlcv_daily`` (the single daily-bar table).

Correction band
  max_drawdown_from_ath_pct = (ATH − trough_close_or_low) / ATH × 100
  Default interesting band: ``min_corr``–``max_corr`` (5–15%).

Stages
  Broken (>15%)     max_dd > max_corr
  U-turn confirmed  last close ≥ ATH×0.98 AND some session in the last
                    ``uturn_lookback`` bars had close ≤ ATH×0.95 AND
                    5-day EMA slope is rising (EMA5[t] > EMA5[t−1])
  Turning           dip ≤ ATH×0.95 in lookback AND rising EMA5 AND
                    close still < ATH×0.98 (recovering but not confirmed)
  Correcting        max_dd in [min_corr, max_corr], no rising recovery yet

Volume / delivery confirmation (optional, read-only)
  volume_confirmed   recent 5d avg volume ≥ 1.2× prior 20d avg
  delivery_confirmed DeliveryDailyMetric recent 5d avg delivery_pct
                     ≥ prior 20d avg (when rows exist)

Confidence
  Starts at 0.55; +0.15 for ≥40 bars; +0.10 for delivery data;
  +0.10 for volume confirmation; −0.20 if <15 bars; floored at 0.15.

Registered in app/main.py.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from ..models import DeliveryDailyMetric, IPOListing, OhlcvDaily
from .price_math import ema_series

logger = logging.getLogger(__name__)

STAGES = (
    "Correcting",
    "Turning",
    "U-turn confirmed",
    "Broken (>15%)",
)

STAGE_PRIORITY = {
    "U-turn confirmed": 0,
    "Turning": 1,
    "Correcting": 2,
    "Broken (>15%)": 3,
}

DEFAULT_LOOKBACK_DAYS = 365
DEFAULT_MIN_CORR = 5.0
DEFAULT_MAX_CORR = 15.0
DEFAULT_LIMIT = 50
DEFAULT_UTURN_LOOKBACK = 20  # sessions
ATH_DIP_RATIO = 0.95        # close ≤ ATH×0.95 = meaningful dip
ATH_RECLAIM_RATIO = 0.98    # close ≥ ATH×0.98 = U-turn reclaim
EMA_PERIOD = 5
VOL_SPIKE_RATIO = 1.2


@dataclass(frozen=True)
class Bar:
    trade_date: date
    open: Optional[float]
    high: Optional[float]
    low: Optional[float]
    close: float
    volume: Optional[float]


_ema_series = ema_series


def _ema5_rising(closes: list[float]) -> bool:
    emas = _ema_series(closes, EMA_PERIOD)
    if len(emas) < 2:
        return False
    a, b = emas[-2], emas[-1]
    if a is None or b is None:
        return False
    return b > a


def _drawdown_pct(ath: float, price: float) -> float:
    if ath <= 0:
        return 0.0
    return max(0.0, (ath - price) / ath * 100.0)


def classify_stage(
    bars: list[Bar],
    *,
    min_corr: float = DEFAULT_MIN_CORR,
    max_corr: float = DEFAULT_MAX_CORR,
    uturn_lookback: int = DEFAULT_UTURN_LOOKBACK,
) -> dict[str, Any]:
    """Classify a synthetic or real OHLCV series (must be ascending by date).

    Returns ath / drawdowns / stage / flags. Does not query the DB.
    """
    gaps: list[str] = []
    if len(bars) < 5:
        gaps.append("insufficient_bars")
        return {
            "ath": None,
            "ath_date": None,
            "max_drawdown_from_ath_pct": None,
            "current_drawdown_pct": None,
            "last_close": bars[-1].close if bars else None,
            "stage": None,
            "had_dip_to_95": False,
            "ema5_rising": False,
            "uturn_confirmed": False,
            "data_gaps": gaps,
        }

    # ATH from highs (fallback to close when high missing)
    ath = 0.0
    ath_date: Optional[date] = None
    for b in bars:
        h = b.high if b.high is not None and b.high > 0 else b.close
        if h > ath:
            ath = h
            ath_date = b.trade_date

    if ath <= 0 or ath_date is None:
        gaps.append("no_ath")
        return {
            "ath": None,
            "ath_date": None,
            "max_drawdown_from_ath_pct": None,
            "current_drawdown_pct": None,
            "last_close": bars[-1].close,
            "stage": None,
            "had_dip_to_95": False,
            "ema5_rising": False,
            "uturn_confirmed": False,
            "data_gaps": gaps,
        }

    # Trough after ATH (prefer low, else close)
    trough = ath
    ath_idx = next(i for i, b in enumerate(bars) if b.trade_date == ath_date)
    for b in bars[ath_idx:]:
        px = b.low if b.low is not None and b.low > 0 else b.close
        if px < trough:
            trough = px

    max_dd = _drawdown_pct(ath, trough)
    last_close = bars[-1].close
    cur_dd = _drawdown_pct(ath, last_close)

    look = bars[-max(1, uturn_lookback) :]
    dip_level = ath * ATH_DIP_RATIO
    reclaim_level = ath * ATH_RECLAIM_RATIO
    had_dip = any(b.close <= dip_level for b in look)
    closes = [b.close for b in bars]
    rising = _ema5_rising(closes)
    uturn = bool(had_dip and last_close >= reclaim_level and rising)

    if max_dd > max_corr:
        stage = "Broken (>15%)"
    elif uturn:
        stage = "U-turn confirmed"
    elif had_dip and rising and last_close < reclaim_level and max_dd >= min_corr:
        stage = "Turning"
    elif min_corr <= max_dd <= max_corr:
        stage = "Correcting"
    else:
        stage = None  # never corrected enough (or already fully reclaimed without dip)

    if len(bars) < 15:
        gaps.append("short_history")

    return {
        "ath": round(ath, 4),
        "ath_date": ath_date.isoformat(),
        "max_drawdown_from_ath_pct": round(max_dd, 2),
        "current_drawdown_pct": round(cur_dd, 2),
        "last_close": round(last_close, 4),
        "stage": stage,
        "had_dip_to_95": had_dip,
        "ema5_rising": rising,
        "uturn_confirmed": uturn,
        "data_gaps": gaps,
    }


def _volume_confirmed(bars: list[Bar]) -> tuple[Optional[bool], Optional[float]]:
    vols = [b.volume for b in bars if b.volume is not None and b.volume > 0]
    if len(vols) < 25:
        return None, None
    recent = sum(vols[-5:]) / 5.0
    prior = sum(vols[-25:-5]) / 20.0
    if prior <= 0:
        return None, None
    ratio = recent / prior
    return ratio >= VOL_SPIKE_RATIO, round(ratio, 3)


def _load_bars(db: Session, symbol: str, since: date) -> tuple[list[Bar], list[str]]:
    """Daily bars from ohlcv_daily since ``since``."""
    gaps: list[str] = []
    by_date: dict[date, Bar] = {}

    try:
        ohlcv_rows = db.scalars(
            select(OhlcvDaily)
            .where(OhlcvDaily.symbol == symbol)
            .where(OhlcvDaily.trade_date >= since)
            .where(OhlcvDaily.close.isnot(None))
            .order_by(OhlcvDaily.trade_date.asc())
        ).all()
    except (OperationalError, ProgrammingError):
        db.rollback()
        ohlcv_rows = []
        gaps.append("ohlcv_daily_unavailable")

    for r in ohlcv_rows:
        if r.close is None:
            continue
        # Prefer first source chronologically; later overwrite only if higher high
        existing = by_date.get(r.trade_date)
        high = float(r.high) if r.high is not None else float(r.close)
        low = float(r.low) if r.low is not None else None
        if existing is None:
            by_date[r.trade_date] = Bar(
                trade_date=r.trade_date,
                open=float(r.open) if r.open is not None else None,
                high=high,
                low=low,
                close=float(r.close),
                volume=float(r.volume) if r.volume is not None else None,
            )
        else:
            # Keep max high across sources for ATH fidelity
            new_high = max(existing.high or existing.close, high)
            lows = [x for x in (existing.low, low) if x is not None]
            by_date[r.trade_date] = Bar(
                trade_date=r.trade_date,
                open=existing.open,
                high=new_high,
                low=min(lows) if lows else None,
                close=float(r.close),  # prefer later ohlcv close
                volume=existing.volume
                if existing.volume is not None
                else (float(r.volume) if r.volume is not None else None),
            )

    if not ohlcv_rows:
        gaps.append("no_ohlcv_daily")
    if not by_date:
        gaps.append("no_price_history")

    bars = [by_date[d] for d in sorted(by_date)]
    return bars, gaps


def _delivery_confirmation(
    db: Session, symbol: str, as_of: date
) -> tuple[Optional[bool], Optional[float], list[str]]:
    gaps: list[str] = []
    try:
        rows = db.scalars(
            select(DeliveryDailyMetric)
            .where(DeliveryDailyMetric.symbol == symbol)
            .where(DeliveryDailyMetric.trade_date >= as_of - timedelta(days=60))
            .where(DeliveryDailyMetric.delivery_pct.isnot(None))
            .order_by(DeliveryDailyMetric.trade_date.asc())
        ).all()
    except (OperationalError, ProgrammingError):
        db.rollback()
        gaps.append("delivery_table_unavailable")
        return None, None, gaps
    if len(rows) < 10:
        gaps.append("no_delivery_history")
        return None, None, gaps
    pcts = [float(r.delivery_pct) for r in rows if r.delivery_pct is not None]
    if len(pcts) < 10:
        gaps.append("sparse_delivery")
        return None, None, gaps
    recent = sum(pcts[-5:]) / 5.0
    prior = sum(pcts[-min(25, len(pcts)) : -5]) / max(1, min(20, len(pcts) - 5))
    if prior <= 0:
        return None, None, gaps
    ratio = recent / prior
    return ratio >= 1.0, round(ratio, 3), gaps


def _confidence(
    bar_count: int,
    *,
    has_delivery: bool,
    volume_ok: Optional[bool],
    gaps: list[str],
) -> float:
    c = 0.55
    if bar_count >= 40:
        c += 0.15
    elif bar_count < 15:
        c -= 0.20
    if has_delivery:
        c += 0.10
    if volume_ok:
        c += 0.10
    return max(0.15, min(0.95, round(c, 2)))


def scan_ipo_uturn(
    db: Session,
    *,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    min_corr: float = DEFAULT_MIN_CORR,
    max_corr: float = DEFAULT_MAX_CORR,
    limit: int = DEFAULT_LIMIT,
    uturn_lookback: int = DEFAULT_UTURN_LOOKBACK,
) -> dict[str, Any]:
    """Scan IPO listings for U-turn / correction stages. Never writes."""
    today = date.today()
    cutoff = today - timedelta(days=max(1, lookback_days))
    listings = db.scalars(
        select(IPOListing)
        .where(IPOListing.listing_date.isnot(None))
        .where(IPOListing.listing_date >= cutoff)
        .order_by(IPOListing.listing_date.desc())
    ).all()

    candidates: list[dict[str, Any]] = []
    skipped_no_history = 0
    skipped_no_stage = 0

    for ipo in listings:
        listing_date = ipo.listing_date
        if listing_date is None:
            continue
        bars, hist_gaps = _load_bars(db, ipo.symbol, listing_date)
        if not bars:
            skipped_no_history += 1
            continue

        classified = classify_stage(
            bars,
            min_corr=min_corr,
            max_corr=max_corr,
            uturn_lookback=uturn_lookback,
        )
        stage = classified.get("stage")
        if stage is None:
            skipped_no_stage += 1
            continue

        # Include Broken always when max_dd > max_corr; band stages when max_dd >= min_corr
        max_dd = classified.get("max_drawdown_from_ath_pct") or 0.0
        if stage != "Broken (>15%)" and max_dd < min_corr:
            skipped_no_stage += 1
            continue

        vol_ok, vol_ratio = _volume_confirmed(bars)
        del_ok, del_ratio, del_gaps = _delivery_confirmation(db, ipo.symbol, bars[-1].trade_date)
        gaps = list(classified.get("data_gaps") or []) + hist_gaps + del_gaps
        # de-dupe gaps preserving order
        seen: set[str] = set()
        uniq_gaps: list[str] = []
        for g in gaps:
            if g not in seen:
                seen.add(g)
                uniq_gaps.append(g)

        conf = _confidence(
            len(bars),
            has_delivery=del_ok is not None,
            volume_ok=vol_ok,
            gaps=uniq_gaps,
        )

        days_since = (today - listing_date).days
        candidates.append(
            {
                "symbol": ipo.symbol,
                "company_name": ipo.company_name,
                "listing_date": listing_date.isoformat(),
                "days_since_listing": days_since,
                "issue_price": ipo.issue_price,
                "ath": classified["ath"],
                "ath_date": classified["ath_date"],
                "max_drawdown_from_ath_pct": classified["max_drawdown_from_ath_pct"],
                "current_drawdown_pct": classified["current_drawdown_pct"],
                "last_close": classified["last_close"],
                "stage": stage,
                "ema5_rising": classified["ema5_rising"],
                "uturn_confirmed": classified["uturn_confirmed"],
                "volume_confirmed": vol_ok,
                "volume_ratio": vol_ratio,
                "delivery_confirmed": del_ok,
                "delivery_ratio": del_ratio,
                "bars": len(bars),
                "confidence": conf,
                "data_gaps": uniq_gaps,
            }
        )

    candidates.sort(
        key=lambda c: (
            STAGE_PRIORITY.get(c["stage"], 9),
            -(c.get("confidence") or 0),
            c.get("current_drawdown_pct") or 0,
        )
    )
    limited = candidates[: max(1, limit)]

    by_stage: dict[str, int] = {s: 0 for s in STAGES}
    for c in candidates:
        by_stage[c["stage"]] = by_stage.get(c["stage"], 0) + 1

    return {
        "params": {
            "lookback_days": lookback_days,
            "min_corr": min_corr,
            "max_corr": max_corr,
            "limit": limit,
            "uturn_lookback": uturn_lookback,
            "ath_dip_ratio": ATH_DIP_RATIO,
            "ath_reclaim_ratio": ATH_RECLAIM_RATIO,
        },
        "universe_count": len(listings),
        "candidate_count": len(candidates),
        "returned": len(limited),
        "by_stage": by_stage,
        "skipped_no_history": skipped_no_history,
        "skipped_no_stage": skipped_no_stage,
        "candidates": limited,
        "meta": {
            "computed_at": datetime.now(timezone.utc).isoformat(),
            "advisory_only": True,
            "note": (
                "ATH is max high since listing. Empty universe usually means "
                "ipo_listings needs NSE refresh (POST /api/ipo/refresh)."
            ),
        },
    }
