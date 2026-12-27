"""100X Multibagger Research API routes."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import MultibaggerResearch
from ..services import multibagger_service as svc

router = APIRouter(prefix="/api/multibagger", tags=["multibagger"])


class ResearchCreate(BaseModel):
    symbol: str
    name: Optional[str] = None
    sector: Optional[str] = None
    theme: Optional[str] = None


class ResearchUpdate(BaseModel):
    name: Optional[str] = None
    sector: Optional[str] = None
    theme: Optional[str] = None
    notes_moat: Optional[str] = None
    notes_mgmt: Optional[str] = None
    notes_order_book: Optional[str] = None
    notes_capex: Optional[str] = None
    notes_risks: Optional[str] = None
    notes_industry_runway: Optional[str] = None
    notes_customer_concentration: Optional[str] = None
    export_revenue_pct: Optional[float] = None
    score_mgmt_execution: Optional[float] = Field(None, ge=0, le=10)
    score_order_book: Optional[float] = Field(None, ge=0, le=10)
    score_capex: Optional[float] = Field(None, ge=0, le=10)
    score_moat: Optional[float] = Field(None, ge=0, le=10)
    score_industry_tailwind: Optional[float] = Field(None, ge=0, le=10)


class SnapshotCreate(BaseModel):
    quarter_label: Optional[str] = None
    notes: Optional[str] = None
    score_mgmt_execution: Optional[float] = Field(None, ge=0, le=10)
    score_order_book: Optional[float] = Field(None, ge=0, le=10)
    score_capex: Optional[float] = Field(None, ge=0, le=10)
    score_moat: Optional[float] = Field(None, ge=0, le=10)
    score_industry_tailwind: Optional[float] = Field(None, ge=0, le=10)


_universe_refresh_running = False


@router.get("/universe/status")
def universe_status_v2(db: Session = Depends(get_db)) -> dict:
    """Coverage of stock_fundamentals across the NSE universe (includes refresh_running flag)."""
    base = svc.universe_status(db)
    base["refresh_running"] = _universe_refresh_running
    return base


@router.post("/universe/refresh")
def universe_refresh(background_tasks: BackgroundTasks) -> dict:
    """Queue a background job to gradually seed Yahoo fundamentals for missing NSE symbols.

    Architecture:
    - Runs entirely in background — UI immediately reads existing DB data
    - Processes missing symbols in batches of 50 with 2s pauses between batches
    - Never blocks UI; scanner shows whatever is already in stock_fundamentals
    - Screener is NOT called here — only Yahoo (no SSL noise)
    - Takes ~30 min for a cold DB; subsequent runs are near-instant (only new symbols)

    The scanner page shows current DB coverage and re-queries after job completes.
    """
    global _universe_refresh_running
    if _universe_refresh_running:
        return {"status": "already_running", "message": "Universe seed already in progress."}

    def _run() -> None:
        import time
        global _universe_refresh_running
        _universe_refresh_running = True
        try:
            from ..services.fundamentals import seed_nse_universe_fundamentals
            total_seeded = 0
            while True:
                result = seed_nse_universe_fundamentals(batch_size=50)
                total_seeded += result.get("updated", 0)
                if result.get("remaining", 0) == 0:
                    break
                time.sleep(2)  # rate-limit: pause 2s between batches
        finally:
            _universe_refresh_running = False

    background_tasks.add_task(_run)
    return {
        "status": "queued",
        "message": "Seeding missing NSE symbols in background (50/batch, 2s pause). Scanner reads DB immediately.",
    }


@router.get("/screen")
def screen_multibagger(
    mcap_min: float = Query(500.0, ge=0),
    mcap_max: float = Query(10000.0, ge=0),
    min_sales_growth: float = Query(10.0),
    min_roce: float = Query(0.0),
    min_roe: float = Query(0.0),
    min_score: float = Query(0.0, ge=0, le=100),
    fii_buying_only: bool = Query(False),
    sector: Optional[str] = Query(None),
    theme: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return svc.screen_stocks(
        db,
        mcap_min=mcap_min,
        mcap_max=mcap_max,
        min_sales_growth=min_sales_growth,
        min_roce=min_roce,
        min_roe=min_roe,
        min_score=min_score,
        fii_buying_only=fii_buying_only,
        sector=sector,
        theme=theme,
        limit=limit,
    )


@router.get("/universe-status")
def get_universe_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    return svc.universe_status(db)


@router.get("/research")
def list_research(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return svc.list_research(db)


@router.post("/research")
def create_research(
    body: ResearchCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = svc.add_research(
        db,
        body.symbol,
        name=body.name,
        sector=body.sector,
        theme=body.theme,
    )
    # Trigger Screener fetch in background for this symbol so ROCE/ROE populate.
    # Safe no-op when Screener is blocked — Yahoo data already in DB.
    def _fetch_screener_for_symbol() -> None:
        try:
            from ..services.screener_refresh import refresh_screener_symbol
            from ..db import SessionLocal
            with SessionLocal() as bg_db:
                status = refresh_screener_symbol(bg_db, body.symbol)
                if status == "ok":
                    # Also refresh unified snapshot for this symbol
                    from ..services.fundamentals import get_fundamentals
                    get_fundamentals(bg_db, [body.symbol], force_refresh=True)
        except Exception:
            pass  # never block the response
    background_tasks.add_task(_fetch_screener_for_symbol)
    return {"id": row.id, "symbol": row.symbol, "status": "created"}


@router.put("/research/{research_id}")
def update_research_entry(
    research_id: int,
    body: ResearchUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        row = svc.update_research(db, research_id, body.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"id": row.id, "symbol": row.symbol, "status": "updated"}


@router.delete("/research/{research_id}")
def delete_research_entry(research_id: int, db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        svc.delete_research(db, research_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {"status": "deleted"}


@router.post("/research/{research_id}/snapshot")
def create_snapshot(
    research_id: int,
    body: SnapshotCreate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    overrides: dict[str, float] = {}
    for k in (
        "score_mgmt_execution",
        "score_order_book",
        "score_capex",
        "score_moat",
        "score_industry_tailwind",
    ):
        v = getattr(body, k, None)
        if v is not None:
            overrides[k.replace("score_", "")] = v
    try:
        snap = svc.take_snapshot(
            db,
            research_id,
            quarter_label=body.quarter_label,
            notes=body.notes,
            manual_overrides=overrides or None,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return {
        "id": snap.id,
        "quarter_label": snap.quarter_label,
        "multibagger_score": snap.multibagger_score,
        "tier": snap.tier,
        "status": "snapshot_created",
    }


@router.get("/research/{research_id}/history")
def get_history(research_id: int, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    row = db.get(MultibaggerResearch, research_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Research entry not found")
    return svc.snapshot_history(db, research_id)


@router.get("/research/{research_id}/suggest-scores")
def suggest_scores(research_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Auto-compute smart suggestions for the 5 manual pillar scores.

    Uses fundamentals (ROE, ROCE, margins, growth) + momentum (sector, returns)
    already in the DB — no external API calls. Returns scores 0–10 with a
    short reason string for each so the user can see WHY the score was suggested.

    User can always override; these are starting points, not locked values.
    """
    from ..services.auto_pillar_suggest import suggest_manual_pillars
    row = db.get(MultibaggerResearch, research_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Research entry not found")
    return suggest_manual_pillars(db, row.symbol)
