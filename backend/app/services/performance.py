"""Historical portfolio value and time-weighted return (TWR).

**Value mode** — absolute ₹ invested vs mark-to-market (legacy Summary chart).

**Return mode** — indexed TWR (100 = range start) vs Nifty 50, cash-aware trade
ledger so sells do not look like performance crashes.

Value-curve dates follow **`_eod_through_date()`** from `nav_daily` — the same
rule the NAV series uses: weekend → previous session, weekday before snapshot
time → previous session, otherwise today. This keeps the performance chart
aligned with all other chart series without an extra Yahoo round-trip.

Value curve: one source — ``portfolio_nav_daily`` (``holdings_mtm`` = value,
``invested`` = basket cost on that day), plus today's live point from
``compute_summary``. (``portfolio_value_daily`` / ``portfolio_snapshots`` were
retired 2026-12-18; their invested amounts were copied into NAV rows.)

Return index prefers a full trade ledger; without trades it falls back to
holdings MTM chained returns (current book only — less accurate after trades).
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Optional

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Account, Holding, PortfolioNavDaily, Trade
from ..schemas.common import PerformancePoint, PerformanceSeries
from .portfolio import _resolve_account_ids, compute_summary
from .yfinance_client import get_historical_closes, to_yf_symbol

logger = logging.getLogger(__name__)

NIFTY_YF_SYMBOL = "^NSEI"

# ---------------------------------------------------------------------------
# Process-level response cache
# Key: (accounts_param, range_key, end_date)
# On non-trading days (weekends) end_date is stable → cache holds all day.
# On trading days the live summary merges a fresh compute_summary on top of
# the cached base; cache TTL is 5 minutes so the line refreshes intraday.
# ---------------------------------------------------------------------------
_PERF_CACHE: dict[tuple, tuple[datetime, PerformanceSeries]] = {}
_PERF_CACHE_LOCK = threading.Lock()
_PERF_CACHE_TTL_SECONDS = 300  # 5 minutes intraday; effectively infinite on weekends


def _perf_cache_get(key: tuple) -> Optional[PerformanceSeries]:
    with _PERF_CACHE_LOCK:
        entry = _PERF_CACHE.get(key)
    if entry is None:
        return None
    cached_at, result = entry
    age = (datetime.utcnow() - cached_at).total_seconds()
    if age > _PERF_CACHE_TTL_SECONDS:
        with _PERF_CACHE_LOCK:
            _PERF_CACHE.pop(key, None)
        return None
    return result


def _perf_cache_set(key: tuple, result: PerformanceSeries) -> None:
    with _PERF_CACHE_LOCK:
        _PERF_CACHE[key] = (datetime.utcnow(), result)


def invalidate_performance_cache(accounts_param: Optional[str] = None) -> None:
    """Called by snapshot job to force fresh data after EOD write."""
    with _PERF_CACHE_LOCK:
        if accounts_param is None:
            _PERF_CACHE.clear()
        else:
            to_del = [k for k in _PERF_CACHE if k[0] == accounts_param]
            for k in to_del:
                del _PERF_CACHE[k]

RANGE_TO_DAYS: dict[str, Optional[int]] = {
    "1W": 7,
    "1M": 30,
    "3M": 90,
    "6M": 180,
    "1Y": 365,
    "3Y": 365 * 3,
    "ALL": None,
}


def _is_nse_weekday(d: date) -> bool:
    """Mon–Fri calendar day (NSE cash week). Used as final safety filter on all point lists."""
    return d.weekday() < 5


def _filter_points_to_nse_weekdays(points: list[PerformancePoint]) -> list[PerformancePoint]:
    return [p for p in points if _is_nse_weekday(p.date)]


def _resolve_date_window(
    db: Session,
    account_ids: list[int],
    range_key: str,
) -> tuple[date, date, list[Trade]]:
    trades = db.scalars(
        select(Trade)
        .where(Trade.account_id.in_(account_ids))
        .order_by(Trade.trade_date.asc())
    ).all()
    from .nav_daily import nav_scope_key as _nav_scope_key
    first_nav = db.scalar(
        select(func.min(PortfolioNavDaily.nav_date)).where(
            PortfolioNavDaily.account_scope == _nav_scope_key(db, account_ids)
        )
    )

    earliest_candidates: list[date] = []
    if trades:
        earliest_candidates.append(trades[0].trade_date)
    if first_nav:
        earliest_candidates.append(first_nav)
    if not earliest_candidates:
        holdings = db.scalars(
            select(Holding).where(Holding.account_id.in_(account_ids))
        ).all()
        if holdings:
            earliest_candidates.append(min(h.uploaded_at.date() for h in holdings))

    earliest = min(earliest_candidates) if earliest_candidates else date.today()
    from .nav_daily import _eod_through_date
    end = _eod_through_date()
    rk = (range_key or "3M").upper()
    days_back = RANGE_TO_DAYS.get(rk, 30)
    if days_back is None:
        start = earliest
        if start >= end:
            start = end - timedelta(days=365 * 8)
    else:
        start = end - timedelta(days=days_back)
    if start > end:
        start = end
    return start, end, trades


def _apply_trade(
    *,
    side: str,
    quantity: float,
    price: float,
    cash: float,
    qty: float,
) -> tuple[float, float, float]:
    """Apply one trade; return (new_cash, new_qty, external_flow).

    External flow = net capital added from outside when buys exceed cash on hand.
    Sale proceeds stay inside the portfolio (cash).
    """
    cf = 0.0
    if side == "BUY":
        cost = quantity * price
        if cash < cost:
            cf += cost - cash
            cash = 0.0
        else:
            cash -= cost
        qty += quantity
    else:
        sell_qty = min(quantity, qty) if qty > 0 else 0.0
        if sell_qty > 0:
            cash += sell_qty * price
            qty -= sell_qty
    return cash, qty, cf


def _ledger_daily_values(
    trades: list[Trade],
    start: date,
    end: date,
) -> list[tuple[date, float, float]]:
    """Cash + holdings MTM per calendar day; external_flow for Modified Dietz TWR."""
    if not trades:
        return []

    by_symbol: dict[str, list[Trade]] = defaultdict(list)
    for t in trades:
        by_symbol[t.symbol].append(t)

    yf_symbols = {sym: to_yf_symbol(sym) for sym in by_symbol.keys()}
    fetch_start = datetime.combine(min(t.trade_date for t in trades), datetime.min.time())
    fetch_end = datetime.combine(end, datetime.min.time()) + timedelta(days=1)
    closes = get_historical_closes(list(yf_symbols.values()) + [NIFTY_YF_SYMBOL], fetch_start, fetch_end)
    if closes.empty:
        logger.warning("Ledger: no historical closes")
        return []

    date_range = pd.date_range(start=start, end=end, freq="D").normalize()
    closes = closes.reindex(date_range).ffill()

    trades_by_date: dict[date, list[Trade]] = defaultdict(list)
    for t in trades:
        trades_by_date[t.trade_date].append(t)

    cash = 0.0
    qty: dict[str, float] = {sym: 0.0 for sym in by_symbol}

    # Establish opening state from trades before the visible window.
    for t in sorted(trades, key=lambda x: (x.trade_date, x.id or 0)):
        if t.trade_date >= start:
            break
        q = qty.get(t.symbol, 0.0)
        cash, new_q, cf = _apply_trade(
            side=t.side,
            quantity=float(t.quantity),
            price=float(t.price),
            cash=cash,
            qty=q,
        )
        if cf > 0:
            cash += cf
        qty[t.symbol] = new_q

    out: list[tuple[date, float, float]] = []
    for d in date_range:
        dd = d.date() if hasattr(d, "date") else d
        day_cf = 0.0
        for t in sorted(trades_by_date.get(dd, []), key=lambda x: x.id or 0):
            q = qty.get(t.symbol, 0.0)
            cash, new_q, cf = _apply_trade(
                side=t.side,
                quantity=float(t.quantity),
                price=float(t.price),
                cash=cash,
                qty=q,
            )
            if cf > 0:
                cash += cf
            day_cf += cf
            qty[t.symbol] = new_q

        total = cash
        for sym, q in qty.items():
            if q <= 0:
                continue
            yfs = yf_symbols[sym]
            if yfs not in closes.columns:
                continue
            px = closes.at[d, yfs]
            if pd.isna(px):
                continue
            total += float(px) * q

        if total > 0 or out:
            out.append((dd, round(total, 2), round(day_cf, 2)))

    return out


def _aggregate_holdings_qty(
    db: Session, account_ids: list[int]
) -> dict[str, float]:
    rows = db.scalars(
        select(Holding).where(Holding.account_id.in_(account_ids))
    ).all()
    qty: dict[str, float] = defaultdict(float)
    for h in rows:
        qty[h.symbol] += float(h.quantity)
    return dict(qty)


def _quantity_by_day(
    trades: list[Trade],
    current_qty: dict[str, float],
    start: date,
    end: date,
) -> dict[date, dict[str, float]]:
    """End-of-day quantities per symbol across the window (trade replay + current book)."""
    symbols = set(current_qty.keys())
    for t in trades:
        symbols.add(t.symbol)

    trades_by_date: dict[date, list[Trade]] = defaultdict(list)
    for t in trades:
        trades_by_date[t.trade_date].append(t)

    qty: dict[str, float] = {s: 0.0 for s in symbols}

    for t in sorted(trades, key=lambda x: (x.trade_date, x.id or 0)):
        if t.trade_date >= start:
            break
        q = qty.get(t.symbol, 0.0)
        if t.side == "BUY":
            qty[t.symbol] = q + float(t.quantity)
        else:
            qty[t.symbol] = max(0.0, q - float(t.quantity))

    timeline: dict[date, dict[str, float]] = {}
    for d in pd.date_range(start=start, end=end, freq="D"):
        dd = d.date() if hasattr(d, "date") else d
        for t in sorted(trades_by_date.get(dd, []), key=lambda x: x.id or 0):
            q = qty.get(t.symbol, 0.0)
            if t.side == "BUY":
                qty[t.symbol] = q + float(t.quantity)
            else:
                qty[t.symbol] = max(0.0, q - float(t.quantity))
        timeline[dd] = dict(qty)
    return timeline


LOOKBACK_CALENDAR_DAYS = 14


def _fetch_symbol_closes(
    symbols: dict[str, str],
    start: date,
    end: date,
    *,
    lookback_days: int = LOOKBACK_CALENDAR_DAYS,
) -> pd.DataFrame:
    """Daily closes forward-filled; includes lookback before ``start`` for holidays."""
    if not symbols:
        return pd.DataFrame()
    buf_start = start - timedelta(days=lookback_days)
    fetch_start = datetime.combine(buf_start, datetime.min.time())
    fetch_end = datetime.combine(end, datetime.min.time()) + timedelta(days=1)
    closes = get_historical_closes(list(symbols.values()), fetch_start, fetch_end)
    if closes.empty:
        return pd.DataFrame()
    date_range = pd.date_range(start=buf_start, end=end, freq="D").normalize()
    return closes.reindex(date_range).ffill()


def _weighted_price_return(
    qty: dict[str, float],
    yf_map: dict[str, str],
    closes: pd.DataFrame,
    prev_d: date,
    sess_d: date,
) -> Optional[float]:
    """Value-weighted average price return (same symbols in num and den)."""
    ts0 = pd.Timestamp(prev_d)
    ts1 = pd.Timestamp(sess_d)
    if ts0 not in closes.index or ts1 not in closes.index:
        return None
    num = 0.0
    den = 0.0
    for sym, yf in yf_map.items():
        if yf not in closes.columns:
            continue
        q = float(qty.get(sym, 0.0))
        if q <= 0:
            continue
        p0 = closes.at[ts0, yf]
        p1 = closes.at[ts1, yf]
        if pd.isna(p0) or pd.isna(p1) or float(p0) <= 0:
            continue
        p0f = float(p0)
        p1f = float(p1)
        num += q * p0f * (p1f / p0f - 1.0)
        den += q * p0f
    if den <= 0:
        return None
    return num / den


def _mtm_on_date(
    qty: dict[str, float],
    yf_map: dict[str, str],
    closes: pd.DataFrame,
    dd: date,
) -> float:
    ts = pd.Timestamp(dd)
    total = 0.0
    for sym, yf in yf_map.items():
        if yf not in closes.columns:
            continue
        q = float(qty.get(sym, 0.0))
        if q <= 0:
            continue
        if ts not in closes.index:
            continue
        px = closes.at[ts, yf]
        if pd.isna(px):
            continue
        total += q * float(px)
    return total


def _trades_reliable_for_timeline(
    trades: list[Trade],
    current_qty: dict[str, float],
    yf_map: dict[str, str],
    closes: pd.DataFrame,
    end: date,
) -> bool:
    """True when replayed trade quantities match the live book on the last day."""
    if not trades or not current_qty:
        return False
    timeline = _quantity_by_day(trades, current_qty, end, end)
    if not timeline:
        return False
    last_d = max(timeline.keys())
    v_replay = _mtm_on_date(timeline[last_d], yf_map, closes, last_d)
    v_current = _mtm_on_date(current_qty, yf_map, closes, last_d)
    if v_current <= 0 or v_replay <= 0:
        return False
    ratio = v_replay / v_current
    return 0.88 <= ratio <= 1.12


def nav_scope_key(db: Session, account_ids: list[int]) -> str:
    all_ids = [a.id for a in db.scalars(select(Account)).all()]
    if sorted(account_ids) == sorted(all_ids):
        return "all"
    return ",".join(str(i) for i in sorted(account_ids))


def _nifty_return_between(prev_d: date, session_d: date) -> Optional[float]:
    buf_start = prev_d - timedelta(days=LOOKBACK_CALENDAR_DAYS)
    fetch_start = datetime.combine(buf_start, datetime.min.time())
    fetch_end = datetime.combine(session_d, datetime.min.time()) + timedelta(days=1)
    closes = get_historical_closes([NIFTY_YF_SYMBOL], fetch_start, fetch_end)
    if closes.empty or NIFTY_YF_SYMBOL not in closes.columns:
        return None
    idx = pd.date_range(start=buf_start, end=session_d, freq="D").normalize()
    series = closes[NIFTY_YF_SYMBOL].reindex(idx).ffill()
    ts0 = pd.Timestamp(prev_d)
    ts1 = pd.Timestamp(session_d)
    if ts0 not in series.index or ts1 not in series.index:
        return None
    p0 = series.loc[ts0]
    p1 = series.loc[ts1]
    if pd.isna(p0) or pd.isna(p1) or float(p0) <= 0:
        return None
    return float(p1) / float(p0) - 1.0


def compute_session_price_return(
    db: Session,
    account_ids: list[int],
    session_date: date,
    prev_session_date: date,
    *,
    frozen_qty: Optional[dict[str, float]] = None,
    frozen_exchange: Optional[dict[str, str]] = None,
) -> tuple[Optional[float], Optional[float], float, str]:
    """One session's price return for EOD NAV (prior-day qty × price change)."""
    if frozen_qty is not None:
        current_qty = dict(frozen_qty)
        exchange = dict(frozen_exchange or {})
        yf_map = {
            sym: to_yf_symbol(sym, exchange.get(sym, "NSE"))
            for sym in current_qty.keys()
        }
        if not yf_map:
            return None, None, 0.0, "none"
        closes = _fetch_symbol_closes(yf_map, prev_session_date, session_date)
        if closes.empty:
            return None, None, 0.0, "none"
        q_prev = current_qty
        port_r = _weighted_price_return(
            q_prev, yf_map, closes, prev_session_date, session_date
        )
        if port_r is None:
            v_prev = _mtm_on_date(q_prev, yf_map, closes, prev_session_date)
            v_sess = _mtm_on_date(q_prev, yf_map, closes, session_date)
            port_r = (v_sess / v_prev - 1.0) if v_prev > 0 else None
        mtm = _mtm_on_date(q_prev, yf_map, closes, session_date)
        nifty_r = _nifty_return_between(prev_session_date, session_date)
        return port_r, nifty_r, mtm, "price_chain_gap"

    holdings = db.scalars(
        select(Holding).where(Holding.account_id.in_(account_ids))
    ).all()
    if not holdings:
        return None, None, 0.0, "none"

    current_qty = _aggregate_holdings_qty(db, account_ids)
    exchange: dict[str, str] = {}
    for h in holdings:
        if h.exchange:
            exchange[h.symbol] = str(h.exchange)
    yf_map = {
        sym: to_yf_symbol(sym, exchange.get(sym, "NSE")) for sym in current_qty.keys()
    }
    if not yf_map:
        return None, None, 0.0, "none"

    trades = db.scalars(
        select(Trade)
        .where(Trade.account_id.in_(account_ids))
        .order_by(Trade.trade_date.asc())
    ).all()

    closes = _fetch_symbol_closes(yf_map, prev_session_date, session_date)
    if closes.empty:
        return None, None, 0.0, "none"

    if trades and _trades_reliable_for_timeline(
        trades, current_qty, yf_map, closes, session_date
    ):
        timeline = _quantity_by_day(
            trades, current_qty, prev_session_date, session_date
        )
        method = "twr_ledger"
    else:
        timeline = {
            prev_session_date: dict(current_qty),
            session_date: dict(current_qty),
        }
        method = "price_chain"

    q_prev = timeline.get(prev_session_date, current_qty)
    port_r = _weighted_price_return(q_prev, yf_map, closes, prev_session_date, session_date)
    if port_r is None:
        v_prev = _mtm_on_date(q_prev, yf_map, closes, prev_session_date)
        v_sess = _mtm_on_date(q_prev, yf_map, closes, session_date)
        port_r = (v_sess / v_prev - 1.0) if v_prev > 0 else None

    q_end = timeline.get(session_date, q_prev)
    mtm = _mtm_on_date(q_end, yf_map, closes, session_date)
    nifty_r = _nifty_return_between(prev_session_date, session_date)
    return port_r, nifty_r, mtm, method


