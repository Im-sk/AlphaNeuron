"""Signal change alerts — derive notifications from score / state flips.

No LLM. Compares latest vs previous rows from:
  - StockMomentum / MomentumScoreHistory (momentum_cross, classification_flip, score_jump)
  - StockMetricChange (phase_flip, score_jump on NMS/MPS/GV)
  - StateTransition / DecisionHistory (state_transition)

Thresholds (module constants — tune here):
  MOMENTUM_CROSS_LEVELS  classification boundaries on 0–100 momentum score
  SCORE_JUMP_MOMENTUM    abs Δ on momentum_score to emit score_jump
  SCORE_JUMP_UNIFIED     abs Δ on nms / mps / growth_visibility (matches What's Changed)
  SEVERITY_*             mapping rules for info / warn / high

``ensure_table`` creates ``signal_alerts`` when used standalone (before lead
wires models_alerts into init_db). ``scan_for_alerts(..., dry_run=True)``
returns would-be alerts without writing.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    MomentumScoreHistory,
    StateTransition,
    StockMetricChange,
    StockMomentum,
)
from ..models_alerts import SignalAlert

try:
    from ..models_decisions import DecisionHistory
except Exception:  # pragma: no cover — optional if lane not wired
    DecisionHistory = None  # type: ignore[misc, assignment]

logger = logging.getLogger(__name__)

# ── Thresholds ───────────────────────────────────────────────────────────────
# Match momentum._classify boundaries so a cross = classification change risk.
MOMENTUM_CROSS_LEVELS: tuple[float, ...] = (35.0, 50.0, 65.0, 80.0, 90.0)

# Absolute points on 0–100 scale.
SCORE_JUMP_MOMENTUM: float = 8.0
SCORE_JUMP_UNIFIED: float = 5.0  # nms / mps / growth_visibility (aligned with whats_changed)

ALERT_TYPES = (
    "momentum_cross",
    "classification_flip",
    "phase_flip",
    "score_jump",
    "state_transition",
)
SEVERITIES = ("info", "warn", "high")

_UNIFIED_SCORE_KEYS = ("nms", "mps", "growth_visibility")


def ensure_table(db: Session) -> None:
    """Create signal_alerts if missing (standalone / pre-init_db wiring)."""
    try:
        bind = db.get_bind()
        SignalAlert.__table__.create(bind=bind, checkfirst=True)
    except Exception:
        logger.exception("ensure_table failed for signal_alerts")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _dedupe_key(symbol: str, alert_type: str, day: date) -> str:
    return f"{symbol.upper()}|{alert_type}|{day.isoformat()}"


def _crossed_levels(prev: float, curr: float) -> list[float]:
    crossed: list[float] = []
    lo, hi = (prev, curr) if prev <= curr else (curr, prev)
    for lvl in MOMENTUM_CROSS_LEVELS:
        if lo < lvl <= hi:
            crossed.append(lvl)
    return crossed


def _severity_for_momentum_cross(levels: list[float], curr: float) -> str:
    if any(lvl >= 80 for lvl in levels) or curr >= 80 or curr < 35:
        return "high"
    if any(lvl >= 50 for lvl in levels):
        return "warn"
    return "info"


def _severity_for_classification(prev: str, curr: str) -> str:
    hot = {"Elite Momentum", "Strong Bullish", "Bearish"}
    if curr in hot or prev in hot:
        return "high"
    return "warn"


def _severity_for_phase(after: str) -> str:
    low = after.lower()
    if any(x in low for x in ("euphor", "exit", "breakdown", "late")):
        return "high"
    return "warn"


def _severity_for_state(to_state: str) -> str:
    s = (to_state or "").upper()
    if "EXIT" in s or s in {"TRIM", "SELL"}:
        return "high"
    if s in {"CONSOLIDATE", "WATCH"}:
        return "warn"
    return "info"


def _candidate(
    *,
    symbol: str,
    alert_type: str,
    severity: str,
    title: str,
    detail: dict[str, Any],
    day: date,
) -> dict[str, Any]:
    return {
        "symbol": symbol.upper(),
        "alert_type": alert_type,
        "severity": severity if severity in SEVERITIES else "info",
        "title": title[:200],
        "detail": detail,
        "detail_json": json.dumps(detail, default=str),
        "dedupe_key": _dedupe_key(symbol, alert_type, day),
        "day": day.isoformat(),
    }


def _from_momentum(db: Session, cutoff: datetime) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    rows = db.scalars(select(StockMomentum)).all()
    today = date.today()
    for row in rows:
        sym = (row.symbol or "").upper()
        if not sym:
            continue
        updated = _as_aware(row.updated_at)
        # Prefer live previous_score vs momentum_score when recently updated.
        if (
            updated is not None
            and updated >= cutoff
            and row.previous_score is not None
            and row.momentum_score is not None
        ):
            prev_s = float(row.previous_score)
            curr_s = float(row.momentum_score)
            levels = _crossed_levels(prev_s, curr_s)
            if levels:
                direction = "up" if curr_s > prev_s else "down"
                out.append(
                    _candidate(
                        symbol=sym,
                        alert_type="momentum_cross",
                        severity=_severity_for_momentum_cross(levels, curr_s),
                        title=f"{sym} momentum crossed {', '.join(str(int(l)) for l in levels)} ({direction})",
                        detail={
                            "previous_score": round(prev_s, 2),
                            "momentum_score": round(curr_s, 2),
                            "levels": levels,
                            "direction": direction,
                            "classification": row.classification,
                        },
                        day=today,
                    )
                )
            if abs(curr_s - prev_s) >= SCORE_JUMP_MOMENTUM:
                delta = round(curr_s - prev_s, 2)
                out.append(
                    _candidate(
                        symbol=sym,
                        alert_type="score_jump",
                        severity="high" if abs(delta) >= SCORE_JUMP_MOMENTUM * 1.5 else "warn",
                        title=f"{sym} momentum {delta:+.1f} pts",
                        detail={
                            "metric": "momentum_score",
                            "before": round(prev_s, 2),
                            "after": round(curr_s, 2),
                            "delta": delta,
                        },
                        day=today,
                    )
                )
    return out


def _from_momentum_history(db: Session, cutoff: datetime) -> list[dict[str, Any]]:
    """Classification flips: each symbol's latest score against its last one from an earlier day."""
    out: list[dict[str, Any]] = []
    # Limit to symbols that have a recent history row.
    recent_syms = db.scalars(
        select(MomentumScoreHistory.symbol)
        .where(MomentumScoreHistory.created_at >= cutoff)
        .distinct()
    ).all()
    for sym_raw in recent_syms:
        sym = (sym_raw or "").upper()
        if not sym:
            continue
        hist = db.scalars(
            select(MomentumScoreHistory)
            .where(MomentumScoreHistory.symbol == sym)
            .order_by(MomentumScoreHistory.created_at.desc())
            .limit(2)
        ).all()
        if len(hist) < 2:
            continue
        latest = hist[0]
        latest_at = _as_aware(latest.created_at)
        if latest_at is None or latest_at < cutoff:
            continue
        day = latest_at.date()
        # Compare with the last score of an earlier day, not the previous recalculation.
        prev = db.scalars(
            select(MomentumScoreHistory)
            .where(MomentumScoreHistory.symbol == sym,
                   MomentumScoreHistory.created_at < datetime(day.year, day.month, day.day))
            .order_by(MomentumScoreHistory.created_at.desc())
            .limit(1)
        ).first() or hist[1]  # a new symbol has no earlier day yet
        prev_c = (prev.classification or "").strip()
        curr_c = (latest.classification or "").strip()
        if prev_c and curr_c and prev_c != curr_c:
            out.append(
                _candidate(
                    symbol=sym,
                    alert_type="classification_flip",
                    severity=_severity_for_classification(prev_c, curr_c),
                    title=f"{sym} {prev_c} → {curr_c}",
                    detail={
                        "before": prev_c,
                        "after": curr_c,
                        "previous_score": prev.smoothed_score,
                        "score": latest.smoothed_score,
                    },
                    day=day,
                )
            )
        # History-based momentum cross when StockMomentum.previous_score was stale.
        if prev.smoothed_score is not None and latest.smoothed_score is not None:
            levels = _crossed_levels(float(prev.smoothed_score), float(latest.smoothed_score))
            if levels:
                curr_s = float(latest.smoothed_score)
                prev_s = float(prev.smoothed_score)
                direction = "up" if curr_s > prev_s else "down"
                out.append(
                    _candidate(
                        symbol=sym,
                        alert_type="momentum_cross",
                        severity=_severity_for_momentum_cross(levels, curr_s),
                        title=(
                            f"{sym} momentum crossed "
                            f"{', '.join(str(int(l)) for l in levels)} ({direction})"
                        ),
                        detail={
                            "previous_score": round(prev_s, 2),
                            "momentum_score": round(curr_s, 2),
                            "levels": levels,
                            "direction": direction,
                            "source": "momentum_score_history",
                        },
                        day=day,
                    )
                )
    return out


