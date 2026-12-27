"""STCG / LTCG tax report for Indian listed equity (FIFO from trade ledger).

Estimate only — not tax advice. Rates are configurable via ``TAX_RULES``
(keyed by effective date) and optional query overrides.

Registered in app/main.py.
"""

from __future__ import annotations

import csv
import io
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Holding, Trade
from .portfolio import _resolve_account_ids
from .tradebook import (
    _CAEvent,
    fifo_realized,
    incomplete_ledger_warning,
    load_corporate_actions_for_symbols,
    match_fifo,
)

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "Estimate, not tax advice. Figures are indicative for listed equity with "
    "STT-paid transfers under FIFO lot matching. Confirm with a tax professional "
    "before filing."
)

# Configurable, dated rate table — NOT hardcoded in tax arithmetic.
# Effective for equity STT-paid transfers on/after each ``effective_from``.
TAX_RULES: list[dict[str, Any]] = [
    {
        "effective_from": date(2018, 4, 1),
        "stcg_rate": 0.15,
        "ltcg_rate": 0.10,
        "ltcg_exemption": 100_000.0,
        "cess_rate": 0.04,
        "label": "Pre-23 Jul 2024 equity (STT-paid): STCG 15%, LTCG 10%, ₹1L exemption",
    },
    {
        "effective_from": date(2024, 7, 23),
        "stcg_rate": 0.20,
        "ltcg_rate": 0.125,
        "ltcg_exemption": 125_000.0,
        "cess_rate": 0.04,
        "label": "On/after 23 Jul 2024 equity (STT-paid): STCG 20%, LTCG 12.5%, ₹1.25L exemption",
    },
]

# Indian rule: listed equity is long-term if held for MORE THAN 12 MONTHS (calendar
# months, not 365 days) — see tradebook.is_long_term (shared with realized P&L).

# Capital-loss carry-forward window (informational).
_CARRY_FORWARD_YEARS = 8


@dataclass
class ClosedLot:
    symbol: str
    isin: Optional[str]
    buy_date: date
    sell_date: date
    qty: float
    cost: float
    sale_value: float
    gain: float
    holding_days: int
    term: str  # "STCG" | "LTCG" | "INTRADAY" (same-day; speculative business income, slab rate)
    stcg_rate: float
    ltcg_rate: float
    account_id: Optional[int] = None
    sell_trade_id: Optional[str] = None


@dataclass
class UnmatchedSell:
    account_id: Optional[int]
    symbol: str
    isin: Optional[str]
    sell_date: date
    qty: float
    sale_value: float
    reason: str = "No matching buy in ledger — cost basis unknown; excluded from tax totals"


@dataclass
class _FyCarry:
    stcg_loss: float = 0.0
    ltcg_loss: float = 0.0
    origin_fy: str = ""
    expires_after_fy_start_year: int = 0  # calendar year of FY start + 8


def fy_label(d: date) -> str:
    """Indian financial year label for a calendar date (Apr–Mar)."""
    if d.month >= 4:
        return f"{d.year}-{str(d.year + 1)[2:]}"
    return f"{d.year - 1}-{str(d.year)[2:]}"


def fy_bounds(fy: str) -> tuple[date, date]:
    """Return (start, end) inclusive for ``YYYY-YY`` / ``YYYY-YYYY`` labels."""
    parts = fy.strip().split("-")
    if len(parts) != 2:
        raise ValueError(f"Invalid FY label: {fy!r} (expected e.g. 2025-26)")
    start_year = int(parts[0])
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


def fy_start_year(fy: str) -> int:
    return int(fy.strip().split("-")[0])


def rule_for_date(d: date) -> dict[str, Any]:
    """Latest TAX_RULES entry with effective_from <= d."""
    applicable = [r for r in TAX_RULES if r["effective_from"] <= d]
    if not applicable:
        return dict(TAX_RULES[0])
    return dict(max(applicable, key=lambda r: r["effective_from"]))