def _next_session(d: date) -> date:
    n = d + timedelta(days=1)
    while n.weekday() >= 5:
        n += timedelta(days=1)
    return n


def _extend_nav_through_today(
    db: Session,
    account_ids: list[int],
    port_index: dict[date, float],
    nifty_index: dict[date, float],
    live_value: Optional[float],
    live_day_return_pct: Optional[float] = None,
) -> tuple[dict[date, float], dict[date, float]]:
    """Chain stored EOD NAV forward through today (intraday until next EOD job).

    Fast path: when ``live_value`` (Kite MTM) is available for today, use it
    directly via a ratio to yesterday's portfolio MTM — no Yahoo Finance call.
    This makes the response instant for the "today" extension and avoids
    rate-limit errors on Yahoo.

    Yahoo Finance is only used when live_value is absent (e.g. non-trading day
    or Kite session not connected) and there are past sessions to fill.
    """
    from .nav_daily import MAX_SANE_DAILY_RETURN_PCT, _eod_through_date, nav_scope_key as _nav_scope_key
    today = _eod_through_date()
    if not port_index:
        return port_index, nifty_index

    last_d = max(port_index.keys())
    if last_d >= today:
        return port_index, nifty_index

    # --- Fast live-value injection ----------------------------------------
    # When the only gap is yesterday → today AND we have Kite live_value,
    # use the stored yesterday holdings_mtm as the denominator for a ratio-
    # based index extension.  This avoids any Yahoo round-trip for today.
    # If the ratio fails the sanity guard (e.g. capital addition today skews
    # the MTM), we simply skip today's extension — the frontend's dayPct
    # (from live Kite summary) chains today's move on top of yesterday's index.
    yday = _prev_session_for_nav(today)
    if last_d == yday:
        # Only gap is yday → today.  Either inject via live ratio or leave today
        # without an extension (frontend will chain dayPct).  Never call Yahoo
        # for today; it's either not available yet or rate-limited.
        if live_value is not None and live_value > 0:
            scope = _nav_scope_key(db, account_ids)
            yday_row = db.scalar(
                select(PortfolioNavDaily).where(
                    PortfolioNavDaily.account_scope == scope,
                    PortfolioNavDaily.nav_date == yday,
                )
            )
            if yday_row and yday_row.holdings_mtm and float(yday_row.holdings_mtm) > 0:
                v_yday = float(yday_row.holdings_mtm)
                ratio = live_value / v_yday
                # Sanity guard: reject if live vs stored MTM diverge > 15%.
                # Differences beyond 15% usually indicate a capital addition today
                # (new stock bought) or a Kite/Yahoo price mismatch — both would
                # produce a false spike in the return index.
                if abs(ratio - 1.0) <= 0.15:
                    port_index[today] = round(port_index[yday] * ratio, 4)
                    # Extend Nifty via a lightweight Yahoo call for just ^NSEI
                    nifty_r = _nifty_return_between(yday, today)
                    if nifty_r is not None:
                        nifty_idx_yday = nifty_index.get(yday, 100.0)
                        nifty_index[today] = round(float(nifty_idx_yday) * (1.0 + nifty_r), 4)
                elif (
                    live_day_return_pct is not None
                    and yday in port_index
                    and abs(float(live_day_return_pct)) <= MAX_SANE_DAILY_RETURN_PCT
                ):
                    # Capital added today: MTM ratio is wrong; chain session return %.
                    r = float(live_day_return_pct) / 100.0
                    port_index[today] = round(port_index[yday] * (1.0 + r), 4)
                    nifty_r = _nifty_return_between(yday, today)
                    if nifty_r is not None:
                        nifty_idx_yday = nifty_index.get(yday, 100.0)
                        nifty_index[today] = round(float(nifty_idx_yday) * (1.0 + nifty_r), 4)
        # Either way, don't call Yahoo for today — return now.
        return port_index, nifty_index

    # --- Legacy path: fill any multi-day gap via Yahoo -------------------
    port_idx = float(port_index[last_d])
    nifty_idx = float(nifty_index.get(last_d, 100.0))
    d = last_d
    while True:
        nxt = _next_session(d)
        if nxt > today:
            break
        port_r, nifty_r, _, _ = compute_session_price_return(
            db, account_ids, nxt, d
        )
        if port_r is not None:
            port_idx = round(port_idx * (1.0 + port_r), 4)
            port_index[nxt] = port_idx
        if nifty_r is not None:
            nifty_idx = round(nifty_idx * (1.0 + nifty_r), 4)
            nifty_index[nxt] = nifty_idx
        d = nxt

    # Only inject live value when the while loop did NOT already reach today.
    # If the loop covered today via Yahoo EOD prices, those are authoritative — do
    # not overwrite with Kite (different source → mismatches cause chart spikes).
    if (
        live_value is not None
        and live_value > 0
        and today not in port_index
    ):
        if yday in port_index:
            holdings = _aggregate_holdings_qty(db, account_ids)
            exchange: dict[str, str] = {}
            for h in db.scalars(
                select(Holding).where(Holding.account_id.in_(account_ids))
            ).all():
                if h.exchange:
                    exchange[h.symbol] = str(h.exchange)
            yf_map = {
                sym: to_yf_symbol(sym, exchange.get(sym, "NSE"))
                for sym in holdings.keys()
            }
            closes = _fetch_symbol_closes(yf_map, yday, today)
            v_y = _mtm_on_date(holdings, yf_map, closes, yday)
            if v_y > 0 and abs(live_value / v_y - 1.0) <= 0.15:
                port_index[today] = round(port_index[yday] * (live_value / v_y), 4)

    return port_index, nifty_index


