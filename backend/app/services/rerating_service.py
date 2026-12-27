"""B1 (EGR + FRGS) + B2 (NMS) + B3 (Phase + Risk) — Narrative Rerating KPIs.

Data sources (no OHLC raw bars needed):
  - StockMomentum  : rank_52w, rank_3m, rank_6m, rank_1y, ema_alignment,
                     relative_volume, high_vol_days_30d, benchmark_relative_3m,
                     volatility_3m, return_1m/3m/6m/1y
  - StockFundamentals: profit_growth, sales_growth, roe, operating_margin,
                       net_profit_margin, pe, debt_to_equity
  - InstitutionalMomentum: fii_change, dii_change, promoter_change
  - MultibaggerResearch (optional): manual order_book, capex, industry_tailwind

Compute order (spec §12.13):
  FRGS + EGR subcomponents → NMS → Phase → Risk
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
    MultibaggerResearch,
    ReratingKpi,
    StockFundamentals,
    StockMomentum,
    WatchlistItem,
)
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

_CLAMP = lambda v, lo, hi: max(lo, min(hi, v))  # noqa: E731
_DEFAULT = 5.0  # neutral 0–10 pillar default


# ── Helpers ───────────────────────────────────────────────────────────────────

def _rank_to_0_100(rank: Optional[float]) -> Optional[float]:
    """Percentile ranks are 0–100 already. Guard None."""
    if rank is None:
        return None
    return _CLAMP(float(rank), 0.0, 100.0)


def _avg(*vals: Optional[float]) -> Optional[float]:
    good = [v for v in vals if v is not None]
    return sum(good) / len(good) if good else None


def _weighted_avg(pairs: list[tuple[Optional[float], float]]) -> Optional[float]:
    """Weighted average; skip None values and re-normalise weights."""
    total_w, total_v = 0.0, 0.0
    for v, w in pairs:
        if v is not None:
            total_v += v * w
            total_w += w
    return total_v / total_w if total_w > 0 else None


# ── B1: PriceRegime (0–100) ───────────────────────────────────────────────────

def _price_regime(mom: Optional[StockMomentum]) -> Optional[float]:
    """How strong is the price structure? Higher = stronger regime momentum."""
    if mom is None:
        return None
    parts: list[tuple[Optional[float], float]] = [
        (_rank_to_0_100(mom.rank_52w), 0.25),         # closeness to 52W high
        (_rank_to_0_100(mom.rank_3m), 0.20),           # 3M relative return
        (_rank_to_0_100(mom.rank_6m), 0.20),           # 6M relative return
        (_rank_to_0_100(mom.rank_1y), 0.15),           # 1Y relative return
        (_rank_to_0_100(mom.rank_ema), 0.10),          # EMA alignment rank
        (_rank_to_0_100(mom.rank_benchmark), 0.10),    # vs benchmark
    ]
    return _weighted_avg(parts)


# ── B1: EarningsAcceleration (0–100) ─────────────────────────────────────────

def _earnings_acceleration(fund: Optional[StockFundamentals]) -> Optional[float]:
    """Business growth momentum — higher = stronger earnings acceleration."""
    if fund is None:
        return None

    def _pct_to_score(val: Optional[float], cap: float = 60.0) -> Optional[float]:
        if val is None:
            return None
        return _CLAMP(val / cap * 100.0, 0.0, 100.0)

    # Acceleration bonus: profit > sales = expanding margins
    accel_bonus = 0.0
    if fund.profit_growth is not None and fund.sales_growth is not None:
        if fund.profit_growth > fund.sales_growth:
            accel_bonus = 10.0

    parts: list[tuple[Optional[float], float]] = [
        (_pct_to_score(fund.profit_growth), 0.40),
        (_pct_to_score(fund.sales_growth, 50.0), 0.30),
        (_CLAMP((fund.roe or 0) / 30.0 * 100.0, 0.0, 100.0) if fund.roe else None, 0.20),
        (_CLAMP((fund.operating_margin or 0) / 30.0 * 100.0, 0.0, 100.0) if fund.operating_margin else None, 0.10),
    ]
    base = _weighted_avg(parts)
    if base is None:
        return None
    return _CLAMP(base + accel_bonus, 0.0, 100.0)


# ── B1: NarrativeCrowding (0–100) ─────────────────────────────────────────────

def _closeness_to_52w_high_pct(v: Optional[float]) -> Optional[float]:
    """0–100 closeness to the 52W high.

    momentum.py stores ``distance_from_52w_high`` as last/high_52w (0–1 ratio, 1.0 = at high).
    Defensively, values > 1.5 are treated as already being a percent.
    """
    if v is None:
        return None
    pct = v if v > 1.5 else v * 100.0
    return _CLAMP(pct, 0.0, 100.0)


def _narrative_crowding(mom: Optional[StockMomentum]) -> Optional[float]:
    """How crowded is the narrative? 100 = euphoric, 0 = ignored."""
    if mom is None:
        return None
    parts: list[tuple[Optional[float], float]] = [
        (_rank_to_0_100(mom.rank_rvol), 0.40),             # relative volume rank
        (
            _CLAMP((mom.high_vol_days_30d or 0) / 15.0 * 100.0, 0.0, 100.0),
            0.35,
        ),
        # Closeness to 52W high → crowding proxy (100 - distance rank → near high = crowded)
        (_closeness_to_52w_high_pct(mom.distance_from_52w_high), 0.25),
    ]
    return _weighted_avg(parts)


# ── B1: FRGS (0–100) ─────────────────────────────────────────────────────────

def _frgs(
    fund: Optional[StockFundamentals],
    inst: Optional[InstitutionalMomentum],
    manual: Optional[MultibaggerResearch],
) -> tuple[float, str]:
    """Forward Rerating Growth Score.

    Spec weights: guidance 25% + orderbook 20% + EPS revision 20% +
    margin expansion 10% + capex 10% + mgmt commentary 10% + sector tailwind 5%.
    Stubs for data we don't have; confidence degrades.
    """
    # Channels we CAN compute
    margin_expansion = None
    if fund and fund.profit_growth is not None and fund.sales_growth is not None:
        margin_expansion = _CLAMP(
            50.0 + (fund.profit_growth - fund.sales_growth) * 2.0, 0.0, 100.0
        )

    capex_score = None
    orderbook_score = None
    sector_score = None
    if manual:
        if manual.score_capex is not None:
            capex_score = manual.score_capex * 10.0  # 0–10 → 0–100
        if manual.score_order_book is not None:
            orderbook_score = manual.score_order_book * 10.0
        if manual.score_industry_tailwind is not None:
            sector_score = manual.score_industry_tailwind * 10.0

    # Stubs (no guidance data, no transcripts)
    guidance_stub = 50.0
    eps_revision_stub = 50.0
    mgmt_stub = 50.0

    parts: list[tuple[Optional[float], float]] = [
        (guidance_stub, 0.25),
        (orderbook_score, 0.20),
        (eps_revision_stub, 0.20),
        (margin_expansion, 0.10),
        (capex_score, 0.10),
        (mgmt_stub, 0.10),
        (sector_score, 0.05),
    ]
    score = _weighted_avg(parts) or 50.0

    # Confidence degrades based on how many channels are data-driven vs stubbed
    real = sum(1 for v, _ in parts if v not in (guidance_stub, eps_revision_stub, mgmt_stub) and v is not None)
    if real >= 3:
        conf = "Medium"
    else:
        conf = "Low"

    return round(score, 1), conf


# ── B1: EGR = ExpectedGrowth / PriceRerating ─────────────────────────────────

def _egr(
    fund: Optional[StockFundamentals],
    mom: Optional[StockMomentum],
) -> tuple[Optional[float], Optional[float], Optional[float], Optional[float], str]:
    """Expected Growth vs Price Rerating ratio.

    Returns: (egr_ratio, egr_norm_0_100, expected_growth_index, price_rerating_index, confidence)
    price_rerating_index is the exact (rounded) denominator used in the ratio (incl. PE stretch).
    No PEG allowed in this ratio (spec §12.13 D1).
    """
    if fund is None and mom is None:
        return None, None, None, None, "Low"

    # Expected Growth index (0–10): pure fundamentals, no price
    eg_parts = []
    if fund:
        if fund.profit_growth is not None:
            eg_parts.append(_CLAMP(fund.profit_growth / 5.0, 0.0, 10.0))
        if fund.sales_growth is not None:
            eg_parts.append(_CLAMP(fund.sales_growth / 5.0, 0.0, 10.0))
        if fund.roe is not None:
            eg_parts.append(_CLAMP(fund.roe / 30.0 * 10.0, 0.0, 10.0))
    eg_index = sum(eg_parts) / len(eg_parts) if eg_parts else None

    # Price Rerating index (0–10): how much has the price already re-rated?
    # Higher = price has run ahead → more expensive → EGR ↓
    pr_parts = []
    if mom:
        if mom.rank_3m is not None:
            pr_parts.append(_CLAMP(mom.rank_3m / 10.0, 0.0, 10.0))
        if mom.rank_6m is not None:
            pr_parts.append(_CLAMP(mom.rank_6m / 10.0, 0.0, 10.0))
        # PE stretch: high PE = expensive rerating
        if fund and fund.pe is not None and fund.pe > 0:
            pe_stretch = _CLAMP(fund.pe / 60.0 * 10.0, 0.0, 10.0)
            pr_parts.append(pe_stretch)
    pr_index = sum(pr_parts) / len(pr_parts) if pr_parts else None

    if eg_index is None or pr_index is None:
        return None, None, eg_index, (round(pr_index, 3) if pr_index is not None else None), "Low"

    if pr_index <= 0:
        return None, None, eg_index, (round(pr_index, 3) if pr_index is not None else None), "Low"

    ratio = round(eg_index / pr_index, 3)

    # Normalise ratio to 0–100 (spec thresholds)
    # >1.8 strong → 85–100; 1.2–1.8 healthy → 65–85; 0.9–1.2 fair → 45–65;
    # 0.7–0.9 expensive → 25–45; <0.7 dangerous → 0–25
    if ratio > 1.8:
        norm = _CLAMP(85.0 + (ratio - 1.8) * 15.0, 0.0, 100.0)
    elif ratio > 1.2:
        norm = 65.0 + (ratio - 1.2) / 0.6 * 20.0
    elif ratio > 0.9:
        norm = 45.0 + (ratio - 0.9) / 0.3 * 20.0
    elif ratio > 0.7:
        norm = 25.0 + (ratio - 0.7) / 0.2 * 20.0
    else:
        norm = _CLAMP(ratio / 0.7 * 25.0, 0.0, 25.0)

    conf = "Medium" if len(eg_parts) >= 2 and len(pr_parts) >= 2 else "Low"
    return ratio, round(norm, 1), round(eg_index, 3), round(pr_index, 3), conf


def _egr_label(ratio: Optional[float]) -> Optional[str]:
    if ratio is None:
        return None
    if ratio > 1.8:
        return "strong"
    if ratio > 1.2:
        return "healthy"
    if ratio > 0.9:
        return "fair"
    if ratio > 0.7:
        return "expensive"
    return "dangerous"


# ── B2: NMS composite (0–100) ─────────────────────────────────────────────────

def _nms_band(nms: float) -> str:
    if nms < 40:
        return "weak"
    if nms < 60:
        return "emerging"
    if nms < 75:
        return "recognition"
    if nms < 85:
        return "late_momentum"
    return "euphoric_risk"


def _compute_nms(
    price_regime: Optional[float],
    earnings_acc: Optional[float],
    mcs: float,
    frgs: float,
    egr_norm: Optional[float],
    crowding: Optional[float],
    similarity: float,
) -> Optional[float]:
    """NMS = 0.25×PriceRegime + 0.20×EarningsAcc + 0.15×MCS + 0.15×FRGS
           + 0.10×EGR_norm + 0.10×Crowding + 0.05×Similarity"""
    parts: list[tuple[Optional[float], float]] = [
        (price_regime, 0.25),
        (earnings_acc, 0.20),
        (mcs, 0.15),
        (frgs, 0.15),
        (egr_norm, 0.10),
        (crowding, 0.10),
        (similarity, 0.05),
    ]
    return _weighted_avg(parts)


# ── B3: Phase ─────────────────────────────────────────────────────────────────

def _phase(
    nms: Optional[float],
    trend_score: Optional[float],
    crowding: Optional[float],
    egr_norm: Optional[float],
    frgs: Optional[float],
    valuation_stretch: Optional[float],  # PE / 60 * 100
) -> tuple[str, str]:
    """Deterministic rule engine → one of six lifecycle labels.

    Priority order (spec: define tie-break order):
    1. Post-Mania (worst conditions)
    2. Euphoric
    3. Momentum
    4. Recognition (best zone)
    5. Accumulation
    6. Dormant (default)
    """
    nms = nms or 0.0
    trend = trend_score or 50.0
    crowd = crowding or 50.0
    egr = egr_norm or 50.0
    frgs_val = frgs or 50.0
    val = valuation_stretch or 50.0

    # Post-Mania: high NMS + high crowding + poor EGR
    if nms > 80 and crowd > 80 and egr < 35:
        return "Post-Mania", "High"

    # Euphoric: very high NMS + high crowding + expensive valuation
    if nms > 75 and crowd > 70 and val > 75:
        return "Euphoric", "Medium" if nms > 85 else "Low"

    # Momentum: strong NMS + strong trend, still reasonable EGR
    if nms > 60 and trend > 60 and egr > 45:
        return "Momentum", "High" if nms > 70 else "Medium"

    # Recognition: green zone — NMS 55–75, improving FRGS, healthy EGR
    if 50 <= nms <= 75 and frgs_val > 50 and egr > 55:
        return "Recognition", "High" if egr > 65 else "Medium"

    # Accumulation: low NMS but improving earnings acceleration
    if nms < 55 and frgs_val > 50:
        return "Accumulation", "Low"

    return "Dormant", "Low"


# ── B3: Risk label ────────────────────────────────────────────────────────────

def _risk_label(
    nms: Optional[float],
    egr_norm: Optional[float],
    crowding: Optional[float],
    valuation_stretch: Optional[float],
    volatility_3m: Optional[float],
) -> str:
    """Low / Medium / High / Severe from valuation stretch, crowding, EGR, volatility."""
    score = 0
    nms = nms or 50
    egr = egr_norm or 50
    crowd = crowding or 50
    val = valuation_stretch or 50
    vol = volatility_3m or 20

    if nms > 80:
        score += 2  # late momentum / euphoric
    elif nms > 70:
        score += 1

    if egr < 35:
        score += 2  # price has run far ahead of growth
    elif egr < 45:
        score += 1

    if crowd > 80:
        score += 2
    elif crowd > 65:
        score += 1

    if val > 80:
        score += 2
    elif val > 65:
        score += 1

    if vol > 35:
        score += 1

    if score >= 7:
        return "Severe"
    if score >= 5:
        return "High"
    if score >= 3:
        return "Medium"
    return "Low"


# ── Lifecycle coordinates ─────────────────────────────────────────────────────

def _lifecycle_coords(
    valuation_stretch: Optional[float],
    crowding: Optional[float],
    earnings_acc: Optional[float],
    frgs: Optional[float],
) -> tuple[Optional[float], Optional[float]]:
    """X = expectations priced in (val + crowding); Y = business acceleration."""
    if valuation_stretch is None or crowding is None:
        return None, None
    x = (valuation_stretch * 0.6 + crowding * 0.4) / 100.0
    y = None
    if earnings_acc is not None and frgs is not None:
        y = (earnings_acc * 0.6 + frgs * 0.4) / 100.0
    return round(x, 3), round(y, 3) if y is not None else None


# ── Full compute for one symbol ───────────────────────────────────────────────

def compute_rerating(
    symbol: str,
    mom: Optional[StockMomentum],
    fund: Optional[StockFundamentals],
    inst: Optional[InstitutionalMomentum],
    manual: Optional[MultibaggerResearch],
) -> ReratingKpi:
    pr = _price_regime(mom)
    ea = _earnings_acceleration(fund)
    nc = _narrative_crowding(mom)
    frgs_val, frgs_conf = _frgs(fund, inst, manual)
    egr_ratio, egr_norm, eg_index, pr_index, egr_conf = _egr(fund, mom)
    mcs = 50.0   # stub until transcript data available
    sim = 50.0   # stub V1

    nms_raw = _compute_nms(pr, ea, mcs, frgs_val, egr_norm, nc, sim)
    nms = round(nms_raw, 1) if nms_raw is not None else None
    band = _nms_band(nms) if nms is not None else None

    trend_score = None
    if mom:
        from .basket_trend import trend_score_from_metric
        from ..schemas.common import WatchlistMetric as WM
        _wm = WM(
            symbol=symbol,
            rank_1m=mom.rank_1m, rank_3m=mom.rank_3m, rank_6m=mom.rank_6m,
            rank_1y=mom.rank_1y, rank_rvol=mom.rank_rvol, rank_52w=mom.rank_52w,
            rank_ema=mom.rank_ema, rank_benchmark=mom.rank_benchmark, rank_sector=mom.rank_sector,
        )
        ts = trend_score_from_metric(_wm)
        trend_score = (ts * 100.0) if ts is not None else None

    val_stretch = None
    if fund and fund.pe is not None and fund.pe > 0:
        val_stretch = _CLAMP(fund.pe / 60.0 * 100.0, 0.0, 100.0)

    phase, phase_conf = _phase(nms, trend_score, nc, egr_norm, frgs_val, val_stretch)
    risk = _risk_label(nms, egr_norm, nc, val_stretch, mom.volatility_3m if mom else None)
    lx, ly = _lifecycle_coords(val_stretch, nc, ea, frgs_val)

    # Overall confidence
    has_fund = fund is not None and (fund.profit_growth is not None or fund.sales_growth is not None)
    has_mom = mom is not None and mom.rank_52w is not None
    if has_fund and has_mom:
        conf = "Medium"  # MCS is stub → can't be High yet
    else:
        conf = "Low"

    return ReratingKpi(
        symbol=symbol,
        nms=nms,
        nms_band=band,
        price_regime=round(pr, 1) if pr is not None else None,
        earnings_acceleration=round(ea, 1) if ea is not None else None,
        narrative_crowding=round(nc, 1) if nc is not None else None,
        mcs=mcs,
        historical_similarity=sim,
        frgs=frgs_val,
        frgs_confidence=frgs_conf,
        egr_ratio=egr_ratio,
        egr_norm=egr_norm,
        egr_label=_egr_label(egr_ratio),
        expected_growth_index=eg_index,
        price_rerating_index=pr_index,
        phase_label=phase,
        phase_confidence=phase_conf,
        risk_label=risk,
        lifecycle_x=lx,
        lifecycle_y=ly,
        confidence=conf,
        computed_at=datetime.now(timezone.utc),
    )


# ── Batch refresh (watchlist and holdings) ───────────────────────────────────

def refresh_rerating_kpis(db: Session) -> dict[str, int]:
    """Recompute NMS/EGR/FRGS/Phase/Risk for every watched or held stock."""
    listed = [*db.scalars(select(WatchlistItem.symbol.distinct())).all(),
              *db.scalars(select(Holding.symbol).distinct()).all()]
    # one entry per stock, however its symbol is written
    syms = list({plain_symbol(s.strip().upper()): s.strip().upper() for s in listed if s}.values())
    if not syms:
        return {"computed": 0, "errors": 0}

    plain_syms = [plain_symbol(s) for s in syms]

    mom_map: dict[str, StockMomentum] = {
        r.symbol: r for r in db.scalars(
            select(StockMomentum).where(StockMomentum.symbol.in_(plain_syms + syms))
        ).all()
    }
    fund_map: dict[str, StockFundamentals] = {
        r.symbol: r for r in db.scalars(
            select(StockFundamentals).where(StockFundamentals.symbol.in_(plain_syms + syms))
        ).all()
    }
    inst_map: dict[str, InstitutionalMomentum] = {
        r.symbol: r for r in db.scalars(
            select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(plain_syms + syms))
        ).all()
    }
    research_map: dict[str, MultibaggerResearch] = {
        r.symbol.upper(): r for r in db.scalars(select(MultibaggerResearch)).all()
    }

    computed = 0
    errors = 0
    for sym in syms:
        plain = plain_symbol(sym)
        mom = mom_map.get(plain) or mom_map.get(sym)
        fund = fund_map.get(plain) or fund_map.get(sym)
        inst = inst_map.get(plain) or inst_map.get(sym)
        manual = research_map.get(plain)
        try:
            row = compute_rerating(plain, mom, fund, inst, manual)
            existing = db.get(ReratingKpi, plain)
            if existing:
                for col in ("nms", "nms_band", "price_regime", "earnings_acceleration",
                            "narrative_crowding", "mcs", "historical_similarity",
                            "frgs", "frgs_confidence", "egr_ratio", "egr_norm",
                            "egr_label", "expected_growth_index", "price_rerating_index",
                            "phase_label", "phase_confidence", "risk_label",
                            "lifecycle_x", "lifecycle_y", "confidence", "computed_at"):
                    setattr(existing, col, getattr(row, col))
            else:
                db.add(row)
            computed += 1
        except Exception:
            logger.exception("rerating compute failed for %s", sym)
            errors += 1

    db.commit()
    logger.info("Rerating KPIs refreshed: %d computed, %d errors", computed, errors)
    return {"computed": computed, "errors": errors}
