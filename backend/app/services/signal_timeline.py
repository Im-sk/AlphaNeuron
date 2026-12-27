"""Signal history timeline + daily momentum delta.

Reads MomentumScoreHistory (and optional SignalHistory when populated).
Does not write to the database.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Holding, MomentumScoreHistory, SignalHistory, WatchlistItem
from .unified_snapshot import _all_symbols
from .symbols import plain_symbol

Scope = Literal["watchlist", "holdings", "all"]


_plain = plain_symbol


def _as_date(dt: datetime | date | None) -> Optional[date]:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.date()
    return dt


def _round_opt(v: Optional[float], nd: int = 2) -> Optional[float]:
    if v is None:
        return None
    try:
        return round(float(v), nd)
    except (TypeError, ValueError):
        return None


def resolve_scope_symbols(db: Session, scope: Scope) -> list[str]:
    """Resolve watchlist / holdings / all symbols (mirrors unified_snapshot._all_symbols)."""
    scope_n = (scope or "all").strip().lower()
    if scope_n == "watchlist":
        return sorted(
            {
                _plain(s)
                for s in db.scalars(select(WatchlistItem.symbol)).all()
                if s
            }
        )
    if scope_n == "holdings":
        return sorted(
            {_plain(h.symbol) for h in db.scalars(select(Holding)).all() if h.symbol}
        )
    # "all" — same union as unified_snapshot._all_symbols
    return [_plain(s) for s in _all_symbols(db)]


def _latest_per_day(
    rows: list[MomentumScoreHistory],
) -> list[MomentumScoreHistory]:
    """Keep the latest row (by created_at) for each calendar day."""
    by_day: dict[date, MomentumScoreHistory] = {}
    for r in rows:
        d = _as_date(r.created_at)
        if d is None:
            continue
        prev = by_day.get(d)
        if prev is None or (r.created_at or datetime.min.replace(tzinfo=timezone.utc)) >= (
            prev.created_at or datetime.min.replace(tzinfo=timezone.utc)
        ):
            by_day[d] = r
    return [by_day[d] for d in sorted(by_day.keys())]


def _flip_markers(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    flips: list[dict[str, Any]] = []
    prev_cls: Optional[str] = None
    for p in points:
        cls = p.get("classification")
        if prev_cls is not None and cls is not None and cls != prev_cls:
            flips.append(
                {
                    "date": p["date"],
                    "from": prev_cls,
                    "to": cls,
                    "momentum_score": p.get("momentum_score"),
                }
            )
        if cls is not None:
            prev_cls = cls
    return flips


def get_signal_timeline(
    db: Session,
    symbol: str,
    *,
    days: int = 180,
) -> dict[str, Any]:
    """KPI score timeline for one stock from momentum_score_history.

    One point per trading day (latest intra-day snapshot). Flip markers where
    classification changed vs the prior day. Optionally attaches SignalHistory
    events when that table is populated.
    """
    plain = _plain(symbol)
    days_n = max(1, min(int(days or 180), 730))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_n)

    variants = {plain, f"{plain}.NS", f"{plain}.BO", (symbol or "").strip().upper()}
    variants.discard("")

    hist = db.scalars(
        select(MomentumScoreHistory)
        .where(
            MomentumScoreHistory.symbol.in_(list(variants)),
            MomentumScoreHistory.created_at >= cutoff,
        )
        .order_by(MomentumScoreHistory.created_at.asc())
    ).all()

    day_rows = _latest_per_day(list(hist))
    points: list[dict[str, Any]] = []
    for r in day_rows:
        d = _as_date(r.created_at)
        if d is None:
            continue
        points.append(
            {
                "date": d.isoformat(),
                "momentum_score": _round_opt(r.smoothed_score),
                "raw_score": _round_opt(r.raw_score),
                "penalty_total": _round_opt(r.penalty_total),
                "classification": r.classification,
                # trend_score is not stored in momentum_score_history
                "trend_score": None,
            }
        )

    flips = _flip_markers(points)

    sig_rows = db.scalars(
        select(SignalHistory)
        .where(
            SignalHistory.symbol.in_(list(variants)),
            SignalHistory.created_at >= cutoff,
        )
        .order_by(SignalHistory.created_at.asc())
    ).all()
    signal_events = [
        {
            "date": (_as_date(s.created_at) or date.today()).isoformat(),
            "signal_name": s.signal_name,
            "signal_value": s.signal_value,
            "explanation": s.explanation,
            "confidence_score": _round_opt(s.confidence_score),
        }
        for s in sig_rows
    ]

    return {
        "symbol": plain,
        "days": days_n,
        "points": points,
        "flips": flips,
        "signal_events": signal_events,
        "meta": {
            "point_count": len(points),
            "flip_count": len(flips),
            "raw_history_rows": len(hist),
            "signal_history_rows": len(sig_rows),
            "trend_score_available": False,
            "note": (
                "Points are latest MomentumScoreHistory row per calendar day. "
                "trend_score is not persisted in history; SignalHistory is empty until writers land."
            ),
        },
    }


def get_daily_delta(
    db: Session,
    *,
    scope: Scope = "all",
    min_abs: float = 5.0,
    limit: int = 50,
) -> dict[str, Any]:
    """Compare latest two distinct trading days per symbol in momentum_score_history."""
    scope_n: Scope = scope if scope in ("watchlist", "holdings", "all") else "all"
    min_abs_n = max(0.0, float(min_abs))
    limit_n = max(1, min(int(limit or 50), 500))

    symbols = resolve_scope_symbols(db, scope_n)
    if not symbols:
        return {
            "scope": scope_n,
            "min_abs": min_abs_n,
            "items": [],
            "symbols_without_history": [],
            "count": 0,
            "meta": {"symbols_requested": 0},
        }

    # Expand variants for query; map results back to plain.
    variants: set[str] = set()
    plain_of: dict[str, str] = {}
    for s in symbols:
        plain = _plain(s)
        for v in (plain, f"{plain}.NS", f"{plain}.BO"):
            variants.add(v)
            plain_of[v] = plain

    rows = db.scalars(
        select(MomentumScoreHistory)
        .where(MomentumScoreHistory.symbol.in_(list(variants)))
        .order_by(MomentumScoreHistory.created_at.desc())
    ).all()

    # Group by plain symbol, keep chronological day series (latest first for pick).
    by_sym: dict[str, list[MomentumScoreHistory]] = {}
    for r in rows:
        plain = plain_of.get(r.symbol) or _plain(r.symbol)
        by_sym.setdefault(plain, []).append(r)

    items: list[dict[str, Any]] = []
    without: list[str] = []

    for plain in symbols:
        hist = by_sym.get(plain, [])
        day_rows = _latest_per_day(list(reversed(hist)))  # chronological
        if len(day_rows) < 2:
            without.append(plain)
            continue
        prev_r, curr_r = day_rows[-2], day_rows[-1]
        before = prev_r.smoothed_score
        after = curr_r.smoothed_score
        if before is None or after is None:
            without.append(plain)
            continue
        delta = float(after) - float(before)
        cls_b = prev_r.classification
        cls_a = curr_r.classification
        flipped = bool(cls_b and cls_a and cls_b != cls_a)
        if abs(delta) < min_abs_n and not flipped:
            continue
        items.append(
            {
                "symbol": plain,
                "date": (_as_date(curr_r.created_at) or date.today()).isoformat(),
                "prev_date": (_as_date(prev_r.created_at) or date.today()).isoformat(),
                "momentum_before": _round_opt(before),
                "momentum_after": _round_opt(after),
                "delta": _round_opt(delta),
                "classification_before": cls_b,
                "classification_after": cls_a,
                "flipped": flipped,
            }
        )

    items.sort(key=lambda x: abs(float(x["delta"] or 0)), reverse=True)
    items = items[:limit_n]

    return {
        "scope": scope_n,
        "min_abs": min_abs_n,
        "items": items,
        "symbols_without_history": without,
        "count": len(items),
        "meta": {
            "symbols_requested": len(symbols),
            "symbols_with_pair": len(symbols) - len(without),
        },
    }