def _isin_map(db: Session, account_ids: list[int], symbols: Iterable[str]) -> dict[str, str]:
    syms = {s.upper() for s in symbols if s}
    if not account_ids or not syms:
        return {}
    rows = db.scalars(
        select(Holding).where(
            Holding.account_id.in_(account_ids),
            Holding.symbol.in_(syms),
        )
    ).all()
    out: dict[str, str] = {}
    for h in rows:
        if h.isin and h.symbol.upper() not in out:
            out[h.symbol.upper()] = h.isin
    return out


def fifo_closed_lots(
    trades: Iterable[Trade],
    actions_by_symbol: Optional[dict[str, list[_CAEvent]]] = None,
    isin_by_symbol: Optional[dict[str, str]] = None,
) -> tuple[list[ClosedLot], list[UnmatchedSell], float]:
    """Tax lots from ``tradebook.match_fifo``. Returns (closed_lots, unmatched_sells, matched_realized_pnl).

    Unmatched sell qty is excluded from matched_realized_pnl (no cost basis).
    """
    isin_by_symbol = isin_by_symbol or {}
    res = match_fifo(trades, actions_by_symbol)
    closed: list[ClosedLot] = []
    unmatched: list[UnmatchedSell] = []
    matched_pnl = 0.0
    for sr in res.sells:
        for m in sr.matches:
            rule = rule_for_date(m.sell_date)
            closed.append(
                ClosedLot(
                    symbol=m.symbol,
                    isin=isin_by_symbol.get(m.symbol.upper()),
                    buy_date=m.buy_date,
                    sell_date=m.sell_date,
                    qty=m.qty,
                    cost=m.cost,
                    sale_value=m.proceeds,
                    gain=m.pnl,
                    holding_days=m.holding_days,
                    term="INTRADAY" if m.intraday else ("LTCG" if m.long_term else "STCG"),
                    stcg_rate=float(rule["stcg_rate"]),
                    ltcg_rate=float(rule["ltcg_rate"]),
                    account_id=m.account_id,
                    sell_trade_id=m.sell_trade_id,
                )
            )
            matched_pnl += m.pnl
        if sr.unmatched_qty:
            t = sr.trade
            unmatched.append(
                UnmatchedSell(
                    account_id=getattr(t, "account_id", None),
                    symbol=t.symbol,
                    isin=isin_by_symbol.get(t.symbol.upper()),
                    sell_date=t.trade_date,
                    qty=sr.unmatched_qty,
                    sale_value=sr.unmatched_qty * t.price,
                )
            )
    return closed, unmatched, matched_pnl


def _merge_overrides(
    rule: dict[str, Any],
    *,
    stcg_rate: Optional[float],
    ltcg_rate: Optional[float],
    exemption: Optional[float],
    cess_rate: Optional[float] = None,
) -> dict[str, Any]:
    out = dict(rule)
    if stcg_rate is not None:
        out["stcg_rate"] = float(stcg_rate)
    if ltcg_rate is not None:
        out["ltcg_rate"] = float(ltcg_rate)
    if exemption is not None:
        out["ltcg_exemption"] = float(exemption)
    if cess_rate is not None:
        out["cess_rate"] = float(cess_rate)
    return out


