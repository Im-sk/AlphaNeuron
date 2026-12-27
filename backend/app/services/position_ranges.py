"""Position target ranges — §37 portfolio optimization rules.

Recommends a RANGE (never a forced 10% single weight) per holding:
  Target 7–9%, Current 4.2%, ACCUMULATE

Does NOT edit portfolio_optimizer.py — imports analyze_portfolio read-only.
"""

from __future__ import annotations

import dataclasses
import math
from typing import Any, Mapping, Optional

from sqlalchemy.orm import Session

from .pie_config import PieConfig, get_config
from .portfolio_optimizer import analyze_portfolio
from .symbols import plain_symbol
from app.services.numeric import clamp

Action = str  # 'ACCUMULATE' | 'HOLD' | 'TRIM' | 'REDUCE'


_clamp = clamp


def _as_mapping(obj: Any) -> dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, Mapping):
        return dict(obj)
    if hasattr(obj, "model_dump"):
        try:
            return dict(obj.model_dump())
        except Exception:
            pass
    if hasattr(obj, "__dict__"):
        return {k: v for k, v in vars(obj).items() if not k.startswith("_")}
    out: dict[str, Any] = {}
    for key in (
        "symbol",
        "recommendation",
        "allocation_tier",
        "target_weight_pct",
        "weight_pct",
        "conviction_score",
        "mps",
        "growth_visibility",
        "thesis_health",
        "capital_allocation_score",
        "thesis_label",
    ):
        if hasattr(obj, key):
            out[key] = getattr(obj, key)
    return out


