"""Public REST API for the shareholding page.

GET /api/shareholding/{symbol}        — full quarterly history + reconciled meta
GET /api/shareholding/{symbol}/refresh — force-refresh from upstream sources
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import ShareholdingHistory
from ..schemas.common import (
    FilingMetaRead,
    OfficialFilingsResponse,
    ShareholdingQuarter,
    ShareholdingResponse,
)
from ..services.shareholding import get_filings, get_shareholding

router = APIRouter(prefix="/api/shareholding", tags=["shareholding"])


def _is_stale(fetched_at: Optional[datetime]) -> bool:
    if fetched_at is None:
        return True
    t = fetched_at if fetched_at.tzinfo else fetched_at.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() >= settings.shareholding_cache_ttl_seconds


def _serialize(symbol: str, db: Session, *, force_refresh: bool) -> ShareholdingResponse:
    snapshots = get_shareholding(db, [symbol], force_refresh=force_refresh)
    snap = snapshots.get(symbol.strip().upper())
    if snap is None or not snap.history:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No shareholding data found for {symbol}. "
            "The symbol may not be in any watchlist (pre-cached data unavailable) "
            "and live fetch from upstream sources failed — this can happen on "
            "networks with outbound HTTPS filtering. "
            "Add the symbol to a watchlist to pre-fetch it during the next nightly refresh.",
        )

    # Look up the underlying ShareholdingHistory rows so we can surface the
    # parse-time anomalies + source per quarter exactly as persisted.
    history_rows = {
        (row.quarter, row.source): row
        for row in db.scalars(
            select(ShareholdingHistory).where(
                ShareholdingHistory.symbol == symbol.strip().upper(),
            )
        ).all()
    }

    out_history: list[ShareholdingQuarter] = []
    latest_fetched: Optional[datetime] = None
    for r in snap.history:
        db_row = history_rows.get((r.quarter, r.source))
        anomalies: list[str] = []
        sum_check: Optional[float] = None
        if db_row and db_row.payload_json:
            try:
                payload = json.loads(db_row.payload_json)
            except ValueError:
                payload = {}
            if isinstance(payload, dict):
                a = payload.get("anomalies") or []
                if isinstance(a, list):
                    anomalies = [str(x) for x in a]
                if "sum_check_pct" in payload:
                    sum_check = payload.get("sum_check_pct")
        if db_row and db_row.fetched_at:
            t = db_row.fetched_at
            t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
            if latest_fetched is None or t > latest_fetched:
                latest_fetched = t
        out_history.append(
            ShareholdingQuarter(
                quarter=r.quarter,
                quarter_label=r.quarter_label,
                quarter_end=r.quarter_end,
                promoter_holding=r.promoter_holding,
                fii_holding=r.fii_holding,
                dii_holding=r.dii_holding,
                mutual_fund_holding=r.mutual_fund_holding,
                insurance_holding=r.insurance_holding,
                government_holding=r.government_holding,
                retail_holding=r.retail_holding,
                others_holding=r.others_holding,
                pledged_pct=r.pledged_pct,
                promoter_change=getattr(r, "promoter_change", None),
                fii_change=getattr(r, "fii_change", None),
                dii_change=getattr(r, "dii_change", None),
                mutual_fund_change=getattr(r, "mutual_fund_change", None),
                retail_change=getattr(r, "retail_change", None),
                insurance_change=getattr(r, "insurance_change", None),
                pledged_change=getattr(r, "pledged_change", None),
                source=r.source,
                confidence_score=r.confidence_score,
                sum_check_pct=sum_check,
                anomalies=anomalies,
            )
        )

    return ShareholdingResponse(
        symbol=symbol.strip().upper(),
        source=snap.source,
        confidence_score=snap.confidence_score,
        is_stale=_is_stale(latest_fetched),
        fetched_at=latest_fetched,
        history=out_history,
    )


@router.get("/{symbol}", response_model=ShareholdingResponse)
def get_pattern(symbol: str, db: Session = Depends(get_db)) -> ShareholdingResponse:
    return _serialize(symbol, db, force_refresh=False)


@router.get("/{symbol}/refresh", response_model=ShareholdingResponse)
def refresh_pattern(symbol: str, db: Session = Depends(get_db)) -> ShareholdingResponse:
    return _serialize(symbol, db, force_refresh=True)


@router.get("/{symbol}/filings", response_model=OfficialFilingsResponse)
def list_official_filings(
    symbol: str,
    parse_latest: bool = True,
) -> OfficialFilingsResponse:
    """Stage-2 pipeline: official NSE/BSE filings with best-effort numeric extraction.

    Always returns a 200 with whatever could be assembled — parse failures
    are reported in the `notes` list rather than as an HTTP error so the UI
    can still render the filing-list view for verification.
    """
    result = get_filings(symbol, parse_latest=parse_latest)
    parsed_quarters = [
        ShareholdingQuarter(
            quarter=r.quarter or "",
            quarter_label=r.quarter_label,
            quarter_end=r.quarter_end,
            promoter_holding=r.promoter_holding,
            fii_holding=r.fii_holding,
            dii_holding=r.dii_holding,
            mutual_fund_holding=r.mutual_fund_holding,
            insurance_holding=r.insurance_holding,
            government_holding=r.government_holding,
            retail_holding=r.retail_holding,
            others_holding=r.others_holding,
            pledged_pct=r.pledged_pct,
            source=r.source,
            confidence_score=r.confidence_score,
            sum_check_pct=r.sum_check_pct,
            anomalies=r.anomalies,
        )
        for r in result.parsed_rows
    ]
    return OfficialFilingsResponse(
        symbol=symbol.strip().upper(),
        nse=[
            FilingMetaRead(
                exchange=f.exchange, symbol=f.symbol, period=f.period,
                quarter=f.quarter, quarter_end=f.quarter_end,
                submission_date=f.submission_date,
                submission_link=f.submission_link, file_type=f.file_type,
            )
            for f in result.nse
        ],
        bse=[
            FilingMetaRead(
                exchange=f.exchange, symbol=f.symbol, period=f.period,
                quarter=f.quarter, quarter_end=f.quarter_end,
                submission_date=f.submission_date,
                submission_link=f.submission_link, file_type=f.file_type,
            )
            for f in result.bse
        ],
        parsed_rows=parsed_quarters,
        notes=result.notes,
    )
