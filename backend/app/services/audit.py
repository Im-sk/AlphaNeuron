from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import DataAuditLog, DeliveryMetric, StockFundamentals, StockMomentum


def log_event(
    db: Session,
    *,
    event_type: str,
    message: str,
    symbol: Optional[str] = None,
    source: Optional[str] = None,
    severity: str = "info",
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(
        DataAuditLog(
            event_type=event_type,
            symbol=symbol,
            source=source,
            severity=severity,
            message=message,
            payload_json=json.dumps(payload or {}),
        )
    )
    db.commit()


def data_quality_summary(db: Session) -> dict[str, Any]:
    stale_cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    fundamentals_total = db.scalar(select(func.count(StockFundamentals.symbol))) or 0
    fundamentals_low = (
        db.scalar(
            select(func.count(StockFundamentals.symbol)).where(
                (StockFundamentals.confidence_score.is_(None))
                | (StockFundamentals.confidence_score < 0.5)
            )
        )
        or 0
    )
    fundamentals_stale = (
        db.scalar(
            select(func.count(StockFundamentals.symbol)).where(
                StockFundamentals.updated_at < stale_cutoff
            )
        )
        or 0
    )
    momentum_total = db.scalar(select(func.count(StockMomentum.symbol))) or 0
    delivery_total = db.scalar(select(func.count(DeliveryMetric.symbol))) or 0
    audit_recent = (
        db.scalar(
            select(func.count(DataAuditLog.id)).where(
                DataAuditLog.created_at >= datetime.now(timezone.utc) - timedelta(days=1)
            )
        )
        or 0
    )
    return {
        "fundamentals_total": fundamentals_total,
        "fundamentals_low_confidence": fundamentals_low,
        "fundamentals_stale_7d": fundamentals_stale,
        "momentum_total": momentum_total,
        "delivery_total": delivery_total,
        "audit_events_24h": audit_recent,
    }
