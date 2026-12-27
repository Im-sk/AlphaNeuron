"""D3 — Unified score explainability + confidence + freshness.

Every major score returns pillars, WHAT CHANGED (from PortfolioScoreSnapshot
history), confidence with reason, and data freshness. Never raises — degrades
via ``data_gaps``.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    HoldingThesisState,
    InstitutionalMomentum,
    MultibaggerResearch,
    PortfolioScoreSnapshot,
    ReratingKpi,
    StockFundamentals,
    StockMomentum,
    StockUnifiedSnapshot,
)
from .pie_config import SCORE_RECALIBRATION_BOUNDARIES
from .growth_pillars import (
    GROWTH_VISIBILITY_WEIGHTS,
    MPS_WEIGHTS,
    NMS_MB_WEIGHTS,
    compute_growth_pillars,
    compute_growth_visibility,
    compute_mps,
    compute_nms_mb_score,
    pillar_confidence_note,
)
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

SCORE_TYPES = (
    "growth_visibility",
    "mps",
    "nms",
    "conviction",
    "capital_allocation",
    "fundamental_score",
    "momentum_score",
)

# Human labels for group / pillar keys
_LABELS: dict[str, str] = {
    "growth_runway": "Growth runway",
    "earnings_scalability": "Earnings scalability",
    "future_revenue_visibility": "Revenue visibility",
    "competitive_advantage": "Competitive advantage",
    "balance_sheet": "Cash / balance sheet",
    "valuation_vs_growth": "Valuation",
    "revenue_earnings": "Revenue & earnings",
    "industry_tam": "Industry / TAM",
    "capacity": "Capacity",
    "order_book_visibility": "Order book",
    "new_products": "New products",
    "customer_export": "Customer / export",
    "mgmt_execution": "Mgmt execution",
    "revenue_scalability": "Revenue scalability",
    "earnings_visibility": "Earnings visibility",
    "margin_expansion": "Margin expansion",
    "institutional_conviction": "Institutional conviction",
    "valuation_comfort": "Valuation comfort",
    "order_book": "Order book",
    "capex": "Capex",
    "moat": "Moat",
    "industry_tailwind": "Industry tailwind",
    "promoter_quality": "Promoter quality",
    "price_regime": "Price regime",
    "earnings_acceleration": "Earnings acceleration",
    "mcs": "Management confidence",
    "frgs": "FRGS",
    "egr_norm": "EGR",
    "narrative_crowding": "Narrative crowding",
    "historical_similarity": "Historical similarity",
    "business_quality": "Business quality",
    "growth_visibility": "Growth visibility",
    "mps": "MPS",
    "valuation": "Valuation",
    "execution": "Execution",
    "market_validation": "Market validation",
    "market_engine": "Market engine",
    "thesis_health": "Thesis health",
    "weight_gap": "Weight gap vs target",
    "quality": "Quality",
    "governance": "Governance",
    "growth": "Growth",
    "delivery": "Delivery",
    "rank_1m": "1M return rank",
    "rank_3m": "3M return rank",
    "rank_6m": "6M return rank",
    "rank_1y": "1Y return rank",
    "rank_rvol": "Relative volume rank",
    "rank_52w": "52W rank",
    "rank_ema": "EMA alignment rank",
    "rank_benchmark": "Benchmark relative",
    "rank_sector": "Sector relative",
    "price_momentum": "Price momentum",
    "institutional": "Institutional",
    "trend_volume": "Trend / volume",
}

NMS_PILLAR_WEIGHTS: dict[str, int] = {
    "price_regime": 25,
    "earnings_acceleration": 20,
    "mcs": 15,
    "frgs": 15,
    "egr_norm": 10,
    "narrative_crowding": 10,
    "historical_similarity": 5,
}

CONVICTION_WEIGHTS: dict[str, int] = {
    "business_quality": 25,
    "growth_visibility": 25,
    "mps": 20,
    "valuation": 10,
    "execution": 10,
    "market_validation": 5,
    "market_engine": 5,
}

CAPITAL_ALLOC_WEIGHTS: dict[str, int] = {
    "conviction": 25,
    "growth_visibility": 20,
    "mps": 20,
    "thesis_health": 15,
    "weight_gap": 15,
    "valuation": 5,
}

FUNDAMENTAL_WEIGHTS: dict[str, int] = {
    "quality": 35,
    "governance": 22,
    "growth": 18,
    "valuation": 15,
    "delivery": 10,
}

MOMENTUM_RANK_WEIGHTS: dict[str, int] = {
    "rank_1m": 12,
    "rank_3m": 22,
    "rank_6m": 22,
    "rank_1y": 16,
    "rank_rvol": 5,
    "rank_52w": 5,
    "rank_ema": 5,
    "rank_benchmark": 8,
    "rank_sector": 5,
}

# Freshness thresholds (calendar days)
_FRESH_DAYS = 3
_AGING_DAYS = 14


_plain = plain_symbol


def _label(key: str) -> str:
    return _LABELS.get(key, key.replace("_", " ").title())


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _days_since(dt: Optional[datetime], now: Optional[datetime] = None) -> Optional[int]:
    dt = _aware(dt)
    if dt is None:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0, (now - dt).days)


def _freshness_from_days(days: Optional[int]) -> tuple[str, Optional[int]]:
    if days is None:
        return "stale", None
    if days <= _FRESH_DAYS:
        return "fresh", days
    if days <= _AGING_DAYS:
        return "aging", days
    return "stale", days


def _iso(dt: Optional[datetime]) -> Optional[str]:
    dt = _aware(dt)
    return dt.isoformat() if dt else None


def _conf_band_from_float(v: Optional[float]) -> tuple[str, str]:
    if v is None:
        return "Low", "No confidence metric available"
    if v >= 0.75:
        return "High", f"Coverage {round(v * 100):.0f}%"
    if v >= 0.45:
        return "Medium", f"Coverage {round(v * 100):.0f}%"
    return "Low", f"Coverage {round(v * 100):.0f}%"


def _pillar_row(
    key: str,
    group_0_100: Optional[float],
    max_pts: int,
    note: Optional[str] = None,
) -> dict[str, Any]:
    """Convert a 0–100 group average into weighted points vs max (spec 23/25)."""
    if group_0_100 is None:
        score = None
    else:
        score = round(float(group_0_100) / 100.0 * max_pts, 1)
    return {
        "name": _label(key),
        "key": key,
        "score": score,
        "max": max_pts,
        "note": note,
    }


def _parse_sub_scores(raw: Optional[str]) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_history(db: Session, symbol: str, limit: int = 2) -> list[PortfolioScoreSnapshot]:
    return list(
        db.scalars(
            select(PortfolioScoreSnapshot)
            .where(PortfolioScoreSnapshot.symbol == symbol)
            .order_by(
                PortfolioScoreSnapshot.score_date.desc(),
                PortfolioScoreSnapshot.as_of.desc(),
            )
            .limit(limit)
        ).all()
    )


def _what_changed_from_groups(
    current_groups: dict[str, float],
    prior_groups: dict[str, float],
    *,
    since_date: Optional[date],
    prior_score: Optional[float],
    weights: Optional[dict[str, int]] = None,
    min_abs: float = 0.5,
) -> Optional[dict[str, Any]]:
    """Build WHAT CHANGED from two group dicts (0–100 or weighted points)."""
    if not prior_groups and not current_groups:
        return None
    items: list[dict[str, Any]] = []
    keys = sorted(set(current_groups) | set(prior_groups))
    net = 0.0
    for k in keys:
        cur = current_groups.get(k)
        pri = prior_groups.get(k)
        if cur is None or pri is None:
            continue
        # Prefer weighted contribution deltas when weights provided;
        # skip keys outside the weight map so unrelated groups don't pollute net.
        if weights is not None:
            if k not in weights:
                continue
            w = weights[k]
            c_pts = float(cur) / 100.0 * w
            p_pts = float(pri) / 100.0 * w
            delta = round(c_pts - p_pts, 1)
        else:
            delta = round(float(cur) - float(pri), 1)
        if abs(delta) < min_abs:
            continue
        items.append({"label": _label(k), "delta": delta})
        net += delta
    if not items and prior_score is None:
        return None
    items.sort(key=lambda x: -abs(x["delta"]))
    return {
        "items": items,
        "net": round(net, 1),
        "since_date": since_date.isoformat() if since_date else None,
        "prior_score": prior_score,
    }


def _what_changed_for_score_type(
    score_type: str,
    recent: list[PortfolioScoreSnapshot],
    score_field: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    if len(recent) < 2:
        return None
    cur, prior = recent[0], recent[1]
    if score_type in ("growth_visibility", "capital_allocation") and any(
        prior.score_date < b <= cur.score_date for b in SCORE_RECALIBRATION_BOUNDARIES
    ):
        return None  # the scoring rules changed in between: a difference would not be a real move
    cur_payload = _parse_sub_scores(cur.sub_scores_json)
    prior_payload = _parse_sub_scores(prior.sub_scores_json)

    prior_score_val: Optional[float] = None
    field = score_field
    if field and hasattr(cur, field):
        prior_score_val = getattr(prior, field, None)

    if score_type == "growth_visibility":
        return _what_changed_from_groups(
            cur_payload.get("growth_visibility_groups") or {},
            prior_payload.get("growth_visibility_groups") or {},
            since_date=prior.score_date,
            prior_score=prior.growth_visibility,
            weights=GROWTH_VISIBILITY_WEIGHTS,
        )
    if score_type == "mps":
        return _what_changed_from_groups(
            cur_payload.get("mps_groups") or {},
            prior_payload.get("mps_groups") or {},
            since_date=prior.score_date,
            prior_score=prior.mps,
            weights=MPS_WEIGHTS,
        )
    if score_type in ("nms", "conviction", "capital_allocation"):
        # NMS narrative / conviction / alloc: use raw pillar sub_scores deltas when present,
        # plus overall score delta as a single-item fallback.
        cur_sub = cur_payload.get("sub_scores") or {}
        prior_sub = prior_payload.get("sub_scores") or {}
        wc = _what_changed_from_groups(
            {k: float(v) * 10.0 for k, v in cur_sub.items() if isinstance(v, (int, float))},
            {k: float(v) * 10.0 for k, v in prior_sub.items() if isinstance(v, (int, float))},
            since_date=prior.score_date,
            prior_score=prior_score_val
            if prior_score_val is not None
            else (prior.nms_mb_score if score_type == "nms" else None),
            weights=None,
            min_abs=1.0,
        )
        if score_type == "capital_allocation":
            # Prefer capital_allocation_score top-level delta when groups empty
            if (wc is None or not wc["items"]) and prior.capital_allocation_score is not None and cur.capital_allocation_score is not None:
                delta = round(float(cur.capital_allocation_score) - float(prior.capital_allocation_score), 1)
                return {
                    "items": [{"label": "Capital allocation", "delta": delta}] if abs(delta) >= 0.5 else [],
                    "net": delta,
                    "since_date": prior.score_date.isoformat(),
                    "prior_score": prior.capital_allocation_score,
                }
        if score_type == "nms":
            if (wc is None or not wc["items"]) and prior.nms_mb_score is not None and cur.nms_mb_score is not None:
                # Narrative NMS may not be in snapshot — fall back to NMS-MB top-level
                delta = round(float(cur.nms_mb_score) - float(prior.nms_mb_score), 1)
                return {
                    "items": [{"label": "NMS-MB", "delta": delta}] if abs(delta) >= 0.5 else [],
                    "net": delta,
                    "since_date": prior.score_date.isoformat(),
                    "prior_score": prior.nms_mb_score,
                }
        return wc

    # fundamental / momentum: no sub_scores history — overall score if available
    return None


def _empty_payload(
    symbol: str,
    score_type: str,
    gaps: list[str],
) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "score_type": score_type,
        "score": None,
        "confidence": {"level": "Low", "reason": "Insufficient data"},
        "data_updated_at": None,
        "freshness": {"status": "stale", "days": None},
        "pillars": [],
        "what_changed": None,
        "data_gaps": gaps,
    }


def _explain_growth_visibility(
    db: Session,
    symbol: str,
    unified: Optional[StockUnifiedSnapshot],
    recent: list[PortfolioScoreSnapshot],
) -> dict[str, Any]:
    gaps: list[str] = []
    fund = db.get(StockFundamentals, symbol)
    inst = db.get(InstitutionalMomentum, symbol)
    manual = db.scalars(
        select(MultibaggerResearch).where(MultibaggerResearch.symbol == symbol)
    ).first()

    score: Optional[float] = None
    conf = "Low"
    conf_reason = "Limited fundamentals"
    pillars: list[dict[str, Any]] = []
    updated_at: Optional[datetime] = None

    try:
        pillars_raw = compute_growth_pillars(fund, inst, manual)
        gv, groups, gv_conf = compute_growth_visibility(pillars_raw, fund, manual)
        score = gv
        conf = gv_conf
        notes = pillar_confidence_note(pillars_raw)
        conf_reason = "; ".join(notes[:2]) if notes else f"Growth Visibility confidence {gv_conf}"
        for k, max_pts in GROWTH_VISIBILITY_WEIGHTS.items():
            pillars.append(_pillar_row(k, groups.get(k), max_pts))
        updated_at = (
            (unified.scores_updated_at if unified else None)
            or (fund.updated_at if fund else None)
            or (recent[0].as_of if recent else None)
        )
    except Exception as exc:
        logger.debug("gv recompute failed %s: %s", symbol, exc)
        gaps.append("live_recompute_failed")

    if score is None and recent:
        score = recent[0].growth_visibility
        conf = recent[0].confidence or conf
        conf_reason = f"From score snapshot ({recent[0].score_date})"
        payload = _parse_sub_scores(recent[0].sub_scores_json)
        groups = payload.get("growth_visibility_groups") or {}
        for k, max_pts in GROWTH_VISIBILITY_WEIGHTS.items():
            pillars.append(_pillar_row(k, groups.get(k), max_pts))
        updated_at = recent[0].as_of
        gaps.append("using_snapshot_fallback")
    elif score is None and unified and unified.growth_visibility is not None:
        score = unified.growth_visibility
        updated_at = unified.scores_updated_at or unified.snapshot_built_at
        gaps.append("no_pillar_breakdown_in_unified")
        conf_reason = "Unified snapshot only — pillar groups unavailable"

    if fund is None:
        gaps.append("missing_fundamentals")
    if manual is None:
        gaps.append("missing_multibagger_research")

    days = _days_since(updated_at)
    status, d = _freshness_from_days(days)
    wc = _what_changed_for_score_type("growth_visibility", recent)

    if score is None:
        gaps.append("score_unavailable")

    return {
        "symbol": symbol,
        "score_type": "growth_visibility",
        "score": score,
        "confidence": {"level": conf, "reason": conf_reason},
        "data_updated_at": _iso(updated_at),
        "freshness": {"status": status, "days": d},
        "pillars": pillars,
        "what_changed": wc,
        "data_gaps": gaps,
    }


def _explain_mps(
    db: Session,
    symbol: str,
    unified: Optional[StockUnifiedSnapshot],
    recent: list[PortfolioScoreSnapshot],
) -> dict[str, Any]:
    gaps: list[str] = []
    fund = db.get(StockFundamentals, symbol)
    inst = db.get(InstitutionalMomentum, symbol)
    manual = db.scalars(
        select(MultibaggerResearch).where(MultibaggerResearch.symbol == symbol)
    ).first()

    score: Optional[float] = None
    conf = "Low"
    conf_reason = "Limited fundamentals"
    pillars: list[dict[str, Any]] = []
    updated_at: Optional[datetime] = None

    try:
        pillars_raw = compute_growth_pillars(fund, inst, manual)
        mps, groups, _bands, mps_conf = compute_mps(pillars_raw, fund)
        score = mps
        conf = mps_conf
        notes = pillar_confidence_note(pillars_raw)
        conf_reason = "; ".join(notes[:2]) if notes else f"MPS confidence {mps_conf}"
        for k, max_pts in MPS_WEIGHTS.items():
            pillars.append(_pillar_row(k, groups.get(k), max_pts))
        updated_at = (
            (unified.scores_updated_at if unified else None)
            or (fund.updated_at if fund else None)
            or (recent[0].as_of if recent else None)
        )
    except Exception as exc:
        logger.debug("mps recompute failed %s: %s", symbol, exc)
        gaps.append("live_recompute_failed")

    if score is None and recent:
        score = recent[0].mps
        conf = recent[0].confidence or conf
        conf_reason = f"From score snapshot ({recent[0].score_date})"
        payload = _parse_sub_scores(recent[0].sub_scores_json)
        groups = payload.get("mps_groups") or {}
        for k, max_pts in MPS_WEIGHTS.items():
            pillars.append(_pillar_row(k, groups.get(k), max_pts))
        updated_at = recent[0].as_of
        gaps.append("using_snapshot_fallback")
    elif score is None and unified and unified.mps is not None:
        score = unified.mps
        updated_at = unified.scores_updated_at or unified.snapshot_built_at
        gaps.append("no_pillar_breakdown_in_unified")

    if fund is None:
        gaps.append("missing_fundamentals")
    if manual is None:
        gaps.append("missing_multibagger_research")

    days = _days_since(updated_at)
    status, d = _freshness_from_days(days)
    wc = _what_changed_for_score_type("mps", recent)

    if score is None:
        gaps.append("score_unavailable")

    return {
        "symbol": symbol,
        "score_type": "mps",
        "score": score,
        "confidence": {"level": conf, "reason": conf_reason},
        "data_updated_at": _iso(updated_at),
        "freshness": {"status": status, "days": d},
        "pillars": pillars,
        "what_changed": wc,
        "data_gaps": gaps,
    }


def _explain_nms(
    db: Session,
    symbol: str,
    unified: Optional[StockUnifiedSnapshot],
    recent: list[PortfolioScoreSnapshot],
) -> dict[str, Any]:
    """Narrative Momentum Score (rerating_kpi), not NMS-MB."""
    gaps: list[str] = []
    rk = db.get(ReratingKpi, symbol)
    score: Optional[float] = None
    conf = "Low"
    conf_reason = "No rerating KPI row"
    pillars: list[dict[str, Any]] = []
    updated_at: Optional[datetime] = None

    if rk is not None:
        score = rk.nms
        conf = rk.confidence or "Medium"
        conf_reason = f"Rerating confidence {conf}"
        if rk.phase_confidence:
            conf_reason += f"; phase {rk.phase_confidence}"
        updated_at = rk.computed_at
        values = {
            "price_regime": rk.price_regime,
            "earnings_acceleration": rk.earnings_acceleration,
            "mcs": rk.mcs,
            "frgs": rk.frgs,
            "egr_norm": rk.egr_norm,
            "narrative_crowding": rk.narrative_crowding,
            "historical_similarity": rk.historical_similarity,
        }
        for k, max_pts in NMS_PILLAR_WEIGHTS.items():
            pillars.append(_pillar_row(k, values.get(k), max_pts))
        if rk.frgs_confidence == "Low" or any(v is None for v in (rk.price_regime, rk.earnings_acceleration)):
            gaps.append("partial_nms_components")
    elif unified and unified.nms is not None:
        score = unified.nms
        updated_at = unified.scores_updated_at or unified.snapshot_built_at
        gaps.append("no_nms_pillar_breakdown")
        conf = "Medium"
        conf_reason = "Unified snapshot only"
    else:
        gaps.append("missing_rerating_kpi")

    # Secondary: NMS-MB pillars from live growth pillars when narrative NMS missing pillars
    if not pillars:
        try:
            fund = db.get(StockFundamentals, symbol)
            inst = db.get(InstitutionalMomentum, symbol)
            manual = db.scalars(
                select(MultibaggerResearch).where(MultibaggerResearch.symbol == symbol)
            ).first()
            pr = compute_growth_pillars(fund, inst, manual)
            nms_mb = compute_nms_mb_score(pr)
            if score is None and recent:
                score = recent[0].nms_mb_score
                gaps.append("using_nms_mb_as_proxy")
            d = pr.as_dict()
            for k, max_pts in NMS_MB_WEIGHTS.items():
                # sub-scores are 0–10 → scale to 0–100 group
                pillars.append(_pillar_row(k, d.get(k, 5.0) * 10.0, max_pts))
            if score is None:
                score = nms_mb
                gaps.append("narrative_nms_missing_showing_nms_mb")
        except Exception as exc:
            logger.debug("nms_mb fallback failed %s: %s", symbol, exc)
            gaps.append("nms_mb_fallback_failed")

    days = _days_since(updated_at)
    status, d = _freshness_from_days(days)
    wc = _what_changed_for_score_type("nms", recent, score_field="nms_mb_score")

    if score is None:
        gaps.append("score_unavailable")

    return {
        "symbol": symbol,
        "score_type": "nms",
        "score": score,
        "confidence": {"level": conf, "reason": conf_reason},
        "data_updated_at": _iso(updated_at),
        "freshness": {"status": status, "days": d},
        "pillars": pillars,
        "what_changed": wc,
        "data_gaps": gaps,
    }


def _explain_conviction(
    db: Session,
    symbol: str,
    unified: Optional[StockUnifiedSnapshot],
    recent: list[PortfolioScoreSnapshot],
) -> dict[str, Any]:
    gaps: list[str] = []
    thesis = db.scalars(
        select(HoldingThesisState)
        .where(HoldingThesisState.symbol == symbol)
        .order_by(HoldingThesisState.as_of.desc())
    ).first()
    fund = db.get(StockFundamentals, symbol)
    inst = db.get(InstitutionalMomentum, symbol)
    manual = db.scalars(
        select(MultibaggerResearch).where(MultibaggerResearch.symbol == symbol)
    ).first()
    rk = db.get(ReratingKpi, symbol)
    mom = db.get(StockMomentum, symbol)

    score: Optional[float] = None
    conf = "Medium"
    conf_reason = "Derived from conviction components"
    pillars: list[dict[str, Any]] = []
    updated_at: Optional[datetime] = None

    try:
        from .growth_pillars import (
            compute_conviction_score,
            score_market_engine,
            score_market_validation,
        )

        pr = compute_growth_pillars(fund, inst, manual)
        gv, _g, gv_conf = compute_growth_visibility(pr, fund, manual)
        mps, _m, _b, mps_conf = compute_mps(pr, fund)
        mv, _ = score_market_validation(
            mom.momentum_score if mom else None,
            mom.rank_52w if mom else None,
            mom.ema_alignment if mom else None,
            mom.return_3m if mom else None,
            mom.return_6m if mom else None,
        )
        me, _ = score_market_engine(
            nms=rk.nms if rk else None,
            phase_label=rk.phase_label if rk else None,
            egr_norm=rk.egr_norm if rk else None,
            egr_label=rk.egr_label if rk else None,
            frgs=rk.frgs if rk else None,
        )
        market_validation_100 = mv * 10.0
        market_engine_100 = me * 10.0
        score = compute_conviction_score(
            pr, fund, gv, mps,
            market_validation=market_validation_100,
            market_engine=market_engine_100,
        )
        biz_parts = [
            pr.earnings_visibility,
            pr.margin_expansion,
            pr.revenue_scalability,
            pr.promoter_quality,
        ]
        biz = (sum(biz_parts) / len(biz_parts)) * 10.0
        components = {
            "business_quality": biz,
            "growth_visibility": gv,
            "mps": mps,
            "valuation": pr.valuation_comfort * 10.0,
            "execution": pr.mgmt_execution * 10.0,
            "market_validation": market_validation_100,
            "market_engine": market_engine_100,
        }
        for k, max_pts in CONVICTION_WEIGHTS.items():
            pillars.append(_pillar_row(k, components.get(k), max_pts))
        conf_list = [gv_conf, mps_conf]
        if "Low" in conf_list:
            conf = "Low"
        elif conf_list.count("High") == len(conf_list):
            conf = "High"
        else:
            conf = "Medium"
        conf_reason = f"GV {gv_conf} / MPS {mps_conf}"
        updated_at = (
            (thesis.as_of if thesis else None)
            or (unified.scores_updated_at if unified else None)
            or (recent[0].as_of if recent else None)
        )
    except Exception as exc:
        logger.debug("conviction recompute failed %s: %s", symbol, exc)
        gaps.append("live_recompute_failed")

    if score is None:
        if thesis and thesis.conviction_score is not None:
            score = thesis.conviction_score
            updated_at = thesis.as_of
            gaps.append("using_thesis_state_only")
            conf_reason = "Holding thesis state (no live pillars)"
        elif unified and unified.conviction_score is not None:
            score = unified.conviction_score
            updated_at = unified.scores_updated_at or unified.snapshot_built_at
            gaps.append("using_unified_only")
        else:
            gaps.append("score_unavailable")

    if fund is None:
        gaps.append("missing_fundamentals")

    days = _days_since(updated_at)
    status, d = _freshness_from_days(days)
    wc = _what_changed_for_score_type("conviction", recent)

    return {
        "symbol": symbol,
        "score_type": "conviction",
        "score": score,
        "confidence": {"level": conf, "reason": conf_reason},
        "data_updated_at": _iso(updated_at),
        "freshness": {"status": status, "days": d},
        "pillars": pillars,
        "what_changed": wc,
        "data_gaps": gaps,
    }


def _explain_capital_allocation(
    db: Session,
    symbol: str,
    unified: Optional[StockUnifiedSnapshot],
    recent: list[PortfolioScoreSnapshot],
) -> dict[str, Any]:
    gaps: list[str] = []
    thesis = db.scalars(
        select(HoldingThesisState)
        .where(HoldingThesisState.symbol == symbol)
        .order_by(HoldingThesisState.as_of.desc())
    ).first()

    score: Optional[float] = None
    conf = "Medium"
    conf_reason = "From thesis / snapshot"
    pillars: list[dict[str, Any]] = []
    updated_at: Optional[datetime] = None

    if thesis and thesis.capital_allocation_score is not None:
        score = thesis.capital_allocation_score
        updated_at = thesis.as_of
        # Approximate component display from related fields (0–100)
        components = {
            "conviction": thesis.conviction_score,
            "growth_visibility": None,
            "mps": None,
            "thesis_health": thesis.thesis_health,
            "weight_gap": None,
            "valuation": None,
        }
        if recent:
            components["growth_visibility"] = recent[0].growth_visibility
            components["mps"] = recent[0].mps
            conf = recent[0].confidence or conf
        if unified:
            components["growth_visibility"] = components["growth_visibility"] or unified.growth_visibility
            components["mps"] = components["mps"] or unified.mps
        for k, max_pts in CAPITAL_ALLOC_WEIGHTS.items():
            pillars.append(_pillar_row(k, components.get(k), max_pts))
        conf_reason = f"Recommendation {thesis.recommendation or 'n/a'}; thesis {thesis.thesis_label or 'n/a'}"
        if components["weight_gap"] is None:
            gaps.append("weight_gap_not_reconstructed")
    elif recent and recent[0].capital_allocation_score is not None:
        score = recent[0].capital_allocation_score
        updated_at = recent[0].as_of
        conf = recent[0].confidence or conf
        conf_reason = f"Score snapshot {recent[0].score_date}"
        gaps.append("using_snapshot_only")
    else:
        gaps.append("score_unavailable")

    days = _days_since(updated_at)
    status, d = _freshness_from_days(days)
    wc = _what_changed_for_score_type("capital_allocation", recent, score_field="capital_allocation_score")

    return {
        "symbol": symbol,
        "score_type": "capital_allocation",
        "score": score,
        "confidence": {"level": conf, "reason": conf_reason},
        "data_updated_at": _iso(updated_at),
        "freshness": {"status": status, "days": d},
        "pillars": pillars,
        "what_changed": wc,
        "data_gaps": gaps,
    }


def _explain_fundamental_score(
    db: Session,
    symbol: str,
    unified: Optional[StockUnifiedSnapshot],
) -> dict[str, Any]:
    gaps: list[str] = []
    score: Optional[float] = None
    conf = "Low"
    conf_reason = "No fundamental score"
    pillars: list[dict[str, Any]] = []
    updated_at: Optional[datetime] = None

    try:
        from .fundamental_score import compute_fundamental_scores

        inst = db.get(InstitutionalMomentum, symbol)
        mom = db.get(StockMomentum, symbol)
        prom_4q = {}
        pledged = {}
        pledged_chg = {}
        if inst is not None:
            if getattr(inst, "promoter_cumulative_4q", None) is not None:
                prom_4q[symbol] = inst.promoter_cumulative_4q
            if getattr(inst, "pledged_pct", None) is not None:
                pledged[symbol] = inst.pledged_pct
            if getattr(inst, "pledged_change", None) is not None:
                pledged_chg[symbol] = inst.pledged_change
        ret_1y = {symbol: mom.return_1y} if mom and mom.return_1y is not None else {}
        price_override: dict[str, Optional[float]] = {}
        if unified and unified.last_price is not None:
            price_override[symbol] = unified.last_price

        results = compute_fundamental_scores(
            db,
            [symbol],
            promoter_cumulative_4q_by_symbol=prom_4q,
            pledged_pct_by_symbol=pledged,
            pledged_change_by_symbol=pledged_chg,
            return_1y_by_symbol=ret_1y,
            last_price_override=price_override,
        )
        res = results.get(symbol)
        if res and res.fundamental_score is not None:
            score = round(float(res.fundamental_score), 1)
            cov = float(res.data_coverage or 0.0)
            conf, conf_reason = _conf_band_from_float(cov)
            conf_reason = f"Pillar weight coverage {round(cov * 100):.0f}%"
            components = {
                "quality": res.quality_score,
                "governance": res.governance_score,
                "growth": res.growth_score,
                "valuation": res.valuation_score,
                "delivery": res.delivery_score,
            }
            for k, max_pts in FUNDAMENTAL_WEIGHTS.items():
                pillars.append(_pillar_row(k, components.get(k), max_pts))
            fund = db.get(StockFundamentals, symbol)
            updated_at = (
                (fund.updated_at if fund else None)
                or (unified.fundamentals_updated_at if unified else None)
                or (unified.scores_updated_at if unified else None)
            )
            if cov < 0.6:
                gaps.append("partial_fundamental_coverage")
        else:
            gaps.append("fundamental_score_null")
    except Exception as exc:
        logger.debug("fundamental explain failed %s: %s", symbol, exc)
        gaps.append("fundamental_compute_failed")

    if score is None and unified and unified.fundamental_score is not None:
        score = round(float(unified.fundamental_score), 1)
        updated_at = unified.fundamentals_updated_at or unified.scores_updated_at
        conf = "Medium"
        conf_reason = "Unified snapshot (no live pillar recompute)"
        gaps.append("using_unified_only")

    if score is None:
        gaps.append("score_unavailable")

    days = _days_since(updated_at)
    status, d = _freshness_from_days(days)

    return {
        "symbol": symbol,
        "score_type": "fundamental_score",
        "score": score,
        "confidence": {"level": conf, "reason": conf_reason},
        "data_updated_at": _iso(updated_at),
        "freshness": {"status": status, "days": d},
        "pillars": pillars,
        "what_changed": None,  # no PortfolioScoreSnapshot history for this type
        "data_gaps": gaps,
    }


def _explain_momentum_score(
    db: Session,
    symbol: str,
    unified: Optional[StockUnifiedSnapshot],
) -> dict[str, Any]:
    gaps: list[str] = []
    mom = db.get(StockMomentum, symbol)
    score: Optional[float] = None
    conf = "Low"
    conf_reason = "No momentum row"
    pillars: list[dict[str, Any]] = []
    updated_at: Optional[datetime] = None

    if mom is not None:
        score = mom.momentum_score
        level, reason = _conf_band_from_float(mom.confidence_score)
        conf, conf_reason = level, reason
        updated_at = mom.updated_at
        for k, max_pts in MOMENTUM_RANK_WEIGHTS.items():
            val = getattr(mom, k, None)
            pillars.append(_pillar_row(k, val, max_pts))
        if mom.confidence_score is not None and mom.confidence_score < 0.5:
            gaps.append("low_momentum_coverage")
        if mom.penalty_total and mom.penalty_total > 0:
            gaps.append(f"penalties_applied:{mom.penalty_total}")
    elif unified and unified.momentum_score is not None:
        score = unified.momentum_score
        updated_at = unified.scores_updated_at or unified.snapshot_built_at
        conf = "Medium"
        conf_reason = "Unified snapshot only"
        gaps.append("no_rank_breakdown")
    else:
        gaps.append("score_unavailable")

    days = _days_since(updated_at)
    status, d = _freshness_from_days(days)

    return {
        "symbol": symbol,
        "score_type": "momentum_score",
        "score": score,
        "confidence": {"level": conf, "reason": conf_reason},
        "data_updated_at": _iso(updated_at),
        "freshness": {"status": status, "days": d},
        "pillars": pillars,
        "what_changed": None,
        "data_gaps": gaps,
    }


_EXPLAINERS = {
    "growth_visibility": _explain_growth_visibility,
    "mps": _explain_mps,
    "nms": _explain_nms,
    "conviction": _explain_conviction,
    "capital_allocation": _explain_capital_allocation,
    "fundamental_score": lambda db, sym, uni, recent: _explain_fundamental_score(db, sym, uni),
    "momentum_score": lambda db, sym, uni, recent: _explain_momentum_score(db, sym, uni),
}


def explain_score(db: Session, symbol: str, score_type: str) -> dict[str, Any]:
    """Return explainability payload for one score type. Never raises."""
    try:
        sym = _plain(symbol)
        st = (score_type or "").strip().lower()
        if st not in SCORE_TYPES:
            return _empty_payload(
                sym,
                st or "unknown",
                [f"unknown_score_type:{score_type}", f"supported:{','.join(SCORE_TYPES)}"],
            )
        unified = db.get(StockUnifiedSnapshot, sym)
        recent = _load_history(db, sym, limit=2)
        fn = _EXPLAINERS[st]
        if st in ("fundamental_score", "momentum_score"):
            return fn(db, sym, unified, recent)  # type: ignore[misc]
        return fn(db, sym, unified, recent)  # type: ignore[misc]
    except Exception as exc:
        logger.exception("explain_score failed for %s/%s", symbol, score_type)
        return _empty_payload(
            _plain(symbol),
            (score_type or "").strip().lower() or "unknown",
            [f"internal_error:{type(exc).__name__}"],
        )


def explain_all_scores(db: Session, symbol: str) -> dict[str, Any]:
    """Explain every supported score type for a symbol. Never raises."""
    try:
        sym = _plain(symbol)
        scores: dict[str, Any] = {}
        for st in SCORE_TYPES:
            scores[st] = explain_score(db, sym, st)
        available = [st for st, p in scores.items() if p.get("score") is not None]
        return {
            "symbol": sym,
            "available": available,
            "scores": scores,
        }
    except Exception as exc:
        logger.exception("explain_all_scores failed for %s", symbol)
        return {
            "symbol": _plain(symbol),
            "available": [],
            "scores": {},
            "data_gaps": [f"internal_error:{type(exc).__name__}"],
        }