def _prev_session_for_nav(d: date) -> date:
    p = d - timedelta(days=1)
    while p.weekday() >= 5:
        p -= timedelta(days=1)
    return p


def _chain_holding_price_return_index(
    db: Session,
    account_ids: list[int],
    start: date,
    end: date,
    trades: list[Trade],
    live_value: Optional[float],
) -> tuple[dict[date, float], str]:
    """Chain daily **price** returns on shares held (prior-day qty).

    Sells reduce next day's qty but do not create a negative return on the sell
    day — matches: ₹102 → sell half → still +2% until prices move again.
    """
    holdings = db.scalars(
        select(Holding).where(Holding.account_id.in_(account_ids))
    ).all()
    if not holdings:
        return {}, "none"

    exchange: dict[str, str] = {}
    current_qty = _aggregate_holdings_qty(db, account_ids)
    for h in holdings:
        if h.exchange:
            exchange[h.symbol] = str(h.exchange)

    yf_map = {
        sym: to_yf_symbol(sym, exchange.get(sym, "NSE")) for sym in current_qty.keys()
    }
    closes = _fetch_symbol_closes(yf_map, start, end)
    if closes.empty:
        return {}, "none"

    if trades and _trades_reliable_for_timeline(trades, current_qty, yf_map, closes, end):
        qty_timeline = _quantity_by_day(trades, current_qty, start, end)
        method = "twr_ledger"
    else:
        qty_timeline = {
            d.date() if hasattr(d, "date") else d: dict(current_qty)
            for d in pd.date_range(start=start, end=end, freq="D")
        }
        method = "price_chain"

    dates = sorted(qty_timeline.keys())
    index = 100.0
    out: dict[date, float] = {}
    prev_prices: dict[str, float] = {}

    for i, dd in enumerate(dates):
        q_prev = qty_timeline[dates[i - 1]] if i > 0 else qty_timeline[dd]
        if i == 0:
            for sym, yf in yf_map.items():
                col = closes[yf] if yf in closes.columns else None
                if col is None:
                    continue
                ts = pd.Timestamp(dd)
                if ts in col.index and not pd.isna(col.loc[ts]):
                    prev_prices[sym] = float(col.loc[ts])
            out[dd] = round(index, 4)
            continue

        v_prev = 0.0
        v_price = 0.0
        for sym, yf in yf_map.items():
            if yf not in closes.columns:
                continue
            ts = pd.Timestamp(dd)
            px = closes.at[ts, yf] if ts in closes.index else float("nan")
            if pd.isna(px):
                continue
            px = float(px)
            q = float(q_prev.get(sym, 0.0))
            if q <= 0:
                continue
            p0 = prev_prices.get(sym, px)
            v_prev += q * p0
            v_price += q * px
            prev_prices[sym] = px

        if v_prev > 0:
            r = v_price / v_prev - 1.0
            index *= 1.0 + r
        out[dd] = round(index, 4)

    # Only inject live value when today is NOT already in the series.
    # After 4 PM the series extends through today using Yahoo EOD closes —
    # overwriting that with Kite can create spikes (different source, or new
    # capital added today inflating the ratio).  Before 4 PM, today is NOT in
    # the series (end = yesterday), so the live injection correctly extends it.
    today = date.today()
    if live_value is not None and live_value > 0 and len(dates) >= 2 and today not in out:
        yday = dates[-2]
        v_yday = _mtm_on_date(qty_timeline[yday], yf_map, closes, yday)
        if v_yday > 0:
            r_live = live_value / v_yday - 1.0
            if abs(r_live) <= 0.15:
                out[today] = round(out.get(yday, 100.0) * (1.0 + r_live), 4)

    return out, method


