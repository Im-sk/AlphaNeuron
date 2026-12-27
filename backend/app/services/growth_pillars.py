"""Shared fundamental growth pillars — Multibagger (C1), Growth Visibility (D2), MPS (D3).

Price-free: uses stock_fundamentals, institutional_momentum, optional multibagger research
manual overrides. No OHLC dependency.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from ..models import InstitutionalMomentum, MultibaggerResearch, StockFundamentals
from .pie_config import get_config
from .units import normalize_pct
from app.services.numeric import clamp

DEFAULT_MANUAL_SCORE = 5.0

# Shipped multibagger score (legacy display).
LEGACY_MULTIBAGGER_WEIGHTS: dict[str, int] = {
    "revenue_scalability": 12,
    "earnings_visibility": 12,
    "margin_expansion": 10,
    "institutional_conviction": 8,
    "valuation_comfort": 10,
    "mgmt_execution": 12,
    "order_book": 8,
    "capex": 8,
    "moat": 12,
    "industry_tailwind": 8,
}

# C1 — Next Multibagger Score (NMS-MB). Spec: wiki/NMS_NEXT_MULTIBAGGER_SCORE.md
NMS_MB_WEIGHTS: dict[str, int] = {
    "earnings_visibility": 18,
    "revenue_scalability": 15,
    "order_book": 12,
    "mgmt_execution": 10,
    "industry_tailwind": 10,
    "capex": 10,
    "margin_expansion": 8,
    "institutional_conviction": 7,
    "valuation_comfort": 5,
    "promoter_quality": 5,
}

# D2 — Growth Visibility composite groups (weight out of 100).
GROWTH_VISIBILITY_WEIGHTS: dict[str, int] = {
    "revenue_earnings": 20,
    "industry_tam": 15,
    "capacity": 15,
    "order_book_visibility": 15,
    "new_products": 10,
    "customer_export": 10,
    "mgmt_execution": 10,
    "competitive_advantage": 5,
}

# D3 — Multibagger Potential Score groups.
MPS_WEIGHTS: dict[str, int] = {
    "growth_runway": 25,
    "earnings_scalability": 20,
    "future_revenue_visibility": 20,
    "competitive_advantage": 15,
    "balance_sheet": 10,
    "valuation_vs_growth": 10,
}


_clamp = clamp


def _fund_src(fund: Optional[StockFundamentals]) -> str:
    src = getattr(fund, "source", None) if fund else None
    return (src or "fundamentals").strip().lower()


def _fund_norm(
    fund: Optional[StockFundamentals], field: str
) -> Optional[float]:
    """Canonical units: percent fields → %, debt_to_equity → plain ratio."""
    if fund is None:
        return None
    return normalize_pct(getattr(fund, field, None), field, _fund_src(fund))


def _score_revenue_scalability(sales_growth: Optional[float]) -> float:
    if sales_growth is None:
        return DEFAULT_MANUAL_SCORE
    return _clamp(sales_growth / 5.0, 0.0, 10.0)


def _score_earnings_visibility(
    profit_growth: Optional[float], roe: Optional[float]
) -> float:
    pg = _clamp((profit_growth or 0) / 5.0, 0.0, 10.0) if profit_growth is not None else 5.0
    roe_s = _clamp((roe or 0) / 30.0 * 10.0, 0.0, 10.0) if roe is not None else 5.0
    return 0.6 * pg + 0.4 * roe_s


def _score_margin_expansion(
    opm: Optional[float],
    npm: Optional[float],
    sales_growth: Optional[float],
    profit_growth: Optional[float],
) -> float:
    opm_pts = 1.0
    if opm is not None:
        if opm > 20:
            opm_pts = 4.0
        elif opm > 15:
            opm_pts = 3.0
        elif opm > 10:
            opm_pts = 2.0
    accel = 1.0
    if (
        sales_growth is not None
        and profit_growth is not None
        and profit_growth > sales_growth
    ):
        accel = 3.0
    npm_pts = 1.0
    if npm is not None:
        if npm > 12:
            npm_pts = 3.0
        elif npm > 8:
            npm_pts = 2.0
    return _clamp(opm_pts + accel + npm_pts, 0.0, 10.0)


def _score_institutional_conviction(
    fii_change: Optional[float],
    dii_change: Optional[float] = None,
    *,
    nms_mb: bool = False,
) -> float:
    if fii_change is None and dii_change is None:
        return DEFAULT_MANUAL_SCORE
    if nms_mb:
        return _clamp(
            5.0 + 0.5 * (fii_change or 0.0) + 0.3 * (dii_change or 0.0),
            0.0,
            10.0,
        )
    if fii_change is None:
        return DEFAULT_MANUAL_SCORE
    return _clamp(5.0 + fii_change * 2.0, 0.0, 10.0)


def _score_valuation_comfort(pe: Optional[float], peg: Optional[float]) -> float:
    if peg is not None and peg > 0:
        if peg < 0.8:
            return 9.0
        if peg <= 1.2:
            return 7.0
        if peg <= 2.0:
            return 5.0
        return 2.0
    if pe is not None and pe > 0:
        if pe < 12:
            return 9.0
        if pe <= 20:
            return 7.0
        if pe <= 35:
            return 5.0
        return 2.0
    return DEFAULT_MANUAL_SCORE


def _score_promoter_quality(inst: Optional[InstitutionalMomentum]) -> float:
    if inst is None:
        return DEFAULT_MANUAL_SCORE
    pts = 5.0
    if inst.promoter_holding is not None:
        if inst.promoter_holding >= 50:
            pts += 2.0
        elif inst.promoter_holding >= 35:
            pts += 1.0
        elif inst.promoter_holding < 25:
            pts -= 1.0
    if inst.promoter_change is not None:
        if inst.promoter_change > 0.5:
            pts += 1.5
        elif inst.promoter_change < -0.5:
            pts -= 1.5
    if inst.pledged_pct is not None:
        if inst.pledged_pct > 25:
            pts -= 2.0
        elif inst.pledged_pct > 10:
            pts -= 1.0
    return _clamp(pts, 0.0, 10.0)


def _score_balance_sheet(
    debt_to_equity: Optional[float], roce: Optional[float]
) -> float:
    pts = 5.0
    if debt_to_equity is not None:
        if debt_to_equity < 0.3:
            pts += 2.5
        elif debt_to_equity < 0.8:
            pts += 1.0
        elif debt_to_equity > 1.5:
            pts -= 2.0
        elif debt_to_equity > 1.0:
            pts -= 1.0
    if roce is not None:
        if roce >= 20:
            pts += 2.5
        elif roce >= 15:
            pts += 1.5
        elif roce < 8:
            pts -= 1.5
    return _clamp(pts, 0.0, 10.0)


@dataclass
class GrowthPillarScores:
    revenue_scalability: float
    earnings_visibility: float
    margin_expansion: float
    institutional_conviction: float
    valuation_comfort: float
    mgmt_execution: float
    order_book: float
    capex: float
    moat: float
    industry_tailwind: float
    promoter_quality: float
    # Explicit "was a real value supplied?" flag per pillar (key -> bool).
    # None = unknown (legacy construction) -> fall back to ``score != 5``.
    observed: Optional[dict[str, bool]] = None

    def is_observed(self, key: str) -> bool:
        if self.observed is not None:
            return bool(self.observed.get(key, False))
        return self.as_dict().get(key, DEFAULT_MANUAL_SCORE) != DEFAULT_MANUAL_SCORE

    def as_dict(self) -> dict[str, float]:
        return {
            "revenue_scalability": self.revenue_scalability,
            "earnings_visibility": self.earnings_visibility,
            "margin_expansion": self.margin_expansion,
            "institutional_conviction": self.institutional_conviction,
            "valuation_comfort": self.valuation_comfort,
            "mgmt_execution": self.mgmt_execution,
            "order_book": self.order_book,
            "capex": self.capex,
            "moat": self.moat,
            "industry_tailwind": self.industry_tailwind,
            "promoter_quality": self.promoter_quality,
        }

    def weighted_total(self, weights: Mapping[str, int]) -> float:
        d = self.as_dict()
        used = {k: weights[k] for k in weights if k in d}
        if not used:
            return 0.0
        return sum(d[k] * w for k, w in used.items())

    def coverage(self, keys: Optional[list[str]] = None) -> float:
        d = self.as_dict()
        check = keys or list(d.keys())
        if not check:
            return 0.0
        return sum(1 for k in check if self.is_observed(k)) / len(check)


# pillar key -> (MultibaggerResearch score column, notes column)
_MANUAL_FIELDS: dict[str, tuple[str, str]] = {
    "mgmt_execution": ("score_mgmt_execution", "notes_mgmt"),
    "order_book": ("score_order_book", "notes_order_book"),
    "capex": ("score_capex", "notes_capex"),
    "moat": ("score_moat", "notes_moat"),
    "industry_tailwind": ("score_industry_tailwind", "notes_industry_runway"),
}


def _manual_observed(m: Optional[MultibaggerResearch]) -> dict[str, bool]:
    """Which manual pillars carry a real (human/automated) value.

    ``multibagger_research.score_*`` are NOT NULL with default 5.0, so the DB alone
    cannot tell an explicit 5 from an untouched default. A channel counts as observed
    when a research row exists, its value is not None AND any of:
      * value != 5.0 (clearly set), or
      * the channel's notes column is non-empty (analyst wrote about it), or
      * any other manual channel on the row != 5.0 (row was actually scored, so the
        remaining 5s are deliberate).
    A row where every score is 5.0 and no notes exist is treated as not observed.
    """
    out = {k: False for k in _MANUAL_FIELDS}
    if m is None:
        return out
    vals = {k: getattr(m, col, None) for k, (col, _n) in _MANUAL_FIELDS.items()}
    row_engaged = any(
        v is not None and float(v) != DEFAULT_MANUAL_SCORE for v in vals.values()
    )
    for k, (_col, ncol) in _MANUAL_FIELDS.items():
        v = vals[k]
        if v is None:
            continue
        note = getattr(m, ncol, None)
        has_note = bool(note and str(note).strip())
        out[k] = float(v) != DEFAULT_MANUAL_SCORE or has_note or row_engaged
    return out


def compute_growth_pillars(
    fund: Optional[StockFundamentals],
    inst: Optional[InstitutionalMomentum],
    manual: Optional[MultibaggerResearch] = None,
) -> GrowthPillarScores:
    m = manual
    sg = _fund_norm(fund, "sales_growth")
    pg = _fund_norm(fund, "profit_growth")
    roe = _fund_norm(fund, "roe")
    opm = _fund_norm(fund, "operating_margin")
    npm = _fund_norm(fund, "net_profit_margin")
    pe = fund.pe if fund else None
    peg = fund.peg if fund else None
    observed = {
        "revenue_scalability": sg is not None,
        "earnings_visibility": pg is not None or roe is not None,
        "margin_expansion": opm is not None or npm is not None,
        "institutional_conviction": bool(
            inst is not None
            and (inst.fii_change is not None or inst.dii_change is not None)
        ),
        "valuation_comfort": (peg is not None and peg > 0) or (pe is not None and pe > 0),
        "promoter_quality": bool(
            inst is not None
            and (
                inst.promoter_holding is not None
                or inst.promoter_change is not None
                or inst.pledged_pct is not None
            )
        ),
    }
    observed.update(_manual_observed(m))
    return GrowthPillarScores(
        revenue_scalability=_score_revenue_scalability(sg),
        earnings_visibility=_score_earnings_visibility(
            pg,
            _fund_norm(fund, "roe"),
        ),
        margin_expansion=_score_margin_expansion(
            _fund_norm(fund, "operating_margin"),
            _fund_norm(fund, "net_profit_margin"),
            sg,
            pg,
        ),
        institutional_conviction=_score_institutional_conviction(
            inst.fii_change if inst else None,
            inst.dii_change if inst else None,
            nms_mb=True,
        ),
        valuation_comfort=_score_valuation_comfort(
            fund.pe if fund else None,
            fund.peg if fund else None,
        ),
        mgmt_execution=m.score_mgmt_execution if m else DEFAULT_MANUAL_SCORE,
        order_book=m.score_order_book if m else DEFAULT_MANUAL_SCORE,
        capex=m.score_capex if m else DEFAULT_MANUAL_SCORE,
        moat=m.score_moat if m else DEFAULT_MANUAL_SCORE,
        industry_tailwind=m.score_industry_tailwind if m else DEFAULT_MANUAL_SCORE,
        promoter_quality=_score_promoter_quality(inst),
        observed=observed,
    )


def display_score(pillars: GrowthPillarScores, weights: Mapping[str, int]) -> float:
    """0–100 display from 0–10 pillars × integer weights summing to 100."""
    return round(pillars.weighted_total(weights) / 10.0, 1)


def compute_nms_mb_score(pillars: GrowthPillarScores) -> float:
    return display_score(pillars, NMS_MB_WEIGHTS)


def legacy_multibagger_sub_scores(
    pillars: GrowthPillarScores,
    inst: Optional[InstitutionalMomentum],
) -> dict[str, float]:
    """The 10 sub-scores (0–10) behind the legacy Multibagger Score.

    Same pillars as NMS-MB, except institutional conviction uses the FII-only
    legacy formula. Single source for both the displayed breakdown and the total.
    """
    d = pillars.as_dict()
    d["institutional_conviction"] = _score_institutional_conviction(
        inst.fii_change if inst else None,
        nms_mb=False,
    )
    return {k: d[k] for k in LEGACY_MULTIBAGGER_WEIGHTS}


def compute_legacy_multibagger_score_from_inst(
    pillars: GrowthPillarScores,
    inst: Optional[InstitutionalMomentum],
) -> float:
    d = legacy_multibagger_sub_scores(pillars, inst)
    total = sum(d[k] * w for k, w in LEGACY_MULTIBAGGER_WEIGHTS.items())
    return round(total / 10.0, 1)


def _group_avg(*scores: float) -> float:
    vals = [s for s in scores if s is not None]
    if not vals:
        return DEFAULT_MANUAL_SCORE
    return sum(vals) / len(vals)


@dataclass
class CompositeResult:
    """Score + breakdown + observed-channel coverage for a GV / MPS composite."""

    score: float  # 0–100
    groups: dict[str, float]  # 0–100 per group (mean of OBSERVED members; 50 if none)
    confidence: str  # High | Medium | Low
    coverage: float  # 0–1 weighted share of observed channels
    group_coverage: dict[str, float] = field(default_factory=dict)  # 0–1 per group

    @property
    def coverage_pct(self) -> float:
        return round(self.coverage * 100.0, 1)


# A channel is (value 0–10, observed?). Each group's weight is split equally over
# its member channels; only observed channels contribute to the score and weights
# are renormalised over them.
Channel = tuple[float, bool]


def _composite(
    members: Mapping[str, list[Channel]], weights: Mapping[str, int]
) -> tuple[float, dict[str, float], float, dict[str, float]]:
    total_all = 0.0
    total_obs = 0.0
    weighted = 0.0
    groups: dict[str, float] = {}
    gcov: dict[str, float] = {}
    for key, w in weights.items():
        chans = members[key]
        per = w / len(chans)
        obs = [v for v, o in chans if o]
        total_all += w
        total_obs += per * len(obs)
        weighted += per * sum(obs)
        groups[key] = round((sum(obs) / len(obs) if obs else DEFAULT_MANUAL_SCORE) * 10, 1)
        gcov[key] = round(len(obs) / len(chans), 3)
    coverage = (total_obs / total_all) if total_all else 0.0
    if total_obs > 0:
        score = round(weighted / total_obs * 10.0, 1)
    else:
        score = round(DEFAULT_MANUAL_SCORE * 10.0, 1)  # nothing observed -> neutral
    return score, groups, round(coverage, 4), gcov


def _confidence_from_coverage(coverage: float, fund: Optional[Any]) -> str:
    if fund is None or coverage < 0.4:
        return "Low"
    if coverage >= 0.75:
        return "High"
    return "Medium"


def compute_growth_visibility_detailed(
    pillars: GrowthPillarScores,
    fund: Optional[StockFundamentals],
    manual: Optional[MultibaggerResearch] = None,
) -> CompositeResult:
    """D2 — Growth Visibility with observed-channel renormalisation + coverage."""
    export_pct = manual.export_revenue_pct if manual else None
    customer_export = (
        _clamp(5.0 + export_pct / 10.0, 0.0, 10.0)
        if export_pct is not None
        else DEFAULT_MANUAL_SCORE
    )

    def ch(key: str) -> Channel:
        return (getattr(pillars, key), pillars.is_observed(key))

    members: dict[str, list[Channel]] = {
        "revenue_earnings": [
            ch("revenue_scalability"), ch("earnings_visibility"), ch("margin_expansion"),
        ],
        "industry_tam": [ch("industry_tailwind")],
        "capacity": [ch("capex")],
        "order_book_visibility": [ch("order_book")],
        # No data source exists for new products yet -> never observed.
        "new_products": [(DEFAULT_MANUAL_SCORE, False)],
        "customer_export": [(customer_export, export_pct is not None)],
        "mgmt_execution": [ch("mgmt_execution")],
        "competitive_advantage": [ch("moat")],
    }
    score, groups, cov, gcov = _composite(members, GROWTH_VISIBILITY_WEIGHTS)
    return CompositeResult(score, groups, _confidence_from_coverage(cov, fund), cov, gcov)


def compute_growth_visibility(
    pillars: GrowthPillarScores,
    fund: Optional[StockFundamentals],
    manual: Optional[MultibaggerResearch] = None,
) -> tuple[float, dict[str, float], str]:
    """D2 — Growth Visibility 0–100 with group breakdown and confidence."""
    r = compute_growth_visibility_detailed(pillars, fund, manual)
    return r.score, r.groups, r.confidence


def _mps_potential_bands(
    fund: Optional[StockFundamentals],
    mps: float,
) -> dict[str, float]:
    """Heuristic 3×/5×/10× potential bands — not promises."""
    pg = _fund_norm(fund, "profit_growth")
    sg = _fund_norm(fund, "sales_growth")
    base = mps / 100.0
    growth_boost = 0.0
    if pg is not None and pg > 20:
        growth_boost += 0.15
    if sg is not None and sg > 20:
        growth_boost += 0.10
    p3 = _clamp(base * 0.85 + growth_boost, 0.05, 0.92)
    p5 = _clamp(p3 * 0.65, 0.02, 0.75)
    p10 = _clamp(p5 * 0.35, 0.01, 0.40)
    return {
        "potential_3x_pct": round(p3 * 100, 1),
        "potential_5x_pct": round(p5 * 100, 1),
        "potential_10x_pct": round(p10 * 100, 1),
    }


def compute_mps_detailed(
    pillars: GrowthPillarScores,
    fund: Optional[StockFundamentals],
) -> tuple[CompositeResult, dict[str, float]]:
    """D3 — MPS with observed-channel renormalisation. Returns (result, potential bands)."""
    de = _fund_norm(fund, "debt_to_equity")
    roce = _fund_norm(fund, "roce")
    balance = _score_balance_sheet(de, roce)

    def ch(key: str) -> Channel:
        return (getattr(pillars, key), pillars.is_observed(key))

    members: dict[str, list[Channel]] = {
        "growth_runway": [ch("revenue_scalability"), ch("industry_tailwind")],
        "earnings_scalability": [ch("earnings_visibility"), ch("margin_expansion")],
        "future_revenue_visibility": [ch("order_book"), ch("capex")],
        "competitive_advantage": [ch("moat")],
        "balance_sheet": [(balance, de is not None or roce is not None)],
        "valuation_vs_growth": [ch("valuation_comfort")],
    }
    score, groups, cov, gcov = _composite(members, MPS_WEIGHTS)
    bands = _mps_potential_bands(fund, score)
    return (
        CompositeResult(score, groups, _confidence_from_coverage(cov, fund), cov, gcov),
        bands,
    )


def compute_mps(
    pillars: GrowthPillarScores,
    fund: Optional[StockFundamentals],
) -> tuple[float, dict[str, float], dict[str, float], str]:
    """D3 — Multibagger Potential Score 0–100."""
    r, bands = compute_mps_detailed(pillars, fund)
    return r.score, r.groups, bands, r.confidence


def score_market_engine(
    nms: Optional[float],
    phase_label: Optional[str],
    egr_norm: Optional[float],
    egr_label: Optional[str],
    frgs: Optional[float] = None,
) -> tuple[float, str]:
    """D6 — Market Engine signal from NMS/Phase/EGR rerating KPIs.

    Returns (score 0–10, signal: "Bullish" | "Neutral" | "Bearish")
    """
    pts = 5.0

    if nms is not None:
        if nms > 70:
            pts += 2.0
        elif nms > 55:
            pts += 1.0
        elif nms < 30:
            pts -= 2.0
        elif nms < 40:
            pts -= 1.0

    _phase_adj: dict[str, float] = {
        "Recognition": 2.0,
        "Accumulation": 1.0,
        "Momentum": 0.5,
        "Dormant": -0.5,
        "Euphoric": -1.0,
        "Post-Mania": -2.0,
    }
    if phase_label:
        pts += _phase_adj.get(phase_label, 0.0)

    if egr_norm is not None:
        if egr_norm > 70:
            pts += 1.5
        elif egr_norm > 50:
            pts += 0.5
        elif egr_norm < 20:
            pts -= 1.5
        elif egr_norm < 35:
            pts -= 0.5

    if egr_label in ("stretched", "dangerous"):
        pts -= 0.5

    score = _clamp(pts, 0.0, 10.0)
    if score >= 7.0:
        signal = "Bullish"
    elif score <= 3.5:
        signal = "Bearish"
    else:
        signal = "Neutral"
    return round(score, 1), signal


def score_market_validation(
    momentum_score: Optional[float],
    rank_52w: Optional[float],
    ema_alignment: Optional[float],
    return_3m: Optional[float],
    return_6m: Optional[float] = None,
) -> tuple[float, str]:
    """Market Validation signal: is price action confirming the fundamental thesis?

    Returns (score 0–10, signal: "Confirming" | "Neutral" | "Diverging")

    Key insight: When a stock is at a 52W high with strong 3M returns and EMA fully
    aligned, the market IS validating the thesis. Ignoring this signal causes
    fundamentally strong stocks in momentum to show "Weakening" — which is misleading.
    """
    if all(v is None for v in [momentum_score, rank_52w, ema_alignment, return_3m]):
        return 5.0, "Neutral"

    pts = 5.0

    # 52W rank: near high = market accumulating = thesis confirmed
    if rank_52w is not None:
        if rank_52w >= 90:
            pts += 2.5
        elif rank_52w >= 70:
            pts += 1.5
        elif rank_52w >= 50:
            pts += 0.5
        elif rank_52w < 25:
            pts -= 2.0
        elif rank_52w < 40:
            pts -= 0.8

    # EMA alignment: all EMAs stacked up = sustained institutional trend
    if ema_alignment is not None:
        pts += (ema_alignment - 0.5) * 2.0  # range: -1 to +1

    # 3M return: strong outperformance = price confirming story
    if return_3m is not None:
        if return_3m > 0.30:
            pts += 1.5
        elif return_3m > 0.15:
            pts += 0.8
        elif return_3m > 0.05:
            pts += 0.3
        elif return_3m < -0.20:
            pts -= 2.0
        elif return_3m < -0.10:
            pts -= 1.0

    # 6M return adds conviction weight — sustained trend
    if return_6m is not None:
        if return_6m > 0.40:
            pts += 0.5
        elif return_6m < -0.20:
            pts -= 0.5

    score = _clamp(pts, 0.0, 10.0)
    if score >= 7.0:
        signal = "Confirming"
    elif score >= 4.0:
        signal = "Neutral"
    else:
        signal = "Diverging"
    return round(score, 1), signal


def compute_conviction_score(
    pillars: GrowthPillarScores,
    fund: Optional[StockFundamentals],
    growth_visibility: float,
    mps: float,
    market_validation: float = 50.0,
    market_engine: float = 50.0,
) -> float:
    """Portfolio Conviction Score (spec §15) — 0–100.

    Business Quality 25% + Growth Visibility 25% + MPS 20% + Valuation 10%
    + Execution 10% + Market Validation 5% + Market Engine (NMS/Phase/EGR) 5%.

    market_validation: 0–100 signal from score_market_validation() × 10.
    market_engine: 0–100 signal from score_market_engine() × 10 (D6).
    """
    biz_quality = _group_avg(
        pillars.earnings_visibility,
        pillars.margin_expansion,
        pillars.revenue_scalability,
        pillars.promoter_quality,
    ) * 10.0  # → 0–100

    valuation = pillars.valuation_comfort * 10.0
    execution = pillars.mgmt_execution * 10.0

    score = (
        0.25 * biz_quality
        + 0.25 * growth_visibility
        + 0.20 * mps
        + 0.10 * valuation
        + 0.10 * execution
        + 0.05 * market_validation
        + 0.05 * market_engine
    )
    return round(_clamp(score, 0.0, 100.0), 1)


def compute_thesis_health(
    conviction: float,
    growth_visibility: float,
    mps: float,
    pillars: GrowthPillarScores,
    fund: Optional[StockFundamentals],
    market_validation: float = 50.0,
    market_signal: str = "Neutral",
) -> tuple[float, str]:
    """D4 — Thesis Health 0–100 + label (Strong/Stable/Weakening/Broken).

    Combines conviction, growth visibility, MPS, balance sheet health,
    and market validation signal.

    Key design rule: "Weakening" / "Broken" labels REQUIRE at minimum two
    confirming negatives:
      1. Low fundamental scores (data-backed, not default)
      2. Market NOT confirming (Diverging signal)

    A stock at its 52W high with +30% 3M return is by definition NOT weakening —
    the market is the ultimate arbiter of thesis health.
    """
    bs_score = _score_balance_sheet(
        _fund_norm(fund, "debt_to_equity"),
        _fund_norm(fund, "roce"),
    ) * 10.0

    raw = (
        0.30 * conviction          # conviction is primary
        + 0.25 * growth_visibility  # growth case
        + 0.20 * mps               # scalability evidence
        + 0.10 * bs_score          # balance sheet quality
        + 0.15 * market_validation  # market confirmation (was missing!)
    )
    score = round(_clamp(raw, 0.0, 100.0), 1)

    if score >= 72:
        label = "Strong"
    elif score >= 57:
        label = "Stable"
    elif score >= 42:
        label = "Weakening"
    else:
        label = "Broken"

    # Guard 1 — data sparsity: insufficient data ≠ bad thesis
    auto_count = sum(
        1
        for k in ("revenue_scalability", "earnings_visibility",
                  "margin_expansion", "valuation_comfort")
        if pillars.is_observed(k)
    )
    has_fund = fund is not None and (fund.profit_growth is not None or fund.sales_growth is not None)
    data_sparse = not has_fund or auto_count < 2
    if data_sparse and label in ("Weakening", "Broken"):
        label = "Stable"

    # Guard 2 — market confirmation override: if market is strongly confirming
    # (Confirming signal + rank_52w near high), the thesis is NOT weakening.
    # This prevents the false "Weakening" for momentum stocks with strong results.
    if market_signal == "Confirming" and label == "Weakening":
        label = "Stable"  # market validates thesis — cannot say it's weakening

    # Guard 3 — market divergence + weak fundamentals = escalate severity
    if market_signal == "Diverging" and label == "Stable":
        # Both market AND fundamentals weak → downgrade label
        label = "Weakening"

    return score, label


def compute_capital_allocation_full(
    *,
    conviction: float,
    growth_visibility: float,
    mps: float,
    thesis_health: float,
    weight_pct: float,
    target_weight_pct: float,
    pillars: GrowthPillarScores,
    fund: Optional[StockFundamentals],
    allocation_tier: int = 2,
    market_signal: str = "Neutral",
    market_engine_signal: str = "Neutral",
    gv_coverage: Optional[float] = None,
    mps_coverage: Optional[float] = None,
) -> tuple[float, str, list[str]]:
    """D5/D6 — Full Capital Allocation Score.

    Spec §16: conviction + GV + MPS + valuation + weight gap + opportunity cost.
    D6: NMS/Phase/EGR market engine signal adjusts ACCUMULATE/CONSOLIDATE thresholds.

    ``gv_coverage`` / ``mps_coverage`` (0–1, observed-channel share): when given, the
    lower one must be >= ``min_coverage_for_accumulate`` for ACCUMULATE / CORE HOLD,
    else the recommendation is capped at HOLD ("low coverage"). None = gate skipped.
    """
    cfg = get_config()
    # Opportunity: how much below target is this holding?
    gap = max(0.0, target_weight_pct - weight_pct)
    gap_norm = _clamp(gap / max(target_weight_pct, 0.01) * 100.0, 0.0, 100.0)

    # Overweight penalty: holding double the target gets penalised
    overweight_penalty = 0.0
    if weight_pct > target_weight_pct * 2.0:
        overweight_penalty = 20.0
    elif weight_pct > target_weight_pct * 1.5:
        overweight_penalty = 10.0

    valuation_score = _clamp(pillars.valuation_comfort * 10.0, 0.0, 100.0)  # 0–100

    score = (
        0.25 * conviction
        + 0.20 * growth_visibility
        + 0.20 * mps
        + 0.15 * thesis_health
        + 0.15 * gap_norm
        + 0.05 * valuation_score
    ) - overweight_penalty

    score = round(_clamp(score, 0.0, 100.0), 1)

    # Decision matrix (tier-aware + market signal aware)
    reasons: list[str] = []

    # Thresholds scale by tier: Tier 1 stocks get benefit of the doubt
    # because they earned their position through conviction ranking.
    # All values come from pie_config (defaults identical to the former literals).
    def _tier_val(mapping: Mapping[Any, float], default: float) -> float:
        try:
            return float(mapping.get(allocation_tier, mapping.get(str(allocation_tier), default)))
        except (TypeError, ValueError):
            return default

    tier_accumulate_thesis  = _tier_val(cfg.tier_accumulate_thesis, 70.0)
    tier_consolidate_thesis = _tier_val(cfg.tier_consolidate_thesis, 48.0)
    tier_exit_threshold     = _tier_val(cfg.tier_exit_threshold, 45.0)
    # ADVISORY ONLY: no longer an ACCUMULATE gate (see pie_config.tier_score_accumulate).
    tier_score_advisory     = _tier_val(cfg.tier_score_accumulate, 62.0)

    market_boost = (
        cfg.market_boost if market_signal == "Confirming"
        else (-cfg.market_boost if market_signal == "Diverging" else 0.0)
    )

    # D6 — Market engine (NMS/Phase/EGR) adjusts decision thresholds
    shift = cfg.market_engine_threshold_shift
    if market_engine_signal == "Bullish":
        tier_accumulate_thesis = max(0.0, tier_accumulate_thesis - shift)
    elif market_engine_signal == "Bearish":
        tier_consolidate_thesis = tier_consolidate_thesis + shift

    # ACCUMULATE hard gates (provisional, see pie_config): the ONLY ACCUMULATE
    # conditions. The allocation score ranks eligible names but does not gate.
    accumulate_gates_ok = (
        growth_visibility >= cfg.accumulate_min_gv
        and mps >= cfg.accumulate_min_mps
        and thesis_health >= tier_accumulate_thesis
        and gap > cfg.accumulate_gap_score_pct
    )

    if accumulate_gates_ok:
        rec = "ACCUMULATE"
        reasons.append("Strong fundamentals + market confirming + below target weight" if market_signal == "Confirming"
                        else "Strong fundamentals + below target weight")
        if (score + market_boost) < tier_score_advisory:
            reasons.append(
                f"Allocation score {score + market_boost:.1f} below advisory floor "
                f"{tier_score_advisory:.0f} — ranking only, not a gate"
            )
    elif mps > cfg.core_hold_mps and thesis_health >= tier_accumulate_thesis and weight_pct >= target_weight_pct:
        rec = "CORE HOLD"
        reasons.append("High conviction at target weight — hold and compound")
    elif thesis_health < tier_exit_threshold and market_signal == "Diverging":
        rec = "EXIT WATCH"
        reasons.append("Thesis health low AND market diverging — monitor for exit signals")
    elif thesis_health < tier_consolidate_thesis and market_signal != "Confirming":
        rec = "CONSOLIDATE"
        reasons.append("Thesis weakening + market not confirming — review position size")
    elif weight_pct > target_weight_pct * cfg.overweight_mult_soft and market_signal != "Confirming":
        rec = "CONSOLIDATE"
        reasons.append("Significantly overweight vs target allocation")
    elif (score + market_boost) >= cfg.hold_score_floor:
        rec = "HOLD"
        reasons.append("Adequate conviction, within target range" + (" — market confirming thesis" if market_signal == "Confirming" else ""))
    else:
        rec = "HOLD"
        reasons.append("Neutral — accumulate manual research scores to improve signal quality")

    # Coverage gate: don't promote to ACCUMULATE / CORE HOLD on mostly-default inputs.
    covs = [c for c in (gv_coverage, mps_coverage) if c is not None]
    if covs and rec in ("ACCUMULATE", "CORE HOLD") and min(covs) < cfg.min_coverage_for_accumulate:
        reasons.append(
            f"low coverage ({min(covs) * 100:.0f}% of weighted inputs observed, "
            f"need {cfg.min_coverage_for_accumulate * 100:.0f}%) — capped at HOLD"
        )
        rec = "HOLD"

    return score, rec, reasons


def apply_accumulate_vetoes(
    rec: str,
    *,
    exit_state: Optional[str] = None,
    governance_triggered: bool = False,
    market_signal: Optional[str] = None,
    drawdown_52w_pct: Optional[float] = None,
) -> tuple[str, list[str]]:
    """Cap an ACCUMULATE at HOLD when a veto fires. Never upgrades any other state.

    Returns (recommendation, veto_reason_strings). Each veto is config-gated
    (``veto_on_exit_state`` / ``veto_on_governance`` / ``veto_on_divergence_drawdown``,
    ``veto_drawdown_pct``). Missing inputs (None) never trigger a veto.
    """
    if rec != "ACCUMULATE":
        return rec, []
    cfg = get_config()
    vetoes: list[str] = []
    if cfg.veto_on_exit_state and exit_state in ("Watch", "Approaching Exit"):
        vetoes.append(f"Exit-logic state '{exit_state}' — ACCUMULATE vetoed, capped at HOLD")
    if cfg.veto_on_governance and governance_triggered:
        vetoes.append("Governance concern (promoter selling / pledge) — governance review, capped at HOLD")
    if (
        cfg.veto_on_divergence_drawdown
        and market_signal == "Diverging"
        and drawdown_52w_pct is not None
        and drawdown_52w_pct > cfg.veto_drawdown_pct
    ):
        vetoes.append(
            f"Market validation Diverging with {drawdown_52w_pct:.1f}% drawdown from 52w high "
            f"(> {cfg.veto_drawdown_pct:.0f}%) — capped at HOLD"
        )
    if vetoes:
        return "HOLD", vetoes
    return rec, []


def compute_slot_efficiency(
    growth_visibility: float,
    conviction: float,
    weight_pct: float,
    target_weight_pct: float,
) -> float:
    """Slot efficiency = (GV × conviction × allocation_opportunity) / capital_occupied."""
    opp = _clamp(1.0 - weight_pct / max(target_weight_pct, 0.01), 0.0, 1.0)
    raw = growth_visibility * conviction * (1.0 + opp) / max(weight_pct, 0.5)
    return round(_clamp(raw / 1000.0 * 100.0, 0.0, 100.0), 1)


def compute_capital_allocation_lite(
    *,
    growth_visibility: float,
    mps: float,
    weight_pct: float,
    target_weight_pct: float,
) -> tuple[float, str]:
    """Backward-compat lite version used in D1 initial analysis."""
    opportunity = max(0.0, target_weight_pct - weight_pct)
    opp_norm = _clamp(opportunity / max(target_weight_pct, 0.01) * 100.0, 0.0, 100.0)
    score = round(0.45 * growth_visibility + 0.35 * mps + 0.20 * opp_norm, 1)
    if score >= 75 and opportunity > 1.0:
        rec = "ACCUMULATE"
    elif score >= 60:
        rec = "HOLD"
    elif weight_pct > target_weight_pct * 1.5:
        rec = "CONSOLIDATE"
    else:
        rec = "HOLD"
    return score, rec


def tier_from_score(score: float) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    return "Reject"


def pillar_confidence_note(pillars: GrowthPillarScores) -> list[str]:
    notes: list[str] = []
    d = pillars.as_dict()
    for key in ("order_book", "capex", "mgmt_execution", "moat", "industry_tailwind"):
        if not pillars.is_observed(key):
            notes.append(f"{key.replace('_', ' ').title()} uses neutral default (no manual input)")
    return notes