def _from_metric_changes(db: Session, cutoff: datetime) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cutoff_date = cutoff.date()
    rows = db.scalars(
        select(StockMetricChange).where(
            (StockMetricChange.created_at >= cutoff)
            | (StockMetricChange.change_date >= cutoff_date)
        )
    ).all()
    for row in rows:
        sym = (row.symbol or "").upper()
        if not sym:
            continue
        day = row.change_date or date.today()
        try:
            changes = json.loads(row.changes_json or "{}")
        except Exception:
            continue
        if not isinstance(changes, dict):
            continue
        phase = changes.get("phase_label")
        if isinstance(phase, dict) and phase.get("before") and phase.get("after"):
            before, after = str(phase["before"]), str(phase["after"])
            if before != after:
                out.append(
                    _candidate(
                        symbol=sym,
                        alert_type="phase_flip",
                        severity=_severity_for_phase(after),
                        title=f"{sym} phase {before} → {after}",
                        detail={"before": before, "after": after, "headline": row.headline},
                        day=day,
                    )
                )
        for key in _UNIFIED_SCORE_KEYS:
            block = changes.get(key)
            if not isinstance(block, dict):
                continue
            delta = block.get("delta")
            if delta is None:
                continue
            try:
                d = float(delta)
            except (TypeError, ValueError):
                continue
            if abs(d) < SCORE_JUMP_UNIFIED:
                continue
            out.append(
                _candidate(
                    symbol=sym,
                    alert_type="score_jump",
                    severity="high" if abs(d) >= SCORE_JUMP_UNIFIED * 2 else "warn",
                    title=f"{sym} {key} {d:+.1f}",
                    detail={
                        "metric": key,
                        "before": block.get("before"),
                        "after": block.get("after"),
                        "delta": d,
                        "headline": row.headline,
                    },
                    day=day,
                )
            )
    return out


