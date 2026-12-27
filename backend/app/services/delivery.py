from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import DeliveryDailyMetric, DeliveryMetric
from ..schemas.common import DeliveryMetricRead
from .background_refresh import BackgroundRefresh
from .momentum import get_watchlist_metrics

logger = logging.getLogger(__name__)
NSE_MTO_URL = "https://archives.nseindia.com/archives/equities/mto/MTO_{date}.DAT"
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (AlphaNeuron delivery analytics)",
    "Accept": "text/plain,*/*",
    "Referer": "https://www.nseindia.com/",
}


@dataclass
class DeliveryDay:
    symbol: str
    trade_date: date
    traded_quantity: float
    delivered_quantity: float
    delivery_pct: float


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
    return (datetime.now(timezone.utc) - t).total_seconds() < settings.delivery_cache_ttl_seconds


def _parse_float(raw: str) -> Optional[float]:
    try:
        return float(raw.replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _fetch_mto_for_date(day: date, symbols: set[str]) -> list[DeliveryDay]:
    """Fetch NSE MTO delivery file for a date and return rows for requested symbols.

    MTO files are official NSE delivery stats. We cache parsed daily rows in
    SQLite because archives are immutable and rate-limited.
    """
    url = NSE_MTO_URL.format(date=day.strftime("%d%m%Y"))
    try:
        with httpx.Client(timeout=12.0, headers=NSE_HEADERS, follow_redirects=True) as client:
            res = client.get(url)
            if res.status_code == 404:
                return []
            res.raise_for_status()
            text = res.text
    except Exception as e:
        logger.debug("NSE MTO fetch failed for %s: %s", day, e)
        return []

    rows: list[DeliveryDay] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("Record Type", "Security Wise")):
            continue
        parts = [p.strip() for p in line.split(",")]
        # Expected: 20,Sr No,Symbol,Series,Traded Qty,Deliverable Qty,% Delivery
        if len(parts) < 7:
            continue
        if parts[0] != "20":
            continue
        symbol = parts[2].upper()
        series = parts[3].upper()
        if symbol not in symbols or series != "EQ":
            continue
        traded = _parse_float(parts[4])
        delivered = _parse_float(parts[5])
        pct = _parse_float(parts[6])
        if traded is None or delivered is None:
            continue
        if pct is None:
            pct = (delivered / traded * 100.0) if traded else 0.0
        rows.append(
            DeliveryDay(
                symbol=symbol,
                trade_date=day,
                traded_quantity=traded,
                delivered_quantity=delivered,
                delivery_pct=pct,
            )
        )
    return rows


def _cache_missing_daily_rows(db: Session, symbols: list[str], lookback_days: int = 45) -> None:
    if not symbols:
        return
    symbol_set = set(symbols)
    today = date.today()
    start = today - timedelta(days=lookback_days)
    existing_pairs = {
        (row.symbol, row.trade_date)
        for row in db.scalars(
            select(DeliveryDailyMetric).where(
                DeliveryDailyMetric.symbol.in_(symbols),
                DeliveryDailyMetric.trade_date >= start,
            )
        ).all()
    }

    pending: list[dict] = []
    for offset in range(lookback_days + 1):
        day = today - timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        # If every symbol already has a row for this date, skip the archive file.
        if all((sym, day) in existing_pairs for sym in symbols):
            continue
        fetched = _fetch_mto_for_date(day, symbol_set)
        for row in fetched:
            if (row.symbol, row.trade_date) in existing_pairs:
                continue
            pending.append(
                {
                    "symbol": row.symbol,
                    "trade_date": row.trade_date,
                    "traded_quantity": row.traded_quantity,
                    "delivered_quantity": row.delivered_quantity,
                    "delivery_pct": row.delivery_pct,
                    "fetched_at": datetime.now(timezone.utc),
                }
            )
            existing_pairs.add((row.symbol, row.trade_date))
    # Conflict-safe write: a concurrent request / the 15-min batch job may have inserted the same
    # (symbol, trade_date) since we read `existing_pairs`; that must be a no-op, not a 500.
    for i in range(0, len(pending), 500):
        db.execute(sqlite_insert(DeliveryDailyMetric).values(pending[i : i + 500]).on_conflict_do_nothing())
    if pending:
        db.commit()