def _compute_portfolio_return_index(
    db: Session,
    account_ids: list[int],
    start: date,
    end: date,
    trades: list[Trade],
    live_value: Optional[float],
) -> tuple[dict[date, float], str]:
    """Return index from chained **price** returns — sells do not crash the line."""
    return _chain_holding_price_return_index(
        db, account_ids, start, end, trades, live_value
    )


def _nifty_index_series(start: date, end: date) -> dict[date, float]:
    fetch_start = datetime.combine(start, datetime.min.time())
    fetch_end = datetime.combine(end, datetime.min.time()) + timedelta(days=1)
    closes = get_historical_closes([NIFTY_YF_SYMBOL], fetch_start, fetch_end)
    if closes.empty or NIFTY_YF_SYMBOL not in closes.columns:
        return {}

    date_range = pd.date_range(start=start, end=end, freq="D").normalize()
    series = closes[NIFTY_YF_SYMBOL].reindex(date_range).ffill()
    first_valid = series.first_valid_index()
    if first_valid is None:
        return {}
    base = float(series.loc[first_valid])
    if base <= 0:
        return {}

    out: dict[date, float] = {}
    for d in date_range:
        px = series.loc[d]
        if pd.isna(px):
            continue
        out[d.date() if hasattr(d, "date") else d] = round(100.0 * float(px) / base, 4)
    return out