def _from_state_transitions(db: Session, cutoff: datetime) -> list[dict[str, Any]]:
    """State-transition alerts from recent decision/transition *dates* only.

    Backfilled rows often have a fresh ``created_at`` but an old
    ``transition_date`` / ``decision_date``.  Alerts must follow the event
    date (within ``since_hours`` of now), never ``created_at``, so a first
    scan of an empty alerts table does not flood from historical backfills.
    """
    out: list[dict[str, Any]] = []
    cutoff_date = cutoff.date()
    rows = db.scalars(
        select(StateTransition).where(StateTransition.transition_date >= cutoff_date)
    ).all()
    for row in rows:
        sym = (row.symbol or "").upper()
        if not sym:
            continue
        day = row.transition_date or date.today()
        if day < cutoff_date:
            continue
        to_s = row.to_state or "?"
        from_s = row.from_state or "—"
        out.append(
            _candidate(
                symbol=sym,
                alert_type="state_transition",
                severity=_severity_for_state(to_s),
                title=f"{sym} {from_s} → {to_s}",
                detail={
                    "from_state": row.from_state,
                    "to_state": row.to_state,
                    "account_scope": row.account_scope,
                    "gv_before": row.gv_before,
                    "gv_after": row.gv_after,
                    "mps_before": row.mps_before,
                    "mps_after": row.mps_after,
                },
                day=day,
            )
        )

    if DecisionHistory is not None:
        try:
            drows = db.scalars(
                select(DecisionHistory).where(
                    DecisionHistory.decision_date >= cutoff_date
                )
            ).all()
        except Exception:
            drows = []
        for row in drows:
            sym = (row.symbol or "").upper()
            if not sym:
                continue
            day = row.decision_date or date.today()
            if day < cutoff_date:
                continue
            # Prefer StateTransition-derived alert; only add if novel day key
            # (same dedupe_key as state_transition — will collapse on insert).
            to_s = row.new_state or "?"
            from_s = row.previous_state or "—"
            out.append(
                _candidate(
                    symbol=sym,
                    alert_type="state_transition",
                    severity=_severity_for_state(to_s),
                    title=f"{sym} {from_s} → {to_s}",
                    detail={
                        "from_state": row.previous_state,
                        "to_state": row.new_state,
                        "account_scope": row.account_scope,
                        "trigger": row.trigger,
                        "reason": row.reason,
                        "source": "decision_history",
                    },
                    day=day,
                )
            )
    return out


