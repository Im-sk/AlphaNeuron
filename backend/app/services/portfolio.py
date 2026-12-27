"""Portfolio aggregation: current value, P&L, weighted KPIs, sector breakdown."""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Account, Holding
from ..schemas.common import HoldingDetail, PortfolioSummary, SectorSlice
from .fundamentals import get_fundamentals
from .portfolio_math import harmonic_pe, load_stock_metrics, weighted_mean
from .yfinance_client import QuoteInfo, get_quotes, to_yf_symbol

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# In-process cache for portfolio summary (avoids re-fetching Yahoo on every
# page load while the price_cache TTL is still valid).
# ---------------------------------------------------------------------------
_SUMMARY_CACHE_TTL = 300  # seconds — 5 minutes
_summary_cache: dict[str, tuple[PortfolioSummary, float]] = {}  # key → (result, ts)
_summary_lock = threading.Lock()


def _resolve_account_ids(db: Session, accounts_param: Optional[str]) -> list[int]:
    if accounts_param is None or accounts_param.strip().lower() in ("", "all"):
        return [a.id for a in db.scalars(select(Account)).all()]
    ids: list[int] = []
    for part in accounts_param.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.append(int(part))
        except ValueError:
            continue
    return ids


# Backward-compatible name; the single definition lives in portfolio_math.
_weighted = weighted_mean


def invalidate_summary_cache() -> None:
    """Call after Kite sync or any write that changes portfolio state."""
    with _summary_lock:
        _summary_cache.clear()
    logger.debug("Portfolio summary cache invalidated")


