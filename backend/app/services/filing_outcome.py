"""What the market did around a company filing: trend before it, delivery and price after it.

Stored on the filing so it can be re-tested later from the app's own data. Information only.

- Reaction day: the filing's day if filed before 15:30, otherwise the next trading day.
- day1_pct / week_pct: close of the reaction day / of the 5th trading day, against the close before it.
- delivery_x: shares delivered on the reaction day against the average of the 20 trading days before.

A candle is used only if it was saved after that day's close, so a half-finished day never counts.
"""

from __future__ import annotations

import logging
from bisect import bisect_left
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import DeliveryDailyMetric, OhlcvDaily
from ..models_filings import CorporateFiling
from . import delivery
from .filing_verdict import is_falling, is_rising

logger = logging.getLogger(__name__)

WINDOW_DAYS = 14            # how far back the daily run still fills results in
DELIVERY_LOOKBACK_DAYS = 60  # 20 trading days of usual delivery before the week ahead of a filing
WEEK_SESSIONS = 5
MIN_PRIOR_DAYS = 10
MAX_DAY_MOVE = 25.0         # beyond the circuit limit: an unadjusted split or bonus, not a reaction
MAX_WEEK_MOVE = 60.0
_CLOSE_UTC = time(10, 0)    # 15:30 IST

Candles = dict[date, tuple[float, Optional[datetime]]]  # day -> (close, fetched_at in UTC)


def reaction_cutoff(filed_at: datetime) -> date:
    """First day whose trading could react to the filing (filed_at is IST)."""
    return filed_at.date() + timedelta(days=0 if (filed_at.hour, filed_at.minute) < (15, 30) else 1)


def _final(day: date, fetched_at: Optional[datetime]) -> bool:
    return fetched_at is not None and fetched_at.replace(tzinfo=None) >= datetime.combine(day, _CLOSE_UTC)


def _move(close: float, base: float, limit: float) -> Optional[float]:
    pct = (close / base - 1) * 100
    return round(pct, 2) if abs(pct) <= limit else None


def price_moves(candles: Candles, filed_at: datetime) -> tuple[Optional[date], Optional[float], Optional[float]]:
    """(reaction day, day-1 %, one-week %). None where not known yet."""
    days = sorted(candles)
    cutoff = reaction_cutoff(filed_at)
    i = bisect_left(days, cutoff)
    if i == 0 or i >= len(days):
        return None, None, None
    day, before = days[i], days[i - 1]
    if (day - cutoff).days > 5 or (day - before).days > 10:  # candles missing around the news
        return None, None, None
    if not (_final(day, candles[day][1]) and _final(before, candles[before][1])):
        return None, None, None
    base = candles[before][0]
    day1 = _move(candles[day][0], base, MAX_DAY_MOVE)
    week = None
    j = i + WEEK_SESSIONS - 1
    if day1 is not None and j < len(days) and (days[j] - day).days <= 12 and _final(days[j], candles[days[j]][1]):
        week = _move(candles[days[j]][0], base, MAX_WEEK_MOVE)
    return day, day1, week


def delivery_multiple(delivered: dict[date, float], day: date) -> Optional[float]:
    """Delivered shares on *day* against the average of the (up to 20) trading days before it."""
    prior = [delivered[d] for d in sorted(delivered) if day - timedelta(days=40) <= d < day][-20:]
    if day not in delivered or len(prior) < MIN_PRIOR_DAYS or not sum(prior):
        return None
    return round(delivered[day] / (sum(prior) / len(prior)), 2)


def week_view(candles: Candles, delivered: dict[date, float], filed_at: datetime) -> Optional[dict]:
    """Price and delivery from a week before the filing to up to a week after it (finished days only).

    News is often in the market days before the company files it, so the filing day alone misses it.
    """
    days = [d for d in sorted(candles) if _final(d, candles[d][1])]
    i = bisect_left(days, reaction_cutoff(filed_at))
    if i <= WEEK_SESSIONS or (reaction_cutoff(filed_at) - days[i - 1]).days > 10:  # too little, or stale prices
        return None
    start = i - WEEK_SESSIONS
    span, before = days[start:i + WEEK_SESSIONS], days[start - 1]
    moves = [(d, (candles[d][0] / candles[p][0] - 1) * 100) for p, d in zip([before, *span], span)]
    if any(abs(m) > MAX_DAY_MOVE for _, m in moves):  # an unadjusted split or bonus
        return None
    big_day, big = max(moves, key=lambda m: abs(m[1]))
    view = {"from": span[0], "to": span[-1],
            "price_pct": round((candles[span[-1]][0] / candles[before][0] - 1) * 100, 1),
            "big_day": big_day, "big_pct": round(big, 1), "delivery_x": None, "peak_day": None, "peak_x": None}
    usual = [delivered[d] for d in sorted(delivered) if span[0] - timedelta(days=40) <= d < span[0]][-20:]
    now = {d: delivered[d] for d in span if d in delivered}
    if len(usual) >= MIN_PRIOR_DAYS and sum(usual) and len(now) >= 3:
        base = sum(usual) / len(usual)
        peak = max(now, key=now.get)
        view |= {"delivery_x": round(sum(now.values()) / len(now) / base, 1),
                 "peak_day": peak, "peak_x": round(now[peak] / base, 1)}
    return view


