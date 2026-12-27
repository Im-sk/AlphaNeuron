"""Detailed chart history endpoint for the Watchlist popup.

Reuses the centralised market-data service so the candles, lookback window
and corporate-action handling all flow through `ohlcv_daily` — no isolated
download paths, no duplicate cache logic.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas.common import Candle, ChartHistoryResponse
from ..services.market_data import get_daily_ohlcv
from app.services.numeric import safe_float

router = APIRouter(prefix="/api/chart", tags=["chart"])


# Range → (lookback days to fetch, slice days to return).  We always pull a
# bit extra so technical overlays (EMA, etc.) added later have warmup data
# available; the response slice is sized to the user's choice.
_RANGES: dict[str, tuple[int, int]] = {
    "1D": (10, 2),       # ~last 1 trading day window with a few sessions of context
    "1W": (40, 8),
    "1M": (90, 32),
    "3M": (200, 95),
    "6M": (320, 190),
    "1Y": (520, 380),
    "3Y": (1250, 1100),
    "5Y": (2000, 1850),
}


_safe_float = safe_float


@router.get("/history/{symbol}", response_model=ChartHistoryResponse)
def get_chart_history(
    symbol: str,
    range: str = Query("3M", description="One of 1D, 1W, 1M, 3M, 6M, 1Y"),
    db: Session = Depends(get_db),
) -> ChartHistoryResponse:
    """Return daily OHLCV candles for the requested time range.

    Source: cached `ohlcv_daily`, refreshed lazily by the market-data service
    when the cached window is incomplete.  The returned list is sorted oldest
    → newest so the frontend chart library can ingest it directly.
    """
    sym = symbol.strip().upper()
    if not sym:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "symbol required")

    key = range.upper()
    if key not in _RANGES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"range must be one of {sorted(_RANGES.keys())}",
        )
    lookback_days, slice_days = _RANGES[key]
    frames = get_daily_ohlcv(db, [sym], lookback_days=lookback_days)
    frame: pd.DataFrame = frames.get(sym, pd.DataFrame())
    if frame.empty:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No OHLCV data available for {sym}.",
        )

    # Take the trailing `slice_days` rows so the chart renders the requested
    # window without truncating warmup history that may still be in the cache.
    if slice_days > 0:
        frame = frame.tail(slice_days)

    candles: list[Candle] = []
    for ts, row in frame.iterrows():
        try:
            d = ts.date() if hasattr(ts, "date") else date.fromisoformat(str(ts)[:10])
        except Exception:  # noqa: BLE001 - skip malformed rows
            continue
        candles.append(
            Candle(
                time=d,
                open=_safe_float(row.get("Open")),
                high=_safe_float(row.get("High")),
                low=_safe_float(row.get("Low")),
                close=_safe_float(row.get("Close")),
                volume=_safe_float(row.get("Volume")),
            )
        )

    return ChartHistoryResponse(symbol=sym, range=key, candles=candles)
