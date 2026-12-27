"""Lazy-cached Yahoo Finance forward EPS & consensus growth estimates.

Caches per-symbol analyst forward estimates in ``forward_estimate_cache`` with
a 7-day TTL (24h TTL for negative misses on uncovered micro-caps) so Growth
Scenarios stay fast and resilient even when offline.
"""

from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import yfinance as yf
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models_financials import ForwardEstimateCache, ensure_table
from .symbols import plain_symbol
from .yfinance_client import to_yf_symbol

logger = logging.getLogger(__name__)

_FETCH_TIMEOUT_S = 12.0
_CACHE_TTL_DAYS = 7
_MISS_TTL_HOURS = 24


def _num(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _df_growth(df: Any, key: str) -> Optional[float]:
    if df is None or getattr(df, "empty", True):
        return None
    try:
        if "growth" not in df.columns or key not in df.index:
            return None
        return _num(df.loc[key, "growth"])
    except Exception:  # noqa: BLE001
        return None


def _fetch_yf_forward(symbol: str) -> Optional[dict[str, Any]]:
    plain = plain_symbol(symbol)
    candidates = [to_yf_symbol(plain)]
    bo = f"{plain}.BO"
    if bo not in candidates:
        candidates.append(bo)

    for ticker_sym in candidates:
        try:
            t = yf.Ticker(ticker_sym)
            info = getattr(t, "info", None) or {}
            ee = getattr(t, "earnings_estimate", None)
            re = getattr(t, "revenue_estimate", None)

            fwd_eps = _num(info.get("forwardEps"))
            tr_eps = _num(info.get("trailingEps"))
            fwd_pe = _num(info.get("forwardPE"))
            payout = _num(info.get("payoutRatio"))
            eg0 = _df_growth(ee, "0y")
            eg1 = _df_growth(ee, "+1y")
            rg0 = _df_growth(re, "0y")
            rg1 = _df_growth(re, "+1y")

            target = _num(info.get("targetMeanPrice"))
            analysts = int(_num(info.get("numberOfAnalystOpinions")) or 0)

            if any(v is not None for v in (fwd_eps, fwd_pe, eg0, eg1, rg0, rg1, payout, target)):
                return {
                    "forward_eps": fwd_eps,
                    "trailing_eps": tr_eps,
                    "forward_pe": fwd_pe,
                    "consensus_eps_growth_0y": eg0,
                    "consensus_eps_growth_1y": eg1,
                    "consensus_rev_growth_0y": rg0,
                    "consensus_rev_growth_1y": rg1,
                    "payout_ratio": payout,
                    "target_mean_price": target,
                    "analyst_count": analysts,
                    "source": "yahoo_consensus",
                }
        except Exception as exc:  # noqa: BLE001
            logger.debug("forward_estimates yf %s failed: %s", ticker_sym, exc)
    return None


def _row_to_dict(row: ForwardEstimateCache) -> dict[str, Any]:
    return {
        "forward_eps": row.forward_eps,
        "trailing_eps": row.trailing_eps,
        "forward_pe": row.forward_pe,
        "consensus_eps_growth_0y": row.consensus_eps_growth_0y,
        "consensus_eps_growth_1y": row.consensus_eps_growth_1y,
        "consensus_rev_growth_0y": row.consensus_rev_growth_0y,
        "consensus_rev_growth_1y": row.consensus_rev_growth_1y,
        "payout_ratio": row.payout_ratio,
        "source": row.source,
    }


def _is_fresh(row: Optional[ForwardEstimateCache]) -> bool:
    if row is None or row.fetched_at is None:
        return False
    ts = row.fetched_at
    ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - ts
    if row.source == "unavailable":
        return age < timedelta(hours=_MISS_TTL_HOURS)
    return age < timedelta(days=_CACHE_TTL_DAYS)


def get_forward_estimates(
    db: Session,
    symbol: str,
    *,
    force_refresh: bool = False,
    allow_live_fetch: bool = True,
) -> Optional[dict[str, Any]]:
    """Return cached or lazily fetched Yahoo analyst forward estimates for ``symbol``."""
    try:
        ensure_table(db)
        plain = plain_symbol(symbol)
        if not plain or len(plain) > 25:
            return None

        row = db.scalar(
            select(ForwardEstimateCache).where(ForwardEstimateCache.symbol == plain)
        )
        if not force_refresh and _is_fresh(row):
            return None if row and row.source == "unavailable" else _row_to_dict(row)  # type: ignore[arg-type]

        if not allow_live_fetch:
            return None if (row is None or row.source == "unavailable") else _row_to_dict(row)

        fetched: Optional[dict[str, Any]] = None
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                fetched = pool.submit(_fetch_yf_forward, plain).result(
                    timeout=_FETCH_TIMEOUT_S
                )
        except FuturesTimeout:
            logger.debug("forward_estimates timeout for %s", plain)
            return None if (row is None or row.source == "unavailable") else _row_to_dict(row)
        except Exception as exc:  # noqa: BLE001
            logger.debug("forward_estimates fetch error for %s: %s", plain, exc)
            return None if (row is None or row.source == "unavailable") else _row_to_dict(row)

        now = datetime.now(timezone.utc)
        if row is None:
            row = ForwardEstimateCache(symbol=plain, fetched_at=now)
            db.add(row)

        if fetched is None and row.source not in (None, "unavailable") and row.forward_eps is not None:
            return _row_to_dict(row)  # a failed lookup (network, rate limit) keeps the last good figures

        if fetched is None:
            row.source = "unavailable"
            row.fetched_at = now
            db.commit()
            return None

        row.forward_eps = fetched["forward_eps"]
        row.trailing_eps = fetched["trailing_eps"]
        row.forward_pe = fetched["forward_pe"]
        row.consensus_eps_growth_0y = fetched["consensus_eps_growth_0y"]
        row.consensus_eps_growth_1y = fetched["consensus_eps_growth_1y"]
        row.consensus_rev_growth_0y = fetched["consensus_rev_growth_0y"]
        row.consensus_rev_growth_1y = fetched["consensus_rev_growth_1y"]
        row.payout_ratio = fetched["payout_ratio"]
        row.target_mean_price = fetched.get("target_mean_price")
        row.analyst_count = fetched.get("analyst_count", 0)
        row.source = fetched["source"]
        row.fetched_at = now
        db.commit()
        return _row_to_dict(row)
    except Exception as exc:  # noqa: BLE001
        logger.debug("get_forward_estimates failed for %s: %s", symbol, exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