def _reconstruct_from_trades(
    db: Session, account_ids: list[int], start: date, end: date
) -> list[PerformancePoint]:
    trades = db.scalars(
        select(Trade)
        .where(Trade.account_id.in_(account_ids))
        .order_by(Trade.trade_date.asc())
    ).all()
    if not trades:
        return []

    by_symbol: dict[str, list[Trade]] = defaultdict(list)
    for t in trades:
        by_symbol[t.symbol].append(t)

    yf_symbols = {sym: to_yf_symbol(sym) for sym in by_symbol.keys()}

    fetch_start = datetime.combine(min(t.trade_date for t in trades), datetime.min.time())
    fetch_end = datetime.combine(end, datetime.min.time()) + timedelta(days=1)
    closes = get_historical_closes(list(yf_symbols.values()), fetch_start, fetch_end)
    if closes.empty:
        logger.warning("No historical closes available for backfill")
        return []

    date_range = pd.date_range(start=start, end=end, freq="D")
    date_range = date_range.normalize()

    closes = closes.reindex(date_range).ffill()

    qty_df = pd.DataFrame(0.0, index=date_range, columns=list(by_symbol.keys()))
    invested_df = pd.DataFrame(0.0, index=date_range, columns=list(by_symbol.keys()))

    for sym, tlist in by_symbol.items():
        current_qty = 0.0
        current_invested = 0.0
        tl_sorted = sorted(tlist, key=lambda x: x.trade_date)
        idx = 0
        for d in date_range:
            dd = d.date() if hasattr(d, "date") else d
            while idx < len(tl_sorted) and tl_sorted[idx].trade_date <= dd:
                tr = tl_sorted[idx]
                if tr.side == "BUY":
                    new_qty = current_qty + tr.quantity
                    if new_qty > 0:
                        current_invested = current_invested + tr.quantity * tr.price
                    current_qty = new_qty
                else:
                    if current_qty > 0:
                        avg = current_invested / current_qty
                        sell_qty = min(tr.quantity, current_qty)
                        current_invested -= avg * sell_qty
                        current_qty -= sell_qty
                idx += 1
            qty_df.at[d, sym] = current_qty
            invested_df.at[d, sym] = current_invested

    value_series = pd.Series(0.0, index=date_range)
    for sym in by_symbol.keys():
        yfs = yf_symbols[sym]
        if yfs in closes.columns:
            col = closes[yfs].reindex(date_range).astype(float)
            value_series = value_series.add(col * qty_df[sym], fill_value=0.0)
        else:
            value_series = value_series.add(invested_df[sym], fill_value=0.0)

    invested_total = invested_df.sum(axis=1)

    points: list[PerformancePoint] = []
    for d in date_range:
        inv = float(invested_total.loc[d])
        cur = float(value_series.loc[d])
        if inv == 0 and cur == 0:
            continue
        dd = d.date() if hasattr(d, "date") else d
        if not _is_nse_weekday(dd):
            continue
        points.append(
            PerformancePoint(
                date=dd,
                invested=round(inv, 2),
                current_value=round(cur, 2),
                total_pnl=round(cur - inv, 2),
            )
        )
    return points


