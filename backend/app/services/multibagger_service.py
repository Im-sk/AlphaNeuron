"""100X Multibagger Research — screening, scoring, and quarterly snapshots."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    InstitutionalMomentum,
    MultibaggerQuarterlyScore,
    MultibaggerResearch,
    PriceCache,
    StockFundamentals,
    WatchlistItem,
)
from ..services.symbol_search_supplement import _load_nse_equity_master
from .growth_pillars import (
    compute_growth_pillars,
    compute_legacy_multibagger_score_from_inst,
    compute_nms_mb_score,
    legacy_multibagger_sub_scores,
    tier_from_score,
)
from .symbols import plain_symbol
from app.services.numeric import clamp

logger = logging.getLogger(__name__)

# Multibagger Score weights live in growth_pillars.LEGACY_MULTIBAGGER_WEIGHTS; the
# NMS-MB (Next Multibagger Score) weights are growth_pillars.NMS_MB_WEIGHTS — see
# wiki/NMS_NEXT_MULTIBAGGER_SCORE.md. Note: KPI_CALCULATIONS.md §12.13 uses "NMS"
# for Narrative Momentum Score (Portfolio) — distinct.


_clamp = clamp


def _market_cap_crore(raw: Optional[float]) -> Optional[float]:
    """Normalize market cap to crore (Cr). Yahoo uses absolute INR; Screener uses Cr."""
    if raw is None:
        return None
    if raw > 1_000_000:
        return raw / 1e7
    return raw


def _auto_data_snapshot(
    fund: Optional[StockFundamentals],
    inst: Optional[InstitutionalMomentum],
    price: Optional[PriceCache],
) -> dict[str, Any]:
    mcap = _market_cap_crore(fund.market_cap if fund else None)
    return {
        "market_cap_crore": mcap,
        "pe": fund.pe if fund else None,
        "peg": fund.peg if fund else None,
        "sales_growth": fund.sales_growth if fund else None,
        "profit_growth": fund.profit_growth if fund else None,
        "roe": fund.roe if fund else None,
        "roce": fund.roce if fund else None,
        "debt_to_equity": fund.debt_to_equity if fund else None,
        "operating_margin": fund.operating_margin if fund else None,
        "net_profit_margin": fund.net_profit_margin if fund else None,
        "promoter_holding": inst.promoter_holding if inst else None,
        "fii_holding": inst.fii_holding if inst else None,
        "dii_holding": inst.dii_holding if inst else None,
        "fii_change": inst.fii_change if inst else None,
        "dii_change": inst.dii_change if inst else None,
        "sector": price.sector if price else None,
        "name": price.long_name if price else None,
    }


def _load_fund_map(db: Session, symbols: list[str]) -> dict[str, StockFundamentals]:
    if not symbols:
        return {}
    rows = db.scalars(
        select(StockFundamentals).where(StockFundamentals.symbol.in_(symbols))
    ).all()
    return {r.symbol: r for r in rows}


def _load_inst_map(db: Session, symbols: list[str]) -> dict[str, InstitutionalMomentum]:
    if not symbols:
        return {}
    rows = db.scalars(
        select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(symbols))
    ).all()
    return {r.symbol: r for r in rows}


def _load_price_map(db: Session, symbols: list[str]) -> dict[str, PriceCache]:
    if not symbols:
        return {}
    plain = [plain_symbol(s) for s in symbols]
    rows = db.scalars(select(PriceCache).where(PriceCache.symbol.in_(plain))).all()
    out: dict[str, PriceCache] = {}
    for r in rows:
        out[r.symbol] = r
        out[f"{r.symbol}.NS"] = r
    return out


def _watchlist_symbols(db: Session) -> set[str]:
    rows = db.scalars(select(WatchlistItem.symbol)).all()
    return {r.upper() for r in rows}


def _nse_name_map() -> dict[str, str]:
    try:
        master = _load_nse_equity_master()
        return {sym: name for sym, name in master}
    except Exception:
        return {}


def _gem_dict(
    symbol: str,
    fund: Optional[StockFundamentals],
    inst: Optional[InstitutionalMomentum],
    price: Optional[PriceCache],
    manual: Optional[MultibaggerResearch],
    in_watchlist: bool,
    in_research: bool,
    nse_names: dict[str, str],
) -> dict[str, Any]:
    pillars = compute_growth_pillars(fund, inst, manual)
    subs = legacy_multibagger_sub_scores(pillars, inst)
    total = compute_legacy_multibagger_score_from_inst(pillars, inst)
    nms_mb = compute_nms_mb_score(pillars)
    mcap = _market_cap_crore(fund.market_cap if fund else None)
    plain = plain_symbol(symbol)
    name = (
        (manual.name if manual else None)
        or (price.long_name if price else None)
        or nse_names.get(plain)
        or plain
    )
    sector = (manual.sector if manual else None) or (price.sector if price else None)
    theme = manual.theme if manual else None
    return {
        "symbol": plain,
        "name": name,
        "sector": sector,
        "theme": theme,
        "market_cap_crore": mcap,
        "pe": fund.pe if fund else None,
        "peg": fund.peg if fund else None,
        "sales_growth": fund.sales_growth if fund else None,
        "profit_growth": fund.profit_growth if fund else None,
        "roe": fund.roe if fund else None,
        "roce": fund.roce if fund else None,
        "debt_to_equity": fund.debt_to_equity if fund else None,
        "operating_margin": fund.operating_margin if fund else None,
        "net_profit_margin": fund.net_profit_margin if fund else None,
        "promoter_holding": inst.promoter_holding if inst else None,
        "fii_holding": inst.fii_holding if inst else None,
        "dii_holding": inst.dii_holding if inst else None,
        "fii_change": inst.fii_change if inst else None,
        "dii_change": inst.dii_change if inst else None,
        "sub_scores": subs,
        "promoter_quality": pillars.promoter_quality,
        "multibagger_score": round(total, 1),
        "nms_mb_score": round(nms_mb, 1),
        "nms_mb_tier": tier_from_score(nms_mb),
        "tier": tier_from_score(total),
        "in_watchlist": in_watchlist,
        "in_research": in_research,
        "research_id": manual.id if manual else None,
    }


def screen_stocks(
    db: Session,
    *,
    mcap_min: float = 1500.0,
    mcap_max: float = 2500.0,
    min_sales_growth: float = 15.0,
    min_roce: float = 15.0,
    min_roe: float = 0.0,
    min_score: float = 0.0,
    fii_buying_only: bool = False,
    sector: Optional[str] = None,
    theme: Optional[str] = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Screen stocks from stock_fundamentals with multibagger auto-scores."""
    funds = db.scalars(select(StockFundamentals)).all()
    nse_total = len(_load_nse_equity_master()) or 2380
    watchlist = _watchlist_symbols(db)
    research_rows = {
        r.symbol.upper(): r
        for r in db.scalars(select(MultibaggerResearch)).all()
    }
    nse_names = _nse_name_map()

    symbols = [f.symbol for f in funds]
    inst_map = _load_inst_map(db, symbols)
    price_map = _load_price_map(db, symbols)

    gems: list[dict[str, Any]] = []
    for fund in funds:
        mcap = _market_cap_crore(fund.market_cap)
        if mcap is None:
            continue
        if mcap < mcap_min or mcap > mcap_max:
            continue
        if fund.sales_growth is not None and fund.sales_growth < min_sales_growth:
            continue
        if fund.roce is not None and fund.roce < min_roce:
            continue
        if min_roe > 0 and fund.roe is not None and fund.roe < min_roe:
            continue

        inst = inst_map.get(fund.symbol)
        if fii_buying_only and (inst is None or (inst.fii_change or 0) <= 0):
            continue

        manual = research_rows.get(fund.symbol.upper())
        price = price_map.get(fund.symbol) or price_map.get(f"{fund.symbol}.NS")
        gem = _gem_dict(
            fund.symbol,
            fund,
            inst,
            price,
            manual,
            fund.symbol.upper() in watchlist,
            fund.symbol.upper() in research_rows,
            nse_names,
        )
        if sector and (gem.get("sector") or "").lower() != sector.lower():
            continue
        if theme and (gem.get("theme") or "").lower() != theme.lower():
            continue
        if gem["multibagger_score"] < min_score:
            continue
        gems.append(gem)

    gems.sort(key=lambda g: g["multibagger_score"], reverse=True)
    if limit > 0:
        gems = gems[:limit]

    return {
        "gems": gems,
        "total_matched": len(gems),
        "nse_universe_coverage": len(funds),
        "nse_universe_total": nse_total,
        "filters_applied": {
            "mcap_min": mcap_min,
            "mcap_max": mcap_max,
            "min_sales_growth": min_sales_growth,
            "min_roce": min_roce,
            "min_roe": min_roe,
            "min_score": min_score,
            "fii_buying_only": fii_buying_only,
            "sector": sector,
            "theme": theme,
        },
    }