def week_views(db: Session, filed: dict[str, list[datetime]], *, fetch_delivery: bool = True
               ) -> dict[str, list[Optional[dict]]]:
    """For each symbol, a week_view per entry of filed[symbol]; delivery files are fetched first if asked."""
    if fetch_delivery and filed:
        delivery._cache_missing_daily_rows(db, sorted(filed), lookback_days=DELIVERY_LOOKBACK_DAYS)
    D = DeliveryDailyMetric
    views = {}
    for symbol, times in filed.items():
        since = min(times).date() - timedelta(days=DELIVERY_LOOKBACK_DAYS + 10)
        delivered = dict(db.execute(select(D.trade_date, D.delivered_quantity)
                                    .where(D.symbol == symbol, D.trade_date >= since)).all())
        candles = candles_of(db, symbol, since)
        views[symbol] = [week_view(candles, delivered, at) for at in times]
    return views


def candles_of(db: Session, symbol: str, since: date) -> Candles:
    rows = db.execute(select(OhlcvDaily.trade_date, OhlcvDaily.close, OhlcvDaily.fetched_at)
                      .where(OhlcvDaily.symbol.in_((symbol, f"{symbol}.NS")), OhlcvDaily.close > 0,
                             OhlcvDaily.trade_date >= since)
                      .order_by(OhlcvDaily.trade_date, OhlcvDaily.fetched_at)).all()
    return {d: (c, at) for d, c, at in rows}  # one candle per day, the latest fetched


def set_trend(filing: CorporateFiling, candles: Candles) -> None:
    """Uptrend / downtrend from the closes the market had before it could react."""
    cutoff = reaction_cutoff(filing.filed_at)
    closes = [candles[d][0] for d in sorted(candles) if cutoff - timedelta(days=420) <= d < cutoff]
    filing.falling, filing.rising = is_falling(closes), is_rising(closes)


def update_outcomes(db: Session, now: datetime, *, days: int = WINDOW_DAYS, fetch_delivery: bool = True,
                    history: Optional[dict[str, dict[date, float]]] = None) -> dict[str, int]:
    """Fill trend, day-1, week and delivery on filings of the last *days* that miss any of them.

    history: extra delivered quantities {symbol: {day: shares}} for a back-fill without downloads.
    """
    F = CorporateFiling
    todo = db.scalars(select(F).where(F.filed_at >= now - timedelta(days=days),
                                      or_(F.rising.is_(None), F.day1_pct.is_(None), F.week_pct.is_(None),
                                          F.delivery_x.is_(None)))).all()
    by_symbol: dict[str, list[CorporateFiling]] = {}
    for f in todo:
        by_symbol.setdefault(f.symbol, []).append(f)

    waiting: dict[str, list[tuple[CorporateFiling, date]]] = {}  # still without delivery
    counts = {"day1": 0, "week": 0, "delivery": 0}
    for symbol, filings in by_symbol.items():
        oldest = min(f.filed_at for f in filings).date()
        candles = candles_of(db, symbol, oldest - timedelta(days=430))
        for f in filings:
            if f.rising is None:
                set_trend(f, candles)
            day, day1, week = price_moves(candles, f.filed_at)
            if f.day1_pct is None and day1 is not None:
                f.day1_pct = day1
                counts["day1"] += 1
            if f.week_pct is None and week is not None:
                f.week_pct = week
                counts["week"] += 1
            if f.delivery_x is None and f.day1_pct is not None and day is not None:
                waiting.setdefault(symbol, []).append((f, day))
    db.commit()  # before the downloads below, so the database is not held

    if not waiting:
        return counts
    if fetch_delivery:
        delivery._cache_missing_daily_rows(db, sorted(waiting), lookback_days=DELIVERY_LOOKBACK_DAYS)
    D = DeliveryDailyMetric
    for symbol, pairs in waiting.items():
        delivered = dict((history or {}).get(symbol, {}))
        since = min(day for _, day in pairs) - timedelta(days=45)
        delivered.update(db.execute(select(D.trade_date, D.delivered_quantity)
                                    .where(D.symbol == symbol, D.trade_date >= since)).all())
        for f, day in pairs:
            f.delivery_x = delivery_multiple(delivered, day)
            counts["delivery"] += f.delivery_x is not None
    db.commit()
    return counts