def _holdings_mtm_points(
    db: Session, account_ids: list[int], start: date, end: date
) -> list[PerformancePoint]:
    """Mark-to-market current holdings across `start..end` using historical closes."""
    holdings = db.scalars(
        select(Holding).where(Holding.account_id.in_(account_ids))
    ).all()
    if not holdings:
        return []

    agg: dict[str, dict[str, float | str]] = defaultdict(
        lambda: {"qty": 0.0, "invested": 0.0, "exchange": "NSE"}
    )
    for h in holdings:
        a = agg[h.symbol]
        a["qty"] = float(a["qty"]) + float(h.quantity)
        a["invested"] = float(a["invested"]) + float(h.quantity) * float(h.avg_price)
        if h.exchange:
            a["exchange"] = str(h.exchange)

    yf_map = {sym: to_yf_symbol(sym, str(a["exchange"])) for sym, a in agg.items()}
    invested_total = sum(float(a["invested"]) for a in agg.values())
    if invested_total <= 0:
        return []

    fetch_start = datetime.combine(start, datetime.min.time())
    fetch_end = datetime.combine(end, datetime.min.time()) + timedelta(days=1)
    closes = get_historical_closes(list(yf_map.values()), fetch_start, fetch_end)
    if closes.empty:
        logger.warning("Holdings MTM: yfinance returned no closes")
        return []

    date_range = pd.date_range(start=start, end=end, freq="D").normalize()
    closes = closes.reindex(date_range).ffill()

    out: list[PerformancePoint] = []
    for d in date_range:
        cv = 0.0
        for sym, a in agg.items():
            yf = yf_map[sym]
            if yf not in closes.columns:
                continue
            px = closes.at[d, yf]
            if pd.isna(px):
                continue
            cv += float(px) * float(a["qty"])
        if cv <= 0:
            continue
        dd = d.date() if hasattr(d, "date") else d
        if not _is_nse_weekday(dd):
            continue
        out.append(
            PerformancePoint(
                date=dd,
                invested=round(invested_total, 2),
                current_value=round(cv, 2),
                total_pnl=round(cv - invested_total, 2),
            )
        )
    return out




