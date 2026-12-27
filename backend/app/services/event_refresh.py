"""Event-driven dirty-symbol refresh (Lane D5).

Dependency-based recalculation for Portfolio Intelligence Engine:

- Price-only updates → do NOT run this pipeline (see ``classify_update``).
- Earnings / new-results → refresh fundamentals + screener + rerating +
  unified snapshot for affected symbols only, then clear ``needs_refresh``.

Triggered by StockResultsCalendar.needs_refresh (set by results_calendar sync).
Never raises — every step is individually guarded.
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Holding,
    InstitutionalMomentum,
    MultibaggerResearch,
    ReratingKpi,
    StockFundamentals,
    StockMomentum,
    StockResultsCalendar,
    WatchlistItem,
)
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

# ── Module-level run state (status + concurrent guard for API / scheduler) ────
_RUN_LOCK = threading.Lock()
_RUNNING = False
_LAST_RUN: Optional[dict[str, Any]] = None

# Fields whose change alone means price / P&L / allocation — not fundamentals.
PRICE_ONLY_FIELDS: frozenset[str] = frozenset(
    {
        "last_price",
        "previous_close",
        "day_change_pct",
        "price",
        "price_source",
        "price_updated_at",
        "market_cap",  # moves with price
        "pe",  # price-linked valuation
        "pb",
        "peg",
        "weight",
        "slot_efficiency",
        "pnl",
        "unrealized_pnl",
        "day_pnl",
        "portfolio_value",
        "quantity",
        "avg_price",
        "capital_allocation_score",
    }
)

# Fields whose change requires fundamentals-dependent score recompute.
FUNDAMENTALS_FIELDS: frozenset[str] = frozenset(
    {
        "roe",
        "roce",
        "eps",
        "book_value",
        "debt_to_equity",
        "operating_margin",
        "net_profit_margin",
        "sales_growth",
        "profit_growth",
        "revenue",
        "profit",
        "latest_quarter",
        "results_date",
        "sector",
        "fundamentals_source",
        "fundamentals_updated_at",
        "fundamental_score",
        "growth_visibility",
        "mps",
        "nms",
        "nms_band",
        "nms_mb_score",
        "frgs",
        "egr_ratio",
        "egr_norm",
        "egr_label",
        "phase_label",
        "risk_label",
        "thesis_health",
        "thesis_label",
        "conviction_score",
        "earnings_acceleration",
    }
)


def classify_update(before: Optional[dict], after: Optional[dict]) -> str:
    """Classify a before/after field dict as price_only | fundamentals | none.

    Used by callers to avoid heavy score recalculation on price ticks.
    Unknown keys that are not in PRICE_ONLY_FIELDS count as fundamentals.
    """
    before = before or {}
    after = after or {}
    keys = set(before) | set(after)
    changed = [k for k in keys if before.get(k) != after.get(k)]
    if not changed:
        return "none"
    if any(k in FUNDAMENTALS_FIELDS for k in changed):
        return "fundamentals"
    if any(k not in PRICE_ONLY_FIELDS for k in changed):
        return "fundamentals"
    return "price_only"


_plain = plain_symbol


def _tracked_symbols(db: Session) -> set[str]:
    wl = {_plain(s) for s in db.scalars(select(WatchlistItem.symbol)).all() if s}
    hl = {_plain(h.symbol) for h in db.scalars(select(Holding)).all()}
    return wl | hl


def _load_dirty_symbols(db: Session, *, max_symbols: int) -> list[str]:
    """Prefer watchlist+holdings dirty symbols, then other dirty rows."""
    rows = db.scalars(
        select(StockResultsCalendar).where(StockResultsCalendar.needs_refresh == True)  # noqa: E712
    ).all()
    if not rows:
        return []
    tracked = _tracked_symbols(db)
    tracked_first: list[str] = []
    others: list[str] = []
    # Stable: oldest results_date first within each bucket
    def _sort_key(r: StockResultsCalendar):
        return (r.results_date or date.max, r.symbol)

    for r in sorted(rows, key=_sort_key):
        sym = _plain(r.symbol)
        if not sym:
            continue
        if sym in tracked:
            tracked_first.append(sym)
        else:
            others.append(sym)
    ordered = tracked_first + others
    # de-dupe while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for s in ordered:
        if s not in seen:
            seen.add(s)
            out.append(s)
        if len(out) >= max(1, max_symbols):
            break
    return out


def _refresh_fundamentals_one(db: Session, symbol: str) -> dict[str, Any]:
    from .fundamentals import get_fundamentals

    data = get_fundamentals(db, [symbol], force_refresh=True)
    ok = symbol in data or _plain(symbol) in {_plain(k) for k in data}
    return {
        "status": "ok" if ok else "no_data",
        "sources": getattr(next(iter(data.values()), None), "source", None) if data else None,
        "count": len(data),
    }


def _refresh_screener_one(db: Session, symbol: str) -> dict[str, Any]:
    if not settings.screener_api_enabled:
        return {"status": "skipped", "reason": "screener_disabled"}
    from .screener_refresh import refresh_screener_symbol

    status = refresh_screener_symbol(db, symbol)
    if status == "disabled":
        return {"status": "skipped", "reason": "screener_disabled"}
    if status == "error":
        return {"status": "skipped", "reason": "screener_blocked_or_error"}
    return {"status": status}


def _refresh_rerating_one(db: Session, symbol: str) -> dict[str, Any]:
    """Per-symbol rerating using compute_rerating (no dedicated refresh_*_symbol API)."""
    from .rerating_service import compute_rerating

    plain = _plain(symbol)
    variants = [plain, f"{plain}.NS", f"{plain}.BO", symbol.upper()]

    mom = db.scalars(select(StockMomentum).where(StockMomentum.symbol.in_(variants))).first()
    fund = db.scalars(
        select(StockFundamentals).where(StockFundamentals.symbol.in_(variants))
    ).first()
    inst = db.scalars(
        select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(variants))
    ).first()
    manual = db.scalars(
        select(MultibaggerResearch).where(MultibaggerResearch.symbol.in_(variants))
    ).first()

    row = compute_rerating(plain, mom, fund, inst, manual)
    existing = db.get(ReratingKpi, plain)
    cols = (
        "nms",
        "nms_band",
        "price_regime",
        "earnings_acceleration",
        "narrative_crowding",
        "mcs",
        "historical_similarity",
        "frgs",
        "frgs_confidence",
        "egr_ratio",
        "egr_norm",
        "egr_label",
        "expected_growth_index",
        "price_rerating_index",
        "phase_label",
        "phase_confidence",
        "risk_label",
        "lifecycle_x",
        "lifecycle_y",
        "confidence",
        "computed_at",
    )
    if existing:
        for col in cols:
            setattr(existing, col, getattr(row, col))
    else:
        db.add(row)
    db.commit()
    return {"status": "ok", "nms": row.nms, "phase": row.phase_label}


def _build_unified_one(db: Session, symbol: str) -> dict[str, Any]:
    from .unified_snapshot import build_unified_snapshot

    result = build_unified_snapshot(db, symbols=[_plain(symbol)])
    built = int(result.get("built") or 0)
    return {"status": "ok" if built > 0 else "empty", "result": result}


def _clear_dirty(db: Session, symbol: str) -> None:
    plain = _plain(symbol)
    row = db.get(StockResultsCalendar, plain)
    if row is None:
        return
    row.needs_refresh = False
    row.last_checked_at = datetime.now(timezone.utc)
    db.commit()


def refresh_dirty_symbols(
    db: Session,
    *,
    max_symbols: int = 25,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Refresh symbols with needs_refresh=True (prefer tracked).

    Per symbol, in order (each try/except):
      1. fundamentals force-refresh
      2. screener refresh (skip if disabled/blocked)
      3. rerating recompute (via compute_rerating)
      4. build_unified_snapshot(symbols=[sym])
      5. clear needs_refresh only if unified step succeeded

    Never raises. Returns per-symbol step results + totals.
    """
    global _LAST_RUN
    started = datetime.now(timezone.utc)
    symbols = _load_dirty_symbols(db, max_symbols=max_symbols)
    per_symbol: list[dict[str, Any]] = []
    totals = {
        "selected": len(symbols),
        "fundamentals_ok": 0,
        "screener_ok": 0,
        "screener_skipped": 0,
        "rerating_ok": 0,
        "unified_ok": 0,
        "cleared": 0,
        "errors": 0,
    }

    if dry_run:
        out = {
            "status": "dry_run",
            "dry_run": True,
            "started_at": started.isoformat(),
            "symbols": symbols,
            "per_symbol": [
                {
                    "symbol": s,
                    "planned": [
                        "fundamentals",
                        "screener",
                        "rerating",
                        "unified_snapshot",
                        "clear_needs_refresh_if_unified_ok",
                    ],
                }
                for s in symbols
            ],
            "totals": totals,
        }
        _LAST_RUN = {**out, "finished_at": datetime.now(timezone.utc).isoformat()}
        return out

    for sym in symbols:
        steps: dict[str, Any] = {}
        unified_ok = False

        # 1. Fundamentals
        try:
            steps["fundamentals"] = _refresh_fundamentals_one(db, sym)
            if steps["fundamentals"].get("status") == "ok":
                totals["fundamentals_ok"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.exception("event_refresh: fundamentals failed for %s", sym)
            steps["fundamentals"] = {"status": "error", "error": str(exc)[:200]}
            totals["errors"] += 1

        # 2. Screener
        try:
            steps["screener"] = _refresh_screener_one(db, sym)
            st = steps["screener"].get("status")
            if st == "ok":
                totals["screener_ok"] += 1
            elif st == "skipped":
                totals["screener_skipped"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.exception("event_refresh: screener failed for %s", sym)
            steps["screener"] = {"status": "error", "error": str(exc)[:200]}
            totals["errors"] += 1

        # 3. Rerating
        try:
            steps["rerating"] = _refresh_rerating_one(db, sym)
            if steps["rerating"].get("status") == "ok":
                totals["rerating_ok"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.exception("event_refresh: rerating failed for %s", sym)
            steps["rerating"] = {
                "status": "error",
                "error": str(exc)[:200],
                "note": "no dedicated refresh_rerating_symbol; used compute_rerating",
            }
            totals["errors"] += 1

        # 4. Unified snapshot (also records What's Changed)
        try:
            steps["unified"] = _build_unified_one(db, sym)
            # Any non-raising return counts as rebuild success (may be empty sources).
            unified_ok = isinstance(steps["unified"].get("result"), dict)
            if unified_ok:
                totals["unified_ok"] += 1
                if steps["unified"].get("status") == "empty":
                    steps["unified"]["note"] = "rebuild_ok_but_zero_rows"
        except Exception as exc:  # noqa: BLE001
            logger.exception("event_refresh: unified failed for %s", sym)
            steps["unified"] = {"status": "error", "error": str(exc)[:200]}
            totals["errors"] += 1
            unified_ok = False

        # 5. Clear dirty only when unified rebuild succeeded
        cleared = False
        if unified_ok:
            try:
                _clear_dirty(db, sym)
                cleared = True
                totals["cleared"] += 1
                steps["clear_dirty"] = {"status": "ok"}
            except Exception as exc:  # noqa: BLE001
                logger.exception("event_refresh: clear dirty failed for %s", sym)
                steps["clear_dirty"] = {"status": "error", "error": str(exc)[:200]}
                totals["errors"] += 1
        else:
            steps["clear_dirty"] = {"status": "skipped", "reason": "unified_not_ok"}

        per_symbol.append({"symbol": sym, "cleared": cleared, "steps": steps})

    finished = datetime.now(timezone.utc)
    out = {
        "status": "ok",
        "dry_run": False,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "elapsed_seconds": round((finished - started).total_seconds(), 2),
        "symbols": symbols,
        "per_symbol": per_symbol,
        "totals": totals,
        "notes": {
            "rerating": "used compute_rerating + upsert (no refresh_rerating_symbol API)",
            "screener": "skipped when SCREENER_API_ENABLED=false or fetch errors",
        },
    }
    _LAST_RUN = out
    return out


def get_refresh_status(db: Session) -> dict[str, Any]:
    """Counts of dirty symbols / oldest dirty date / last run metadata."""
    dirty_count = (
        db.scalar(
            select(func.count())
            .select_from(StockResultsCalendar)
            .where(StockResultsCalendar.needs_refresh == True)  # noqa: E712
        )
        or 0
    )
    oldest = db.scalar(
        select(func.min(StockResultsCalendar.results_date)).where(
            StockResultsCalendar.needs_refresh == True  # noqa: E712
        )
    )
    tracked = _tracked_symbols(db)
    dirty_rows = db.scalars(
        select(StockResultsCalendar).where(StockResultsCalendar.needs_refresh == True)  # noqa: E712
    ).all()
    dirty_tracked = sum(1 for r in dirty_rows if _plain(r.symbol) in tracked)
    sample = [
        {
            "symbol": r.symbol,
            "quarter": r.latest_quarter,
            "results_date": r.results_date.isoformat() if r.results_date else None,
            "tracked": _plain(r.symbol) in tracked,
        }
        for r in sorted(
            dirty_rows,
            key=lambda x: (x.results_date or date.max, x.symbol),
        )[:15]
    ]
    return {
        "running": _RUNNING,
        "dirty_count": int(dirty_count),
        "dirty_tracked_count": dirty_tracked,
        "oldest_dirty_date": oldest.isoformat() if oldest else None,
        "last_run": _LAST_RUN,
        "pending_sample": sample,
    }


def try_acquire_run_lock() -> bool:
    """Non-blocking acquire for concurrent-run guard. Caller must release."""
    global _RUNNING
    acquired = _RUN_LOCK.acquire(blocking=False)
    if not acquired:
        return False
    if _RUNNING:
        _RUN_LOCK.release()
        return False
    _RUNNING = True
    return True


def release_run_lock() -> None:
    global _RUNNING
    _RUNNING = False
    try:
        _RUN_LOCK.release()
    except RuntimeError:
        pass


def is_running() -> bool:
    return _RUNNING