def _strength(avg_pct: Optional[float]) -> str:
    if avg_pct is None:
        return "No Data"
    if avg_pct >= 70:
        return "Strong Accumulation"
    if avg_pct >= 55:
        return "Healthy Buying"
    if avg_pct >= 40:
        return "Neutral"
    if avg_pct >= 25:
        return "Weak Participation"
    return "Speculative Activity"


def _trend(rows: list[DeliveryDailyMetric]) -> str:
    vals = [r.delivery_pct for r in rows if r.delivery_pct is not None]
    if len(vals) < 6:
        return "stable"
    recent = sum(vals[-5:]) / 5
    prior = sum(vals[-10:-5]) / 5 if len(vals) >= 10 else sum(vals[:-5]) / len(vals[:-5])
    if recent > prior + 3:
        return "increasing"
    if recent < prior - 3:
        return "decreasing"
    return "stable"


def _ai_delivery_signal(
    *, price_1m_pct: Optional[float], avg_1m: Optional[float], trend: str
) -> str:
    price_up = price_1m_pct is not None and price_1m_pct > 3
    price_down = price_1m_pct is not None and price_1m_pct < -3
    price_sideways = price_1m_pct is not None and -3 <= price_1m_pct <= 3
    delivery_up = trend == "increasing"
    high_delivery = avg_1m is not None and avg_1m >= 55

    if price_up and delivery_up and high_delivery:
        return "Strong Breakout"
    if price_up and delivery_up:
        return "Accumulation"
    if price_up and trend == "decreasing":
        return "Weak Rally"
    if price_down and delivery_up:
        return "Distribution"
    if price_sideways and delivery_up:
        return "Accumulation"
    return "Neutral"


def _delivery_spike(vals: list[float]) -> Optional[float]:
    if len(vals) < 6:
        return None
    recent = vals[-1]
    base = vals[-21:-1] if len(vals) >= 22 else vals[:-1]
    if not base:
        return None
    avg = sum(base) / len(base)
    return recent - avg


def _delivery_divergence(price_1m_pct: Optional[float], trend: str) -> str:
    if price_1m_pct is None:
        return "unknown"
    if price_1m_pct > 3 and trend == "increasing":
        return "price_up_delivery_up"
    if price_1m_pct > 3 and trend == "decreasing":
        return "weak_rally"
    if price_1m_pct < -3 and trend == "increasing":
        return "distribution"
    if -3 <= price_1m_pct <= 3 and trend == "increasing":
        return "base_formation"
    return "neutral"


def _upsert_rollups(db: Session, symbols: list[str]) -> None:
    if not symbols:
        return
    cutoff = date.today() - timedelta(days=60)
    rows = db.scalars(
        select(DeliveryDailyMetric)
        .where(
            DeliveryDailyMetric.symbol.in_(symbols),
            DeliveryDailyMetric.trade_date >= cutoff,
        )
        .order_by(DeliveryDailyMetric.symbol.asc(), DeliveryDailyMetric.trade_date.asc())
    ).all()
    by_symbol: dict[str, list[DeliveryDailyMetric]] = {s: [] for s in symbols}
    for row in rows:
        by_symbol.setdefault(row.symbol, []).append(row)

    price_metrics = {m.symbol: m for m in get_watchlist_metrics(db, symbols)}
    existing = {
        row.symbol: row
        for row in db.scalars(
            select(DeliveryMetric).where(DeliveryMetric.symbol.in_(symbols))
        ).all()
    }
    now = datetime.now(timezone.utc)
    for symbol in symbols:
        drows = by_symbol.get(symbol, [])
        vals = [r.delivery_pct for r in drows if r.delivery_pct is not None]
        avg_1w = (sum(vals[-5:]) / len(vals[-5:])) if len(vals[-5:]) else None
        avg_1m = (sum(vals[-21:]) / len(vals[-21:])) if len(vals[-21:]) else None
        trend = _trend(drows)
        strength = _strength(avg_1m if avg_1m is not None else avg_1w)
        price_1m = price_metrics.get(symbol).return_1m_pct if price_metrics.get(symbol) else None
        spike = _delivery_spike(vals)
        divergence = _delivery_divergence(price_1m, trend)
        signal = _ai_delivery_signal(price_1m_pct=price_1m, avg_1m=avg_1m, trend=trend)
        if divergence == "base_formation":
            signal = "Base Formation"
        detail = f"{divergence}; spike={spike:.2f}" if spike is not None else divergence

        metric = existing.get(symbol)
        if metric is None:
            metric = DeliveryMetric(symbol=symbol)
            db.add(metric)
        metric.avg_delivery_1w = avg_1w
        metric.avg_delivery_1m = avg_1m
        metric.delivery_trend = trend
        metric.delivery_strength = strength
        metric.ai_delivery_signal = signal
        metric.delivery_spike = spike
        metric.delivery_divergence = divergence
        metric.delivery_signal_detail = detail
        metric.updated_at = now
    db.commit()


