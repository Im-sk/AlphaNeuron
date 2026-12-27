"""A1 — Tradebook import, FIFO realized P&L and XIRR.

Accepts the standard Zerodha/Kite tradebook CSV export
(symbol, trade_date, trade_type, quantity, price, trade_id, order_id, ...).
Trades land in the existing `trades` table (deduped on account+trade_id+symbol),
so performance/NAV code that already reads `trades` benefits too.

Corporate actions: when ``corporate_actions`` has usable split/bonus rows for a
symbol, open BUY lots dated before effective date D are adjusted
``qty *= ratio`` and ``price /= ratio`` (total cost unchanged) before matching
later sells and before valuing open lots. Symbols with no usable CA data are
left unadjusted; if unmatched sells remain, they are listed under
``symbols_without_corporate_action_data``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CorporateAction, Holding, PriceCache, Trade
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

_CA_ADJUST_TYPES = frozenset({"split", "bonus", "stock_split", "stock-split"})

_COLS = {
    "symbol": ("symbol", "tradingsymbol", "scrip"),
    "date": ("trade_date", "date", "order_execution_time"),
    "side": ("trade_type", "side", "buy/sell", "transaction_type"),
    "qty": ("quantity", "qty"),
    "price": ("price", "trade_price", "average_price"),
    "trade_id": ("trade_id", "tradeid"),
    "order_id": ("order_id", "orderid"),
}


def _pick(row: dict[str, str], key: str) -> Optional[str]:
    for name in _COLS[key]:
        v = row.get(name)
        if v is not None and str(v).strip() != "":
            return str(v).strip()
    return None


def _parse_date(raw: str) -> Optional[date]:
    raw = raw.strip()[:19]
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw[: len(datetime.now().strftime(fmt))], fmt).date()
        except ValueError:
            continue
    return None


def parse_tradebook_csv(content: bytes | str) -> tuple[list[dict], list[str]]:
    """Return (rows, errors). Each row: symbol, trade_date, side, quantity, price, trade_id, order_id."""
    text = content.decode("utf-8-sig", errors="replace") if isinstance(content, bytes) else content
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["CSV has no header row"]
    reader.fieldnames = [h.strip().lower().replace(" ", "_") for h in reader.fieldnames]
    rows: list[dict] = []
    errors: list[str] = []
    for i, raw in enumerate(reader, start=2):
        try:
            sym = _pick(raw, "symbol")
            d = _pick(raw, "date")
            side = (_pick(raw, "side") or "").upper()
            qty = _pick(raw, "qty")
            price = _pick(raw, "price")
            if not (sym and d and side and qty and price):
                errors.append(f"row {i}: missing required field")
                continue
            side = "BUY" if side.startswith("B") else "SELL" if side.startswith("S") else ""
            td = _parse_date(d)
            q, p = float(qty.replace(",", "")), float(price.replace(",", ""))
            if not side or td is None or q <= 0 or p < 0:
                errors.append(f"row {i}: invalid side/date/qty/price")
                continue
            sym = plain_symbol(sym)
            tid = _pick(raw, "trade_id")
            oid = _pick(raw, "order_id")
            if not tid:
                tid = "csv-" + hashlib.sha1(f"{sym}|{td}|{side}|{q}|{p}|{oid}|{i}".encode()).hexdigest()[:16]
            rows.append(
                {"symbol": sym, "trade_date": td, "side": side, "quantity": q, "price": p,
                 "trade_id": tid, "order_id": oid}
            )
        except Exception as exc:  # noqa: BLE001 — per-row isolation
            errors.append(f"row {i}: {exc}")
    return rows, errors


def import_tradebook(db: Session, account_id: int, content: bytes | str) -> dict:
    rows, errors = parse_tradebook_csv(content)
    existing = {
        (t, s)
        for t, s in db.execute(
            select(Trade.trade_id, Trade.symbol).where(
                Trade.account_id == account_id, Trade.trade_id.is_not(None)
            )
        ).all()
    }
    inserted = skipped = 0
    for r in rows:
        key = (r["trade_id"], r["symbol"])
        if key in existing:
            skipped += 1
            continue
        db.add(Trade(account_id=account_id, **r))
        existing.add(key)
        inserted += 1
    db.commit()
    return {"parsed": len(rows), "inserted": inserted, "duplicates_skipped": skipped,
            "errors": errors[:20], "error_count": len(errors)}


# ── Corporate-action lot adjustment ──────────────────────────────────────────

@dataclass
class _CAEvent:
    action_date: date
    ratio: float


def load_corporate_actions_for_symbols(
    db: Session, symbols: Iterable[str]
) -> dict[str, list[_CAEvent]]:
    """Load usable split/bonus actions (ratio > 0) keyed by symbol, date-sorted."""
    syms = sorted({(s or "").strip().upper() for s in symbols if s})
    if not syms:
        return {}
    rows = db.scalars(
        select(CorporateAction).where(CorporateAction.symbol.in_(syms))
    ).all()
    out: dict[str, list[_CAEvent]] = defaultdict(list)
    for r in rows:
        at = (r.action_type or "").strip().lower()
        if at not in _CA_ADJUST_TYPES:
            continue
        if r.ratio is None or r.ratio <= 0:
            continue
        out[r.symbol.upper()].append(_CAEvent(r.action_date, float(r.ratio)))
    for sym in out:
        out[sym].sort(key=lambda e: e.action_date)
    return dict(out)


# ── FIFO realized P&L ────────────────────────────────────────────────────────

@dataclass
class _Lot:
    qty: float
    price: float
    date: date
    adj_through: Optional[date] = field(default=None)
    account_id: Optional[int] = None


def _apply_ca_to_lot(lot: _Lot, actions: list[_CAEvent], through: date) -> None:
    """Adjust lot for split/bonus events with lot.date < D <= through."""
    if not actions:
        return
    for ev in actions:
        if not (lot.date < ev.action_date <= through):
            continue
        if lot.adj_through is not None and ev.action_date <= lot.adj_through:
            continue
        lot.qty *= ev.ratio
        lot.price /= ev.ratio
        lot.adj_through = ev.action_date


_EPS = 1e-9


def _add_one_year(d: date) -> date:
    """Same calendar date next year; 29-Feb maps to 28-Feb in non-leap years."""
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # 29 Feb -> non-leap year
        return date(d.year + 1, 2, 28)


def is_long_term(buy: date, sell: date) -> bool:
    """Indian listed equity: long-term iff held MORE than 12 calendar months.

    ``sell > buy + 12 months`` (selling on the exact anniversary is short-term).
    Single rule used by the tax report AND the realized-P&L report.
    """
    return sell > _add_one_year(buy)


@dataclass
class LotMatch:
    """One closed piece: ``qty`` of a BUY lot consumed by a SELL (CA-adjusted)."""

    symbol: str
    account_id: Optional[int]
    buy_date: date
    sell_date: date
    qty: float
    buy_price: float
    sell_price: float
    sell_trade_id: Optional[str] = None

    @property
    def cost(self) -> float:
        return self.qty * self.buy_price

    @property
    def proceeds(self) -> float:
        return self.qty * self.sell_price

    @property
    def pnl(self) -> float:
        return self.proceeds - self.cost

    @property
    def holding_days(self) -> int:
        return (self.sell_date - self.buy_date).days

    @property
    def long_term(self) -> bool:
        return is_long_term(self.buy_date, self.sell_date)

    @property
    def intraday(self) -> bool:
        """Bought and sold the same day (speculative business income, not capital gains)."""
        return self.buy_date == self.sell_date


@dataclass
class SellResult:
    trade: Trade
    matches: list[LotMatch]
    unmatched_qty: float  # sell qty with no BUY lot (pre-tradebook holdings)


@dataclass
class FifoResult:
    sells: list[SellResult]
    bought_value: dict[str, float]
    symbols: list[str]  # every symbol seen, first-trade order
    open_lots: dict[tuple, deque]  # (account_id, symbol) -> remaining lots, CA-adjusted to today


def match_fifo(
    trades: Iterable[Trade],
    actions_by_symbol: Optional[dict[str, list[_CAEvent]]] = None,
) -> FifoResult:
    """THE FIFO lot-matching engine (tradebook, realized-P&L report, tax report).

    Lots are matched per (account_id, symbol) and never cross accounts. BUY lots
    dated before a split/bonus are qty/price adjusted before matching later sells.

    Same-day trades (Zerodha / Indian tax treatment): per (account, symbol, day),
    sells are matched first against THAT DAY's buys (intraday = min(day buy qty,
    day sell qty) — speculative income, ``LotMatch.intraday``). Only the remaining
    sell qty consumes older delivery lots (FIFO), and only the unsold part of the
    day's buys becomes new lots. Trade order within the day does not matter.
    """
    actions_by_symbol = actions_by_symbol or {}
    lots: dict[tuple, deque] = defaultdict(deque)
    sells: list[SellResult] = []
    bought: dict[str, float] = defaultdict(float)
    symbols: dict[str, None] = {}

    def _consume(t: Trade, q: deque, remaining: float, matches: list[LotMatch], acts: list) -> float:
        while remaining > _EPS and q:
            lot = q[0]
            if acts:
                _apply_ca_to_lot(lot, acts, t.trade_date)
            take = min(lot.qty, remaining)
            matches.append(
                LotMatch(
                    symbol=t.symbol,
                    account_id=lot.account_id,
                    buy_date=lot.date,
                    sell_date=t.trade_date,
                    qty=take,
                    buy_price=lot.price,
                    sell_price=t.price,
                    sell_trade_id=getattr(t, "trade_id", None),
                )
            )
            lot.qty -= take
            remaining -= take
            if lot.qty <= _EPS:
                q.popleft()
        return remaining

    ordered = sorted(trades, key=lambda x: (x.trade_date, x.id or 0))
    day_groups: dict[tuple, list[Trade]] = defaultdict(list)
    for t in ordered:
        symbols.setdefault(t.symbol, None)
        day_groups[(t.trade_date, getattr(t, "account_id", None), t.symbol)].append(t)

    for (day, acct, sym), group in sorted(day_groups.items(), key=lambda kv: (kv[0][0], min(t.id or 0 for t in kv[1]))):
        key = (acct, sym)
        acts = actions_by_symbol.get(sym, [])
        # The day's buys form ONE lot at the day's average price (same as Kite's
        # average cost and the NAV rebuild); intraday sells consume it first.
        day_buys = [t for t in group if t.side == "BUY"]
        today_pool: deque = deque()
        if day_buys:
            qty = sum(float(t.quantity) for t in day_buys)
            value = sum(float(t.quantity) * float(t.price) for t in day_buys)
            bought[sym] += value
            if qty > _EPS:
                today_pool.append(_Lot(qty, value / qty, day, account_id=acct))
        for t in group:
            if t.side == "BUY":
                continue
            matches: list[LotMatch] = []
            remaining = _consume(t, today_pool, float(t.quantity), matches, [])
            remaining = _consume(t, lots[key], remaining, matches, acts)
            sells.append(SellResult(t, matches, remaining if remaining > _EPS else 0.0))
        lots[key].extend(today_pool)

    # Bring remaining open lots current through today (post last trade).
    today = date.today()
    for (_acct, sym), q in lots.items():
        acts = actions_by_symbol.get(sym, [])
        for lot in q:
            _apply_ca_to_lot(lot, acts, today)
    return FifoResult(sells, dict(bought), list(symbols), lots)


def _fifo_core(
    trades: Iterable[Trade],
    actions_by_symbol: Optional[dict[str, list[_CAEvent]]] = None,
) -> tuple[dict[str, dict], dict[tuple, deque]]:
    """Per-symbol stats from ``match_fifo``. Returns (stats_by_symbol, lots_by_(account, symbol))."""
    res = match_fifo(trades, actions_by_symbol)
    stats: dict[str, dict] = {
        sym: {"realized_pnl": 0.0, "bought_value": res.bought_value.get(sym, 0.0), "sold_value": 0.0,
              "sell_count": 0, "win_count": 0, "oversold_qty": 0.0,
              "unmatched_sell_count": 0, "unmatched_sell_value": 0.0,
              "matched_cost": 0.0, "matched_cost_days": 0.0}
        for sym in res.symbols
    }
    for sr in res.sells:
        t = sr.trade
        s = stats[t.symbol]
        cost = sum(m.cost for m in sr.matches)
        pnl = sum(m.proceeds for m in sr.matches) - cost
        if sr.unmatched_qty:
            s["oversold_qty"] += sr.unmatched_qty
            s["unmatched_sell_count"] += 1
            s["unmatched_sell_value"] += sr.unmatched_qty * t.price
        s["realized_pnl"] += pnl
        s["matched_cost"] += cost
        s["matched_cost_days"] += sum(m.cost * max(0, m.holding_days) for m in sr.matches)
        s["sold_value"] += t.quantity * t.price
        s["sell_count"] += 1
        if pnl > 0:
            s["win_count"] += 1
    return stats, res.open_lots


def fifo_realized(
    trades: Iterable[Trade],
    actions_by_symbol: Optional[dict[str, list[_CAEvent]]] = None,
) -> tuple[dict[str, dict], dict[str, deque]]:
    """Per-symbol realized P&L via FIFO matched per (account_id, symbol).

    Returns (by_symbol, open_lots_by_symbol). Open lots of different accounts
    are concatenated per symbol for valuation only; matching never crossed them.
    When ``actions_by_symbol`` is provided, BUY lots dated before a split/bonus
    effective date are qty/price adjusted before matching later sells.
    """
    stats, lots = _fifo_core(trades, actions_by_symbol)
    merged: dict[str, deque] = defaultdict(deque)
    for (_acct, sym), q in lots.items():
        merged[sym].extend(q)
    return stats, merged


def incomplete_ledger_warning(count: int, value: float) -> Optional[str]:
    if count <= 0:
        return None
    return (
        f"{count} sells (value {value:,.0f}) have no matching buy in the ledger; "
        "realized P&L and tax are incomplete"
    )


_XIRR_MIN_SPAN_DAYS = 90


def average_capital(stats: dict[str, dict], open_lots: Iterable[_Lot], as_of: date, span_days: int) -> float:
    """Capital-time-weighted average capital deployed over the span (cost x days held / span).

    Uses matched (sold) lots and still-open lots; unmatched sells carry no cost basis.
    """
    cd = sum(s.get("matched_cost_days", 0.0) for s in stats.values())
    cd += sum(l.qty * l.price * max(0, (as_of - l.date).days) for l in open_lots if l.qty > 1e-9)
    return cd / max(1, span_days)


def xirr_presentation(
    x: Optional[float], span_days: int, total_gain: float, capital: float
) -> dict:
    """Period return is primary; annualised XIRR is suppressed for spans < 90 days.

    ``period_return_pct`` = (realized + unrealized) / capital-time-weighted average
    capital deployed (``average_capital``) — cumulative over ``span_days``, NOT annualised.
    """
    reliable = x is not None and span_days >= _XIRR_MIN_SPAN_DAYS
    return {
        "period_return_pct": round(100.0 * total_gain / capital, 2) if capital > 1e-9 else None,
        "span_days": span_days,
        "xirr_pct": round(x * 100.0, 2) if reliable else None,
        "xirr_reliable": bool(reliable),
        "xirr_short_period": span_days < 365,
        "xirr_note": (
            None if reliable
            else f"n/a (history < {_XIRR_MIN_SPAN_DAYS} days)" if span_days < _XIRR_MIN_SPAN_DAYS
            else "n/a (not computable)"
        ),
    }


# ── XIRR ─────────────────────────────────────────────────────────────────────

def xirr(flows: list[tuple[date, float]]) -> Optional[float]:
    """Annualised XIRR (decimal). None if not computable."""
    flows = [(d, a) for d, a in flows if a]
    if len(flows) < 2 or not any(a > 0 for _, a in flows) or not any(a < 0 for _, a in flows):
        return None
    t0 = min(d for d, _ in flows)

    def npv(r: float) -> float:
        return sum(a / (1.0 + r) ** ((d - t0).days / 365.0) for d, a in flows)

    lo, hi = -0.99, 10.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-6:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def _latest_price(db: Session, symbol: str, holding_px: dict[str, float]) -> Optional[float]:
    if symbol in holding_px:
        return holding_px[symbol]
    for key in (symbol, f"{symbol}.NS", f"{symbol}.BO"):
        pc = db.get(PriceCache, key)
        if pc and pc.price:
            return float(pc.price)
    return None


def tradebook_summary(db: Session, account_ids: list[int], as_of: Optional[date] = None) -> dict:
    trades = db.scalars(select(Trade).where(Trade.account_id.in_(account_ids))).all() if account_ids else []
    if not trades:
        return {"has_trades": False, "trade_count": 0}

    symbols = {t.symbol for t in trades}
    actions = load_corporate_actions_for_symbols(db, symbols)
    symbols_with_ca = set(actions.keys())

    stats, lots = fifo_realized(trades, actions)
    today = as_of or date.today()
    hold_px = {
        h.symbol.upper(): float(h.kite_last_price)
        for h in db.scalars(select(Holding).where(Holding.account_id.in_(account_ids))).all()
        if h.kite_last_price
    }

    flows: list[tuple[date, float]] = []
    for t in trades:
        flows.append((t.trade_date, -t.quantity * t.price if t.side == "BUY" else t.quantity * t.price))

    open_value = 0.0
    open_cost = 0.0
    missing_price: list[str] = []
    for sym, q in lots.items():
        qty = sum(l.qty for l in q)
        if qty <= 1e-9:
            continue
        px = _latest_price(db, sym, hold_px)
        cost = sum(l.qty * l.price for l in q)
        open_cost += cost
        if px is None:
            missing_price.append(sym)
            open_value += cost  # fall back to cost so XIRR is not distorted by a zero
        else:
            open_value += qty * px
    if open_value > 0:
        flows.append((today, open_value))

    per_symbol = []
    for sym, s in stats.items():
        per_symbol.append({
            "symbol": sym,
            "realized_pnl": round(s["realized_pnl"], 2),
            "bought_value": round(s["bought_value"], 2),
            "sold_value": round(s["sold_value"], 2),
            "win_rate": round(100.0 * s["win_count"] / s["sell_count"], 1) if s["sell_count"] else None,
            "unmatched_sell_qty": round(s["oversold_qty"], 4),
        })
    per_symbol.sort(key=lambda x: x["realized_pnl"], reverse=True)

    total_realized = sum(s["realized_pnl"] for s in stats.values())
    sells = sum(s["sell_count"] for s in stats.values())
    wins = sum(s["win_count"] for s in stats.values())
    x = xirr(flows)
    first_dt = min(t.trade_date for t in trades)
    span = (today - first_dt).days
    avg_cap = average_capital(stats, [l for q in lots.values() for l in q], today, span)
    pres = xirr_presentation(x, span, total_realized + (open_value - open_cost), avg_cap)
    um_count = sum(s["unmatched_sell_count"] for s in stats.values())
    um_qty = sum(s["oversold_qty"] for s in stats.values())
    um_value = sum(s["unmatched_sell_value"] for s in stats.values())

    # Only surface when unmatched sells suggest missing CA / pre-ledger buys.
    symbols_without_ca = sorted(
        sym
        for sym, s in stats.items()
        if s["oversold_qty"] > 1e-9 and sym not in symbols_with_ca
    )

    return {
        "has_trades": True,
        "trade_count": len(trades),
        "first_trade_date": min(t.trade_date for t in trades).isoformat(),
        "last_trade_date": max(t.trade_date for t in trades).isoformat(),
        "realized_pnl": round(total_realized, 2),
        "unrealized_pnl_on_open_lots": round(open_value - open_cost, 2),
        "open_lots_cost": round(open_cost, 2),
        "open_lots_value": round(open_value, 2),
        **pres,
        "win_rate_pct": round(100.0 * wins / sells, 1) if sells else None,
        "symbols_missing_price": missing_price,
        "has_unmatched_sells": um_count > 0,
        "unmatched_sell_count": um_count,
        "unmatched_sell_qty": round(um_qty, 4),
        "unmatched_sell_value": round(um_value, 2),
        "incomplete_ledger_warning": incomplete_ledger_warning(um_count, um_value),
        "symbols_without_corporate_action_data": symbols_without_ca,
        "by_symbol": per_symbol,
    }
