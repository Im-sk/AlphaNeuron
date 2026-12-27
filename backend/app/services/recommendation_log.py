"""Recommendation log service — daily per-holding snapshot for forward calibration.

``log_recommendations`` upserts one row per (log_date, account_scope, symbol); the latest
run of the day wins. It NEVER raises (logging must not break analysis).
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import IndexHistoryCache
from ..models_reco_log import RecommendationLog
from .pie_config import SCORE_VERSION
from .symbols import plain_symbol
from app.services.numeric import safe_float

logger = logging.getLogger(__name__)

NIFTY_SYMBOL = "^NSEI"

_FLOAT_COLS = (
    "growth_visibility", "mps", "gv_coverage", "mps_coverage", "conviction",
    "thesis_health", "allocation_score", "gap_pct", "weight_pct", "target_low",
    "target_high", "drawdown_52w_pct", "close_price", "benchmark_close",
)
_STR_COLS = (
    "rec_raw", "rec_after_vetoes", "rec_final", "momentum_classification",
    "market_validation", "exit_state", "sector",
)


def ensure_table(db: Session) -> None:
    """Create ``recommendation_log`` if missing (standalone use, no init_db)."""
    RecommendationLog.__table__.create(bind=db.get_bind(), checkfirst=True)


def _benchmark_close(db: Session, on: date) -> Optional[float]:
    """NIFTY close on/before ``on`` from index_history_cache (within 7 days), else None."""
    try:
        rows = db.scalars(
            select(IndexHistoryCache).where(IndexHistoryCache.symbol == NIFTY_SYMBOL)
        ).all()
    except Exception:  # noqa: BLE001
        return None
    best: Optional[tuple[str, float]] = None
    lo = (on - timedelta(days=7)).isoformat()
    hi = on.isoformat()
    for row in rows:
        try:
            raw = json.loads(row.data_json or "[]")
        except (TypeError, ValueError):
            continue
        if not isinstance(raw, list):
            continue
        for p in raw:
            if not isinstance(p, dict):
                continue
            d, c = str(p.get("date") or "")[:10], p.get("close")
            if c is None or not (lo <= d <= hi):
                continue
            try:
                if best is None or d > best[0]:
                    best = (d, float(c))
            except (TypeError, ValueError):
                continue
    return best[1] if best else None


def _num(v: Any) -> Optional[float]:
    return safe_float(v, reject_nan=False, reject_inf=False)


def log_recommendations(
    db: Session,
    scope: str,
    holdings_payload: Iterable[Mapping[str, Any]],
    *,
    log_date: Optional[date] = None,
    commit: bool = True,
) -> int:
    """Upsert one row per payload dict (keys = column names). Returns rows written; never raises."""
    try:
        ensure_table(db)
        day = log_date or date.today()
        scope_n = (scope or "all").strip().lower() or "all"
        bench = _benchmark_close(db, day)
        n = 0
        for item in holdings_payload:
            symbol = plain_symbol(str(item.get("symbol") or ""))
            if not symbol:
                continue
            row = db.scalars(
                select(RecommendationLog).where(
                    RecommendationLog.log_date == day,
                    RecommendationLog.account_scope == scope_n,
                    RecommendationLog.symbol == symbol,
                )
            ).first()
            if row is None:
                row = RecommendationLog(log_date=day, account_scope=scope_n, symbol=symbol,
                                        score_version=SCORE_VERSION)
                db.add(row)
            row.score_version = str(item.get("score_version") or SCORE_VERSION)
            for c in _FLOAT_COLS:
                setattr(row, c, _num(item.get(c)))
            for c in _STR_COLS:
                v = item.get(c)
                setattr(row, c, None if v is None else str(v))
            if row.benchmark_close is None:
                row.benchmark_close = bench
            oc = item.get("observed_channels")
            row.observed_channels = json.dumps(list(oc)) if oc is not None else None
            vr = item.get("veto_reasons")
            row.veto_reasons = json.dumps(list(vr)) if vr is not None else None
            n += 1
        if commit:
            db.commit()
        else:
            db.flush()
        return n
    except Exception:  # noqa: BLE001
        logger.exception("recommendation_log: write failed (non-fatal)")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return 0


def _row_dict(r: RecommendationLog) -> dict[str, Any]:
    out: dict[str, Any] = {
        "log_date": r.log_date.isoformat(),
        "account_scope": r.account_scope,
        "symbol": r.symbol,
        "score_version": r.score_version,
        "observed_channels": json.loads(r.observed_channels) if r.observed_channels else [],
        "veto_reasons": json.loads(r.veto_reasons) if r.veto_reasons else [],
        "created_at": r.created_at.isoformat() if isinstance(r.created_at, datetime) else None,
    }
    for c in _FLOAT_COLS + _STR_COLS:
        out[c] = getattr(r, c)
    return out


def get_recent_log(
    db: Session, scope: str = "all", symbol: Optional[str] = None, days: int = 30
) -> list[dict[str, Any]]:
    """Read-only: rows for the last ``days`` days, newest first. Never raises."""
    try:
        ensure_table(db)
        scope_n = (scope or "all").strip().lower() or "all"
        since = date.today() - timedelta(days=max(0, int(days)))
        q = select(RecommendationLog).where(
            RecommendationLog.account_scope == scope_n,
            RecommendationLog.log_date >= since,
        )
        if symbol:
            q = q.where(RecommendationLog.symbol == plain_symbol(symbol))
        q = q.order_by(RecommendationLog.log_date.desc(), RecommendationLog.symbol)
        return [_row_dict(r) for r in db.scalars(q).all()]
    except Exception:  # noqa: BLE001
        logger.exception("recommendation_log: read failed")
        return []
