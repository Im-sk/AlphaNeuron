"""Public shareholding service — orchestration, reconciliation, persistence.

Resolves a list of symbols to fully-validated quarterly history by querying
all enabled adapters in priority order, normalising each row, reconciling
overlapping quarters across sources, persisting both raw rows
(``shareholding_history``) and the latest snapshot (``institutional_momentum``
side via the dependent scorer), and emitting audit events for every parse
failure or anomaly so the data pipeline is observable.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import settings
from ...db import SessionLocal
from ...models import Holding, ShareholdingHistory, WatchlistItem
from ..audit import log_event
from .models import QuarterRow, ShareholdingSnapshot
from .normalizer import compute_changes, validate_row
from .nse_xbrl_adapter import NseXbrlAdapter
from .screener_adapter import ScreenerShareholdingAdapter

logger = logging.getLogger(__name__)


# Priority order: lower number wins per quarter. Official NSE XBRL first, Screener as
# the fallback (multi-quarter history). These are the only two sources that have ever
# produced data; the NSE/BSE JSON, BSE-PDF and Tickertape adapters were disabled or
# returned nothing and were removed 2026-12-18 (see wiki/SIMPLIFICATION_AUDIT.md).
_ADAPTERS = [
    NseXbrlAdapter(),
    ScreenerShareholdingAdapter(),
]

_SOURCE_PRIORITY = {"nse_xbrl": 0, "screener": 5}

_BASE_CONFIDENCE = {"nse_xbrl": 0.92, "screener": 0.55}


# ── Public API ────────────────────────────────────────────────────────


def get_shareholding(
    db: Session,
    symbols: Iterable[str],
    *,
    force_refresh: bool = False,
) -> dict[str, ShareholdingSnapshot]:
    cleaned = _clean_symbols(symbols)
    if not cleaned:
        return {}

    out: dict[str, ShareholdingSnapshot] = {}
    for symbol in cleaned:
        latest_fetched = _latest_cached_freshness(db, symbol)
        if not force_refresh and _fresh(latest_fetched):
            out[symbol] = _load_history_from_cache(db, symbol)
            continue

        per_source: dict[str, list[QuarterRow]] = {}
        for adapter in _ADAPTERS:
            if not adapter.enabled:
                continue
            try:
                rows = adapter.fetch(symbol)
            except Exception as exc:  # noqa: BLE001 - adapters must never break the batch
                logger.info("Adapter %s failed for %s: %s", adapter.name, symbol, exc)
                log_event(
                    db,
                    event_type="shareholding_source_failure",
                    message=f"{adapter.name} failed for {symbol}: {exc}",
                    symbol=symbol,
                    source=adapter.name,
                    severity="warning",
                )
                rows = []
            if not rows:
                continue
            validated = []
            for row in rows:
                validate_row(row)
                if row.anomalies:
                    log_event(
                        db,
                        event_type="shareholding_anomaly",
                        message=f"{adapter.name}/{symbol}/{row.quarter}: {','.join(row.anomalies)}",
                        symbol=symbol,
                        source=adapter.name,
                        severity="info",
                        payload={"sum_pct": row.sum_check_pct, "anomalies": row.anomalies},
                    )
                validated.append(row)
            per_source[adapter.name] = validated

        history, source_label, conf = _reconcile(per_source)
        history = compute_changes(history)
        for row in history:
            row.confidence_score = max(row.confidence_score, conf)

        _persist_history(db, symbol, history)
        if not history:
            log_event(
                db,
                event_type="shareholding_missing",
                message=f"No shareholding history found across sources for {symbol}",
                symbol=symbol,
                severity="warning",
            )
        out[symbol] = ShareholdingSnapshot(
            symbol=symbol, history=history, source=source_label, confidence_score=conf,
        )
    return out


def refresh_stale_shareholding(limit: int = 100) -> dict[str, int]:
    """Scheduler hook — refresh shareholding for holdings + watchlist symbols."""
    with SessionLocal() as db:
        holding_symbols = set(db.scalars(select(Holding.symbol)).all())
        watchlist_symbols = set(db.scalars(select(WatchlistItem.symbol)).all())
        symbols = sorted(holding_symbols | watchlist_symbols)
        if not symbols:
            return {"attempted": 0, "updated": 0}
        cached_freshness: dict[str, Optional[datetime]] = {
            s: _latest_cached_freshness(db, s) for s in symbols
        }
        stale = [s for s in symbols if not _fresh(cached_freshness.get(s))][: max(1, min(limit, 500))]
        if not stale:
            return {"attempted": 0, "updated": 0}
        result = get_shareholding(db, stale, force_refresh=True)
        updated = sum(1 for snap in result.values() if snap.history)
        # Refresh dependent institutional momentum rows so the UI sees changes
        # right away. Local import to avoid a circular dependency at module load.
        from ..institutional_momentum import score_institutional  # noqa: WPS433

        score_institutional(db, stale, snapshots=result)
        logger.info("Shareholding refresh: attempted=%d updated=%d", len(stale), updated)
        return {"attempted": len(stale), "updated": updated}


# ── Internals ────────────────────────────────────────────────────────


def _clean_symbols(symbols: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in symbols:
        s = (raw or "").strip().upper()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _fresh(dt: Optional[datetime]) -> bool:
    if dt is None:
        return False
    t = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() < settings.shareholding_cache_ttl_seconds


def _latest_cached_freshness(db: Session, symbol: str) -> Optional[datetime]:
    return db.scalar(
        select(ShareholdingHistory.fetched_at)
        .where(ShareholdingHistory.symbol == symbol)
        .order_by(ShareholdingHistory.fetched_at.desc())
        .limit(1)
    )


def _reconcile(per_source: dict[str, list[QuarterRow]]) -> tuple[list[QuarterRow], str, float]:
    merged: dict[str, QuarterRow] = {}
    sources_used: set[str] = set()
    for source_name, rows in per_source.items():
        for row in rows:
            existing = merged.get(row.quarter)
            if existing is None or _SOURCE_PRIORITY.get(source_name, 99) < _SOURCE_PRIORITY.get(existing.source, 99):
                merged[row.quarter] = row
                sources_used.add(source_name)
    history = sorted(merged.values(), key=lambda r: r.quarter)
    if not history:
        return [], "missing", 0.0
    best_source = min((r.source for r in history), key=lambda s: _SOURCE_PRIORITY.get(s, 99))
    base_conf = _BASE_CONFIDENCE.get(best_source, 0.4)
    coverage_bonus = min(len(history) / 8, 1.0) * 0.30
    conf = max(0.0, min(base_conf + coverage_bonus, 1.0))
    return history, "+".join(sorted(sources_used)) if sources_used else best_source, conf


def _persist_history(db: Session, symbol: str, history: list[QuarterRow]) -> None:
    if not history:
        return
    quarters = [r.quarter for r in history]
    existing = {
        (row.quarter, row.source): row
        for row in db.scalars(
            select(ShareholdingHistory).where(
                ShareholdingHistory.symbol == symbol,
                ShareholdingHistory.quarter.in_(quarters),
            )
        ).all()
    }
    now = datetime.now(timezone.utc)
    for row in history:
        key = (row.quarter, row.source)
        existing_row = existing.get(key)
        if existing_row is None:
            existing_row = ShareholdingHistory(symbol=symbol, quarter=row.quarter, source=row.source)
            db.add(existing_row)
        existing_row.quarter_label = row.quarter_label
        existing_row.quarter_end = row.quarter_end
        existing_row.promoter_holding = row.promoter_holding
        existing_row.fii_holding = row.fii_holding
        existing_row.dii_holding = row.dii_holding
        existing_row.mutual_fund_holding = row.mutual_fund_holding
        existing_row.insurance_holding = row.insurance_holding
        existing_row.government_holding = row.government_holding
        existing_row.retail_holding = row.retail_holding
        existing_row.others_holding = row.others_holding
        existing_row.pledged_pct = row.pledged_pct
        existing_row.promoter_change = getattr(row, "promoter_change", None)
        existing_row.fii_change = getattr(row, "fii_change", None)
        existing_row.dii_change = getattr(row, "dii_change", None)
        existing_row.mutual_fund_change = getattr(row, "mutual_fund_change", None)
        existing_row.retail_change = getattr(row, "retail_change", None)
        existing_row.insurance_change = getattr(row, "insurance_change", None)
        existing_row.pledged_change = getattr(row, "pledged_change", None)
        existing_row.confidence_score = row.confidence_score
        # Preserve any anomaly flags so audit downstream can read them.
        payload = dict(row.payload or {})
        if row.anomalies:
            payload["anomalies"] = row.anomalies
        if row.sum_check_pct is not None:
            payload["sum_check_pct"] = row.sum_check_pct
        existing_row.payload_json = json.dumps(payload)
        existing_row.fetched_at = now
    db.commit()


def _load_history_from_cache(db: Session, symbol: str) -> ShareholdingSnapshot:
    rows = db.scalars(
        select(ShareholdingHistory)
        .where(ShareholdingHistory.symbol == symbol)
        .order_by(ShareholdingHistory.quarter.asc())
    ).all()
    if not rows:
        return ShareholdingSnapshot(symbol=symbol)

    history: list[QuarterRow] = []
    for row in rows:
        qrow = QuarterRow(
            quarter=row.quarter,
            quarter_label=row.quarter_label,
            quarter_end=row.quarter_end,
            promoter_holding=row.promoter_holding,
            fii_holding=row.fii_holding,
            dii_holding=row.dii_holding,
            mutual_fund_holding=row.mutual_fund_holding,
            insurance_holding=row.insurance_holding,
            government_holding=row.government_holding,
            retail_holding=row.retail_holding,
            others_holding=row.others_holding,
            pledged_pct=row.pledged_pct,
            source=row.source,
            confidence_score=row.confidence_score or 0.0,
        )
        for f in (
            "promoter_change", "fii_change", "dii_change",
            "mutual_fund_change", "retail_change", "insurance_change", "pledged_change",
        ):
            v = getattr(row, f, None)
            if v is not None:
                setattr(qrow, f, v)
        history.append(qrow)

    # If the same quarter has rows from multiple sources, prefer the highest-
    # priority one. (Same logic as `_reconcile` but applied to cached rows.)
    by_quarter: dict[str, QuarterRow] = {}
    for q in history:
        cur = by_quarter.get(q.quarter)
        if cur is None or _SOURCE_PRIORITY.get(q.source, 99) < _SOURCE_PRIORITY.get(cur.source, 99):
            by_quarter[q.quarter] = q
    history = sorted(by_quarter.values(), key=lambda r: r.quarter)
    history = compute_changes(history)
    sources = sorted({r.source for r in history})
    conf = max((r.confidence_score for r in history), default=0.0)
    return ShareholdingSnapshot(
        symbol=symbol, history=history, source="+".join(sources), confidence_score=conf,
    )
