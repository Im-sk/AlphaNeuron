"""Score explainability API — D3.

Registered in app/main.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.score_explain import explain_all_scores, explain_score

router = APIRouter(prefix="/api/explain", tags=["explain"])


@router.get("/{symbol}/{score_type}")
def explain_one(symbol: str, score_type: str, db: Session = Depends(get_db)) -> dict:
    """Pillar breakdown + confidence + freshness + WHAT CHANGED for one score.

    Unknown score types return a degraded payload with ``data_gaps`` (never 500).
    """
    return explain_score(db, symbol, score_type)


@router.get("/{symbol}")
def explain_all(symbol: str, db: Session = Depends(get_db)) -> dict:
    """All available score explain payloads for a symbol."""
    return explain_all_scores(db, symbol)