def compute_summary(
    db: Session,
    accounts_param: Optional[str],
    *,
    force_price_refresh: bool = False,
    risk_range: str = "1Y",
) -> PortfolioSummary:
    cache_key = ((accounts_param or "all").strip().lower(), (risk_range or "1Y").upper())
    if not force_price_refresh:
        with _summary_lock:
            entry = _summary_cache.get(cache_key)
        if entry is not None:
            result, ts = entry
            if time.monotonic() - ts < _SUMMARY_CACHE_TTL:
                logger.debug("Portfolio summary cache hit: %s", cache_key)
                return result

    account_ids = _resolve_account_ids(db, accounts_param)
    if not account_ids:
        return PortfolioSummary(
            accounts=[],
            invested=0.0,
            current_value=0.0,
            day_pnl=0.0,
            day_pnl_pct=0.0,
            total_pnl=0.0,
            total_pnl_pct=0.0,
            as_of=datetime.now(timezone.utc),
        )

    # Aggregate holdings across accounts: same symbol may appear in multiple accounts
    holdings = db.scalars(
        select(Holding).where(Holding.account_id.in_(account_ids))
    ).all()

    if not holdings:
        return PortfolioSummary(
            accounts=account_ids,
            invested=0.0,
            current_value=0.0,
            day_pnl=0.0,
            day_pnl_pct=0.0,
            total_pnl=0.0,
            total_pnl_pct=0.0,
            as_of=datetime.now(timezone.utc),
        )

    # Aggregate: symbol -> (total_qty, weighted avg price, exchange pref)
    agg: dict[str, dict] = defaultdict(
        lambda: {"qty": 0.0, "invested": 0.0, "exchange": "NSE"}
    )
    for h in holdings:
        a = agg[h.symbol]
        a["qty"] += h.quantity
        a["invested"] += h.quantity * h.avg_price
        if h.exchange:
            a["exchange"] = h.exchange

    # ---------------------------------------------------------------------------
    # Latest Kite quote per symbol — prefer freshest timestamp per symbol.
    # ---------------------------------------------------------------------------
    kite_best: dict[
        str, tuple[Optional[float], Optional[float], Optional[datetime]]
    ] = {}
    for h in holdings:
        if h.kite_last_price is None:
            continue
        ts = h.kite_quote_at
        prev = kite_best.get(h.symbol)
        if prev is None:
            kite_best[h.symbol] = (h.kite_last_price, h.kite_close_price, ts)
        else:
            _, _, pts = prev
            if ts is not None and (pts is None or ts >= pts):
                kite_best[h.symbol] = (h.kite_last_price, h.kite_close_price, ts)

    # ---------------------------------------------------------------------------
    # Fast path: if every symbol has a Kite price, skip the Yahoo API call
    # entirely.  Kite syncs every ~1 min during market hours so this is almost
    # always true.  Sector/fundamentals enrichment still uses the DB cache below.
    # ---------------------------------------------------------------------------
    all_have_kite = len(kite_best) == len(agg) and all(
        kite_best[sym][0] is not None for sym in agg
    )
    symbol_map: dict[str, str] = {
        sym: to_yf_symbol(sym, a["exchange"]) for sym, a in agg.items()
    }
    if all_have_kite and not force_price_refresh:
        # All holdings have live Kite prices — use stale DB cache for sector/name
        # only; do NOT trigger a Yahoo network fetch.
        quotes = get_quotes(db, symbol_map.values(), force_refresh=False, serve_stale=True)
        logger.debug(
            "Portfolio summary: all %d symbols have Kite prices — serving sector/name from stale cache",
            len(agg),
        )
    else:
        quotes = get_quotes(db, symbol_map.values(), force_refresh=force_price_refresh)
    # Fundamentals are NOT refreshed when force_price_refresh=True.
    # Price refresh = fresh Kite/Yahoo prices only.
    # Fundamentals stay on their own 24h TTL; use Screener button / scheduler to refresh.
    fundamentals = get_fundamentals(db, agg.keys(), force_refresh=False)
    # Canonical PE / ROE / ROCE (unified snapshot first, normalised units) — the
    # same per-stock values the Fundamentals panel and KPI baskets use.
    canon = load_stock_metrics(db, agg.keys())

    details: list[HoldingDetail] = []
    unmatched: list[str] = []

    total_invested = 0.0
    total_current = 0.0
    total_day_pnl = 0.0
    total_prev_value = 0.0

    pe_points: list[tuple[Optional[float], float]] = []
    peg_points: list[tuple[Optional[float], float]] = []
    beta_points: list[tuple[Optional[float], float]] = []
    roe_points: list[tuple[Optional[float], float]] = []
    roce_points: list[tuple[Optional[float], float]] = []
    sector_values: dict[str, float] = defaultdict(float)

    for sym, a in agg.items():
        yf_sym = symbol_map[sym]
        q: Optional[QuoteInfo] = quotes.get(yf_sym)
        f = fundamentals.get(sym)
        cm = canon.get(sym) or {}
        pe = cm.get("pe") if cm.get("pe") is not None else (f.pe if f else None)
        roe = cm.get("roe") if cm.get("roe") is not None else (f.roe if f else None)
        roce = cm.get("roce") if cm.get("roce") is not None else (f.roce if f else None)
        qty = a["qty"]
        invested = a["invested"]
        avg_price = invested / qty if qty > 0 else 0.0

        kq = kite_best.get(sym)
        last_price: Optional[float] = None
        prev_close: Optional[float] = None
        if kq is not None:
            last_price, prev_close, _ = kq
        if q is not None:
            if last_price is None:
                last_price = q.price
            if prev_close is None:
                prev_close = q.previous_close

        if last_price is None:
            unmatched.append(sym)

        current_value = last_price * qty if last_price is not None else None
        prev_value = prev_close * qty if prev_close is not None else None
        day_pnl = (
            (last_price - prev_close) * qty
            if (last_price is not None and prev_close is not None)
            else None
        )
        total_pnl = (last_price - avg_price) * qty if last_price is not None else None
        total_pnl_pct = (
            (total_pnl / invested * 100.0)
            if (total_pnl is not None and invested > 0)
            else None
        )

        total_invested += invested
        if current_value is not None:
            total_current += current_value
        if prev_value is not None:
            total_prev_value += prev_value
        if day_pnl is not None:
            total_day_pnl += day_pnl

        weight = current_value if current_value is not None else 0.0
        if q is not None and weight > 0:
            sector = q.sector or "Unknown"
            sector_values[sector] += weight
        if weight > 0:
            pe_points.append((pe, weight))
            roe_points.append((roe, weight))
            roce_points.append((roce, weight))
        if f is not None and weight > 0:
            peg_points.append((f.peg, weight))
            beta_points.append((f.beta, weight))

        details.append(
            HoldingDetail(
                symbol=sym,
                long_name=q.long_name if q else None,
                sector=q.sector if q else None,
                quantity=qty,
                avg_price=avg_price,
                last_price=last_price,
                previous_close=prev_close,
                invested=invested,
                current_value=current_value,
                day_pnl=day_pnl,
                total_pnl=total_pnl,
                total_pnl_pct=total_pnl_pct,
                pe=pe,
                peg=f.peg if f else None,
                beta=f.beta if f else None,
                roe=roe,
                roce=roce,
                eps=f.eps if f else None,
                book_value=f.book_value if f else None,
                debt_to_equity=f.debt_to_equity if f else None,
                market_cap=f.market_cap if f else (q.market_cap if q else None),
                dividend_yield=f.dividend_yield if f else None,
                sales_growth=f.sales_growth if f else None,
                profit_growth=f.profit_growth if f else None,
                operating_margin=f.operating_margin if f else None,
                net_profit_margin=f.net_profit_margin if f else None,
                fundamentals_source=f.source if f else None,
                fundamentals_confidence=f.confidence_score if f else None,
                fundamentals_updated_at=f.updated_at if f else None,
            )
        )

    details.sort(key=lambda d: (d.current_value or 0.0), reverse=True)

    total_pnl = total_current - total_invested if total_current > 0 else 0.0
    total_pnl_pct = (
        (total_pnl / total_invested * 100.0) if total_invested > 0 else 0.0
    )
    day_pnl_pct = (
        (total_day_pnl / total_prev_value * 100.0) if total_prev_value > 0 else 0.0
    )

    sector_total = sum(sector_values.values())
    sector_breakdown = [
        SectorSlice(sector=s, value=v, pct=(v / sector_total * 100.0) if sector_total else 0.0)
        for s, v in sorted(sector_values.items(), key=lambda kv: kv[1], reverse=True)
    ]

    from .portfolio_risk_metrics import compute_portfolio_risk_metrics

    risk = compute_portfolio_risk_metrics(db, account_ids, risk_range)

    result = PortfolioSummary(
        accounts=account_ids,
        invested=round(total_invested, 2),
        current_value=round(total_current, 2),
        day_pnl=round(total_day_pnl, 2),
        day_pnl_pct=round(day_pnl_pct, 4),
        total_pnl=round(total_pnl, 2),
        total_pnl_pct=round(total_pnl_pct, 4),
        weighted_pe=harmonic_pe(pe_points),
        weighted_peg=_weighted(peg_points),
        weighted_beta=_weighted(beta_points),
        weighted_roe=_weighted(roe_points),
        weighted_roce=_weighted(roce_points),
        **risk.as_dict(),
        sector_breakdown=sector_breakdown,
        holdings=details,
        unmatched_symbols=sorted(set(unmatched)),
        as_of=datetime.now(timezone.utc),
    )
    with _summary_lock:
        _summary_cache[cache_key] = (result, time.monotonic())
    return result
