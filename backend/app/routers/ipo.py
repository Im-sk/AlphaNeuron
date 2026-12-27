"""
IPO router — endpoints for the IPO universe used by the IPO Trading strategy scanner.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import IPOListing
from ..services.ipo_fetcher import refresh_ipo_listings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ipo", tags=["ipo"])


class IPOListingRead(BaseModel):
    symbol: str
    company_name: Optional[str]
    listing_date: Optional[date]
    issue_price: Optional[float]
    exchange: str
    source: str

    model_config = {"from_attributes": True}


# ── GET listings ──────────────────────────────────────────────────────────────

@router.get("/listings", response_model=list[IPOListingRead])
def get_ipo_listings(months: int = 12, db: Session = Depends(get_db)):
    """Return IPO listings from the last `months` months."""
    from datetime import timedelta
    cutoff = date.today() - timedelta(days=months * 30)
    rows = db.scalars(
        select(IPOListing)
        .where(IPOListing.listing_date >= cutoff)
        .order_by(IPOListing.listing_date.desc())
    ).all()
    return rows


# ── POST refresh (manual trigger) ────────────────────────────────────────────

@router.post("/refresh")
def trigger_ipo_refresh(background_tasks: BackgroundTasks):
    """Manually trigger an IPO universe refresh from NSE (runs in background)."""
    background_tasks.add_task(_do_refresh)
    return {"status": "refresh_queued"}


def _do_refresh():
    try:
        result = refresh_ipo_listings()
        logger.info("ipo refresh complete: %s", result)
    except Exception as exc:
        logger.exception("ipo refresh failed: %s", exc)


# ── GET summary (count + last fetched) ───────────────────────────────────────

@router.get("/summary")
def ipo_summary(db: Session = Depends(get_db)):
    from sqlalchemy import func as sqlfunc
    total = db.scalar(select(sqlfunc.count()).select_from(IPOListing))
    latest_row = db.scalars(
        select(IPOListing).order_by(IPOListing.fetched_at.desc()).limit(1)
    ).first()
    return {
        "total": total,
        "last_fetched_at": latest_row.fetched_at.isoformat() if latest_row else None,
    }