def _apply_setoff_and_tax(
    fy: str,
    lots: list[ClosedLot],
    carry_in: list[_FyCarry],
    *,
    stcg_rate_override: Optional[float],
    ltcg_rate_override: Optional[float],
    exemption_override: Optional[float],
) -> tuple[dict[str, Any], list[_FyCarry]]:
    """Compute FY summary with loss set-off, exemption, and estimated tax."""
    stcg_total = sum(c.gain for c in lots if c.term == "STCG")
    ltcg_total = sum(c.gain for c in lots if c.term == "LTCG")
    intraday_total = sum(c.gain for c in lots if c.term == "INTRADAY")

    # FY-end rule for exemption / display defaults (sell-date rules still on lines).
    try:
        _, fy_end = fy_bounds(fy)
    except ValueError:
        fy_end = date.today()
    base_rule = rule_for_date(fy_end)
    rule = _merge_overrides(
        base_rule,
        stcg_rate=stcg_rate_override,
        ltcg_rate=ltcg_rate_override,
        exemption=exemption_override,
    )
    exemption_limit = float(rule["ltcg_exemption"])
    stcg_rate = float(rule["stcg_rate"])
    ltcg_rate = float(rule["ltcg_rate"])
    cess_rate = float(rule["cess_rate"])

    # Drop expired carry-forwards (informational window: 8 years from origin FY start).
    y0 = fy_start_year(fy)
    live = [c for c in carry_in if c.expires_after_fy_start_year >= y0]

    bf_stcg = sum(c.stcg_loss for c in live)
    bf_ltcg = sum(c.ltcg_loss for c in live)

    stcg = stcg_total
    ltcg = ltcg_total
    setoff_notes: list[str] = []
    bf_used_stcg = 0.0
    bf_used_ltcg = 0.0

    # BF STCG losses → current STCG gains first.
    if stcg >= 0:
        use = min(bf_stcg, stcg)
        stcg -= use
        bf_stcg -= use
        bf_used_stcg += use
        if use:
            setoff_notes.append(f"BF STCG loss ₹{use:,.2f} → STCG")

    # Within-year: current STCG loss may offset current LTCG.
    cy_stcg_loss_to_ltcg = 0.0
    if stcg < 0 and ltcg > 0:
        use = min(-stcg, ltcg)
        ltcg -= use
        stcg += use  # toward zero
        cy_stcg_loss_to_ltcg = use
        setoff_notes.append(f"Current-year STCG loss ₹{use:,.2f} → LTCG")

    # Remaining BF STCG loss against LTCG.
    if bf_stcg > 0 and ltcg > 0:
        use = min(bf_stcg, ltcg)
        ltcg -= use
        bf_stcg -= use
        bf_used_stcg += use
        if use:
            setoff_notes.append(f"BF STCG loss ₹{use:,.2f} → LTCG")

    # BF LTCG losses only against LTCG (never against STCG).
    if ltcg >= 0:
        use = min(bf_ltcg, ltcg)
        ltcg -= use
        bf_ltcg -= use
        bf_used_ltcg += use
        if use:
            setoff_notes.append(f"BF LTCG loss ₹{use:,.2f} → LTCG")

    # Consume BF buckets FIFO by origin year.
    remain_stcg_use = bf_used_stcg
    remain_ltcg_use = bf_used_ltcg
    new_carry: list[_FyCarry] = []
    for c in sorted(live, key=lambda x: x.origin_fy):
        s_take = min(c.stcg_loss, remain_stcg_use) if remain_stcg_use > 0 else 0.0
        l_take = min(c.ltcg_loss, remain_ltcg_use) if remain_ltcg_use > 0 else 0.0
        remain_stcg_use -= s_take
        remain_ltcg_use -= l_take
        left_s = c.stcg_loss - s_take
        left_l = c.ltcg_loss - l_take
        if left_s > 1e-9 or left_l > 1e-9:
            new_carry.append(
                _FyCarry(
                    stcg_loss=left_s,
                    ltcg_loss=left_l,
                    origin_fy=c.origin_fy,
                    expires_after_fy_start_year=c.expires_after_fy_start_year,
                )
            )

    # Current-year losses to carry forward.
    stcg_loss_cf = max(0.0, -stcg)  # after set-off toward LTCG, leftover STCG loss
    ltcg_loss_cf = max(0.0, -ltcg)
    if stcg_loss_cf > 1e-9 or ltcg_loss_cf > 1e-9:
        new_carry.append(
            _FyCarry(
                stcg_loss=stcg_loss_cf,
                ltcg_loss=ltcg_loss_cf,
                origin_fy=fy,
                expires_after_fy_start_year=y0 + _CARRY_FORWARD_YEARS - 1,
            )
        )

    stcg_after = max(0.0, stcg)
    ltcg_after = max(0.0, ltcg)

    exemption_applied = min(exemption_limit, ltcg_after) if ltcg_after > 0 else 0.0
    taxable_ltcg = max(0.0, ltcg_after - exemption_applied)
    taxable_stcg = stcg_after

    # Estimated tax with explicit per-rate buckets (mixed-rate FYs, e.g. 2024-25).
    # Gains are grouped by the rate in force on each SELL date. Everything that
    # reduces the taxable base (intra-term losses, set-off, brought-forward losses
    # and the LTCG exemption) is allocated to the HIGHEST-rate bucket first.
    # Assumption (documented in ``assumptions``): this is the taxpayer-favourable
    # reading; the statute does not prescribe the order across rate slabs.
    def _bucket_tax(term: str, taxable: float) -> tuple[float, float, list[dict[str, Any]]]:
        pos: dict[float, float] = defaultdict(float)
        for c in lots:
            if c.term == term and c.gain > 0:
                pos[float(c.stcg_rate if term == "STCG" else c.ltcg_rate)] += c.gain
        gross = sum(pos.values())
        reduction = max(0.0, gross - taxable)
        rows: list[dict[str, Any]] = []
        tax = 0.0
        for rate in sorted(pos, reverse=True):
            cut = min(pos[rate], reduction)
            reduction -= cut
            left = pos[rate] - cut
            tax += left * rate
            rows.append({"term": term, "rate": rate, "gross_gain": round(pos[rate], 2),
                         "reduction": round(cut, 2), "taxable": round(left, 2),
                         "tax": round(left * rate, 2)})
        if not pos and taxable > 0:  # defensive: no positive lots yet taxable base
            tax = taxable * (stcg_rate if term == "STCG" else ltcg_rate)
        eff = (tax / taxable) if taxable > 1e-9 else (stcg_rate if term == "STCG" else ltcg_rate)
        return tax, eff, rows

    stcg_tax, eff_stcg_rate, stcg_buckets = _bucket_tax("STCG", taxable_stcg)
    ltcg_tax, eff_ltcg_rate, ltcg_buckets = _bucket_tax("LTCG", taxable_ltcg)
    rate_buckets = stcg_buckets + ltcg_buckets
    mixed_rate_fy = (len(stcg_buckets) > 1) or (len(ltcg_buckets) > 1)
    assumptions = [
        "FIFO per (account, symbol); sells with no matching buy are excluded, so tax is understated if the ledger is incomplete.",
        "Holding period is calendar-based: long-term only if sold MORE THAN 12 months after purchase.",
        "Each gain is taxed at the rate in force on its SELL date (rate change on 23-Jul-2024).",
        "LTCG exemption is a single per-FY limit (₹1.25L for FY ending after 23-Jul-2024) applied to total net LTCG.",
        "Loss set-off, brought-forward losses and the exemption are allocated to the higher-rate bucket first (taxpayer-favourable; not statute-prescribed).",
        "STCG loss sets off against STCG then LTCG; LTCG loss only against LTCG.",
    ]
    if mixed_rate_fy:
        assumptions.append(
            "This FY mixes pre- and post-23-Jul-2024 rates: the estimate depends on the bucket-allocation assumption above. Have a professional review it."
        )

    tax_before_cess = stcg_tax + ltcg_tax
    cess = tax_before_cess * cess_rate
    estimated_tax = tax_before_cess + cess

    carry_fwd_rows = [
        {
            "origin_fy": c.origin_fy,
            "stcg_loss": round(c.stcg_loss, 2),
            "ltcg_loss": round(c.ltcg_loss, 2),
            "expires_after_fy": f"{c.expires_after_fy_start_year}-{str(c.expires_after_fy_start_year + 1)[2:]}",
            "note": f"Informational; capital losses may be carried forward up to {_CARRY_FORWARD_YEARS} years",
        }
        for c in new_carry
        if c.stcg_loss > 1e-9 or c.ltcg_loss > 1e-9
    ]

    summary = {
        "fy": fy,
        "stcg_total": round(stcg_total, 2),
        "ltcg_total": round(ltcg_total, 2),
        "intraday_total": round(intraday_total, 2),
        "intraday_note": (
            "Same-day buy+sell is speculative business income (taxed at your slab rate); "
            "it is not set off against capital gains and is excluded from estimated tax."
        ),
        "ltcg_exemption_limit": round(exemption_limit, 2),
        "ltcg_exemption_applied": round(exemption_applied, 2),
        "taxable_stcg": round(taxable_stcg, 2),
        "taxable_ltcg": round(taxable_ltcg, 2),
        "stcg_rate": round(eff_stcg_rate, 4),
        "ltcg_rate": round(eff_ltcg_rate, 4),
        "cess_rate": round(cess_rate, 4),
        "tax_before_cess": round(tax_before_cess, 2),
        "cess": round(cess, 2),
        "estimated_tax": round(estimated_tax, 2),
        "stcg_loss_set_off_against_ltcg": round(cy_stcg_loss_to_ltcg, 2),
        "brought_forward_stcg_used": round(bf_used_stcg, 2),
        "brought_forward_ltcg_used": round(bf_used_ltcg, 2),
        "carry_forward": carry_fwd_rows,
        "setoff_notes": setoff_notes,
        "rule_label": rule.get("label"),
        "rate_buckets": rate_buckets,
        "mixed_rate_fy": mixed_rate_fy,
        "assumptions": assumptions,
        "needs_professional_review": True,
        "trade_count": len(lots),
        "disclaimer": DISCLAIMER,
    }
    return summary, new_carry