# Only actionable decision signals appear in header notifications
# (excludes noisy phase_flip and raw nms/score_jump chatter).
IMPORTANT_ALERT_TYPES: tuple[str, ...] = (
    "state_transition",
    "classification_flip",
    "momentum_cross",
)


def _collect_candidates(db: Session, since_hours: int) -> list[dict[str, Any]]:
    cutoff = _utcnow() - timedelta(hours=max(1, since_hours))
    raw: list[dict[str, Any]] = []
    raw.extend(_from_momentum(db, cutoff))
    raw.extend(_from_momentum_history(db, cutoff))
    raw.extend(_from_state_transitions(db, cutoff))
    raw = [c for c in raw if c.get("alert_type") in IMPORTANT_ALERT_TYPES]

    # Collapse by dedupe_key — keep highest severity.
    rank = {"info": 0, "warn": 1, "high": 2}
    by_key: dict[str, dict[str, Any]] = {}
    for c in raw:
        k = c["dedupe_key"]
        prev = by_key.get(k)
        if prev is None or rank.get(c["severity"], 0) > rank.get(prev["severity"], 0):
            by_key[k] = c
    return list(by_key.values())


def scan_for_alerts(
    db: Session, *, since_hours: int = 24, dry_run: bool = False
) -> dict[str, Any]:
    """Derive and (unless dry_run) persist alerts. Never raises."""
    try:
        ensure_table(db)
        candidates = _collect_candidates(db, since_hours)
        if dry_run:
            return {
                "dry_run": True,
                "since_hours": since_hours,
                "would_create": len(candidates),
                "alerts": [
                    {
                        "symbol": c["symbol"],
                        "alert_type": c["alert_type"],
                        "severity": c["severity"],
                        "title": c["title"],
                        "detail": c["detail"],
                        "dedupe_key": c["dedupe_key"],
                    }
                    for c in candidates
                ],
            }

        created = 0
        skipped = 0
        errors = 0
        for c in candidates:
            try:
                existing = db.scalars(
                    select(SignalAlert).where(SignalAlert.dedupe_key == c["dedupe_key"])
                ).first()
                if existing:
                    skipped += 1
                    continue
                db.add(
                    SignalAlert(
                        symbol=c["symbol"],
                        alert_type=c["alert_type"],
                        severity=c["severity"],
                        title=c["title"],
                        detail_json=c["detail_json"],
                        dedupe_key=c["dedupe_key"],
                    )
                )
                created += 1
            except Exception:
                errors += 1
                logger.exception("failed to stage alert %s", c.get("dedupe_key"))
        try:
            db.commit()
        except Exception:
            logger.exception("commit failed in scan_for_alerts")
            try:
                db.rollback()
            except Exception:
                pass
            return {
                "dry_run": False,
                "since_hours": since_hours,
                "created": 0,
                "skipped": skipped,
                "errors": errors + 1,
                "candidates": len(candidates),
            }
        return {
            "dry_run": False,
            "since_hours": since_hours,
            "created": created,
            "skipped": skipped,
            "errors": errors,
            "candidates": len(candidates),
        }
    except Exception as exc:
        logger.exception("scan_for_alerts failed")
        try:
            db.rollback()
        except Exception:
            pass
        return {
            "dry_run": dry_run,
            "since_hours": since_hours,
            "created": 0,
            "skipped": 0,
            "errors": 1,
            "error": str(exc),
            "alerts": [],
        }


