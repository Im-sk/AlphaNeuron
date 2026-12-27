"""Portfolio Fundamentals (§12.12d) — value-weighted holding fundamentals.

Weights = current market value share (qty × kite_last_price, else price_cache).
Data: stock_unified_snapshot first (canonical PERCENT / plain D/E), then
stock_fundamentals via units.normalize_pct.

Aggregation rules + data-source choice live in portfolio_math (shared with the
Home summary and KPI baskets). Nulls skipped; coverage_pct reported by weight.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Holding, PriceCache, StockFundamentals, StockUnifiedSnapshot
from .portfolio import _resolve_account_ids
from .portfolio_math import (
    METRIC_FIELDS,
    PE_METHOD_NOTE,
    harmonic_pe as _harmonic_pe,
    pick_metrics,
    weighted_mean as _arith_weighted,
)
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

TOP_N = 5


_plain = plain_symbol


def _coverage_pct(covered_w: float, total_w: float) -> Optional[float]:
    if total_w <= 0:
        return None
    return round(100.0 * covered_w / total_w, 2)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _metric_block(
    *,
    value: Optional[float],
    coverage_pct: Optional[float],
    method: str,
    note: Optional[str] = None,
) -> dict[str, Any]:
    block: dict[str, Any] = {
        "value": round(value, 4) if value is not None else None,
        "coverage_pct": coverage_pct,
        "method": method,
    }
    if note:
        block["note"] = note
    return block


def compute_portfolio_fundamentals(
    db: Session,
    accounts_param: Optional[str] = "all",
) -> dict[str, Any]:
    """Compute portfolio-level weighted fundamentals for the given accounts."""
    accounts_param = (accounts_param or "all").strip() or "all"
    account_ids = _resolve_account_ids(db, accounts_param)
    as_of = datetime.now(timezone.utc)

    empty = {
        "accounts": account_ids,
        "accounts_param": accounts_param,
        "total_value": 0.0,
        "as_of": _iso(as_of),
        "methodology": {
            "pe": f"value-weighted {PE_METHOD_NOTE}",
            "others": "value-weighted arithmetic mean",
            "weights": "current market value share (qty × kite_last_price or price_cache)",
            "units": "PERCENT for ROE/ROCE/margins/growth; D/E plain ratio; PE multiple",
            "data_source": "stock_unified_snapshot → stock_fundamentals (+ units.normalize_pct)",
        },
        "weighted": {f: _metric_block(value=None, coverage_pct=None, method="harmonic" if f == "pe" else "arithmetic") for f in METRIC_FIELDS},
        "holdings": [],
        "contributors": {},
        "sectors": [],
        "flags": {
            "negative_earnings": [],
            "missing_price": [],
            "missing_fundamentals": [],
        },
        "freshness": {
            "oldest_fundamentals_at": None,
            "newest_fundamentals_at": None,
            "stale_symbols": [],
        },
    }
    if not account_ids:
        return empty

    holdings = db.scalars(
        select(Holding).where(Holding.account_id.in_(account_ids))
    ).all()
    if not holdings:
        return empty

    # Aggregate qty + freshest kite quote per symbol
    agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"qty": 0.0, "kite_price": None, "kite_at": None, "exchange": "NSE"}
    )
    for h in holdings:
        sym = _plain(h.symbol)
        a = agg[sym]
        a["qty"] += float(h.quantity or 0.0)
        if h.exchange:
            a["exchange"] = h.exchange
        if h.kite_last_price is not None:
            ts = h.kite_quote_at
            if a["kite_price"] is None:
                a["kite_price"] = float(h.kite_last_price)
                a["kite_at"] = ts
            else:
                pts = a["kite_at"]
                if ts is not None and (pts is None or ts >= pts):
                    a["kite_price"] = float(h.kite_last_price)
                    a["kite_at"] = ts

    symbols = sorted(agg.keys())
    if not symbols:
        return empty

    # Price cache fallback (yf keys like RELIANCE.NS)
    price_rows = db.scalars(select(PriceCache)).all()
    price_by_plain: dict[str, PriceCache] = {}
    for pr in price_rows:
        plain = _plain(pr.symbol)
        if plain not in price_by_plain:
            price_by_plain[plain] = pr
        else:
            # Prefer fresher
            prev = price_by_plain[plain]
            if pr.fetched_at and (prev.fetched_at is None or pr.fetched_at >= prev.fetched_at):
                price_by_plain[plain] = pr

    unified_rows = {
        _plain(r.symbol): r
        for r in db.scalars(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(symbols))
        ).all()
    }
    fund_rows = {
        _plain(r.symbol): r
        for r in db.scalars(
            select(StockFundamentals).where(StockFundamentals.symbol.in_(symbols))
        ).all()
    }

    holdings_out: list[dict[str, Any]] = []
    missing_price: list[str] = []
    missing_fundamentals: list[str] = []
    negative_earnings: list[str] = []
    updated_ats: list[tuple[str, datetime]] = []

    total_value = 0.0

    for sym in symbols:
        a = agg[sym]
        qty = a["qty"]
        price: Optional[float] = a["kite_price"]
        price_source = "kite" if price is not None else None
        pc = price_by_plain.get(sym)
        if price is None and pc is not None and pc.price is not None:
            price = float(pc.price)
            price_source = "price_cache"
        sector = (pc.sector if pc and pc.sector else None) or "Unknown"

        if price is None or qty <= 0:
            missing_price.append(sym)
            current_value = 0.0
        else:
            current_value = qty * price
        total_value += current_value

        u = unified_rows.get(sym)
        f = fund_rows.get(sym)
        metrics = pick_metrics(u, f)
        if metrics is None:
            missing_fundamentals.append(sym)

        if metrics and metrics.get("sector"):
            sector = metrics["sector"] or sector

        pe = metrics.get("pe") if metrics else None
        eps = metrics.get("eps") if metrics else None
        flags: list[str] = []
        if pe is None and metrics is not None:
            # Negative / missing earnings → PE null
            if eps is not None and eps <= 0:
                flags.append("negative_earnings")
                negative_earnings.append(sym)
            else:
                flags.append("missing_pe")
        if current_value <= 0:
            flags.append("no_value")

        updated_at = metrics.get("fundamentals_updated_at") if metrics else None
        if updated_at is not None:
            updated_ats.append((sym, updated_at))

        row_out: dict[str, Any] = {
            "symbol": sym,
            "sector": sector,
            "quantity": qty,
            "last_price": price,
            "price_source": price_source,
            "current_value": round(current_value, 2),
            "weight_pct": None,  # filled after total known
            "pe": pe,
            "roe": metrics.get("roe") if metrics else None,
            "roce": metrics.get("roce") if metrics else None,
            "operating_margin": metrics.get("operating_margin") if metrics else None,
            "net_profit_margin": metrics.get("net_profit_margin") if metrics else None,
            "debt_to_equity": metrics.get("debt_to_equity") if metrics else None,
            "sales_growth": metrics.get("sales_growth") if metrics else None,
            "profit_growth": metrics.get("profit_growth") if metrics else None,
            "eps": eps,
            "data_source": metrics.get("source") if metrics else None,
            "fundamentals_source": metrics.get("fundamentals_source") if metrics else None,
            "fundamentals_updated_at": _iso(updated_at) if updated_at else None,
            "flags": flags,
        }
        holdings_out.append(row_out)

    if total_value <= 0:
        empty["flags"]["missing_price"] = sorted(set(missing_price))
        empty["flags"]["missing_fundamentals"] = sorted(set(missing_fundamentals))
        empty["holdings"] = holdings_out
        return empty

    for h in holdings_out:
        h["weight_pct"] = round(100.0 * (h["current_value"] or 0.0) / total_value, 4)

    # Build weighted metrics + contribution points
    pe_points: list[tuple[float, float]] = []  # included in harmonic
    points: dict[str, list[tuple[float, float]]] = {f: [] for f in METRIC_FIELDS if f != "pe"}
    covered_w: dict[str, float] = {f: 0.0 for f in METRIC_FIELDS}

    # Per-holding contribution = weight_share * value (for sorting)
    contrib_lists: dict[str, list[dict[str, Any]]] = {f: [] for f in METRIC_FIELDS}

    for h in holdings_out:
        w = float(h["current_value"] or 0.0)
        if w <= 0:
            continue
        pe = h.get("pe")
        if pe is not None and pe > 0:
            pe_points.append((float(pe), w))
            covered_w["pe"] += w
            # contribution proxy: weight × earnings yield (pulls harmonic PE down when high)
            ey = 1.0 / float(pe)
            contrib_lists["pe"].append(
                {
                    "symbol": h["symbol"],
                    "value": pe,
                    "weight_pct": h["weight_pct"],
                    "earnings_yield": round(ey, 6),
                    "contribution": round(ey * (w / total_value), 8),
                    "excluded": False,
                }
            )

        for field in points:
            v = h.get(field)
            if v is None:
                continue
            fv = float(v)
            points[field].append((fv, w))
            covered_w[field] += w
            contrib_lists[field].append(
                {
                    "symbol": h["symbol"],
                    "value": round(fv, 4),
                    "weight_pct": h["weight_pct"],
                    "contribution": round(fv * (w / total_value), 6),
                    "excluded": False,
                }
            )

    weighted: dict[str, Any] = {
        "pe": _metric_block(
            value=_harmonic_pe(pe_points),
            coverage_pct=_coverage_pct(covered_w["pe"], total_value),
            method="harmonic",
        ),
    }
    for field in points:
        weighted[field] = _metric_block(
            value=_arith_weighted(points[field]),
            coverage_pct=_coverage_pct(covered_w[field], total_value),
            method="arithmetic",
        )

    # Top / bottom contributors (by contribution absolute pull)
    contributors: dict[str, Any] = {}
    for field, items in contrib_lists.items():
        included = [x for x in items if not x.get("excluded")]
        if field == "pe":
            # Higher earnings yield → cheaper → pulls harmonic PE lower
            ranked = sorted(included, key=lambda x: x.get("contribution") or 0.0, reverse=True)
        else:
            ranked = sorted(included, key=lambda x: x.get("contribution") or 0.0, reverse=True)
        contributors[field] = {
            "top": ranked[:TOP_N],
            "bottom": list(reversed(ranked[-TOP_N:])) if ranked else [],
        }

    # Sector-wise weighted fundamentals
    sector_bags: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "weight": 0.0,
            "pe_points": [],
            "points": {f: [] for f in METRIC_FIELDS if f != "pe"},
        }
    )
    for h in holdings_out:
        w = float(h["current_value"] or 0.0)
        if w <= 0:
            continue
        sec = h.get("sector") or "Unknown"
        bag = sector_bags[sec]
        bag["weight"] += w
        pe = h.get("pe")
        if pe is not None and pe > 0:
            bag["pe_points"].append((float(pe), w))
        for field in bag["points"]:
            v = h.get(field)
            if v is not None:
                bag["points"][field].append((float(v), w))

    sectors_out: list[dict[str, Any]] = []
    for sec, bag in sorted(sector_bags.items(), key=lambda kv: kv[1]["weight"], reverse=True):
        sw = bag["weight"]
        sec_weighted: dict[str, Any] = {
            "pe": _metric_block(
                value=_harmonic_pe(bag["pe_points"]),
                coverage_pct=_coverage_pct(sum(w for _, w in bag["pe_points"]), sw) if sw else None,
                method="harmonic",
            ),
        }
        for field, pts in bag["points"].items():
            sec_weighted[field] = _metric_block(
                value=_arith_weighted(pts),
                coverage_pct=_coverage_pct(sum(w for _, w in pts), sw) if sw else None,
                method="arithmetic",
            )
        sectors_out.append(
            {
                "sector": sec,
                "value": round(sw, 2),
                "weight_pct": round(100.0 * sw / total_value, 4),
                "weighted": sec_weighted,
            }
        )

    # Freshness
    oldest = newest = None
    stale_symbols: list[str] = []
    if updated_ats:
        updated_ats_sorted = sorted(updated_ats, key=lambda t: t[1])
        oldest = updated_ats_sorted[0][1]
        newest = updated_ats_sorted[-1][1]
        # Stale if older than 14 days
        for sym, dt in updated_ats:
            aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            age_days = (as_of - aware).total_seconds() / 86400.0
            if age_days > 14:
                stale_symbols.append(sym)

    holdings_out.sort(key=lambda x: x.get("current_value") or 0.0, reverse=True)

    return {
        "accounts": account_ids,
        "accounts_param": accounts_param,
        "total_value": round(total_value, 2),
        "as_of": _iso(as_of),
        "methodology": empty["methodology"],
        "weighted": weighted,
        "holdings": holdings_out,
        "contributors": contributors,
        "sectors": sectors_out,
        "flags": {
            "negative_earnings": sorted(set(negative_earnings)),
            "missing_price": sorted(set(missing_price)),
            "missing_fundamentals": sorted(set(missing_fundamentals)),
        },
        "freshness": {
            "oldest_fundamentals_at": _iso(oldest),
            "newest_fundamentals_at": _iso(newest),
            "stale_symbols": sorted(stale_symbols),
            "stale_threshold_days": 14,
        },
    }