def _refresh_delivery(symbols: list[str]) -> None:
    with SessionLocal() as db:
        get_delivery_metrics(db, symbols)


_delivery_refresh = BackgroundRefresh("delivery-refresh", _refresh_delivery)


def get_delivery_metrics(
    db: Session,
    symbols: Iterable[str],
    *,
    force_refresh: bool = False,
    wait: bool = True,
) -> list[DeliveryMetricRead]:
    cleaned = _clean_symbols(symbols)
    if not cleaned:
        return []

    cached = {
        row.symbol: row
        for row in db.scalars(
            select(DeliveryMetric).where(DeliveryMetric.symbol.in_(cleaned))
        ).all()
    }
    stale = [s for s in cleaned if force_refresh or s not in cached or not _fresh(cached[s].updated_at)]
    if stale and not (wait or force_refresh):
        _delivery_refresh.add(stale)
    elif stale:
        _cache_missing_daily_rows(db, stale)
        _upsert_rollups(db, stale)

    rows = {
        row.symbol: row
        for row in db.scalars(
            select(DeliveryMetric).where(DeliveryMetric.symbol.in_(cleaned))
        ).all()
    }
    out: list[DeliveryMetricRead] = []
    for symbol in cleaned:
        row = rows.get(symbol)
        if row is None:
            out.append(DeliveryMetricRead(symbol=symbol))
            continue
        out.append(
            DeliveryMetricRead(
                symbol=row.symbol,
                avg_delivery_1w=row.avg_delivery_1w,
                avg_delivery_1m=row.avg_delivery_1m,
                delivery_trend=row.delivery_trend,
                delivery_strength=row.delivery_strength,
                ai_delivery_signal=row.ai_delivery_signal,
                delivery_spike=row.delivery_spike,
                delivery_divergence=row.delivery_divergence,
                delivery_signal_detail=row.delivery_signal_detail,
                updated_at=row.updated_at,
            )
        )
    return out


def get_delivery_metric_for_symbol(
    db: Session, symbol: str, *, force_refresh: bool = False, wait: bool = True
) -> DeliveryMetricRead:
    rows = get_delivery_metrics(db, [symbol], force_refresh=force_refresh, wait=wait)
    if not rows:
        raise ValueError("No delivery data")
    return rows[0]


def refresh_cached_delivery_batch(limit: int = 500) -> dict[str, int]:
    with SessionLocal() as db:
        rows = db.scalars(
            select(DeliveryMetric)
            .order_by(DeliveryMetric.updated_at.asc())
            .limit(max(1, min(limit, 1000)))
        ).all()
        symbols = [r.symbol for r in rows]
        if not symbols:
            return {"attempted": 0, "updated": 0}
        get_delivery_metrics(db, symbols, force_refresh=True)
        return {"attempted": len(symbols), "updated": len(symbols)}