def _lot_to_dict(c: ClosedLot) -> dict[str, Any]:
    return {
        "symbol": c.symbol,
        "isin": c.isin,
        "buy_date": c.buy_date.isoformat(),
        "sell_date": c.sell_date.isoformat(),
        "qty": round(c.qty, 4),
        "cost": round(c.cost, 2),
        "sale_value": round(c.sale_value, 2),
        "gain": round(c.gain, 2),
        "holding_days": c.holding_days,
        "term": c.term,
        "stcg_rate": c.stcg_rate,
        "ltcg_rate": c.ltcg_rate,
        "applicable_rate": None if c.term == "INTRADAY" else (c.ltcg_rate if c.term == "LTCG" else c.stcg_rate),
        "fy": fy_label(c.sell_date),
        "account_id": c.account_id,
        "sell_trade_id": c.sell_trade_id,
    }


def build_tax_report(
    db: Session,
    accounts: Optional[str] = "all",
    fy: Optional[str] = None,
    *,
    stcg_rate: Optional[float] = None,
    ltcg_rate: Optional[float] = None,
    exemption: Optional[float] = None,
    include_trades: bool = False,
) -> dict[str, Any]:
    """Build STCG/LTCG tax report for resolved accounts.

    ``fy`` omitted → all FYs summary. Overrides are what-if rates (fractions,
    e.g. 0.20) and absolute exemption rupees.
    """
    account_ids = _resolve_account_ids(db, accounts)
    trades = (
        list(db.scalars(select(Trade).where(Trade.account_id.in_(account_ids))).all())
        if account_ids
        else []
    )
    symbols = {t.symbol for t in trades}
    actions = load_corporate_actions_for_symbols(db, symbols) if symbols else {}
    isins = _isin_map(db, account_ids, symbols)

    closed, unmatched, matched_pnl = fifo_closed_lots(trades, actions, isins)

    # Sanity: matched closed-lot P&L should equal tradebook fifo_realized.
    tb_stats, _ = fifo_realized(trades, actions)
    tb_realized = sum(s["realized_pnl"] for s in tb_stats.values()) if tb_stats else 0.0

    by_fy: dict[str, list[ClosedLot]] = defaultdict(list)
    for c in closed:
        by_fy[fy_label(c.sell_date)].append(c)

    unmatched_by_fy: dict[str, list[UnmatchedSell]] = defaultdict(list)
    for u in unmatched:
        unmatched_by_fy[fy_label(u.sell_date)].append(u)

    all_fys = sorted(set(by_fy) | set(unmatched_by_fy), key=fy_start_year)
    if fy:
        fy = fy.strip()
        if fy not in all_fys and fy not in by_fy:
            # Still return empty shell for requested FY
            all_fys_iter = [fy]
        else:
            # Need chronological process through requested FY for carry-forward
            all_fys_iter = [f for f in all_fys if fy_start_year(f) <= fy_start_year(fy)]
    else:
        all_fys_iter = all_fys

    carry: list[_FyCarry] = []
    summaries: list[dict[str, Any]] = []
    target_summary: Optional[dict[str, Any]] = None

    for f in all_fys_iter:
        lots_f = by_fy.get(f, [])
        # Apply overrides onto lot rates when provided (what-if)
        if stcg_rate is not None or ltcg_rate is not None:
            adjusted: list[ClosedLot] = []
            for c in lots_f:
                adjusted.append(
                    ClosedLot(
                        symbol=c.symbol,
                        isin=c.isin,
                        buy_date=c.buy_date,
                        sell_date=c.sell_date,
                        qty=c.qty,
                        cost=c.cost,
                        sale_value=c.sale_value,
                        gain=c.gain,
                        holding_days=c.holding_days,
                        term=c.term,
                        stcg_rate=float(stcg_rate) if stcg_rate is not None else c.stcg_rate,
                        ltcg_rate=float(ltcg_rate) if ltcg_rate is not None else c.ltcg_rate,
                        account_id=c.account_id,
                        sell_trade_id=c.sell_trade_id,
                    )
                )
            lots_f = adjusted

        summary, carry = _apply_setoff_and_tax(
            f,
            lots_f,
            carry,
            stcg_rate_override=stcg_rate,
            ltcg_rate_override=ltcg_rate,
            exemption_override=exemption,
        )
        um = unmatched_by_fy.get(f, [])
        summary["unmatched_sell_count"] = len(um)
        summary["unmatched_sell_qty"] = round(sum(u.qty for u in um), 4)
        summary["unmatched_sell_value"] = round(sum(u.sale_value for u in um), 2)
        summary["warning"] = (
            incomplete_ledger_warning(len(um), summary["unmatched_sell_value"]) if um else None
        )
        if include_trades:
            summary["trades"] = [_lot_to_dict(c) for c in lots_f]
            summary["unmatched_sells"] = [
                {
                    "symbol": u.symbol,
                    "isin": u.isin,
                    "sell_date": u.sell_date.isoformat(),
                    "qty": round(u.qty, 4),
                    "sale_value": round(u.sale_value, 2),
                    "reason": u.reason,
                    "account_id": u.account_id,
                    "fy": f,
                }
                for u in um
            ]
        summaries.append(summary)
        if fy and f == fy:
            target_summary = summary

    um_total_value = sum(u.sale_value for u in unmatched)
    incomplete = incomplete_ledger_warning(len(unmatched), um_total_value)
    caveats = [
        *([incomplete] if incomplete else []),
        "NOT modelled: surcharge on high incomes.",
        "NOT modelled: basic-exemption-limit adjustment (resident individuals' unused basic exemption against STCG/LTCG) and Section 87A rebate eligibility against special-rate gains (verify with a professional).",
        "NOT modelled: grandfathering of cost at 31 Jan 2018 FMV for pre-2018 holdings.",
        "NOT modelled: transaction costs (brokerage, STT, stamp duty, GST) that affect cost of acquisition and sale expenses.",
        "NOT modelled: trades on which STT was not paid (off-market, some IPO/OFS/bonds) which follow different rates.",
        "Capital-loss carry-forward is shown for information only and is allowed only if the return is filed on time.",
        "Intraday / speculative business income not classified separately; F&O and other non-equity segments and dividends are not covered.",
        "FY 2024-25 mixes rates before/after 23-Jul-2024; allocation of exemption/set-off across the two rate buckets is an assumption (see assumptions).",
        DISCLAIMER,
    ]
    assumptions = [
        "FIFO per (account, symbol); lots never cross accounts.",
        "Long-term = sold more than 12 calendar months after purchase.",
        "Rate in force on the sell date applies; exemption/set-off are allocated to the higher-rate bucket first.",
        "Rates assume listed equity with STT paid on transfer.",
    ]

    rules_public = [
        {
            "effective_from": r["effective_from"].isoformat(),
            "stcg_rate": r["stcg_rate"],
            "ltcg_rate": r["ltcg_rate"],
            "ltcg_exemption": r["ltcg_exemption"],
            "cess_rate": r["cess_rate"],
            "label": r["label"],
        }
        for r in TAX_RULES
    ]

    base = {
        "disclaimer": DISCLAIMER,
        "caveats": caveats,
        "assumptions": assumptions,
        "needs_professional_review": True,
        "incomplete_ledger_warning": incomplete,
        "tax_rules": rules_public,
        "accounts": accounts or "all",
        "account_ids": account_ids,
        "trade_count": len(trades),
        "closed_lot_count": len(closed),
        "matched_realized_pnl": round(matched_pnl, 2),
        "tradebook_realized_pnl": round(tb_realized, 2),
        "realized_pnl_match": abs(matched_pnl - tb_realized) < 0.02,
        "overrides": {
            "stcg_rate": stcg_rate,
            "ltcg_rate": ltcg_rate,
            "exemption": exemption,
        },
        "unmatched_sells_total": len(unmatched),
    }

    if fy:
        if target_summary is None:
            # Requested FY with no activity — empty summary shell
            empty, _ = _apply_setoff_and_tax(
                fy,
                [],
                carry,
                stcg_rate_override=stcg_rate,
                ltcg_rate_override=ltcg_rate,
                exemption_override=exemption,
            )
            empty["unmatched_sell_count"] = 0
            empty["unmatched_sell_qty"] = 0.0
            empty["unmatched_sell_value"] = 0.0
            empty["warning"] = None
            if include_trades:
                empty["trades"] = []
                empty["unmatched_sells"] = []
            target_summary = empty
        return {**base, "fy": fy, "summary": target_summary, "by_fy": None}

    return {**base, "fy": None, "summary": None, "by_fy": summaries}