def _tier_center_pct(tier: int, target_holdings: int, cfg: PieConfig) -> float:
    """Center target weight for an allocation tier (matches optimizer §15 pools)."""
    n = max(1, int(target_holdings))
    tier_size = max(1, n // 3)
    remaining = max(1, n - tier_size * 2)
    if tier == 1:
        return round(cfg.tier1_pool_pct / tier_size, 2)
    if tier == 2:
        return round(cfg.tier2_pool_pct / tier_size, 2)
    return round(cfg.tier3_pool_pct / remaining, 2)


def _derive_action(
    *,
    current: float,
    low: float,
    high: float,
    optimizer_rec: Optional[str],
    cfg: PieConfig,
) -> tuple[Action, float, str]:
    """Map gap + existing optimizer recommendation → ACCUMULATE|HOLD|TRIM|REDUCE."""
    gap = round(current - ((low + high) / 2.0), 2)  # positive = overweight vs mid
    under_gap = round(low - current, 2)
    over_gap = round(current - high, 2)
    rec = (optimizer_rec or "").strip().upper()

    if rec == "EXIT WATCH":
        return (
            "REDUCE",
            over_gap if over_gap > 0 else round(current - low, 2),
            "Thesis on exit watch — reduce toward zero or replace capital",
        )
    if rec == "CONSOLIDATE":
        if current > high * cfg.reduce_overweight_mult or current > cfg.max_position_pct:
            return "REDUCE", over_gap, "Consolidate / severely oversized vs target range"
        return "TRIM", max(over_gap, 0.0), "Consolidate — trim toward target range"

    if current < low - 1e-9:
        return (
            "ACCUMULATE",
            under_gap,
            f"Below target range ({low:.1f}–{high:.1f}%); current {current:.1f}%",
        )
    if current > high + 1e-9:
        if current >= high * cfg.reduce_overweight_mult or current > cfg.max_position_pct:
            return (
                "REDUCE",
                over_gap,
                f"Well above target range ({low:.1f}–{high:.1f}%); current {current:.1f}%",
            )
        if over_gap >= cfg.trim_gap_pct:
            return (
                "TRIM",
                over_gap,
                f"Above target range ({low:.1f}–{high:.1f}%); current {current:.1f}%",
            )
    # Within range (or barely over)
    if rec == "ACCUMULATE" and current < (low + high) / 2.0:
        return (
            "ACCUMULATE",
            round(((low + high) / 2.0) - current, 2),
            f"In range but still room to mid-target; optimizer says ACCUMULATE",
        )
    return (
        "HOLD",
        0.0,
        f"Within target range ({low:.1f}–{high:.1f}%); current {current:.1f}%",
    )


def recommend_position_range(
    holding_state: Any,
    weight_pct: Optional[float] = None,
    score_inputs: Optional[Mapping[str, Any]] = None,
    config: Optional[PieConfig] = None,
    *,
    target_holdings: Optional[int] = None,
) -> dict[str, Any]:
    """Recommend a target weight RANGE for one holding.

    Parameters
    ----------
    holding_state :
        dict / pydantic / object with optional keys:
        symbol, recommendation, allocation_tier, target_weight_pct, weight_pct, …
    weight_pct :
        Current portfolio weight %. Falls back to holding_state.weight_pct.
    score_inputs :
        Optional conviction/mps/growth_visibility/thesis_health overrides.
    config :
        PieConfig; defaults to get_config().
    target_holdings :
        Override for tier-center math when target_weight_pct is absent.

    Returns
    -------
    dict with target_low_pct, target_high_pct, current_pct, action, gap_pct, rationale
    (+ symbol when available).
    """
    cfg = config or get_config()
    state = _as_mapping(holding_state)
    scores = dict(score_inputs or {})

    current = float(
        weight_pct
        if weight_pct is not None
        else state.get("weight_pct")
        if state.get("weight_pct") is not None
        else 0.0
    )
    current = round(current, 2)

    tier_raw = state.get("allocation_tier") or scores.get("allocation_tier") or 2
    try:
        tier = int(tier_raw)
    except (TypeError, ValueError):
        tier = 2
    if tier not in (1, 2, 3):
        tier = 2

    n = int(target_holdings or cfg.target_holdings)
    # Prefer optimizer's tiered target as center — never invent a forced 10%.
    center_raw = state.get("target_weight_pct")
    if center_raw is not None:
        try:
            center = float(center_raw)
        except (TypeError, ValueError):
            center = _tier_center_pct(tier, n, cfg)
    else:
        center = _tier_center_pct(tier, n, cfg)

    # Optimizer assigns exactly 0 to holdings beyond target_holdings: keep them at 0
    # instead of snapping up to the configured minimum position.
    outside_target = center_raw is not None and abs(center) < 1e-9
    if outside_target:
        result0: dict[str, Any] = {
            "target_low_pct": 0.0,
            "target_high_pct": 0.0,
            "current_pct": current,
            "action": "REDUCE",
            "gap_pct": round(current, 2),
            "rationale": "Outside target holdings — target weight 0%; reduce/exit or replace",
            "center_pct": 0.0,
            "allocation_tier": tier,
        }
        sym0 = state.get("symbol")
        if sym0:
            result0["symbol"] = plain_symbol(str(sym0))
        rec0 = state.get("recommendation") or scores.get("recommendation")
        if rec0:
            result0["optimizer_recommendation"] = str(rec0)
        return result0

    # Soft clamp center into [min, max] without snapping everything to max.
    center = _clamp(center, cfg.min_position_pct, cfg.max_position_pct)

    half = float(cfg.range_half_width_pct)
    mps = scores.get("mps", state.get("mps"))
    conviction = scores.get("conviction_score", state.get("conviction_score"))
    try:
        mps_f = float(mps) if mps is not None else None
    except (TypeError, ValueError):
        mps_f = None
    try:
        conv_f = float(conviction) if conviction is not None else None
    except (TypeError, ValueError):
        conv_f = None

    high_extra = 0.0
    if (mps_f is not None and mps_f >= cfg.high_conviction_mps) or (
        conv_f is not None and conv_f >= cfg.high_conviction_score
    ):
        # Allow a little more upside for high conviction — still <= max_position_pct.
        high_extra = float(cfg.high_conviction_extra_pct)

    low = round(center - half, 2)
    high = round(center + half + high_extra, 2)

    # Honor min/max; never force the high side up to max_position_pct.
    low = max(low, cfg.min_position_pct)
    high = min(high, cfg.max_position_pct)
    if low > high:
        # Degenerate (e.g. min almost equals max) — collapse to a point band.
        mid = _clamp(center, cfg.min_position_pct, cfg.max_position_pct)
        low = high = round(mid, 2)

    # Floor low so a tiny band still sits at least at min for meaningful positions
    # when center itself was below min (shouldn't happen after clamp, but safe).
    if low < cfg.min_position_pct:
        low = cfg.min_position_pct
    if high < low:
        high = low

    optimizer_rec = state.get("recommendation") or scores.get("recommendation")
    action, gap_pct, rationale = _derive_action(
        current=current,
        low=low,
        high=high,
        optimizer_rec=str(optimizer_rec) if optimizer_rec else None,
        cfg=cfg,
    )

    # Prefer signed gap relative to range for callers:
    # negative → underweight (need to add), positive → overweight.
    mid = (low + high) / 2.0
    signed_gap = round(current - mid, 2)

    result: dict[str, Any] = {
        "target_low_pct": round(low, 2),
        "target_high_pct": round(high, 2),
        "current_pct": current,
        "action": action,
        "gap_pct": signed_gap,
        "rationale": rationale,
        "center_pct": round(center, 2),
        "allocation_tier": tier,
    }
    sym = state.get("symbol")
    if sym:
        result["symbol"] = plain_symbol(str(sym))
    if optimizer_rec:
        result["optimizer_recommendation"] = str(optimizer_rec)
    return result


def portfolio_position_ranges(
    db: Session,
    accounts_param: Optional[str] = "all",
) -> dict[str, Any]:
    """Run analyze_portfolio (read-only persist=False) and attach ranges per holding."""
    cfg = get_config()
    analysis = analyze_portfolio(db, accounts_param, persist=False)
    _custom_cap = getattr(analysis, "max_position_pct", None)
    if isinstance(_custom_cap, (int, float)) and _custom_cap > 0:
        # the user's own cap (optimizer settings) overrides the config default
        cfg = dataclasses.replace(cfg, max_position_pct=float(_custom_cap))
    holdings = list(getattr(analysis, "holdings", None) or [])
    target_n = int(getattr(analysis, "target_holdings", None) or cfg.target_holdings)

    ranges: list[dict[str, Any]] = []
    for h in holdings:
        state = _as_mapping(h)
        ranges.append(
            recommend_position_range(
                state,
                weight_pct=state.get("weight_pct"),
                score_inputs={
                    "mps": state.get("mps"),
                    "conviction_score": state.get("conviction_score"),
                    "growth_visibility": state.get("growth_visibility"),
                    "thesis_health": state.get("thesis_health"),
                    "recommendation": state.get("recommendation"),
                    "allocation_tier": state.get("allocation_tier"),
                },
                config=cfg,
                target_holdings=target_n,
            )
        )

    # Sort: ACCUMULATE first (most underweight), then HOLD, TRIM, REDUCE
    order = {"ACCUMULATE": 0, "HOLD": 1, "TRIM": 2, "REDUCE": 3}
    ranges.sort(
        key=lambda r: (
            order.get(str(r.get("action")), 9),
            r.get("gap_pct") if r.get("action") == "ACCUMULATE" else 0,
            -(r.get("gap_pct") or 0) if r.get("action") in ("TRIM", "REDUCE") else 0,
            str(r.get("symbol") or ""),
        )
    )

    warnings = list(getattr(analysis, "warnings", None) or [])
    cap_msg = (
        f"target_holdings={target_n} x max_position_pct={cfg.max_position_pct:g}% "
        f"= {target_n * cfg.max_position_pct:g}% < 100% — cannot fully allocate; "
        f"need at least {math.ceil(100.0 / cfg.max_position_pct)} holdings"
    )
    if target_n * cfg.max_position_pct < 100.0 and not any(
        "cannot fully allocate" in w for w in warnings
    ):
        warnings.append(cap_msg)

    return {
        "account_scope": getattr(analysis, "account_scope", accounts_param or "all"),
        "target_holdings": target_n,
        "min_position_pct": cfg.min_position_pct,
        "max_position_pct": cfg.max_position_pct,
        "holdings_count": len(ranges),
        "items": ranges,
        "warnings": warnings,
        "as_of": getattr(analysis, "as_of", None),
    }
