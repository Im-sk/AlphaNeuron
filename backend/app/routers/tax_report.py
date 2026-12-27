"""STCG / LTCG tax report API.

Registered in app/main.py.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.tax_report import DISCLAIMER, build_tax_report, trades_csv
from ..services.tax_statement import StatementError, parse_statement, reconcile, save_statement

router = APIRouter(prefix="/api/tax-report", tags=["tax-report"])


def _rate_param(v: Optional[float]) -> Optional[float]:
    """Accept rate as fraction (0.20) or percent (20)."""
    if v is None:
        return None
    if v > 1.0:
        return v / 100.0
    return v


@router.get("")
def tax_report(
    accounts: str = Query(default="all"),
    fy: Optional[str] = Query(default=None, description="e.g. 2025-26; omit for all FYs"),
    stcg_rate: Optional[float] = Query(default=None, description="What-if STCG rate (0.20 or 20)"),
    ltcg_rate: Optional[float] = Query(default=None, description="What-if LTCG rate (0.125 or 12.5)"),
    exemption: Optional[float] = Query(default=None, description="What-if LTCG exemption ₹"),
    db: Session = Depends(get_db),
) -> dict:
    """FY tax summary (STCG/LTCG). Estimate, not tax advice."""
    return build_tax_report(
        db,
        accounts=accounts,
        fy=fy,
        stcg_rate=_rate_param(stcg_rate),
        ltcg_rate=_rate_param(ltcg_rate),
        exemption=exemption,
        include_trades=False,
    )


@router.post("/statement")
async def upload_tax_statement(
    file: UploadFile = File(...),
    fy: Optional[str] = Query(default=None, description="FY if it can't be read from the file, e.g. 2026-27"),
    accounts: str = Query(default="all"),
    db: Session = Depends(get_db),
) -> dict:
    """Upload Zerodha Console Tax P&L (XLSX/CSV) → stored per FY → reconciliation vs app numbers."""
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large (max 10MB)")
    try:
        parsed = parse_statement(content, file.filename or "")
    except StatementError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    target = parsed.get("fy") or fy
    if not target:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not tell the financial year — pick an FY and retry")
    save_statement(parsed, target, file.filename or "")
    return reconcile(db, target, accounts)


@router.get("/reconcile")
def tax_reconcile(
    fy: str = Query(..., description="e.g. 2026-27"),
    accounts: str = Query(default="all"),
    db: Session = Depends(get_db),
) -> dict:
    """App FIFO numbers vs the last uploaded Console Tax P&L statement for ``fy``."""
    return reconcile(db, fy, accounts)


@router.get("/trades")
def tax_report_trades(
    accounts: str = Query(default="all"),
    fy: Optional[str] = Query(default=None, description="e.g. 2025-26; omit for all FYs"),
    format: str = Query(default="json", description="json | csv"),
    stcg_rate: Optional[float] = Query(default=None),
    ltcg_rate: Optional[float] = Query(default=None),
    exemption: Optional[float] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Per-trade Schedule 112A-style lines (JSON or downloadable CSV)."""
    report = build_tax_report(
        db,
        accounts=accounts,
        fy=fy,
        stcg_rate=_rate_param(stcg_rate),
        ltcg_rate=_rate_param(ltcg_rate),
        exemption=exemption,
        include_trades=True,
    )
    fmt = (format or "json").strip().lower()
    if fmt == "csv":
        body = trades_csv(report)
        fname = f"tax-report-{fy or 'all-fys'}.csv"
        return Response(
            content=body,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{fname}"',
                "X-Disclaimer": DISCLAIMER[:120],
            },
        )
    return report
