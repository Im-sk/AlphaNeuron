"""StockUnifiedSnapshot — downstream derived table.

Merges all source tables into one row per symbol so features
read from a single place instead of joining 6+ tables at request time.

Source priority per field group:
    Price:          Kite (from holdings) > NSE bhavcopy > Yahoo (price_cache)
    Fundamentals:   screener_cache > stock_fundamentals (which blends Yahoo/Tickertape)
    Momentum:       stock_momentum (already computed)
    Rerating KPIs:  rerating_kpi (already computed)
    Institutional:  institutional_momentum
    PIE scores:     portfolio_score_snapshots (latest per symbol)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Holding,
    InstitutionalMomentum,
    PortfolioScoreSnapshot,
    PriceCache,
    ReratingKpi,
    ScreenerCache,
    StockFundamentals,
    StockMomentum,
    StockUnifiedSnapshot,
    WatchlistItem,
)
from .basket_trend import trend_score_from_metric
from .fundamental_score import compute_fundamental_scores
from .screener_refresh import get_screener_cached
from .units import normalize_pct
from .whats_changed import record_change, snapshot_values
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

# Percent / ratio fields that must be canonicalized when merging sources.
_UNIT_FIELDS = frozenset(
    {
        "roe",
        "roce",
        "sales_growth",
        "profit_growth",
        "operating_margin",
        "net_profit_margin",
        "debt_to_equity",
    }
)


def _all_symbols(db: Session) -> list[str]:
    wl = {s.strip().upper() for s in db.scalars(select(WatchlistItem.symbol)).all() if s}
    hl = {h.symbol.strip().upper() for h in db.scalars(select(Holding)).all()}
    return sorted(wl | hl)


def _build_one(
    symbol: str,
    price: Optional[PriceCache],
    holding: Optional[Holding],
    fund: Optional[StockFundamentals],
    screener: Optional[ScreenerCache],
    mom: Optional[StockMomentum],
    inst: Optional[InstitutionalMomentum],
    rerating: Optional[ReratingKpi],
    pie: Optional[PortfolioScoreSnapshot],
    trend_score_val: Optional[float],
    fundamental_score_val: Optional[float],
    now: datetime,
) -> StockUnifiedSnapshot:
    # ── Price: Kite holding price > price_cache ────────────────────────────
    kite_price = float(holding.kite_last_price) if holding and holding.kite_last_price else None
    cache_price = float(price.price) if price and price.price else None
    prev_close = float(price.previous_close) if price and price.previous_close else None
    last_price = kite_price or cache_price
    day_change_pct = (
        (last_price / prev_close - 1.0) * 100.0
        if last_price and prev_close and prev_close > 0
        else None
    )
    price_source = "kite" if kite_price else ("price_cache" if cache_price else None)

    # ── Fundamentals: screener_cache first, stock_fundamentals fallback ────
    def _s(field: str) -> Optional[float]:
        """Get field from screener_cache if available and valid, else stock_fundamentals.

        Per-field source is tracked so ratio-scale screener values and
        percent-scale fundamentals are both normalized to canonical units.
        """
        sc_val = getattr(screener, field, None) if screener and screener.fetch_status == "ok" else None
        if sc_val is not None:
            if field in _UNIT_FIELDS:
                return normalize_pct(sc_val, field, "screener")
            return sc_val
        fund_val = getattr(fund, field, None) if fund else None
        if fund_val is not None and field in _UNIT_FIELDS:
            return normalize_pct(fund_val, field, fund.source if fund else "fundamentals")
        return fund_val

    fund_source = "screener" if (screener and screener.fetch_status == "ok") else (fund.source if fund else None)

    # ── Momentum fields ────────────────────────────────────────────────────
    def _m(field: str) -> Optional[float]:
        return getattr(mom, field, None) if mom else None

    return StockUnifiedSnapshot(
        symbol=symbol,
        # Price
        last_price=last_price,
        previous_close=prev_close,
        day_change_pct=round(day_change_pct, 4) if day_change_pct is not None else None,
        price_source=price_source,
        # Fundamentals
        pe=_s("pe"),
        peg=_s("peg") if hasattr(StockFundamentals, "peg") or (fund and fund.peg) else None,
        roe=_s("roe"),
        roce=_s("roce"),
        beta=_s("beta") if hasattr(StockFundamentals, "beta") or (fund and fund.beta) else None,
        eps=_s("eps"),
        book_value=_s("book_value"),
        market_cap=_s("market_cap"),
        debt_to_equity=_s("debt_to_equity"),
        operating_margin=_s("operating_margin"),
        net_profit_margin=_s("net_profit_margin"),
        sales_growth=_s("sales_growth"),
        profit_growth=_s("profit_growth"),
        sector=price.sector if price else None,
        fundamentals_source=fund_source,
        # Momentum
        momentum_score=_m("momentum_score"),
        trend_score=trend_score_val,
        fundamental_score=fundamental_score_val,
        return_1m=_m("return_1m"),
        return_3m=_m("return_3m"),
        return_6m=_m("return_6m"),
        return_1y=_m("return_1y"),
        relative_volume=_m("relative_volume"),
        rank_52w=_m("rank_52w"),
        ema_alignment=_m("ema_alignment"),
        # Rerating KPIs
        nms=rerating.nms if rerating else None,
        nms_band=rerating.nms_band if rerating else None,
        egr_ratio=rerating.egr_ratio if rerating else None,
        egr_label=rerating.egr_label if rerating else None,
        frgs=rerating.frgs if rerating else None,
        phase_label=rerating.phase_label if rerating else None,
        risk_label=rerating.risk_label if rerating else None,
        # Institutional
        promoter_holding=inst.promoter_holding if inst else None,
        fii_holding=inst.fii_holding if inst else None,
        dii_holding=inst.dii_holding if inst else None,
        fii_change=inst.fii_change if inst else None,
        dii_change=inst.dii_change if inst else None,
        institutional_score=inst.institutional_score if inst else None,
        # PIE scores
        growth_visibility=pie.growth_visibility if pie else None,
        mps=pie.mps if pie else None,
        nms_mb_score=pie.nms_mb_score if pie else None,
        conviction_score=None,  # conviction not stored in portfolio_score_snapshots; recomputed on demand
        # Freshness
        price_updated_at=price.fetched_at if price else None,
        fundamentals_updated_at=fund.updated_at if fund and hasattr(fund, "updated_at") else None,
        scores_updated_at=mom.updated_at if mom and hasattr(mom, "updated_at") else None,
        snapshot_built_at=now,
    )


def build_unified_snapshot(db: Session, *, symbols: Optional[list[str]] = None) -> dict:
    """Build/refresh stock_unified_snapshot for all (or specified) symbols.

    Reads from all source tables and writes one merged row per symbol.
    Safe to call repeatedly — upserts existing rows.
    """
    target = symbols or _all_symbols(db)
    if not target:
        return {"built": 0}

    now = datetime.now(timezone.utc)

    # Bulk-load all source tables.
    # price_cache keys are usually SYMBOL.NS / SYMBOL.BO; watchlist/holdings are bare.
    # Expand the query to include suffix variants, then index under the bare symbol
    # preferring .NS > .BO > bare (same order as growth_scenarios / sector_ranking).
    price_keys: set[str] = set()
    for s in target:
        plain = plain_symbol(s)
        price_keys.update((plain, f"{plain}.NS", f"{plain}.BO", s))
    price_by_key = {
        r.symbol: r
        for r in db.scalars(select(PriceCache).where(PriceCache.symbol.in_(list(price_keys)))).all()
    }
    price_map: dict[str, PriceCache] = {}
    for s in target:
        plain = plain_symbol(s)
        row = (
            price_by_key.get(f"{plain}.NS")
            or price_by_key.get(f"{plain}.BO")
            or price_by_key.get(plain)
            or price_by_key.get(s)
        )
        if row is not None:
            price_map[plain] = row
            if s != plain:
                price_map[s] = row

    holding_map = {
        h.symbol.upper(): h for h in db.scalars(
            select(Holding).where(Holding.symbol.in_(target))
        ).all()
    }

    fund_map = {
        r.symbol: r for r in db.scalars(
            select(StockFundamentals).where(StockFundamentals.symbol.in_(target))
        ).all()
    }
    screener_map = {
        r.symbol: r for r in db.scalars(
            select(ScreenerCache).where(ScreenerCache.symbol.in_(target))
        ).all()
    }
    mom_map = {
        r.symbol: r for r in db.scalars(
            select(StockMomentum).where(StockMomentum.symbol.in_(target))
        ).all()
    }
    inst_map = {
        r.symbol: r for r in db.scalars(
            select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(target))
        ).all()
    }
    rerating_map = {
        r.symbol: r for r in db.scalars(
            select(ReratingKpi).where(ReratingKpi.symbol.in_(target))
        ).all()
    }
    # Latest PIE score per symbol
    pie_rows = db.scalars(
        select(PortfolioScoreSnapshot).where(PortfolioScoreSnapshot.symbol.in_(target))
        .order_by(PortfolioScoreSnapshot.score_date.desc())
    ).all()
    pie_map: dict[str, PortfolioScoreSnapshot] = {}
    for r in pie_rows:
        if r.symbol not in pie_map:
            pie_map[r.symbol] = r

    # Compute trend score for all symbols with momentum data
    from ..schemas.common import WatchlistMetric as WM
    def _trend(sym: str) -> Optional[float]:
        m = mom_map.get(sym)
        if not m:
            return None
        wm = WM(
            symbol=sym,
            rank_1m=m.rank_1m, rank_3m=m.rank_3m, rank_6m=m.rank_6m,
            rank_1y=m.rank_1y, rank_rvol=m.rank_rvol, rank_52w=m.rank_52w,
            rank_ema=m.rank_ema, rank_benchmark=m.rank_benchmark, rank_sector=m.rank_sector,
        )
        ts = trend_score_from_metric(wm)
        return ts * 100.0 if ts is not None else None

    # Compute fundamental scores (with required kwargs filled from loaded data)
    prom_4q = {sym: None for sym in target}
    pledged = {sym: None for sym in target}
    pledged_chg = {sym: None for sym in target}
    ret_1y = {sym: mom_map.get(sym, mom_map.get(plain_symbol(sym), None)) for sym in target}
    ret_1y = {sym: (m.return_1y if m else None) for sym, m in {s: mom_map.get(s) for s in target}.items()}
    for inst_row in inst_map.values():
        if hasattr(inst_row, "promoter_cumulative_4q"):
            prom_4q[inst_row.symbol] = inst_row.promoter_cumulative_4q
        if hasattr(inst_row, "pledged_pct"):
            pledged[inst_row.symbol] = inst_row.pledged_pct
        if hasattr(inst_row, "pledged_change"):
            pledged_chg[inst_row.symbol] = inst_row.pledged_change

    price_override = {sym: float(price_map[sym].price) for sym in target if sym in price_map and price_map[sym].price}

    try:
        fs_scores = compute_fundamental_scores(
            db, target,
            promoter_cumulative_4q_by_symbol=prom_4q,
            pledged_pct_by_symbol=pledged,
            pledged_change_by_symbol=pledged_chg,
            return_1y_by_symbol=ret_1y,
            last_price_override=price_override,
        )
    except Exception:
        logger.exception("compute_fundamental_scores failed — skipping")
        fs_scores = {}

    built = 0
    for sym in target:
        plain = plain_symbol(sym)
        price = price_map.get(plain) or price_map.get(sym)
        fund = fund_map.get(plain) or fund_map.get(sym)
        screener = screener_map.get(plain) or screener_map.get(sym)
        mom = mom_map.get(plain) or mom_map.get(sym)
        inst = inst_map.get(plain) or inst_map.get(sym)
        rerating = rerating_map.get(plain) or rerating_map.get(sym)
        pie = pie_map.get(plain) or pie_map.get(sym)
        holding = holding_map.get(plain) or holding_map.get(sym)
        fs = fs_scores.get(plain) or fs_scores.get(sym)
        fund_score_val = fs.fundamental_score if fs else None
        trend_val = _trend(plain) or _trend(sym)

        row = _build_one(
            plain, price, holding, fund, screener, mom, inst, rerating, pie,
            trend_val, fund_score_val, now
        )

        existing = db.get(StockUnifiedSnapshot, plain)
        if existing:
            try:  # D12 — record material before/after moves
                record_change(db, plain, snapshot_values(existing), snapshot_values(row))
            except Exception:
                logger.exception("whats_changed record failed for %s", plain)
            for col in StockUnifiedSnapshot.__table__.columns.keys():
                if col != "symbol":
                    setattr(existing, col, getattr(row, col))
        else:
            db.add(row)
        built += 1

    db.commit()
    logger.info("stock_unified_snapshot: built %d rows", built)
    return {"built": built, "built_at": now.isoformat()}


def get_unified(db: Session, symbol: str) -> Optional[StockUnifiedSnapshot]:
    """Get the unified snapshot for one symbol."""
    plain = plain_symbol(symbol)
    return db.get(StockUnifiedSnapshot, plain)
