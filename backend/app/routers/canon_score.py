"""Canon library score API — Phase 1 deterministic composite (§12.9).

Registered in app/main.py.
"""

from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.canon_score import compute_canon_score, list_canon_scores

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/canon-score", tags=["canon-score"])


@router.get("")
def canon_score_list(
    scope: Literal["watchlist", "holdings", "all"] = Query(default="watchlist"),
    preset: Optional[str] = Query(
        default=None,
        description="Filter by preset tag (e.g. 'Graham-style value')",
    ),
    min_score: Optional[float] = Query(default=None, ge=0, le=100),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict:
    """List canon scores for watchlist / holdings / all. Never raises."""
    try:
        return list_canon_scores(
            db,
            scope=scope,
            preset=preset,
            min_score=min_score,
            limit=limit,
        )
    except Exception:  # noqa: BLE001
        logger.exception("canon_score_list endpoint failed")
        return {
            "scope": scope,
            "preset": preset,
            "min_score": min_score,
            "limit": limit,
            "count": 0,
            "total_scanned": 0,
            "items": [],
            "data_gaps": ["endpoint_error"],
        }


@router.get("/{symbol}")
def canon_score_one(symbol: str, db: Session = Depends(get_db)) -> dict:
    """Canon library score for one symbol (five framework sub-scores). Never raises."""
    try:
        return compute_canon_score(db, symbol)
    except Exception:  # noqa: BLE001
        logger.exception("canon_score_one endpoint failed for %s", symbol)
        return {
            "symbol": (symbol or "").strip().upper(),
            "overall": None,
            "band": "Insufficient",
            "sub_scores": [],
            "presets": [],
            "data_gaps": ["endpoint_error"],
            "confidence": "Low",
        }
