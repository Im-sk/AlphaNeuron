"""Realized P&L report — closed-lot ledger, series, and lifetime return (§12.11).

Builds on tradebook FIFO rules (corporate-action lot adjustment, unmatched-sell
flagging) but emits per-closed-lot detail that ``fifo_realized`` does not return.
Totals are asserted to match ``tradebook.fifo_realized`` / ``tradebook_summary``.

Unmatched sells (sells without matching buys — pre-history holdings) are listed
under ``unmatched_sells`` and excluded from closed-trade stats (win rate, avg
holding, profit factor, winners/losers). Their contribution to realized P&L is
already zero in the FIFO engine (only matched qty counts).
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Holding, Trade
from .portfolio import _resolve_account_ids
from .tradebook import (
    _latest_price,
    average_capital,
    fifo_realized,
    incomplete_ledger_warning,
    load_corporate_actions_for_symbols,
    match_fifo,
    tradebook_summary,
    xirr,
    xirr_presentation,
)

_EPS = 1e-9


@dataclass
class ClosedLot:
    symbol: str
    buy_date: date
    sell_date: date
    qty: float
    buy_price: float
    sell_price: float
    holding_days: int
    realized_pnl: float
    return_pct: float
    term: str  # "short" | "long" | "intraday" — long iff held > 12 calendar months; intraday = same-day
    account_id: Optional[int] = None


@dataclass
class UnmatchedSell:
    symbol: str
    sell_date: date
    qty: float
    sell_price: float
    note: str = "Sell without matching buy (pre-history / incomplete tradebook)"
    account_id: Optional[int] = None


@dataclass
class OpenLotRow:
    symbol: str
    buy_date: date
    qty: float
    cost_price: float
    cost_value: float
    mark_price: Optional[float]
    market_value: Optional[float]
    unrealized_pnl: Optional[float]
    account_id: Optional[int] = None


@dataclass
class _MatchState:
    closed: list[ClosedLot] = field(default_factory=list)
    unmatched: list[UnmatchedSell] = field(default_factory=list)
    open_lots: dict[str, deque] = field(default_factory=lambda: defaultdict(deque))
    realized_by_symbol: dict[str, float] = field(default_factory=lambda: defaultdict(float))


def fifo_closed_lots(
    trades: Iterable[Trade],
    actions_by_symbol: Optional[dict[str, list]] = None,
) -> _MatchState:
    """Per-closed-lot rows + unmatched-sell flags from ``tradebook.match_fifo``."""
    res = match_fifo(trades, actions_by_symbol)
    state = _MatchState()
    for sr in res.sells:
        for m in sr.matches:
            cost = m.cost
            state.closed.append(
                ClosedLot(
                    symbol=m.symbol,
                    buy_date=m.buy_date,
                    sell_date=m.sell_date,
                    qty=m.qty,
                    buy_price=m.buy_price,
                    sell_price=m.sell_price,
                    holding_days=m.holding_days,
                    realized_pnl=m.pnl,
                    return_pct=(m.pnl / cost * 100.0) if cost > _EPS else 0.0,
                    term="intraday" if m.intraday else ("long" if m.long_term else "short"),
                    account_id=m.account_id,
                )
            )
            state.realized_by_symbol[m.symbol] += m.pnl
        if sr.unmatched_qty:
            t = sr.trade
            state.unmatched.append(
                UnmatchedSell(
                    symbol=t.symbol,
                    sell_date=t.trade_date,
                    qty=sr.unmatched_qty,
                    sell_price=t.price,
                    account_id=getattr(t, "account_id", None),
                )
            )
    for (_acct, sym), q in res.open_lots.items():
        state.open_lots[sym].extend(q)  # per-symbol view for valuation; rows keep account_id
    return state


def _closed_to_dict(c: ClosedLot) -> dict[str, Any]:
    return {
        "symbol": c.symbol,
        "buy_date": c.buy_date.isoformat(),
        "sell_date": c.sell_date.isoformat(),
        "qty": round(c.qty, 6),
        "buy_price": round(c.buy_price, 4),
        "sell_price": round(c.sell_price, 4),
        "holding_days": c.holding_days,
        "realized_pnl": round(c.realized_pnl, 2),
        "return_pct": round(c.return_pct, 2),
        "term": c.term,
        "account_id": c.account_id,
    }


def _build_series(closed: list[ClosedLot]) -> list[dict[str, Any]]:
    by_day: dict[date, float] = defaultdict(float)
    for c in closed:
        by_day[c.sell_date] += c.realized_pnl
    cum = 0.0
    out: list[dict[str, Any]] = []
    for d in sorted(by_day):
        cum += by_day[d]
        out.append(
            {
                "date": d.isoformat(),
                "daily_realized": round(by_day[d], 2),
                "cumulative_realized": round(cum, 2),
            }
        )
    return out


def _monthly(closed: list[ClosedLot]) -> list[dict[str, Any]]:
    by_m: dict[str, float] = defaultdict(float)
    for c in closed:
        key = c.sell_date.strftime("%Y-%m")
        by_m[key] += c.realized_pnl
    return [
        {"month": m, "realized_pnl": round(by_m[m], 2)}
        for m in sorted(by_m)
    ]


def _by_symbol(closed: list[ClosedLot]) -> list[dict[str, Any]]:
    agg: dict[str, dict[str, float]] = defaultdict(
        lambda: {"realized_pnl": 0.0, "trades": 0.0, "wins": 0.0, "holding_days_sum": 0.0}
    )
    for c in closed:
        a = agg[c.symbol]
        a["realized_pnl"] += c.realized_pnl
        a["trades"] += 1
        if c.realized_pnl > 0:
            a["wins"] += 1
        a["holding_days_sum"] += c.holding_days
    rows = []
    for sym, a in agg.items():
        n = int(a["trades"])
        rows.append(
            {
                "symbol": sym,
                "realized_pnl": round(a["realized_pnl"], 2),
                "closed_trades": n,
                "win_rate_pct": round(100.0 * a["wins"] / n, 1) if n else None,
                "avg_holding_days": round(a["holding_days_sum"] / n, 1) if n else None,
            }
        )
    rows.sort(key=lambda x: x["realized_pnl"], reverse=True)
    return rows


def _stats(closed: list[ClosedLot]) -> dict[str, Any]:
    if not closed:
        return {
            "closed_trade_count": 0,
            "total_realized_pnl": 0.0,
            "win_rate_pct": None,
            "avg_holding_days": None,
            "profit_factor": None,
            "gross_profit": 0.0,
            "gross_loss": 0.0,
            "short_term_count": 0,
            "long_term_count": 0,
            "short_term_pnl": 0.0,
            "long_term_pnl": 0.0,
            "intraday_count": 0,
            "intraday_pnl": 0.0,
        }
    wins = [c for c in closed if c.realized_pnl > 0]
    losses = [c for c in closed if c.realized_pnl < 0]
    gross_profit = sum(c.realized_pnl for c in wins)
    gross_loss = sum(c.realized_pnl for c in losses)  # negative
    pf = (gross_profit / abs(gross_loss)) if abs(gross_loss) > _EPS else None
    st = [c for c in closed if c.term == "short"]
    lt = [c for c in closed if c.term == "long"]
    it = [c for c in closed if c.term == "intraday"]
    return {
        "closed_trade_count": len(closed),
        "total_realized_pnl": round(sum(c.realized_pnl for c in closed), 2),
        "win_rate_pct": round(100.0 * len(wins) / len(closed), 1),
        "avg_holding_days": round(sum(c.holding_days for c in closed) / len(closed), 1),
        "profit_factor": round(pf, 3) if pf is not None else None,
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "short_term_count": len(st),
        "long_term_count": len(lt),
        "short_term_pnl": round(sum(c.realized_pnl for c in st), 2),
        "long_term_pnl": round(sum(c.realized_pnl for c in lt), 2),
        "intraday_count": len(it),
        "intraday_pnl": round(sum(c.realized_pnl for c in it), 2),
    }


def _open_lot_rows(
    db: Session,
    open_lots: dict[str, deque],
    account_ids: list[int],
) -> tuple[list[OpenLotRow], float, float]:
    hold_px = {
        h.symbol.upper(): float(h.kite_last_price)
        for h in db.scalars(select(Holding).where(Holding.account_id.in_(account_ids))).all()
        if h.kite_last_price
    } if account_ids else {}

    rows: list[OpenLotRow] = []
    open_cost = 0.0
    open_value = 0.0
    for sym, q in open_lots.items():
        px = _latest_price(db, sym, hold_px)
        for lot in q:
            if lot.qty <= _EPS:
                continue
            cost_v = lot.qty * lot.price
            open_cost += cost_v
            mv = (lot.qty * px) if px is not None else None
            if mv is not None:
                open_value += mv
            else:
                open_value += cost_v  # cost fallback (same as tradebook_summary)
            rows.append(
                OpenLotRow(
                    symbol=sym,
                    buy_date=lot.date,
                    qty=lot.qty,
                    cost_price=lot.price,
                    cost_value=cost_v,
                    mark_price=px,
                    market_value=mv if px is not None else None,
                    unrealized_pnl=(mv - cost_v) if mv is not None else None,
                    account_id=lot.account_id,
                )
            )
    return rows, open_cost, open_value


def compute_report(
    db: Session,
    accounts_param: Optional[str] = "all",
    *,
    symbol: Optional[str] = None,
) -> dict[str, Any]:
    """Full realized-P&L report payload (summary + series + closed lots + open lots)."""
    account_ids = _resolve_account_ids(db, accounts_param)
    if not account_ids:
        return _empty_report(note="No accounts found")

    q = select(Trade).where(Trade.account_id.in_(account_ids))
    sym_filter = (symbol or "").strip().upper()
    if sym_filter:
        q = q.where(Trade.symbol == sym_filter)
    trades = list(db.scalars(q).all())
    if not trades:
        return _empty_report(note="No trades for selected accounts")

    symbols = {t.symbol for t in trades}
    actions = load_corporate_actions_for_symbols(db, symbols)
    state = fifo_closed_lots(trades, actions)

    # Parity check vs tradebook aggregate engine (same trades + CA).
    tb_stats, _ = fifo_realized(trades, actions)
    tb_realized = sum(s["realized_pnl"] for s in tb_stats.values())
    our_realized = sum(c.realized_pnl for c in state.closed)
    parity_ok = abs(tb_realized - our_realized) < 0.02

    open_rows, open_cost, open_value = _open_lot_rows(db, state.open_lots, account_ids)
    unrealized = open_value - open_cost

    flows: list[tuple[date, float]] = []
    for t in trades:
        flows.append(
            (t.trade_date, -t.quantity * t.price if t.side == "BUY" else t.quantity * t.price)
        )
    if open_value > 0:
        flows.append((date.today(), open_value))
    x = xirr(flows)
    first_dt = min(t.trade_date for t in trades)
    span = (date.today() - first_dt).days
    avg_cap = average_capital(
        tb_stats, [l for q in state.open_lots.values() for l in q], date.today(), span
    )
    pres = xirr_presentation(x, span, our_realized + unrealized, avg_cap)
    um_count = len(state.unmatched)
    um_value = sum(u.qty * u.sell_price for u in state.unmatched)
    um_qty = sum(u.qty for u in state.unmatched)
    warning = incomplete_ledger_warning(um_count, um_value)

    closed = state.closed
    by_sym = _by_symbol(closed)
    stats = _stats(closed)
    winners = by_sym[:10]
    losers = sorted(by_sym, key=lambda x: x["realized_pnl"])[:10]

    unmatched_note = None
    if state.unmatched:
        unmatched_note = (
            f"{len(state.unmatched)} unmatched sell lot(s) across "
            f"{len({u.symbol for u in state.unmatched})} symbol(s) — "
            "excluded from closed-trade stats (pre-history holdings / incomplete CSV)."
        )

    # Align with tradebook_summary for the same account set (no symbol filter).
    tb_sum = tradebook_summary(db, account_ids) if not sym_filter else None

    return {
        "has_trades": True,
        "trade_count": len(trades),
        "account_ids": account_ids,
        "symbol_filter": sym_filter or None,
        "stats": stats,
        "lifetime": {
            "realized_pnl": round(our_realized, 2),
            "unrealized_pnl_on_open_lots": round(unrealized, 2),
            "total_pnl": round(our_realized + unrealized, 2),
            "open_lots_cost": round(open_cost, 2),
            "open_lots_value": round(open_value, 2),
            **pres,
            "first_trade_date": min(t.trade_date for t in trades).isoformat(),
            "last_trade_date": max(t.trade_date for t in trades).isoformat(),
        },
        "series": _build_series(closed),
        "monthly": _monthly(closed),
        "by_symbol": by_sym,
        "top_winners": winners,
        "top_losers": losers,
        "closed_trades": [_closed_to_dict(c) for c in sorted(
            closed, key=lambda x: (x.sell_date, x.symbol), reverse=True
        )],
        "open_lots": [
            {
                "symbol": r.symbol,
                "buy_date": r.buy_date.isoformat(),
                "qty": round(r.qty, 6),
                "cost_price": round(r.cost_price, 4),
                "cost_value": round(r.cost_value, 2),
                "mark_price": round(r.mark_price, 4) if r.mark_price is not None else None,
                "market_value": round(r.market_value, 2) if r.market_value is not None else None,
                "unrealized_pnl": round(r.unrealized_pnl, 2) if r.unrealized_pnl is not None else None,
                "account_id": r.account_id,
            }
            for r in open_rows
        ],
        "unmatched_sells": [
            {
                "symbol": u.symbol,
                "sell_date": u.sell_date.isoformat(),
                "qty": round(u.qty, 6),
                "sell_price": round(u.sell_price, 4),
                "note": u.note,
                "account_id": u.account_id,
            }
            for u in state.unmatched
        ],
        "unmatched_note": unmatched_note,
        "unmatched_totals": {
            "count": um_count,
            "qty": round(um_qty, 4),
            "value": round(um_value, 2),
        },
        "incomplete_ledger_warning": warning,
        "parity": {
            "ok": parity_ok,
            "fifo_realized_total": round(tb_realized, 2),
            "closed_lots_total": round(our_realized, 2),
            "delta": round(our_realized - tb_realized, 4),
            "tradebook_summary_realized_pnl": (
                tb_sum.get("realized_pnl") if tb_sum and tb_sum.get("has_trades") else None
            ),
        },
        "notes": [
            "FIFO cost basis matched per (account, symbol); a sell never consumes another account's buys. Totals aggregate across selected accounts.",
            "Long term = held more than 12 calendar months; same-day buy+sell is tagged intraday (speculative).",
            "Charges/taxes not deducted (pre-charges v1).",
            *(
                [unmatched_note]
                if unmatched_note
                else []
            ),
        ],
    }


def ledger_page(
    db: Session,
    accounts_param: Optional[str] = "all",
    *,
    symbol: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    sort: str = "sell_date",
    order: str = "desc",
) -> dict[str, Any]:
    """Paginated closed-trades ledger."""
    report = compute_report(db, accounts_param, symbol=symbol)
    rows = list(report.get("closed_trades") or [])
    sort_key = sort if sort in {
        "sell_date", "buy_date", "symbol", "qty", "buy_price", "sell_price",
        "holding_days", "realized_pnl", "return_pct", "term",
    } else "sell_date"
    reverse = (order or "desc").lower() != "asc"

    def _key(r: dict) -> Any:
        v = r.get(sort_key)
        return v if v is not None else ""

    rows.sort(key=_key, reverse=reverse)
    limit = max(1, min(int(limit or 50), 500))
    offset = max(0, int(offset or 0))
    page = rows[offset : offset + limit]
    return {
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "sort": sort_key,
        "order": "desc" if reverse else "asc",
        "items": page,
        "unmatched_sells": report.get("unmatched_sells") or [],
        "unmatched_note": report.get("unmatched_note"),
        "stats": report.get("stats"),
        "parity": report.get("parity"),
    }


def series_payload(
    db: Session,
    accounts_param: Optional[str] = "all",
) -> dict[str, Any]:
    report = compute_report(db, accounts_param)
    return {
        "has_trades": report.get("has_trades", False),
        "series": report.get("series") or [],
        "monthly": report.get("monthly") or [],
        "lifetime": report.get("lifetime"),
        "unmatched_note": report.get("unmatched_note"),
        "parity": report.get("parity"),
    }


def summary_payload(
    db: Session,
    accounts_param: Optional[str] = "all",
) -> dict[str, Any]:
    report = compute_report(db, accounts_param)
    return {
        "has_trades": report.get("has_trades", False),
        "trade_count": report.get("trade_count", 0),
        "stats": report.get("stats"),
        "lifetime": report.get("lifetime"),
        "by_symbol": report.get("by_symbol") or [],
        "top_winners": report.get("top_winners") or [],
        "top_losers": report.get("top_losers") or [],
        "open_lots_count": len(report.get("open_lots") or []),
        "unmatched_sells_count": len(report.get("unmatched_sells") or []),
        "unmatched_note": report.get("unmatched_note"),
        "unmatched_totals": report.get("unmatched_totals"),
        "incomplete_ledger_warning": report.get("incomplete_ledger_warning"),
        "parity": report.get("parity"),
        "notes": report.get("notes") or [],
    }


def _empty_report(*, note: str) -> dict[str, Any]:
    empty_stats = _stats([])
    return {
        "has_trades": False,
        "trade_count": 0,
        "account_ids": [],
        "symbol_filter": None,
        "stats": empty_stats,
        "lifetime": {
            "realized_pnl": 0.0,
            "unrealized_pnl_on_open_lots": 0.0,
            "total_pnl": 0.0,
            "open_lots_cost": 0.0,
            "open_lots_value": 0.0,
            "xirr_pct": None,
            "xirr_short_period": False,
            "xirr_reliable": False,
            "xirr_note": None,
            "period_return_pct": None,
            "span_days": 0,
            "first_trade_date": None,
            "last_trade_date": None,
        },
        "series": [],
        "monthly": [],
        "by_symbol": [],
        "top_winners": [],
        "top_losers": [],
        "closed_trades": [],
        "open_lots": [],
        "unmatched_sells": [],
        "unmatched_note": None,
        "unmatched_totals": {"count": 0, "qty": 0.0, "value": 0.0},
        "incomplete_ledger_warning": None,
        "parity": {
            "ok": True,
            "fifo_realized_total": 0.0,
            "closed_lots_total": 0.0,
            "delta": 0.0,
            "tradebook_summary_realized_pnl": None,
        },
        "notes": [note],
    }