def trades_csv(report: dict[str, Any]) -> str:
    """Schedule 112A-style CSV from a report that includes trades."""
    summary = report.get("summary") or {}
    rows = list(summary.get("trades") or [])
    # Flatten all FYs if summary mode
    if not rows and report.get("by_fy"):
        for s in report["by_fy"]:
            rows.extend(s.get("trades") or [])

    buf = io.StringIO()
    fields = [
        "fy",
        "symbol",
        "isin",
        "buy_date",
        "sell_date",
        "qty",
        "cost",
        "sale_value",
        "gain",
        "holding_days",
        "term",
        "applicable_rate",
    ]
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    # Append unmatched as comments? Better: separate section rows with term=UNMATCHED
    unmatched = list(summary.get("unmatched_sells") or [])
    if not unmatched and report.get("by_fy"):
        for s in report["by_fy"]:
            unmatched.extend(s.get("unmatched_sells") or [])
    for u in unmatched:
        w.writerow(
            {
                "fy": u.get("fy"),
                "symbol": u.get("symbol"),
                "isin": u.get("isin"),
                "buy_date": "",
                "sell_date": u.get("sell_date"),
                "qty": u.get("qty"),
                "cost": "",
                "sale_value": u.get("sale_value"),
                "gain": "",
                "holding_days": "",
                "term": "UNMATCHED",
                "applicable_rate": "",
            }
        )
    return buf.getvalue()
