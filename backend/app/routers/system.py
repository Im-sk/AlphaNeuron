"""System summary: a plain-language view of what the app has been doing (problems, jobs, data freshness)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import log_summary as ls

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/summary")
def system_summary(
    hours: int = Query(24, ge=1, le=168, description="Look-back window"),
    format: str = Query("json", pattern="^(json|text)$"),
    ai: bool = Query(False, description="Add a short AI-written paragraph (NaraRouter; sends the text report to it)"),
    probe: bool = Query(False, description="Also check DNS reachability of Yahoo / Kite / NSE"),
    db: Session = Depends(get_db),
):
    s = ls.summarize(hours, db=db, probe=probe)
    narrative, ai_error = ls.ai_narrative(s) if ai else (None, None)
    if format == "text":
        return PlainTextResponse(ls.render_text(s, narrative))
    s["ai_narrative"], s["ai_error"] = narrative, ai_error
    return s
