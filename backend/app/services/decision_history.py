"""§28 Decision History + §23 Thesis Change Log.

Persists an enriched record whenever a StateTransition is created, and can
backfill from existing ``state_transitions`` rows. Thesis lines are derived
from ``PortfolioScoreSnapshot.sub_scores_json`` deltas around the change date.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import PortfolioScoreSnapshot, StateTransition, StockResultsCalendar
from ..models_decisions import DecisionHistory  # noqa: F401 — register with Base.metadata
from .pie_config import SCORE_RECALIBRATION_BOUNDARIES

logger = logging.getLogger(__name__)

# Results within this window of the transition date count as the trigger.
_RESULTS_RECENT_DAYS = 45

# Absolute delta on 0–100 group scores (or 0–10 pillars×10) to emit a thesis line.
_GROUP_DELTA_THRESHOLD = 5.0
_PILLAR_DELTA_THRESHOLD = 0.8  # on 0–10 scale

# Human labels for growth_visibility_groups / mps_groups / sub_scores keys.
_GROUP_LABELS: dict[str, str] = {
    "revenue_earnings": "Growth visibility",
    "industry_tam": "Industry TAM",
    "capacity": "Capacity",
    "order_book_visibility": "Order book",
    "new_products": "New products",
    "customer_export": "Export mix",
    "mgmt_execution": "Mgmt execution",
    "competitive_advantage": "Competitive advantage",
    "growth_runway": "Growth runway",
    "earnings_scalability": "Earnings acceleration",
    "earnings_quality": "Earnings quality",
    "future_revenue_visibility": "Future revenue visibility",
    "valuation_vs_growth": "Valuation vs growth",
    "balance_sheet": "Balance sheet",
}

_PILLAR_LABELS: dict[str, str] = {
    "revenue_scalability": "Revenue scalability",
    "earnings_visibility": "Earnings acceleration",
    "margin_expansion": "Margin expansion",
    "institutional_conviction": "Institutional conviction",
    "valuation_comfort": "Valuation comfort",
    "mgmt_execution": "Mgmt execution",
    "order_book": "Order book",
    "capex": "Debt/capex",
    "moat": "Moat",
    "industry_tailwind": "Industry tailwind",
    "promoter_quality": "Promoter quality",
}


def _account_scope(accounts_param: Optional[str]) -> str:
    return (accounts_param or "all").strip().lower() or "all"


def _net(before: Optional[float], after: Optional[float]) -> Optional[float]:
    if before is None or after is None:
        return None
    return round(float(after) - float(before), 2)


def _score_block(
    before: Optional[float], after: Optional[float]
) -> dict[str, Optional[float]]:
    return {
        "before": round(float(before), 2) if before is not None else None,
        "after": round(float(after), 2) if after is not None else None,
        "net": _net(before, after),
    }


def build_score_changes(
    gv_before: Optional[float],
    gv_after: Optional[float],
    mps_before: Optional[float],
    mps_after: Optional[float],
    alloc_before: Optional[float],
    alloc_after: Optional[float],
) -> dict[str, dict[str, Optional[float]]]:
    return {
        "gv": _score_block(gv_before, gv_after),
        "mps": _score_block(mps_before, mps_after),
        "capital_allocation": _score_block(alloc_before, alloc_after),
    }


def infer_trigger(
    db: Session,
    symbol: str,
    decision_date: date,
    gv_before: Optional[float],
    gv_after: Optional[float],
    mps_before: Optional[float],
    mps_after: Optional[float],
) -> str:
    """Prefer results quarter when recent; else score change / price move."""
    cal = db.get(StockResultsCalendar, symbol.upper())
    if cal and cal.results_date and cal.latest_quarter:
        delta_days = abs((decision_date - cal.results_date).days)
        if delta_days <= _RESULTS_RECENT_DAYS:
            q = cal.latest_quarter.strip()
            return f"{q} results" if not q.lower().endswith("results") else q

    gv_net = _net(gv_before, gv_after)
    mps_net = _net(mps_before, mps_after)
    if (gv_net is not None and abs(gv_net) >= 5) or (
        mps_net is not None and abs(mps_net) >= 5
    ):
        return "score change"
    return "price move"


def _parse_sub_payload(raw: Optional[str]) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def derive_thesis_lines(
    before_payload: dict[str, Any],
    after_payload: dict[str, Any],
) -> list[str]:
    """Human lines like '+ Capacity', '- Debt/capex' from sub_scores_json deltas."""
    lines: list[str] = []
    seen: set[str] = set()

    def _emit(label: str, delta: float) -> None:
        if label in seen:
            return
        seen.add(label)
        sign = "+" if delta > 0 else "-"
        lines.append(f"{sign} {label}")

    # Prefer group-level deltas (0–100 display scale in snapshots).
    before_g = before_payload.get("growth_visibility_groups") or {}
    after_g = after_payload.get("growth_visibility_groups") or {}
    if isinstance(before_g, dict) and isinstance(after_g, dict):
        for key in set(before_g) | set(after_g):
            try:
                b, a = float(before_g.get(key)), float(after_g.get(key))
            except (TypeError, ValueError):
                continue
            delta = a - b
            if abs(delta) >= _GROUP_DELTA_THRESHOLD:
                _emit(_GROUP_LABELS.get(key, key.replace("_", " ").title()), delta)

    before_m = before_payload.get("mps_groups") or {}
    after_m = after_payload.get("mps_groups") or {}
    if isinstance(before_m, dict) and isinstance(after_m, dict):
        for key in set(before_m) | set(after_m):
            try:
                b, a = float(before_m.get(key)), float(after_m.get(key))
            except (TypeError, ValueError):
                continue
            delta = a - b
            if abs(delta) >= _GROUP_DELTA_THRESHOLD:
                _emit(_GROUP_LABELS.get(key, key.replace("_", " ").title()), delta)

    # Pillar-level fallback / supplement (0–10 scale).
    before_p = before_payload.get("sub_scores") or {}
    after_p = after_payload.get("sub_scores") or {}
    if isinstance(before_p, dict) and isinstance(after_p, dict):
        for key in set(before_p) | set(after_p):
            try:
                b, a = float(before_p.get(key)), float(after_p.get(key))
            except (TypeError, ValueError):
                continue
            delta = a - b
            if abs(delta) >= _PILLAR_DELTA_THRESHOLD:
                _emit(_PILLAR_LABELS.get(key, key.replace("_", " ").title()), delta)

    return lines


def _snapshots_around(
    db: Session,
    scope: str,
    symbol: str,
    decision_date: date,
) -> tuple[Optional[PortfolioScoreSnapshot], Optional[PortfolioScoreSnapshot]]:
    """Snapshot on/before decision_date (before) and on/after (after)."""
    before = db.scalars(
        select(PortfolioScoreSnapshot)
        .where(
            PortfolioScoreSnapshot.account_scope == scope,
            PortfolioScoreSnapshot.symbol == symbol,
            PortfolioScoreSnapshot.score_date <= decision_date,
        )
        .order_by(PortfolioScoreSnapshot.score_date.desc())
        .limit(1)
    ).first()

    after = db.scalars(
        select(PortfolioScoreSnapshot)
        .where(
            PortfolioScoreSnapshot.account_scope == scope,
            PortfolioScoreSnapshot.symbol == symbol,
            PortfolioScoreSnapshot.score_date >= decision_date,
        )
        .order_by(PortfolioScoreSnapshot.score_date.asc())
        .limit(1)
    ).first()

    # If only one side exists, try previous day for before.
    if before is None:
        before = db.scalars(
            select(PortfolioScoreSnapshot)
            .where(
                PortfolioScoreSnapshot.account_scope == scope,
                PortfolioScoreSnapshot.symbol == symbol,
                PortfolioScoreSnapshot.score_date < decision_date,
            )
            .order_by(PortfolioScoreSnapshot.score_date.desc())
            .limit(1)
        ).first()

    # Prefer a true prior snapshot when same-day before == after.
    if before is not None and after is not None and before.id == after.id:
        prior = db.scalars(
            select(PortfolioScoreSnapshot)
            .where(
                PortfolioScoreSnapshot.account_scope == scope,
                PortfolioScoreSnapshot.symbol == symbol,
                PortfolioScoreSnapshot.score_date < decision_date,
            )
            .order_by(PortfolioScoreSnapshot.score_date.desc())
            .limit(1)
        ).first()
        if prior is not None:
            before = prior

    return before, after


def _reason_from_transition(
    reasons_json: Optional[str],
    thesis_lines: list[str],
    score_changes: dict[str, dict[str, Optional[float]]],
) -> str:
    reasons: list[str] = []
    if reasons_json:
        try:
            parsed = json.loads(reasons_json)
            if isinstance(parsed, list):
                reasons = [str(x) for x in parsed if x]
        except Exception:
            pass
    if reasons:
        return "; ".join(reasons)
    if thesis_lines:
        return ", ".join(thesis_lines)
    parts = []
    for key, label in (("gv", "GV"), ("mps", "MPS"), ("capital_allocation", "CapAlloc")):
        block = score_changes.get(key) or {}
        net = block.get("net")
        if net is not None and abs(net) >= 1:
            parts.append(f"{label} {block.get('before')}→{block.get('after')}")
    return ", ".join(parts) if parts else "State recommendation changed"


def record_decision(
    db: Session,
    transition: StateTransition,
    *,
    commit: bool = False,
) -> Optional[DecisionHistory]:
    """Create / upsert DecisionHistory for a freshly created StateTransition.

    Caller typically owns the commit (portfolio_optimizer ``_persist_all``).
    """
    try:
        scope = transition.account_scope
        symbol = transition.symbol
        decision_date = transition.transition_date

        score_changes = build_score_changes(
            transition.gv_before,
            transition.gv_after,
            transition.mps_before,
            transition.mps_after,
            transition.alloc_before,
            transition.alloc_after,
        )
        trigger = infer_trigger(
            db,
            symbol,
            decision_date,
            transition.gv_before,
            transition.gv_after,
            transition.mps_before,
            transition.mps_after,
        )

        snap_before, snap_after = _snapshots_around(db, scope, symbol, decision_date)
        thesis_lines = derive_thesis_lines(
            _parse_sub_payload(snap_before.sub_scores_json if snap_before else None),
            _parse_sub_payload(snap_after.sub_scores_json if snap_after else None),
        )
        confidence = None
        if snap_after and snap_after.confidence:
            confidence = snap_after.confidence
        elif snap_before and snap_before.confidence:
            confidence = snap_before.confidence

        reason = _reason_from_transition(
            transition.reasons_json, thesis_lines, score_changes
        )

        existing = db.scalars(
            select(DecisionHistory).where(
                DecisionHistory.account_scope == scope,
                DecisionHistory.symbol == symbol,
                DecisionHistory.decision_date == decision_date,
                DecisionHistory.previous_state == transition.from_state,
                DecisionHistory.new_state == transition.to_state,
            )
        ).first()

        if existing is None and transition.id is not None:
            existing = db.scalars(
                select(DecisionHistory).where(
                    DecisionHistory.state_transition_id == transition.id
                )
            ).first()

        payload_scores = json.dumps(score_changes)
        payload_thesis = json.dumps(thesis_lines)

        if existing:
            existing.state_transition_id = transition.id or existing.state_transition_id
            existing.trigger = trigger
            existing.reason = reason
            existing.score_changes_json = payload_scores
            existing.thesis_changes_json = payload_thesis
            existing.confidence = confidence
            existing.gv_before = transition.gv_before
            existing.gv_after = transition.gv_after
            existing.mps_before = transition.mps_before
            existing.mps_after = transition.mps_after
            existing.alloc_before = transition.alloc_before
            existing.alloc_after = transition.alloc_after
            row = existing
        else:
            row = DecisionHistory(
                state_transition_id=transition.id,
                account_scope=scope,
                symbol=symbol,
                previous_state=transition.from_state,
                new_state=transition.to_state,
                decision_date=decision_date,
                trigger=trigger,
                reason=reason,
                score_changes_json=payload_scores,
                thesis_changes_json=payload_thesis,
                confidence=confidence,
                gv_before=transition.gv_before,
                gv_after=transition.gv_after,
                mps_before=transition.mps_before,
                mps_after=transition.mps_after,
                alloc_before=transition.alloc_before,
                alloc_after=transition.alloc_after,
            )
            db.add(row)

        if commit:
            db.commit()
            db.refresh(row)
        return row
    except Exception:
        logger.exception(
            "record_decision failed for %s %s→%s",
            getattr(transition, "symbol", "?"),
            getattr(transition, "from_state", None),
            getattr(transition, "to_state", None),
        )
        return None


def backfill_from_state_transitions(
    db: Session, *, force: bool = False
) -> int:
    """Populate decision_history from existing state_transitions. Returns rows written."""
    existing_count = db.scalar(select(func.count()).select_from(DecisionHistory)) or 0
    if existing_count > 0 and not force:
        # Incremental: only missing transition ids
        existing_ids = set(
            db.scalars(
                select(DecisionHistory.state_transition_id).where(
                    DecisionHistory.state_transition_id.is_not(None)
                )
            ).all()
        )
    else:
        existing_ids = set()

    transitions = db.scalars(
        select(StateTransition).order_by(StateTransition.id.asc())
    ).all()
    written = 0
    for t in transitions:
        if t.id in existing_ids:
            continue
        # Also skip if unique key already present (backfill without transition id link)
        dup = db.scalars(
            select(DecisionHistory).where(
                DecisionHistory.account_scope == t.account_scope,
                DecisionHistory.symbol == t.symbol,
                DecisionHistory.decision_date == t.transition_date,
                DecisionHistory.previous_state == t.from_state,
                DecisionHistory.new_state == t.to_state,
            )
        ).first()
        if dup is not None:
            if dup.state_transition_id is None:
                dup.state_transition_id = t.id
            continue
        row = record_decision(db, t, commit=False)
        if row is not None:
            written += 1
    if written:
        db.commit()
    return written


def ensure_backfilled(db: Session) -> int:
    """Idempotent: backfill when decision_history is empty but transitions exist."""
    dh = db.scalar(select(func.count()).select_from(DecisionHistory)) or 0
    st = db.scalar(select(func.count()).select_from(StateTransition)) or 0
    if dh == 0 and st > 0:
        return backfill_from_state_transitions(db, force=True)
    if dh < st:
        return backfill_from_state_transitions(db, force=False)
    return 0


def recalibration_crossed(db: Session, scope: str, symbol: str, decision_date: date) -> Optional[date]:
    """The scoring recalibration date between the previous score snapshot and ``decision_date``, if any."""
    prev = db.scalar(
        select(func.max(PortfolioScoreSnapshot.score_date)).where(
            PortfolioScoreSnapshot.account_scope == scope,
            PortfolioScoreSnapshot.symbol == symbol,
            PortfolioScoreSnapshot.score_date < decision_date,
        )
    )
    if prev is None:
        return None
    crossed = [b for b in SCORE_RECALIBRATION_BOUNDARIES if prev < b <= decision_date]
    return max(crossed) if crossed else None


def drop_gv_lines(reason: Optional[str]) -> Optional[str]:
    """Remove "GV ..." fragments from a stored reason string."""
    if not reason:
        return reason
    kept = [p for p in re.split(r"(?<=[;,]) ", reason) if not re.match(r"\s*(GV|Growth [Vv]isibility|CapAlloc)\b", p)]
    return " ".join(kept).rstrip(";, ") or None


def _row_to_dict(r: DecisionHistory, recalibrated_on: Optional[date] = None) -> dict[str, Any]:
    score_changes: dict = {}
    thesis_changes: list = []
    if r.score_changes_json:
        try:
            score_changes = json.loads(r.score_changes_json)
        except Exception:
            score_changes = {}
    if r.thesis_changes_json:
        try:
            thesis_changes = json.loads(r.thesis_changes_json)
        except Exception:
            thesis_changes = []
    ts = r.created_at
    if isinstance(ts, datetime) and ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    reason, trigger = r.reason, r.trigger
    gv_before, gv_after, alloc_before, alloc_after = r.gv_before, r.gv_after, r.alloc_before, r.alloc_after
    if recalibrated_on:
        # GV / allocation before and after are on different scales: show neither as a change.
        gv_before = gv_after = alloc_before = alloc_after = None
        score_changes = {k: v for k, v in score_changes.items() if k not in ("gv", "capital_allocation")}
        thesis_changes = []
        reason = drop_gv_lines(reason)
        if trigger == "score change":
            trigger = "scoring update"
    return {
        "recalibrated_on": recalibrated_on.isoformat() if recalibrated_on else None,
        "id": r.id,
        "symbol": r.symbol,
        "account_scope": r.account_scope,
        "previous_state": r.previous_state,
        "new_state": r.new_state,
        "timestamp": ts.isoformat() if ts else None,
        "decision_date": r.decision_date.isoformat(),
        "trigger": trigger,
        "reason": reason,
        "score_changes": score_changes,
        "thesis_changes": thesis_changes,
        "confidence": r.confidence,
        "gv_before": gv_before,
        "gv_after": gv_after,
        "mps_before": r.mps_before,
        "mps_after": r.mps_after,
        "alloc_before": alloc_before,
        "alloc_after": alloc_after,
    }


def list_decision_history(
    db: Session,
    *,
    accounts: Optional[str] = "all",
    symbol: Optional[str] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    ensure_backfilled(db)
    scope = _account_scope(accounts)
    q = select(DecisionHistory).where(DecisionHistory.account_scope == scope)
    if symbol:
        q = q.where(DecisionHistory.symbol == symbol.strip().upper())
    q = q.order_by(
        DecisionHistory.decision_date.desc(),
        DecisionHistory.id.desc(),
    ).limit(max(1, min(limit, 500)))
    return [
        _row_to_dict(r, recalibration_crossed(db, scope, r.symbol, r.decision_date)) for r in db.scalars(q).all()
    ]


def get_thesis_log(
    db: Session,
    symbol: str,
    *,
    accounts: Optional[str] = "all",
    limit: int = 50,
) -> dict[str, Any]:
    """§23 Thesis Change Log view for one symbol."""
    ensure_backfilled(db)
    scope = _account_scope(accounts)
    sym = symbol.strip().upper()
    rows = db.scalars(
        select(DecisionHistory)
        .where(
            DecisionHistory.account_scope == scope,
            DecisionHistory.symbol == sym,
        )
        .order_by(DecisionHistory.decision_date.desc(), DecisionHistory.id.desc())
        .limit(max(1, min(limit, 200)))
    ).all()

    entries = []
    for r in rows:
        d = _row_to_dict(r, recalibration_crossed(db, scope, r.symbol, r.decision_date))
        entries.append(
            {
                "date": d["decision_date"],
                "timestamp": d["timestamp"],
                "state": d["new_state"],
                "previous": d["previous_state"],
                "changes": d["thesis_changes"],
                "mps": {
                    "before": d["mps_before"],
                    "after": d["mps_after"],
                    "net": (d["score_changes"].get("mps") or {}).get("net"),
                },
                "growth_visibility": {
                    "before": d["gv_before"],
                    "after": d["gv_after"],
                    "net": (d["score_changes"].get("gv") or {}).get("net"),
                },
                "capital_allocation": {
                    "before": d["alloc_before"],
                    "after": d["alloc_after"],
                    "net": (d["score_changes"].get("capital_allocation") or {}).get("net"),
                },
                "trigger": d["trigger"],
                "reason": d["reason"],
                "confidence": d["confidence"],
                "recalibrated_on": d["recalibrated_on"],
            }
        )
    return {"symbol": sym, "account_scope": scope, "entries": entries}