def _forward_fill_indices(
    points: list[PerformancePoint],
    port_index: dict[date, float],
    nifty_by_date: dict[date, float],
) -> dict[date, tuple[Optional[float], Optional[float], Optional[float], Optional[float]]]:
    """Map every chart date to portfolio/nifty index + return pct."""
    out: dict[date, tuple[Optional[float], Optional[float], Optional[float], Optional[float]]] = {}
    last_pi: Optional[float] = 100.0 if port_index else None
    last_ni: Optional[float] = 100.0 if nifty_by_date else None
    for p in sorted(points, key=lambda x: x.date):
        if p.date in port_index:
            last_pi = port_index[p.date]
        if p.date in nifty_by_date:
            last_ni = nifty_by_date[p.date]
        pr = round(last_pi - 100.0, 4) if last_pi is not None else None
        nr = round(last_ni - 100.0, 4) if last_ni is not None else None
        out[p.date] = (last_pi, last_ni, pr, nr)
    return out


def _attach_return_indices(
    points: list[PerformancePoint],
    *,
    db: Session,
    account_ids: list[int],
    trades: list[Trade],
    start: date,
    end: date,
    live_value: Optional[float],
    live_day_return_pct: Optional[float] = None,
) -> tuple[list[PerformancePoint], str]:
    """Compute portfolio_index + nifty_index — prefers stored EOD NAV when available."""
    from .nav_daily import load_nav_indices_for_range, nav_data_sane

    port_index, nifty_stored, nav_count = load_nav_indices_for_range(
        db, account_ids, start, end
    )

    use_stored = nav_count >= 2 and nav_data_sane(db, account_ids, start, end)

    if use_stored:
        return_method = "eod_nav"
        # nifty_stored already has the full Nifty series from portfolio_nav_daily — skip
        # the extra Yahoo round-trip unless nifty_stored is sparse (< 70% of port rows).
        if len(nifty_stored) >= max(1, int(nav_count * 0.70)):
            nifty_index = nifty_stored
        else:
            nifty_by_date = _nifty_index_series(start, end)
            nifty_index = {**nifty_by_date, **nifty_stored}
        port_index, nifty_index = _extend_nav_through_today(
            db, account_ids, port_index, nifty_index, live_value, live_day_return_pct
        )
    else:
        if nav_count >= 1:
            logger.warning(
                "Stored EOD NAV failed sanity check; using live price-chain for %s",
                nav_scope_key(db, account_ids),
            )
        return_method = "price_chain"
        port_index, return_method = _compute_portfolio_return_index(
            db, account_ids, start, end, trades, live_value
        )
        nifty_index = _nifty_index_series(start, end)

    filled = _forward_fill_indices(points, port_index, nifty_index)

    # The last date that has an explicitly computed portfolio_index.
    # Dates beyond this (i.e. today when the fast path skipped extension)
    # should have portfolio_index = None so the frontend correctly chains
    # dayPct (live Kite intraday return) rather than showing a stale value.
    last_explicit_pi_date = max(port_index.keys()) if port_index else None

    enriched: list[PerformancePoint] = []
    for p in points:
        pi, ni, pr, nr = filled.get(p.date, (None, None, None, None))
        if last_explicit_pi_date is not None and p.date > last_explicit_pi_date:
            pi = None
            pr = None
        enriched.append(
            p.model_copy(
                update={
                    "portfolio_index": pi,
                    "nifty_index": ni,
                    "portfolio_return_pct": pr,
                    "nifty_return_pct": nr,
                }
            )
        )
    return enriched, return_method


