"""PIE config + position-range API.

Wire in main.py with:
    from .routers.pie_config import router as pie_config_router
    app.include_router(pie_config_router)
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.pie_config import config_status, get_config, validate_config
from ..services.position_ranges import portfolio_position_ranges

router = APIRouter(prefix="/api/pie", tags=["pie-config"])


@router.get("/config")
def pie_config() -> dict:
    """Effective PIE config + source file status. No PUT yet."""
    cfg = get_config()
    status = config_status()
    problems = validate_config(cfg)
    return {
        "config": cfg.to_dict(),
        "source": status,
        "validation_ok": len(problems) == 0,
        "validation_problems": problems,
    }


@router.get("/position-ranges")
def position_ranges(
    accounts: Optional[str] = Query(default="all", description="Account scope (default all)"),
    db: Session = Depends(get_db),
) -> dict:
    """Per-holding target weight ranges + ACCUMULATE/HOLD/TRIM/REDUCE actions."""
    return portfolio_position_ranges(db, accounts_param=accounts or "all")