def list_research(db: Session) -> list[dict[str, Any]]:
    """Return all researched companies with live scores."""
    rows = db.scalars(
        select(MultibaggerResearch).order_by(MultibaggerResearch.updated_at.desc())
    ).all()
    if not rows:
        return []

    symbols = [r.symbol for r in rows]
    fund_map = _load_fund_map(db, symbols)
    inst_map = _load_inst_map(db, symbols)
    price_map = _load_price_map(db, symbols)
    watchlist = _watchlist_symbols(db)
    nse_names = _nse_name_map()

    out: list[dict[str, Any]] = []
    for row in rows:
        fund = fund_map.get(row.symbol)
        inst = inst_map.get(row.symbol)
        price = price_map.get(row.symbol) or price_map.get(f"{row.symbol}.NS")
        gem = _gem_dict(
            row.symbol,
            fund,
            inst,
            price,
            row,
            row.symbol.upper() in watchlist,
            True,
            nse_names,
        )
        latest_snap = db.scalars(
            select(MultibaggerQuarterlyScore)
            .where(MultibaggerQuarterlyScore.research_id == row.id)
            .order_by(MultibaggerQuarterlyScore.snapshot_date.desc())
            .limit(1)
        ).first()
        gem["id"] = row.id
        gem["notes_moat"] = row.notes_moat
        gem["notes_mgmt"] = row.notes_mgmt
        gem["notes_order_book"] = row.notes_order_book
        gem["notes_capex"] = row.notes_capex
        gem["notes_risks"] = row.notes_risks
        gem["notes_industry_runway"] = row.notes_industry_runway
        gem["notes_customer_concentration"] = row.notes_customer_concentration
        gem["export_revenue_pct"] = row.export_revenue_pct
        gem["latest_quarter"] = latest_snap.quarter_label if latest_snap else None
        gem["latest_snapshot_score"] = (
            latest_snap.multibagger_score if latest_snap else None
        )
        gem["created_at"] = row.created_at.isoformat() if row.created_at else None
        gem["updated_at"] = row.updated_at.isoformat() if row.updated_at else None
        out.append(gem)
    return out


