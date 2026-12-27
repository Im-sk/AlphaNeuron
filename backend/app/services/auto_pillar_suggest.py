"""Auto-suggest manual pillar scores from available fundamentals + momentum data.

These 5 pillars can't be computed with 100% accuracy from public data, but we
can produce much better starting points than the neutral default of 5.0 by
reading the data we already have in the DB.

The goal: when user opens the Quarterly Update modal, sliders show smart
pre-filled values so they only need to adjust ±1–2 notches, not guess from scratch.

Each pillar returns a score (0–10) + a short reason string explaining the suggestion.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import InstitutionalMomentum, StockFundamentals, StockMomentum
from .symbols import plain_symbol
from app.services.numeric import clamp

logger = logging.getLogger(__name__)

DEFAULT = 5.0  # neutral when no data available


def _clamp(v: float, lo: float = 0.0, hi: float = 10.0) -> float:
    return clamp(v, lo, hi)


# ── Per-pillar computation ────────────────────────────────────────────────────

def _suggest_mgmt_execution(
    fund: Optional[StockFundamentals],
    inst: Optional[InstitutionalMomentum],
) -> tuple[float, str]:
    """Management Execution — how well is management converting resources into results?

    Signals used:
    • Profit growing faster than revenue → margin expansion → execution quality
    • High sustained ROE → capital allocation skill
    • Promoter buying vs pledging → skin in the game
    """
    if fund is None:
        return DEFAULT, "No fundamentals data — using neutral default"

    score = 5.0
    reasons = []

    # Profit > Revenue growth = operational leverage = execution
    pg = fund.profit_growth
    sg = fund.sales_growth
    if pg is not None and sg is not None:
        if pg > sg + 5:
            score += 2.0
            reasons.append(f"profit growth ({pg:.0f}%) >> sales growth ({sg:.0f}%) — operating leverage")
        elif pg > sg:
            score += 1.0
            reasons.append(f"profit ({pg:.0f}%) outpacing revenue ({sg:.0f}%)")
        elif pg < sg - 10:
            score -= 1.5
            reasons.append(f"margins compressing — profit ({pg:.0f}%) lagging revenue ({sg:.0f}%)")

    # High ROE = strong capital allocation
    roe = fund.roe
    if roe is not None:
        if roe >= 20:
            score += 1.5
            reasons.append(f"ROE {roe:.0f}% ≥ 20% — strong capital allocation")
        elif roe >= 15:
            score += 0.5
            reasons.append(f"ROE {roe:.0f}% — adequate")
        elif roe < 8:
            score -= 1.0
            reasons.append(f"ROE {roe:.0f}% below 8% — weak capital efficiency")

    # Promoter signals
    if inst is not None:
        if inst.promoter_change is not None:
            if inst.promoter_change > 0.5:
                score += 1.0
                reasons.append(f"promoters increasing holding (+{inst.promoter_change:.1f}%)")
            elif inst.promoter_change < -1.0:
                score -= 1.0
                reasons.append(f"promoters reducing holding ({inst.promoter_change:.1f}%)")
        if inst.pledged_pct is not None and inst.pledged_pct > 15:
            score -= 1.5
            reasons.append(f"pledging {inst.pledged_pct:.0f}% — governance risk")

    score = _clamp(score)
    reason = "; ".join(reasons) if reasons else "estimated from ROE + profit vs revenue growth"
    return round(score, 1), reason


def _suggest_order_book(
    fund: Optional[StockFundamentals],
    mom: Optional[StockMomentum],
) -> tuple[float, str]:
    """Order Book Strength — demand visibility ahead.

    We don't have actual order book data from filings. Proxy:
    • Sector: capital goods / defense / engineering have order books by definition
    • Revenue growth momentum: if sales growing fast → customers ordering
    • Delivery participation: high del% = institutional order conviction
    """
    score = 5.0
    reasons = []
    sector = (mom.sector if mom else None) or (fund.sector if fund and hasattr(fund, "sector") else None) or ""
    sector_lower = str(sector).lower()

    # Sector-based prior: order-book businesses vs non-order-book
    ob_sectors = ["capital goods", "engineering", "defense", "infrastructure", "construction", "textile", "chemicals"]
    non_ob_sectors = ["financial", "bank", "insurance", "fmcg", "consumer", "pharma", "healthcare", "it", "software"]

    for s in ob_sectors:
        if s in sector_lower:
            score += 1.5
            reasons.append(f"{sector} sector — typically has order book visibility")
            break
    for s in non_ob_sectors:
        if s in sector_lower:
            score -= 1.0
            reasons.append(f"{sector} sector — not an order-book model, using revenue momentum instead")
            break

    # Revenue growth proxy
    if fund and fund.sales_growth is not None:
        sg = fund.sales_growth
        if sg > 25:
            score += 1.5
            reasons.append(f"sales growth {sg:.0f}% — strong demand signal")
        elif sg > 15:
            score += 0.5
            reasons.append(f"sales growth {sg:.0f}%")
        elif sg < 5:
            score -= 0.5
            reasons.append(f"slow sales growth {sg:.0f}%")

    # Delivery participation: high institutional delivery = real demand
    # Stored as percent (0–100), not fraction
    if mom and mom.delivery_participation is not None:
        dp = mom.delivery_participation  # e.g. 53.5 means 53.5%
        if dp > 55:
            score += 0.5
            reasons.append(f"delivery participation {dp:.0f}% — institutional buying")
        elif dp < 30:
            score -= 0.5
            reasons.append(f"low delivery {dp:.0f}% — speculative flow")

    score = _clamp(score)
    reason = "; ".join(reasons) if reasons else "estimated from sector + revenue growth"
    return round(score, 1), reason


def _suggest_capex(
    fund: Optional[StockFundamentals],
) -> tuple[float, str]:
    """Capacity Expansion — is the company investing for future growth?

    Proxy signals (actual capex not in Yahoo fundamentals):
    • High ROCE + high revenue growth = profitable expansion → they MUST be capex-ing
    • High debt alongside growth = could be debt-funded capex (mildly negative quality)
    • Asset-light businesses (IT, financial) don't need capex — neutral default
    """
    if fund is None:
        return DEFAULT, "No fundamentals data — using neutral default"

    score = 5.0
    reasons = []
    sector = str(getattr(fund, "sector", "") or "").lower()

    # Asset-light sectors don't expand via capex
    asset_light = ["software", "it ", "financial", "bank", "insurance", "nbfc"]
    for s in asset_light:
        if s in sector:
            return 5.0, f"{sector} — asset-light model, capex less relevant"

    # High ROCE + high growth = profitable reinvestment happening
    roce = fund.roce
    sg = fund.sales_growth

    if roce is not None and sg is not None:
        if roce > 20 and sg > 15:
            score += 2.0
            reasons.append(f"ROCE {roce:.0f}% + sales growth {sg:.0f}% — profitable expansion in progress")
        elif roce > 15 and sg > 10:
            score += 1.0
            reasons.append(f"ROCE {roce:.0f}% + growing revenues suggest active reinvestment")
        elif roce < 8:
            score -= 1.0
            reasons.append(f"ROCE {roce:.0f}% below 8% — expansion may not be profitable")

    # Profitable growth with some leverage = debt-funded capex (common, not bad)
    d2e = fund.debt_to_equity
    if d2e is not None and sg is not None and sg > 15:
        if 0.3 < d2e < 1.0:
            score += 0.5
            reasons.append(f"moderate leverage (D/E {d2e:.1f}) during growth = likely capex funding")
        elif d2e > 2.0:
            score -= 1.0
            reasons.append(f"high leverage (D/E {d2e:.1f}) — debt stress may limit future capex")

    score = _clamp(score)
    reason = "; ".join(reasons) if reasons else "estimated from ROCE + revenue growth"
    return round(score, 1), reason


def _suggest_moat(
    fund: Optional[StockFundamentals],
    inst: Optional[InstitutionalMomentum],
) -> tuple[float, str]:
    """Business Moat — pricing power and sustainable competitive advantage.

    Best proxies:
    • Operating margin: high margin = pricing power = moat
    • ROE consistently above cost of capital = economic moat
    • FII accumulation: smart money recognises moats
    """
    if fund is None:
        return DEFAULT, "No fundamentals data — using neutral default"

    score = 5.0
    reasons = []

    # Operating margin: the clearest moat signal
    opm = fund.operating_margin
    if opm is not None:
        if opm > 25:
            score += 2.5
            reasons.append(f"operating margin {opm:.0f}% — very strong pricing power")
        elif opm > 18:
            score += 1.5
            reasons.append(f"operating margin {opm:.0f}% — good pricing power")
        elif opm > 12:
            score += 0.5
            reasons.append(f"operating margin {opm:.0f}% — moderate")
        elif opm < 6:
            score -= 1.5
            reasons.append(f"thin margin {opm:.0f}% — commodity / low-moat business")

    # ROE: sustained high return = structural advantage
    roe = fund.roe
    roce = fund.roce
    if roe is not None and roce is not None:
        spread = roe - roce
        if roe > 20 and roce > 15:
            score += 1.0
            reasons.append(f"ROE {roe:.0f}% / ROCE {roce:.0f}% — strong capital efficiency")
        elif spread > 5 and roe > 15:
            score += 0.5
            reasons.append(f"ROE-ROCE spread suggests leverage used efficiently")

    # FII accumulation: institutional recognition of moat
    if inst and inst.fii_change is not None:
        if inst.fii_change > 1.0:
            score += 0.5
            reasons.append(f"FII increasing stake (+{inst.fii_change:.1f}%) — institutional conviction")
        elif inst.fii_change < -1.0:
            score -= 0.5
            reasons.append(f"FII reducing stake ({inst.fii_change:.1f}%) — flag for thesis review")

    score = _clamp(score)
    reason = "; ".join(reasons) if reasons else "estimated from operating margin + ROE"
    return round(score, 1), reason


def _suggest_industry_tailwind(
    fund: Optional[StockFundamentals],
    mom: Optional[StockMomentum],
) -> tuple[float, str]:
    """Industry Tailwind — is the sector in a multi-year structural upcycle?

    Signals used:
    • Sector-relative momentum (benchmark_relative_3m): outperforming = tailwind
    • Sector rank: high rank vs peers = industry in favour
    • Revenue growth: if sector-wide growth is happening, this stock benefits
    """
    score = 5.0
    reasons = []

    if mom is not None:
        # Sector momentum vs benchmark
        bm = mom.benchmark_relative_3m
        if bm is not None:
            if bm > 0.10:
                score += 2.0
                reasons.append(f"sector +{bm:.0%} vs benchmark in 3M — strong tailwind")
            elif bm > 0.03:
                score += 1.0
                reasons.append(f"sector outperforming benchmark by {bm:.0%}")
            elif bm < -0.08:
                score -= 1.5
                reasons.append(f"sector lagging benchmark by {abs(bm):.0%} — headwind")
            elif bm < -0.03:
                score -= 0.5
                reasons.append(f"sector slightly underperforming")

        # Rank vs sector peers (stored as percentile 0–100, higher = better)
        rs = mom.rank_sector
        if rs is not None:
            if rs >= 80:
                score += 1.0
                reasons.append(f"sector rank {rs:.0f}th percentile — strong relative performance")
            elif rs < 30:
                score -= 1.0
                reasons.append(f"sector rank {rs:.0f}th percentile — sector not favoured")

    # Revenue growth as a proxy for industry demand
    if fund and fund.sales_growth is not None:
        sg = fund.sales_growth
        if sg > 20 and not reasons:
            score += 0.5
            reasons.append(f"sales growth {sg:.0f}% suggests healthy industry demand")

    score = _clamp(score)
    reason = "; ".join(reasons) if reasons else "estimated from sector relative performance"
    return round(score, 1), reason


# ── Main entry point ──────────────────────────────────────────────────────────

def suggest_manual_pillars(db: Session, symbol: str) -> dict:
    """Return suggested scores + reasons for all 5 manual pillars.

    Response shape:
    {
        "symbol": "KMCSHIL",
        "source": "auto",
        "pillars": {
            "score_mgmt_execution":  {"score": 7.0, "reason": "..."},
            "score_order_book":      {"score": 5.5, "reason": "..."},
            "score_capex":           {"score": 6.0, "reason": "..."},
            "score_moat":            {"score": 6.5, "reason": "..."},
            "score_industry_tailwind": {"score": 5.5, "reason": "..."},
        },
        "data_available": true,
    }
    """
    plain = plain_symbol(symbol)

    fund = db.scalars(
        select(StockFundamentals).where(StockFundamentals.symbol.in_([plain, f"{plain}.NS"]))
    ).first()
    inst = db.scalars(
        select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_([plain, f"{plain}.NS"]))
    ).first()
    mom = db.scalars(
        select(StockMomentum).where(StockMomentum.symbol.in_([plain, f"{plain}.NS"]))
    ).first()

    data_available = fund is not None

    mgmt_score,    mgmt_reason    = _suggest_mgmt_execution(fund, inst)
    ob_score,      ob_reason      = _suggest_order_book(fund, mom)
    capex_score,   capex_reason   = _suggest_capex(fund)
    moat_score,    moat_reason    = _suggest_moat(fund, inst)
    tail_score,    tail_reason    = _suggest_industry_tailwind(fund, mom)

    return {
        "symbol": plain,
        "source": "auto",
        "data_available": data_available,
        "pillars": {
            "score_mgmt_execution":    {"score": mgmt_score,  "reason": mgmt_reason},
            "score_order_book":        {"score": ob_score,    "reason": ob_reason},
            "score_capex":             {"score": capex_score, "reason": capex_reason},
            "score_moat":              {"score": moat_score,  "reason": moat_reason},
            "score_industry_tailwind": {"score": tail_score,  "reason": tail_reason},
        },
    }
