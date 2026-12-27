"""Portfolio Optimizer — D1–D10 (no OHLC required).

Engines: Fundamental → Growth → Multibagger → Portfolio → Decision.
Market Engine (Phase/NMS/EGR) wired in D6 once OHLC available.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings as app_config
from ..models import (
    HoldingThesisState,
    MultibaggerResearch,
    PortfolioOptimizerSettings,
    PortfolioScoreSnapshot,
    ReratingKpi,
    StateTransition,
    StockFundamentals,
    StockMomentum,
    InstitutionalMomentum,
)
from ..schemas.common import (
    PortfolioOptimizerAnalysis,
    PortfolioOptimizerHoldingScore,
)
from .growth_pillars import (
    DEFAULT_MANUAL_SCORE,
    compute_capital_allocation_full,
    compute_capital_allocation_lite,
    compute_conviction_score,
    compute_growth_pillars,
    compute_growth_visibility_detailed,
    compute_legacy_multibagger_score_from_inst,
    compute_mps_detailed,
    compute_nms_mb_score,
    apply_accumulate_vetoes,
    compute_slot_efficiency,
    compute_thesis_health,
    pillar_confidence_note,
    score_market_engine,
    score_market_validation,
    tier_from_score,
)
from . import decision_history as _decision_history  # noqa: F401 — register DecisionHistory on Base.metadata
from .multibagger_service import _load_fund_map, _load_inst_map, _load_price_map
from .pie_config import COVERAGE_NOTE_BELOW, SCORE_VERSION, get_config
from .portfolio import compute_summary
from .symbols import plain_symbol

# Position limits come from pie_config (single source of truth, shared with position_ranges.py). They used to be
# hardcoded here (15 holdings / 10% cap) while position_ranges read the config, so two screens could disagree.
def _default_target_holdings() -> int:
    return int(get_config().target_holdings)


def _max_position_pct() -> float:
    return float(get_config().max_position_pct)


def __getattr__(name: str):  # backwards-compatible module constants, always read live from the config
    if name == "DEFAULT_TARGET_HOLDINGS":
        return _default_target_holdings()
    if name == "_MAX_POSITION_PCT":
        return _max_position_pct()
    raise AttributeError(name)


def _account_scope(accounts_param: Optional[str]) -> str:
    return (accounts_param or "all").strip().lower() or "all"


# ── Settings ─────────────────────────────────────────────────────────────────

def get_settings(db: Session, accounts_param: Optional[str] = "all") -> PortfolioOptimizerSettings:
    scope = _account_scope(accounts_param)
    row = db.scalars(
        select(PortfolioOptimizerSettings).where(
            PortfolioOptimizerSettings.account_scope == scope
        )
    ).first()
    if row is None:
        row = PortfolioOptimizerSettings(
            account_scope=scope,
            target_holdings=_default_target_holdings(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def effective_max_position_pct(settings: Optional[PortfolioOptimizerSettings]) -> float:
    """Your own cap if you set one, otherwise the pie_config default."""
    custom = getattr(settings, "max_position_pct", None) if settings is not None else None
    return float(custom) if custom else _max_position_pct()


def update_settings(
    db: Session,
    *,
    accounts_param: Optional[str] = "all",
    target_holdings: Optional[int] = None,
    max_position_pct: Optional[float] = None,
    reset_max_position_pct: bool = False,
) -> PortfolioOptimizerSettings:
    row = get_settings(db, accounts_param)
    if target_holdings is not None:
        row.target_holdings = max(1, min(200, int(target_holdings)))
    if reset_max_position_pct:
        row.max_position_pct = None
    elif max_position_pct is not None:
        row.max_position_pct = max(2.0, min(100.0, float(max_position_pct)))
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return row


# ── Data maps ─────────────────────────────────────────────────────────────────

def _load_momentum_map(db: Session, symbols: list[str]) -> dict[str, StockMomentum]:
    if not symbols:
        return {}
    rows = db.scalars(
        select(StockMomentum).where(StockMomentum.symbol.in_(symbols))
    ).all()
    return {r.symbol.upper(): r for r in rows}


def _load_research_map(db: Session, symbols: list[str]) -> dict[str, MultibaggerResearch]:
    if not symbols:
        return {}
    rows = db.scalars(
        select(MultibaggerResearch).where(MultibaggerResearch.symbol.in_(symbols))
    ).all()
    return {r.symbol.upper(): r for r in rows}


def _load_rerating_map(db: Session, symbols: list[str]) -> dict[str, ReratingKpi]:
    """D6 — Load rerating_kpi rows for the given symbols."""
    if not symbols:
        return {}
    rows = db.scalars(
        select(ReratingKpi).where(ReratingKpi.symbol.in_(symbols))
    ).all()
    return {r.symbol.upper(): r for r in rows}


AUTO_DATA_NOTE_PREFIX = "Based on automatic data only"


def _drawdown_52w_pct(momentum: Optional[StockMomentum]) -> Optional[float]:
    """Drawdown % from the 52w high. distance_from_52w_high is a 0–1 ratio (last/high)."""
    if momentum is None:
        return None
    dist = getattr(momentum, "distance_from_52w_high", None)
    if dist is not None:
        try:
            return round((1.0 - float(dist)) * 100.0, 2)
        except (TypeError, ValueError):
            pass
    dd = getattr(momentum, "drawdown_from_52w_high", None)
    try:
        return None if dd is None else round(float(dd), 2)
    except (TypeError, ValueError):
        return None


def _momentum_class(momentum: Optional[StockMomentum]) -> Optional[str]:
    if momentum is None or momentum.momentum_score is None:
        return None
    try:
        from .momentum import _classify

        return _classify(momentum.momentum_score)
    except Exception:  # noqa: BLE001
        return None


def _exit_veto_inputs(
    db: Session,
    symbol: str,
    scope: str,
    log_ctx: Optional[dict[str, dict[str, Any]]] = None,
) -> tuple[Optional[str], bool]:
    """(exit_state, governance_triggered) from exit_logic; (None, False) on any failure.

    Imported lazily: exit_logic imports this module at load time.
    """
    try:
        from . import exit_logic

        shared = log_ctx.setdefault("__shared__", {}) if log_ctx is not None else {}
        if "rmap" not in shared:
            shared["rmap"] = exit_logic._replacement_set(db, scope, [])
        res = exit_logic.evaluate_symbol_exit(
            db, symbol, accounts_param=scope, replacement_map=shared["rmap"]
        )
        state = res.get("exit_state")
        gov = any(
            (sig or {}).get("name") == "governance_concern"
            for sig in (res.get("signals_triggered") or [])
        )
        return state, gov
    except Exception:  # noqa: BLE001 — a veto lookup must never block scoring
        return None, False


# ── Per-holding scoring ───────────────────────────────────────────────────────

def _score_holding(
    symbol: str,
    *,
    weight_pct: float,
    target_weight_pct: float,
    fund: Optional[StockFundamentals],
    inst: Optional[InstitutionalMomentum],
    manual: Optional[MultibaggerResearch],
    momentum: Optional[StockMomentum] = None,
    rerating: Optional[ReratingKpi] = None,
    allocation_tier: int = 2,
    db: Optional[Session] = None,
    scope: str = "all",
    log_ctx: Optional[dict[str, dict[str, Any]]] = None,
) -> PortfolioOptimizerHoldingScore:
    plain = plain_symbol(symbol)

    # Market validation: wire price momentum into conviction + thesis
    mv_score, mv_signal = score_market_validation(
        momentum_score=momentum.momentum_score if momentum else None,
        rank_52w=momentum.rank_52w if momentum else None,
        ema_alignment=momentum.ema_alignment if momentum else None,
        return_3m=momentum.return_3m if momentum else None,
        return_6m=momentum.return_6m if momentum else None,
    )
    market_validation_100 = mv_score * 10.0  # scale to 0–100 for conviction

    # D6 — Market engine: NMS/Phase/EGR rerating signal
    me_score, me_signal = score_market_engine(
        nms=rerating.nms if rerating else None,
        phase_label=rerating.phase_label if rerating else None,
        egr_norm=rerating.egr_norm if rerating else None,
        egr_label=rerating.egr_label if rerating else None,
        frgs=rerating.frgs if rerating else None,
    )
    market_engine_100 = me_score * 10.0  # scale to 0–100 for conviction

    pillars = compute_growth_pillars(fund, inst, manual)
    gv_res = compute_growth_visibility_detailed(pillars, fund, manual)
    gv, gv_groups, gv_conf = gv_res.score, gv_res.groups, gv_res.confidence
    mps_res, mps_bands = compute_mps_detailed(pillars, fund)
    mps, mps_groups, mps_conf = mps_res.score, mps_res.groups, mps_res.confidence
    nms_mb = compute_nms_mb_score(pillars)
    legacy = compute_legacy_multibagger_score_from_inst(pillars, inst)
    conviction = compute_conviction_score(
        pillars, fund, gv, mps,
        market_validation=market_validation_100,
        market_engine=market_engine_100,
    )
    thesis_health, thesis_label = compute_thesis_health(
        conviction, gv, mps, pillars, fund,
        market_validation=market_validation_100,
        market_signal=mv_signal,
    )
    alloc, rec, reasons = compute_capital_allocation_full(
        conviction=conviction,
        growth_visibility=gv,
        mps=mps,
        thesis_health=thesis_health,
        weight_pct=weight_pct,
        target_weight_pct=target_weight_pct,
        pillars=pillars,
        fund=fund,
        allocation_tier=allocation_tier,
        market_signal=mv_signal,
        market_engine_signal=me_signal,
        gv_coverage=gv_res.coverage,
        mps_coverage=mps_res.coverage,
    )
    # ── ACCUMULATE vetoes: after gate evaluation, before the promotion clamp ──
    rec_raw = rec
    exit_state: Optional[str] = None
    governance = False
    drawdown_pct = _drawdown_52w_pct(momentum)
    if rec == "ACCUMULATE" and db is not None:
        exit_state, governance = _exit_veto_inputs(db, plain, scope, log_ctx)
    rec, veto_reasons = apply_accumulate_vetoes(
        rec,
        exit_state=exit_state,
        governance_triggered=governance,
        market_signal=mv_signal,
        drawdown_52w_pct=drawdown_pct,
    )
    if veto_reasons:
        reasons = list(reasons) + veto_reasons
    slot_eff = compute_slot_efficiency(gv, conviction, weight_pct, target_weight_pct)
    notes = pillar_confidence_note(pillars)
    notes.extend(veto_reasons)
    if rec == "ACCUMULATE" and gv_res.coverage < COVERAGE_NOTE_BELOW:
        notes.append(f"{AUTO_DATA_NOTE_PREFIX} (GV coverage {gv_res.coverage_pct:.0f}%)")
    # Coverage is attached as notes (not sub_scores/groups: those feed 0–10 pillar
    # delta explanations, and the response schema is owned elsewhere).
    notes.append(f"Growth visibility coverage: {gv_res.coverage_pct:.0f}% of weighted inputs observed")
    notes.append(f"MPS coverage: {mps_res.coverage_pct:.0f}% of weighted inputs observed")

    conf_list = [gv_conf, mps_conf]
    if "Low" in conf_list:
        conf = "Low"
    elif conf_list.count("High") == len(conf_list):
        conf = "High"
    else:
        conf = "Medium"

    if log_ctx is not None:
        log_ctx.setdefault(plain, {}).update({
            "gv_coverage": gv_res.coverage,
            "mps_coverage": mps_res.coverage,
            "observed_channels": sorted(
                k for k in pillars.as_dict() if pillars.is_observed(k)
            ),
            "rec_raw": rec_raw,
            "rec_after_vetoes": rec,
            "veto_reasons": veto_reasons,
            "momentum_classification": _momentum_class(momentum),
            "market_validation": mv_signal,
            "exit_state": exit_state,
            "drawdown_52w_pct": drawdown_pct,
        })

    return PortfolioOptimizerHoldingScore(
        symbol=plain,
        weight_pct=round(weight_pct, 2),
        target_weight_pct=round(target_weight_pct, 2),
        conviction_score=conviction,
        growth_visibility=gv,
        growth_visibility_confidence=gv_conf,
        mps=mps,
        mps_confidence=mps_conf,
        nms_mb_score=nms_mb,
        multibagger_score_legacy=legacy,
        thesis_health=thesis_health,
        thesis_label=thesis_label,
        capital_allocation_score=alloc,
        recommendation=rec,
        recommendation_reasons=reasons,
        slot_efficiency=slot_eff,
        tier=tier_from_score(nms_mb),
        potential_3x_pct=mps_bands.get("potential_3x_pct"),
        potential_5x_pct=mps_bands.get("potential_5x_pct"),
        potential_10x_pct=mps_bands.get("potential_10x_pct"),
        sub_scores=pillars.as_dict(),
        growth_visibility_groups=gv_groups,
        mps_groups=mps_groups,
        confidence=conf,
        data_notes=notes,
    )


# ── State transition detection ────────────────────────────────────────────────

_STATE_ORDER = ["EXIT WATCH", "CONSOLIDATE", "HOLD", "CORE HOLD", "ACCUMULATE"]


def _clamp_state_step(prior: Optional[str], wanted: str) -> tuple[str, Optional[str]]:
    """Limit PROMOTIONS to one step on ``_STATE_ORDER`` (ordered worst -> best).

    Deterioration is immediate: any move toward a worse state (incl. EXIT WATCH)
    is returned unclamped. Returns (recommendation, clamp_reason_or_None).
    """
    if not prior or prior not in _STATE_ORDER or wanted not in _STATE_ORDER:
        return wanted, None
    pi = _STATE_ORDER.index(prior)
    wi = _STATE_ORDER.index(wanted)
    if wi <= pi or wi - pi <= 1:
        return wanted, None
    clamped = _STATE_ORDER[pi + 1]
    return clamped, f"Clamped: promotion limited to one step — wanted {wanted}, moved to {clamped}"


def _prior_score_gv_mps(
    db: Session, scope: str, symbol: str, before: date
) -> tuple[Optional[float], Optional[float]]:
    """Most recent PortfolioScoreSnapshot before ``before`` → (growth_visibility, mps)."""
    snap = db.scalars(
        select(PortfolioScoreSnapshot)
        .where(
            PortfolioScoreSnapshot.account_scope == scope,
            PortfolioScoreSnapshot.symbol == symbol,
            PortfolioScoreSnapshot.score_date < before,
        )
        .order_by(PortfolioScoreSnapshot.score_date.desc())
    ).first()
    if snap is None:
        return None, None
    return snap.growth_visibility, snap.mps


def _gv_mps_reason_lines(
    old_gv: Optional[float],
    new_gv: float,
    old_mps: Optional[float],
    new_mps: float,
) -> list[str]:
    """Compare against real prior GV/MPS; emit improvement and deterioration (>5 pts)."""
    lines: list[str] = []
    if old_gv is not None:
        delta_gv = new_gv - old_gv
        if delta_gv > 5:
            lines.append(f"Growth visibility improved ({new_gv:.0f})")
        elif delta_gv < -5:
            lines.append(f"Growth visibility fell {abs(delta_gv):.0f} pts")
    if old_mps is not None:
        delta_mps = new_mps - old_mps
        if delta_mps > 5:
            lines.append(f"MPS improved ({new_mps:.0f})")
        elif delta_mps < -5:
            lines.append(f"MPS fell {abs(delta_mps):.0f} pts")
    return lines


def _delete_decision_history_for_day(
    db: Session, scope: str, symbol: str, decision_date: date
) -> None:
    """Remove DecisionHistory rows for (scope, symbol, date) — oscillation unwind."""
    try:
        from ..models_decisions import DecisionHistory

        db.flush()  # ensure prior upserts are queryable (SessionLocal uses autoflush=False)
        rows = db.scalars(
            select(DecisionHistory).where(
                DecisionHistory.account_scope == scope,
                DecisionHistory.symbol == symbol,
                DecisionHistory.decision_date == decision_date,
            )
        ).all()
        for row in rows:
            db.delete(row)
        db.flush()
    except Exception:
        pass


def _upsert_decision_history_for_transition(db: Session, transition: StateTransition) -> None:
    """Create or update DecisionHistory to match ``transition`` (same-day safe).

    ``record_decision`` already upserts by transition id, but does not always
    refresh previous_state/new_state on same-day to_state edits — patch those
    here without editing decision_history.py.
    """
    try:
        from ..models_decisions import DecisionHistory
        from .decision_history import record_decision

        db.flush()  # ensure transition.id
        row = record_decision(db, transition, commit=False)
        if row is not None:
            row.previous_state = transition.from_state
            row.new_state = transition.to_state
            row.gv_before = transition.gv_before
            row.gv_after = transition.gv_after
            row.mps_before = transition.mps_before
            row.mps_after = transition.mps_after
            row.alloc_before = transition.alloc_before
            row.alloc_after = transition.alloc_after
            db.flush()
            return

        # Fallback if record_decision returned None: upsert by transition id / day.
        existing = None
        if transition.id is not None:
            existing = db.scalars(
                select(DecisionHistory).where(
                    DecisionHistory.state_transition_id == transition.id
                )
            ).first()
        if existing is None:
            existing = db.scalars(
                select(DecisionHistory)
                .where(
                    DecisionHistory.account_scope == transition.account_scope,
                    DecisionHistory.symbol == transition.symbol,
                    DecisionHistory.decision_date == transition.transition_date,
                )
                .order_by(DecisionHistory.id.desc())
            ).first()
        if existing is not None:
            existing.state_transition_id = transition.id or existing.state_transition_id
            existing.previous_state = transition.from_state
            existing.new_state = transition.to_state
            existing.gv_before = transition.gv_before
            existing.gv_after = transition.gv_after
            existing.mps_before = transition.mps_before
            existing.mps_after = transition.mps_after
            existing.alloc_before = transition.alloc_before
            existing.alloc_after = transition.alloc_after
            if transition.reasons_json:
                existing.reason = transition.reasons_json
        else:
            db.add(
                DecisionHistory(
                    state_transition_id=transition.id,
                    account_scope=transition.account_scope,
                    symbol=transition.symbol,
                    previous_state=transition.from_state,
                    new_state=transition.to_state,
                    decision_date=transition.transition_date,
                    reason=(
                        ", ".join(json.loads(transition.reasons_json))
                        if transition.reasons_json
                        else None
                    ),
                    gv_before=transition.gv_before,
                    gv_after=transition.gv_after,
                    mps_before=transition.mps_before,
                    mps_after=transition.mps_after,
                    alloc_before=transition.alloc_before,
                    alloc_after=transition.alloc_after,
                )
            )
        db.flush()
    except Exception:
        pass


def _apply_stepwise_clamps(
    db: Session,
    scope: str,
    scored: list[PortfolioOptimizerHoldingScore],
) -> dict[str, str]:
    """Clamp each holding's PROMOTION to ≤1 step per DAY (never demotions).

    The reference is the state the holding had at the START of today, so opening the panel several times in a day
    cannot walk a stock up several steps. Mutates ``scored`` in place. Returns symbol → clamp reason for transition recording.
    """
    prior_rows = db.scalars(
        select(HoldingThesisState).where(HoldingThesisState.account_scope == scope)
    ).all()
    prior_map = {r.symbol: r.recommendation for r in prior_rows}
    # Already changed today? Then the saved state is today's; measure from the state before today's first change.
    for t in db.scalars(
        select(StateTransition).where(
            StateTransition.account_scope == scope, StateTransition.transition_date == date.today()
        ).order_by(StateTransition.id.desc())
    ).all():
        if t.from_state:
            prior_map[t.symbol] = t.from_state  # ascending wins: the earliest row of the day is applied last
    clamp_notes: dict[str, str] = {}
    for h in scored:
        wanted = h.recommendation or "HOLD"
        clamped, note = _clamp_state_step(prior_map.get(h.symbol), wanted)
        if note:
            h.recommendation = clamped
            reasons = list(h.recommendation_reasons or [])
            reasons.append(note)
            h.recommendation_reasons = reasons
            if clamped != "ACCUMULATE":  # coverage note only rides on ACCUMULATE
                h.data_notes = [
                    n for n in (h.data_notes or []) if not n.startswith(AUTO_DATA_NOTE_PREFIX)
                ]
            clamp_notes[h.symbol] = note
    return clamp_notes


def _detect_and_record_transition(
    db: Session,
    scope: str,
    symbol: str,
    new_rec: str,
    new_alloc: float,
    new_gv: float,
    new_mps: float,
    *,
    extra_reasons: Optional[list[str]] = None,
) -> Optional[dict]:
    """Compare new recommendation against stored state; record transition if changed.

    Oscillation guard: if a transition for this symbol was already recorded TODAY
    and the new recommendation matches the state it had BEFORE today's transition
    (i.e. it's flipping back), we delete today's transition and record nothing —
    net effect on the day is zero change, don't pollute the timeline.

    Same-day from_state semantics: when updating today's row in place, keep the
    original ``from_state`` (state before today's first change). Do NOT replace it
    with the intermediate ``HoldingThesisState.recommendation``. Returned dict and
    DecisionHistory both use that preserved from_state.

    Example: OLECTRA starts as EXIT WATCH → first analysis → CONSOLIDATE (recorded).
             Second analysis → EXIT WATCH again → net zero → delete today's entry.
    """
    today = date.today()
    prior = db.scalars(
        select(HoldingThesisState).where(
            HoldingThesisState.account_scope == scope,
            HoldingThesisState.symbol == symbol,
        )
    ).first()

    old_rec = prior.recommendation if prior else None
    if old_rec == new_rec:
        return None  # no change

    prior_gv, prior_mps = _prior_score_gv_mps(db, scope, symbol, today)

    # Oscillation guard: check if there's already a transition recorded today
    todays_transition = db.scalars(
        select(StateTransition).where(
            StateTransition.account_scope == scope,
            StateTransition.symbol == symbol,
            StateTransition.transition_date == today,
        ).order_by(StateTransition.id.desc())
    ).first()

    if todays_transition is not None:
        if new_rec == todays_transition.from_state:
            # Flipped back to where it started today → net zero, delete today's record
            _delete_decision_history_for_day(db, scope, symbol, today)
            db.delete(todays_transition)
            db.flush()
            # Restore HoldingThesisState to the original state (before today's oscillation)
            if prior:
                prior.recommendation = new_rec
            return None
        else:
            # New state is different from both old and today's transition — update today's record.
            # Keep from_state = state BEFORE today's first change (do not set to intermediate).
            reasons_list = _gv_mps_reason_lines(prior_gv, new_gv, prior_mps, new_mps)
            if extra_reasons:
                reasons_list.extend(extra_reasons)
            if not reasons_list:
                reasons_list.append("State updated within same session")
            todays_transition.to_state = new_rec
            todays_transition.alloc_after = new_alloc
            todays_transition.gv_after = new_gv
            todays_transition.mps_after = new_mps
            todays_transition.reasons_json = json.dumps(reasons_list)
            # Preserve original gv_before/mps_before; fill if missing from prior snapshot
            if todays_transition.gv_before is None and prior_gv is not None:
                todays_transition.gv_before = prior_gv
            if todays_transition.mps_before is None and prior_mps is not None:
                todays_transition.mps_before = prior_mps
            _upsert_decision_history_for_transition(db, todays_transition)
            return {
                "symbol": symbol,
                "from_state": todays_transition.from_state,
                "to_state": new_rec,
                "date": today.isoformat(),
                "reasons": reasons_list,
            }

    reasons_list: list[str] = []
    if prior:
        reasons_list.extend(_gv_mps_reason_lines(prior_gv, new_gv, prior_mps, new_mps))
    else:
        reasons_list.append("First recorded state")
    if extra_reasons:
        reasons_list.extend(extra_reasons)

    transition = StateTransition(
        account_scope=scope,
        symbol=symbol,
        transition_date=today,
        from_state=old_rec,
        to_state=new_rec,
        reasons_json=json.dumps(reasons_list),
        gv_before=prior_gv,
        gv_after=new_gv,
        mps_before=prior_mps,
        mps_after=new_mps,
        alloc_before=prior.capital_allocation_score if prior else None,
        alloc_after=new_alloc,
    )
    db.add(transition)
    # §28 Decision History — best-effort; never break optimizer persist path.
    _upsert_decision_history_for_transition(db, transition)
    return {
        "symbol": symbol,
        "from_state": old_rec,
        "to_state": new_rec,
        "date": today.isoformat(),
        "reasons": reasons_list,
    }


def get_recent_transitions(
    db: Session,
    accounts_param: Optional[str] = "all",
    limit: int = 20,
) -> list[dict]:
    """Return the most recent state transitions, deduplicated per symbol per day.

    When a stock makes multiple transitions on the same day (e.g. A→B then B→A
    from repeated analysis runs), only the LATEST one is shown — which reflects
    the actual current state from the final analysis pass.
    """
    scope = _account_scope(accounts_param)
    # Fetch more rows than limit so deduplication doesn't thin the result below limit
    rows = db.scalars(
        select(StateTransition)
        .where(StateTransition.account_scope == scope)
        .order_by(StateTransition.transition_date.desc(), StateTransition.id.desc())
        .limit(limit * 5)
    ).all()

    # Deduplicate: per (symbol, date), keep only the row with the highest id (latest)
    seen: set[tuple[str, str]] = set()
    deduped = []
    for r in rows:
        key = (r.symbol, r.transition_date.isoformat())
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)
        if len(deduped) >= limit:
            break

    result = []
    for r in deduped:
        reasons = []
        if r.reasons_json:
            try:
                reasons = json.loads(r.reasons_json)
            except Exception:
                pass
        from .decision_history import drop_gv_lines, recalibration_crossed

        recal = recalibration_crossed(db, scope, r.symbol, r.transition_date)
        if recal:
            reasons = [x for x in reasons if drop_gv_lines(str(x))]
        result.append({
            "recalibrated_on": recal.isoformat() if recal else None,
            "symbol": r.symbol,
            "from_state": r.from_state,
            "to_state": r.to_state,
            "date": r.transition_date.isoformat(),
            "reasons": reasons,
            "gv_before": None if recal else r.gv_before,
            "gv_after": None if recal else r.gv_after,
            "mps_before": r.mps_before,
            "mps_after": r.mps_after,
            "alloc_before": r.alloc_before,
            "alloc_after": r.alloc_after,
        })
    return result


# ── Replacement queue ─────────────────────────────────────────────────────────

def compute_replacement_queue(
    scored: list[PortfolioOptimizerHoldingScore],
    target_holdings: int,
) -> list[dict]:
    """D9 — Bottom holdings by conviction vs median — potential consolidation candidates."""
    if len(scored) <= target_holdings:
        return []
    sorted_by_alloc = sorted(scored, key=lambda s: s.capital_allocation_score or 0.0)
    excess = len(scored) - target_holdings
    weakest = sorted_by_alloc[:min(excess + 2, 5)]
    median_alloc = sorted_by_alloc[len(scored) // 2].capital_allocation_score or 0
    result = []
    for h in weakest:
        gap = round((median_alloc - (h.capital_allocation_score or 0)), 1)
        result.append({
            "symbol": h.symbol,
            "capital_allocation_score": h.capital_allocation_score,
            "thesis_health": h.thesis_health,
            "thesis_label": h.thesis_label,
            "weight_pct": h.weight_pct,
            "gap_to_median": gap,
            "note": (
                "Below median conviction — potential consolidation candidate"
                if gap > 10
                else "Monitor — near median conviction"
            ),
        })
    return result


# ── Portfolio overlap + thematic concentration ────────────────────────────────

def compute_portfolio_overlap(
    scored: list[PortfolioOptimizerHoldingScore],
    sector_map: dict[str, Optional[str]],
    total_value: float,
    holding_values: dict[str, float],
) -> list[dict]:
    """D10 — Group holdings by sector; flag multiple competing for same capital."""
    sector_groups: dict[str, list[PortfolioOptimizerHoldingScore]] = defaultdict(list)
    for h in scored:
        sector = sector_map.get(h.symbol) or "Uncategorized"
        sector_groups[sector].append(h)

    result = []
    for sector, holdings in sorted(sector_groups.items(), key=lambda x: -len(x[1])):
        sector_weight = sum(holding_values.get(h.symbol, 0) for h in holdings) / max(total_value, 1) * 100
        avg_alloc = sum(h.capital_allocation_score or 0 for h in holdings) / len(holdings)
        competing = len(holdings) > 2 and sector not in ("Uncategorized",)
        result.append({
            "sector": sector,
            "count": len(holdings),
            "weight_pct": round(sector_weight, 1),
            "avg_capital_allocation": round(avg_alloc, 1),
            "symbols": [h.symbol for h in sorted(holdings, key=lambda x: -(x.capital_allocation_score or 0))],
            "flag": "Multiple holdings competing for same capital" if competing and len(holdings) >= 3 else None,
        })
    return result


# ── Persistence ───────────────────────────────────────────────────────────────

def _persist_all(
    db: Session,
    scope: str,
    scored: list[PortfolioOptimizerHoldingScore],
    clamp_notes: Optional[dict[str, str]] = None,
    log_ctx: Optional[dict[str, dict[str, Any]]] = None,
) -> list[dict]:
    today = date.today()
    transitions = []
    clamp_notes = clamp_notes or {}
    for h in scored:
        # Score snapshot
        payload = json.dumps({
            "sub_scores": h.sub_scores,
            "growth_visibility_groups": h.growth_visibility_groups,
            "mps_groups": h.mps_groups,
        })
        existing = db.scalars(
            select(PortfolioScoreSnapshot).where(
                PortfolioScoreSnapshot.account_scope == scope,
                PortfolioScoreSnapshot.symbol == h.symbol,
                PortfolioScoreSnapshot.score_date == today,
            )
        ).first()
        if existing:
            existing.growth_visibility = h.growth_visibility
            existing.mps = h.mps
            existing.nms_mb_score = h.nms_mb_score
            existing.capital_allocation_score = h.capital_allocation_score
            existing.sub_scores_json = payload
            existing.confidence = h.confidence
            existing.as_of = datetime.now(timezone.utc)
        else:
            db.add(PortfolioScoreSnapshot(
                account_scope=scope,
                symbol=h.symbol,
                score_date=today,
                growth_visibility=h.growth_visibility,
                mps=h.mps,
                nms_mb_score=h.nms_mb_score,
                capital_allocation_score=h.capital_allocation_score,
                sub_scores_json=payload,
                confidence=h.confidence,
                as_of=datetime.now(timezone.utc),
            ))

        # Thesis state + transition detection
        extra = [clamp_notes[h.symbol]] if h.symbol in clamp_notes else None
        t = _detect_and_record_transition(
            db, scope, h.symbol,
            h.recommendation or "HOLD",
            h.capital_allocation_score or 0,
            h.growth_visibility or 0,
            h.mps or 0,
            extra_reasons=extra,
        )
        if t:
            transitions.append(t)

        # Upsert latest thesis state
        prior_state = db.scalars(
            select(HoldingThesisState).where(
                HoldingThesisState.account_scope == scope,
                HoldingThesisState.symbol == h.symbol,
            )
        ).first()
        if prior_state:
            prior_state.thesis_health = h.thesis_health
            prior_state.thesis_label = h.thesis_label
            prior_state.conviction_score = h.conviction_score
            prior_state.capital_allocation_score = h.capital_allocation_score
            prior_state.recommendation = h.recommendation
            prior_state.slot_efficiency = h.slot_efficiency
            prior_state.score_date = today
            prior_state.as_of = datetime.now(timezone.utc)
        else:
            db.add(HoldingThesisState(
                account_scope=scope,
                symbol=h.symbol,
                thesis_health=h.thesis_health,
                thesis_label=h.thesis_label,
                conviction_score=h.conviction_score,
                capital_allocation_score=h.capital_allocation_score,
                recommendation=h.recommendation,
                slot_efficiency=h.slot_efficiency,
                score_date=today,
            ))

    db.commit()
    _write_recommendation_log(db, scope, scored, log_ctx)
    return transitions


def _write_recommendation_log(
    db: Session,
    scope: str,
    scored: list[PortfolioOptimizerHoldingScore],
    log_ctx: Optional[dict[str, dict[str, Any]]],
) -> None:
    """Best-effort daily recommendation_log upsert; never raises."""
    try:
        from .recommendation_log import log_recommendations

        ranges: dict[str, dict[str, Any]] = {}
        try:
            from .position_ranges import recommend_position_range  # lazy: imports this module

            for h in scored:
                st = h.model_dump() if hasattr(h, "model_dump") else dict(h)
                ranges[h.symbol] = recommend_position_range(
                    st, weight_pct=h.weight_pct,
                    score_inputs={
                        "mps": h.mps, "conviction_score": h.conviction_score,
                        "growth_visibility": h.growth_visibility,
                        "thesis_health": h.thesis_health,
                        "recommendation": h.recommendation,
                        "allocation_tier": h.allocation_tier,
                    },
                )
        except Exception:  # noqa: BLE001
            ranges = {}
        ctx = log_ctx or {}
        payload = []
        for h in scored:
            c = ctx.get(h.symbol, {})
            r = ranges.get(h.symbol, {})
            payload.append({
                "symbol": h.symbol,
                "score_version": SCORE_VERSION,
                "growth_visibility": h.growth_visibility,
                "mps": h.mps,
                "gv_coverage": c.get("gv_coverage"),
                "mps_coverage": c.get("mps_coverage"),
                "observed_channels": c.get("observed_channels"),
                "conviction": h.conviction_score,
                "thesis_health": h.thesis_health,
                "allocation_score": h.capital_allocation_score,
                "gap_pct": r.get("gap_pct"),
                "weight_pct": h.weight_pct,
                "target_low": r.get("target_low_pct"),
                "target_high": r.get("target_high_pct"),
                "rec_raw": c.get("rec_raw"),
                "rec_after_vetoes": c.get("rec_after_vetoes"),
                "rec_final": h.recommendation,
                "veto_reasons": c.get("veto_reasons"),
                "momentum_classification": c.get("momentum_classification"),
                "market_validation": c.get("market_validation"),
                "exit_state": c.get("exit_state"),
                "drawdown_52w_pct": c.get("drawdown_52w_pct"),
                "close_price": c.get("close_price"),
                "sector": c.get("sector"),
            })
        log_recommendations(db, scope, payload)
    except Exception:  # noqa: BLE001
        pass


def get_score_history(
    db: Session,
    symbol: str,
    accounts_param: Optional[str] = "all",
    limit: int = 90,
) -> list[dict]:
    scope = _account_scope(accounts_param)
    rows = db.scalars(
        select(PortfolioScoreSnapshot)
        .where(
            PortfolioScoreSnapshot.account_scope == scope,
            PortfolioScoreSnapshot.symbol == symbol.upper(),
        )
        .order_by(PortfolioScoreSnapshot.score_date.desc())
        .limit(limit)
    ).all()
    return [
        {
            "date": r.score_date.isoformat(),
            "growth_visibility": r.growth_visibility,
            "mps": r.mps,
            "nms_mb_score": r.nms_mb_score,
            "capital_allocation_score": r.capital_allocation_score,
            "confidence": r.confidence,
        }
        for r in rows
    ]


# ── Main analysis ─────────────────────────────────────────────────────────────

def analyze_portfolio(
    db: Session,
    accounts_param: Optional[str] = "all",
    *,
    persist: bool = True,
) -> PortfolioOptimizerAnalysis:
    scope = _account_scope(accounts_param)
    settings = get_settings(db, accounts_param)
    summary = compute_summary(db, accounts_param or "all")

    cap_pct = effective_max_position_pct(settings)
    if not summary.holdings:
        return PortfolioOptimizerAnalysis(
            account_scope=scope,
            target_holdings=settings.target_holdings,
            max_position_pct=cap_pct,
            holdings_count=0,
            invested=summary.invested,
            current_value=summary.current_value,
            total_pnl=summary.total_pnl,
            total_pnl_pct=summary.total_pnl_pct,
            holdings=[],
            next_rupee_queue=[],
            replacement_queue=[],
            sector_overlap=[],
            recent_transitions=[],
            as_of=summary.as_of,
            warnings=["No portfolio holdings — connect Kite and sync holdings."],
        )

    symbols = [h.symbol for h in summary.holdings]
    fund_map = _load_fund_map(db, symbols)
    inst_map = _load_inst_map(db, symbols)
    research_map = _load_research_map(db, symbols)
    price_map = _load_price_map(db, symbols)
    momentum_map = _load_momentum_map(db, symbols)
    rerating_map = _load_rerating_map(db, symbols)

    total_value = summary.current_value or 0.0
    n = max(1, settings.target_holdings)

    # Build sector map and holding values
    sector_map: dict[str, Optional[str]] = {}
    holding_values: dict[str, float] = {}
    for h in summary.holdings:
        plain = plain_symbol(h.symbol)
        sector_map[plain] = h.sector
        holding_values[plain] = h.current_value or 0.0

    # First pass: score with equal targets to get initial conviction ranking
    flat_target = 100.0 / n
    scored_initial: list[PortfolioOptimizerHoldingScore] = []
    for h in summary.holdings:
        plain = plain_symbol(h.symbol)
        cv = h.current_value or 0.0
        w_pct = (cv / total_value * 100.0) if total_value > 0 else 0.0
        fund = fund_map.get(plain) or fund_map.get(f"{plain}.NS")
        inst = inst_map.get(plain) or inst_map.get(f"{plain}.NS")
        manual = research_map.get(plain)
        mom = momentum_map.get(plain) or momentum_map.get(f"{plain}.NS")
        rerate = rerating_map.get(plain) or rerating_map.get(f"{plain}.NS")
        scored_initial.append(_score_holding(
            plain, weight_pct=w_pct, target_weight_pct=flat_target,
            fund=fund, inst=inst, manual=manual, momentum=mom, rerating=rerate,
        ))

    # ── Tiered allocation (spec §15) ──────────────────────────────────────────
    # Split holdings into 3 tiers by conviction. Target weights:
    #   Tier 1 (top 1/3 by conviction) → 40% of portfolio  (highest priority)
    #   Tier 2 (mid 1/3)               → 35%
    #   Tier 3 (bottom 1/3)            → 25%
    #
    # Dynamic for any target n:
    #   n=15: T1=5 stocks @8%, T2=5 @7%, T3=5 @5%
    #   n=20: T1=7 stocks @5.7%, T2=7 @5.0%, T3=6 @4.2%
    #   n=10: T1=4 stocks @10%, T2=3 @11.7%, T3=3 @8.3%
    # ──────────────────────────────────────────────────────────────────────────
    scored_initial.sort(key=lambda x: x.conviction_score or 0.0, reverse=True)
    _cfg = get_config()
    tier_size = max(1, n // 3)
    remaining_count = max(1, n - tier_size * 2)

    def _tier_num(rank: int) -> int:
        """1 = top, 2 = mid, 3 = bottom — based on 0-based conviction rank."""
        if rank < tier_size:
            return 1
        if rank < tier_size * 2:
            return 2
        return 3

    def _tiered_target(rank: int) -> float:
        """Target weight % for a holding at 0-based conviction rank.

        Only the top ``n`` (= target_holdings) receive tier pool weights; excess
        holdings get 0 (consolidation). Each target is capped at the configured max position (pie_config)
        without renormalising the pool.
        """
        if rank >= n:
            return 0.0
        tier = _tier_num(rank)
        if tier == 1:
            raw = round(_cfg.tier1_pool_pct / tier_size, 2)
        elif tier == 2:
            raw = round(_cfg.tier2_pool_pct / tier_size, 2)
        else:
            raw = round(_cfg.tier3_pool_pct / remaining_count, 2)
        return min(raw, cap_pct)

    # Second pass: re-score with tiered targets and store tier number
    scored: list[PortfolioOptimizerHoldingScore] = []
    log_ctx: dict[str, dict[str, Any]] = {}
    tier_assignment: dict[str, int] = {}
    for rank, s in enumerate(scored_initial):
        h = next((hh for hh in summary.holdings
                  if plain_symbol(hh.symbol) == s.symbol), None)
        if h is None:
            scored.append(s)
            continue
        cv = h.current_value or 0.0
        w_pct = (cv / total_value * 100.0) if total_value > 0 else 0.0
        fund = fund_map.get(s.symbol) or fund_map.get(f"{s.symbol}.NS")
        inst = inst_map.get(s.symbol) or inst_map.get(f"{s.symbol}.NS")
        manual = research_map.get(s.symbol)
        mom = momentum_map.get(s.symbol) or momentum_map.get(f"{s.symbol}.NS")
        rerate = rerating_map.get(s.symbol) or rerating_map.get(f"{s.symbol}.NS")
        target = _tiered_target(rank)
        tier_num = _tier_num(rank)
        tier_assignment[s.symbol] = tier_num
        holding = _score_holding(
            s.symbol, weight_pct=w_pct, target_weight_pct=target,
            fund=fund, inst=inst, manual=manual, momentum=mom, rerating=rerate,
            allocation_tier=tier_num,
            db=db, scope=scope, log_ctx=log_ctx,
        )
        log_ctx.setdefault(s.symbol, {}).update(
            {"close_price": h.last_price, "sector": h.sector}
        )
        holding.allocation_tier = tier_num
        scored.append(holding)

    # Final sort: Tier 1 first → Tier 2 → Tier 3.
    # Within each tier: sorted by Capital Allocation Score DESC so the most
    # actionable (highest conviction + most underweight) appear at the top.
    scored.sort(key=lambda x: (
        tier_assignment.get(x.symbol, 3),       # tier ascending (1 before 2 before 3)
        -(x.capital_allocation_score or 0.0),   # score descending within tier
    ))

    # Stepwise clamp: promotions move at most one _STATE_ORDER step; demotions are immediate.
    # Applied here so displayed + persisted recommendation both use the clamped value.
    clamp_notes = _apply_stepwise_clamps(db, scope, scored)

    # D8 — "Next ₹1" queue (top 10 by capital allocation)
    next_rupee_queue = [
        {
            "rank": i + 1,
            "symbol": s.symbol,
            "capital_allocation_score": s.capital_allocation_score,
            "conviction_score": s.conviction_score,
            "recommendation": s.recommendation,
            "reasons": s.recommendation_reasons,
            "weight_pct": s.weight_pct,
            "target_weight_pct": s.target_weight_pct,
            "growth_visibility": s.growth_visibility,
            "mps": s.mps,
            "thesis_health": s.thesis_health,
            "thesis_label": s.thesis_label,
        }
        for i, s in enumerate(scored[:10])
    ]

    # D9 — replacement queue
    replacement_queue = compute_replacement_queue(scored, settings.target_holdings)

    # D10 — sector overlap
    sector_overlap = compute_portfolio_overlap(scored, sector_map, total_value, holding_values)

    # Transitions (persisted below)
    transitions: list[dict] = []
    if persist and scored:
        transitions = _persist_all(
            db, scope, scored, clamp_notes=clamp_notes, log_ctx=log_ctx
        )

    recent_transitions = get_recent_transitions(db, accounts_param, limit=15)

    # Portfolio-level aggregates
    def _avg(vals: list[Optional[float]]) -> Optional[float]:
        good = [v for v in vals if v is not None]
        return round(sum(good) / len(good), 1) if good else None

    warnings: list[str] = []
    _cap = cap_pct
    if settings.target_holdings * _cap < 100.0:
        warnings.append(
            f"target_holdings={settings.target_holdings} x max position {_cap:g}% "
            f"= {settings.target_holdings * _cap:g}% < 100% — cannot fully allocate; "
            f"need at least {math.ceil(100.0 / _cap)} holdings."
        )
    if len(scored) > settings.target_holdings:
        warnings.append(
            f"{len(scored)} holdings vs target {settings.target_holdings} — "
            f"{len(scored) - settings.target_holdings} potential consolidation candidate(s)."
        )
    low_conf = sum(1 for s in scored if s.confidence == "Low")
    if low_conf > 0:
        warnings.append(
            f"{low_conf} holding(s) Low confidence — enter manual scores in Multibagger Research CRM to improve."
        )
    if not app_config.screener_api_enabled:
        warnings.append(
            "Screener API pending (blocked on office network) — using Yahoo fundamentals. "
            "Set SCREENER_API_ENABLED=true in .env from personal Mac / VPN for richer growth data."
        )

    return PortfolioOptimizerAnalysis(
        account_scope=scope,
        target_holdings=settings.target_holdings,
        max_position_pct=cap_pct,
        holdings_count=len(scored),
        invested=summary.invested,
        current_value=summary.current_value,
        total_pnl=summary.total_pnl,
        total_pnl_pct=summary.total_pnl_pct,
        portfolio_growth_visibility=_avg([s.growth_visibility for s in scored]),
        portfolio_mps=_avg([s.mps for s in scored]),
        portfolio_conviction=_avg([s.conviction_score for s in scored]),
        portfolio_thesis_health=_avg([s.thesis_health for s in scored]),
        holdings=scored,
        next_rupee_queue=next_rupee_queue,
        replacement_queue=replacement_queue,
        sector_overlap=sector_overlap,
        recent_transitions=recent_transitions,
        new_transitions=transitions,
        as_of=summary.as_of,
        warnings=warnings,
    )