def _row_to_dict(row: SignalAlert) -> dict[str, Any]:
    detail: Any = None
    if row.detail_json:
        try:
            detail = json.loads(row.detail_json)
        except Exception:
            detail = row.detail_json
    return {
        "id": row.id,
        "symbol": row.symbol,
        "alert_type": row.alert_type,
        "severity": row.severity,
        "title": row.title,
        "detail": detail,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "read_at": row.read_at.isoformat() if row.read_at else None,
        "dedupe_key": row.dedupe_key,
    }


def list_alerts(
    db: Session, *, unread_only: bool = False, limit: int = 50
) -> list[dict[str, Any]]:
    try:
        ensure_table(db)
        lim = max(1, min(int(limit), 500))
        q = (
            select(SignalAlert)
            .where(SignalAlert.alert_type.in_(IMPORTANT_ALERT_TYPES))
            .order_by(SignalAlert.created_at.desc())
            .limit(lim)
        )
        if unread_only:
            q = (
                select(SignalAlert)
                .where(
                    SignalAlert.alert_type.in_(IMPORTANT_ALERT_TYPES),
                    SignalAlert.read_at.is_(None),
                )
                .order_by(SignalAlert.created_at.desc())
                .limit(lim)
            )
        rows = db.scalars(q).all()
        return [_row_to_dict(r) for r in rows]
    except Exception:
        logger.exception("list_alerts failed")
        return []


def mark_read(
    db: Session,
    ids: list[int],
    *,
    mark_all: bool = False,
) -> dict[str, Any]:
    try:
        ensure_table(db)
        now = _utcnow()
        updated = 0
        if mark_all:
            rows = db.scalars(
                select(SignalAlert).where(SignalAlert.read_at.is_(None))
            ).all()
            for row in rows:
                row.read_at = now
                updated += 1
            db.commit()
            return {"updated": updated}
        if not ids:
            return {"updated": 0}
        for aid in ids:
            try:
                row = db.get(SignalAlert, int(aid))
            except Exception:
                continue
            if row is None or row.read_at is not None:
                continue
            row.read_at = now
            updated += 1
        db.commit()
        return {"updated": updated}
    except Exception:
        logger.exception("mark_read failed")
        try:
            db.rollback()
        except Exception:
            pass
        return {"updated": 0}


def unread_count(db: Session) -> int:
    try:
        ensure_table(db)
        rows = db.scalars(
            select(SignalAlert).where(
                SignalAlert.alert_type.in_(IMPORTANT_ALERT_TYPES),
                SignalAlert.read_at.is_(None),
            )
        ).all()
        return len(rows)
    except Exception:
        logger.exception("unread_count failed")
        return 0