def _points_from_nav_daily(
    db: Session,
    account_ids: list[int],
    start: date,
    end: date,
) -> list[PerformancePoint]:
    """Generate performance points from stored NAV rows (no Yahoo Finance).

    Uses ``holdings_mtm`` stored at each EOD as ``current_value``.  This is
    fast — pure DB read — and gives a correct value curve for all timeframes
    without any external network calls.  The return index is attached later by
    ``_attach_return_indices`` which also reads from the same ``portfolio_nav_daily``
    table, so no Yahoo round-trip is needed at all for the fast path.
    """
    from .nav_daily import nav_scope_key as _nav_scope_key
    from .nav_daily import clip_start_to_trusted_nav

    scope = _nav_scope_key(db, account_ids)
    start = clip_start_to_trusted_nav(start)

    rows = db.scalars(
        select(PortfolioNavDaily)
        .where(
            PortfolioNavDaily.account_scope == scope,
            PortfolioNavDaily.nav_date >= start,
            PortfolioNavDaily.nav_date <= end,
        )
        .order_by(PortfolioNavDaily.nav_date.asc())
    ).all()
    if not rows:
        return []

    # Invested per day comes from the NAV row; unknown days carry the last known value
    # (from before the window if needed, so every range shows the same number for a day).
    # Nothing known before → first known in the window; nothing at all → current book.
    prior = db.scalar(
        select(PortfolioNavDaily.invested)
        .where(
            PortfolioNavDaily.account_scope == scope,
            PortfolioNavDaily.nav_date < start,
            PortfolioNavDaily.invested > 0,
        )
        .order_by(PortfolioNavDaily.nav_date.desc())
        .limit(1)
    )
    known = [float(r.invested) for r in rows if r.invested is not None and r.invested > 0]
    if prior is not None:
        invested_base = float(prior)
    elif known:
        invested_base = known[0]
    else:
        invested_base = sum(
            float(h.quantity) * float(h.avg_price or 0)
            for h in db.scalars(select(Holding).where(Holding.account_id.in_(account_ids))).all()
        )

    points: list[PerformancePoint] = []
    for r in rows:
        if r.invested is not None and r.invested > 0:
            invested_base = float(r.invested)
        if not _is_nse_weekday(r.nav_date):
            continue
        mtm = float(r.holdings_mtm) if r.holdings_mtm and r.holdings_mtm > 0 else 0.0
        if mtm <= 0:
            continue
        points.append(
            PerformancePoint(
                date=r.nav_date,
                invested=round(invested_base, 2),
                current_value=round(mtm, 2),
                total_pnl=round(mtm - invested_base, 2),
            )
        )
    return points


def compute_performance(
    db: Session, accounts_param: Optional[str], range_key: str
) -> PerformanceSeries:
    account_ids = _resolve_account_ids(db, accounts_param)
    if not account_ids:
        return PerformanceSeries(range=range_key.upper(), points=[], return_method="none")

    from .nav_daily import _eod_through_date, clip_start_to_trusted_nav, trusted_nav_start_date
    end_date = _eod_through_date()
    trusted_from = trusted_nav_start_date()

    cache_key = (
        accounts_param or "all",
        range_key.upper(),
        end_date.isoformat(),
        trusted_from.isoformat(),
    )
    cached = _perf_cache_get(cache_key)
    if cached is not None:
        logger.debug("Performance cache hit: %s", cache_key)
        return cached

    start, end, trades = _resolve_date_window(db, account_ids, range_key)
    display_start = clip_start_to_trusted_nav(start)
    # end is already the last proper session date (from _eod_through_date in _resolve_date_window)
    today = date.today()

    from .nav_daily import load_nav_indices_for_range, nav_data_sane

    # ₹ value curve and % chain both come from portfolio_nav_daily.
    _port_index_pre, _nifty_pre, nav_count = load_nav_indices_for_range(
        db, account_ids, display_start, end
    )
    if nav_count >= 2 and nav_data_sane(db, account_ids, display_start, end):
        logger.info(
            "Performance: NAV fast path — %d stored rows cover %s..%s",
            nav_count, display_start, end,
        )
    merged: dict[date, PerformancePoint] = {
        p.date: p for p in _points_from_nav_daily(db, account_ids, display_start, end)
    }

    points = [merged[d] for d in sorted(merged.keys())]

    live_value: Optional[float] = None
    live_day_return_pct: Optional[float] = None
    # Append today's live value from compute_summary().
    if today == end:
        try:
            live = compute_summary(db, accounts_param)
            live_cv = float(live.current_value)
            live_inv = float(live.invested)
            live_tp = float(live.total_pnl)
            live_value = live_cv
            live_day_return_pct = float(live.day_pnl_pct)

            live_pt = PerformancePoint(
                date=today,
                invested=round(live_inv, 2),
                current_value=round(live_cv, 2),
                total_pnl=round(live_tp, 2),
            )
            by_d = {p.date: p for p in points}
            by_d[today] = live_pt
            points = [by_d[d] for d in sorted(by_d.keys())]
        except Exception as e:  # noqa: BLE001
            logger.warning("Performance: could not merge live summary: %s", e)

    # Final safety: strip any non-weekday points
    points = _filter_points_to_nse_weekdays(points)

    return_method = "price_chain"
    points, return_method = _attach_return_indices(
        points,
        db=db,
        account_ids=account_ids,
        trades=trades,
        start=display_start,
        end=end,
        live_value=live_value,
        live_day_return_pct=live_day_return_pct,
    )

    points = [p for p in points if p.date >= display_start]

    result = PerformanceSeries(
        range=range_key.upper(),
        points=points,
        return_method=return_method,
        trusted_nav_from=trusted_from,
    )
    _perf_cache_set(cache_key, result)
    return result