def add_research(
    db: Session,
    symbol: str,
    *,
    name: Optional[str] = None,
    sector: Optional[str] = None,
    theme: Optional[str] = None,
) -> MultibaggerResearch:
    sym = plain_symbol(symbol)
    existing = db.scalar(
        select(MultibaggerResearch).where(MultibaggerResearch.symbol == sym)
    )
    if existing:
        return existing

    price = db.get(PriceCache, sym) or db.get(PriceCache, f"{sym}.NS")
    row = MultibaggerResearch(
        symbol=sym,
        name=name or (price.long_name if price else sym),
        sector=sector or (price.sector if price else None),
        theme=theme,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_research(db: Session, research_id: int, payload: dict[str, Any]) -> MultibaggerResearch:
    row = db.get(MultibaggerResearch, research_id)
    if row is None:
        raise ValueError("Research entry not found")

    text_fields = (
        "name",
        "sector",
        "theme",
        "notes_moat",
        "notes_mgmt",
        "notes_order_book",
        "notes_capex",
        "notes_risks",
        "notes_industry_runway",
        "notes_customer_concentration",
    )
    score_fields = (
        "score_mgmt_execution",
        "score_order_book",
        "score_capex",
        "score_moat",
        "score_industry_tailwind",
    )
    for f in text_fields:
        if f in payload:
            setattr(row, f, payload[f])
    for f in score_fields:
        if f in payload and payload[f] is not None:
            setattr(row, f, _clamp(float(payload[f]), 0.0, 10.0))
    if "export_revenue_pct" in payload:
        row.export_revenue_pct = payload["export_revenue_pct"]

    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return row


def delete_research(db: Session, research_id: int) -> None:
    row = db.get(MultibaggerResearch, research_id)
    if row is None:
        raise ValueError("Research entry not found")
    db.delete(row)
    db.commit()


def take_snapshot(
    db: Session,
    research_id: int,
    *,
    quarter_label: Optional[str] = None,
    notes: Optional[str] = None,
    manual_overrides: Optional[dict[str, float]] = None,
) -> MultibaggerQuarterlyScore:
    row = db.get(MultibaggerResearch, research_id)
    if row is None:
        raise ValueError("Research entry not found")

    if manual_overrides:
        for k, v in manual_overrides.items():
            attr = f"score_{k}" if not k.startswith("score_") else k
            if hasattr(row, attr):
                setattr(row, attr, _clamp(float(v), 0.0, 10.0))

    fund = db.get(StockFundamentals, row.symbol)
    inst = db.get(InstitutionalMomentum, row.symbol)
    price = db.get(PriceCache, row.symbol) or db.get(PriceCache, f"{row.symbol}.NS")

    pillars = compute_growth_pillars(fund, inst, row)
    subs = legacy_multibagger_sub_scores(pillars, inst)
    total = compute_legacy_multibagger_score_from_inst(pillars, inst)
    nms_mb = compute_nms_mb_score(pillars)
    today = date.today()
    ql = quarter_label or _default_quarter_label(today)

    snap = MultibaggerQuarterlyScore(
        research_id=row.id,
        quarter_label=ql,
        snapshot_date=today,
        score_revenue_scalability=subs["revenue_scalability"],
        score_earnings_visibility=subs["earnings_visibility"],
        score_margin_expansion=subs["margin_expansion"],
        score_institutional_conviction=subs["institutional_conviction"],
        score_valuation_comfort=subs["valuation_comfort"],
        score_mgmt_execution=subs["mgmt_execution"],
        score_order_book=subs["order_book"],
        score_capex=subs["capex"],
        score_moat=subs["moat"],
        score_industry_tailwind=subs["industry_tailwind"],
        multibagger_score=round(total, 1),
        tier=tier_from_score(total),
        auto_data_json=json.dumps(_auto_data_snapshot(fund, inst, price)),
        notes=notes,
    )
    db.add(snap)
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(snap)
    return snap


def _default_quarter_label(d: date) -> str:
    """Indian FY quarter label, e.g. Q1 FY27 for Apr–Jun 2026."""
    if d.month >= 4:
        fy = (d.year + 1) % 100
        q = (d.month - 4) // 3 + 1
    else:
        fy = d.year % 100
        q = (d.month + 8) // 3 + 1
    return f"Q{q} FY{fy:02d}"


def snapshot_history(db: Session, research_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(MultibaggerQuarterlyScore)
        .where(MultibaggerQuarterlyScore.research_id == research_id)
        .order_by(MultibaggerQuarterlyScore.snapshot_date.asc())
    ).all()
    out: list[dict[str, Any]] = []
    prev_score: Optional[float] = None
    for r in rows:
        delta = (
            round(r.multibagger_score - prev_score, 1)
            if prev_score is not None
            else None
        )
        prev_score = r.multibagger_score
        auto = {}
        if r.auto_data_json:
            try:
                auto = json.loads(r.auto_data_json)
            except (TypeError, ValueError):
                auto = {}
        out.append(
            {
                "id": r.id,
                "quarter_label": r.quarter_label,
                "snapshot_date": r.snapshot_date.isoformat(),
                "multibagger_score": r.multibagger_score,
                "score_delta": delta,
                "tier": r.tier,
                "sub_scores": {
                    "revenue_scalability": r.score_revenue_scalability,
                    "earnings_visibility": r.score_earnings_visibility,
                    "margin_expansion": r.score_margin_expansion,
                    "institutional_conviction": r.score_institutional_conviction,
                    "valuation_comfort": r.score_valuation_comfort,
                    "mgmt_execution": r.score_mgmt_execution,
                    "order_book": r.score_order_book,
                    "capex": r.score_capex,
                    "moat": r.score_moat,
                    "industry_tailwind": r.score_industry_tailwind,
                },
                "auto_data": auto,
                "notes": r.notes,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return out


def universe_status(db: Session) -> dict[str, Any]:
    fund_count = db.scalar(select(func.count()).select_from(StockFundamentals)) or 0
    research_count = db.scalar(select(func.count()).select_from(MultibaggerResearch)) or 0
    nse_total = len(_load_nse_equity_master()) or 2380
    return {
        "fundamentals_count": fund_count,
        "nse_universe_total": nse_total,
        "research_count": research_count,
        "coverage_pct": round(fund_count / nse_total * 100, 1) if nse_total else 0,
    }
