"""Top-up daily index history used by the regime detector.

Writes into ``index_history_cache`` (same table/columns ``regime_detector`` reads:
``symbol``, ``range_key``, ``data_json`` list of ``{date, close}``).

Fetches ONLY missing recent daily candles via the existing Yahoo helpers
(``_yf_download_closes`` / ``_fetch_history_points``) so the circuit breaker and
crumb-reset path are respected. Never raises — returns a status dict.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import IndexHistoryCache
from .regime_detector import DAILY_RANGE_KEYS, NIFTY_SYMBOL
from .yfinance_client import _fetch_history_points, _yf_download_closes

logger = logging.getLogger(__name__)


def _parse_points(data_json: Optional[str]) -> dict[str, float]:
    by_date: dict[str, float] = {}
    try:
        raw = json.loads(data_json or "[]")
    except (TypeError, ValueError):
        return by_date
    if not isinstance(raw, list):
        return by_date
    for p in raw:
        if not isinstance(p, dict):
            continue
        d, c = p.get("date"), p.get("close")
        if d is None or c is None:
            continue
        try:
            by_date[str(d)[:10]] = float(c)
        except (TypeError, ValueError):
            continue
    return by_date


def _points_list(by_date: dict[str, float]) -> list[dict[str, Any]]:
    return [{"date": d, "close": by_date[d]} for d in sorted(by_date.keys())]


def _fetch_missing_daily(symbol: str, start: date) -> list[dict[str, Any]]:
    """Fetch daily closes from ``start`` (inclusive) via Yahoo helpers."""
    start_dt = datetime(start.year, start.month, start.day)
    closes = _yf_download_closes([symbol], start_dt, None)
    points: list[dict[str, Any]] = []
    if closes is not None and not closes.empty:
        col = symbol if symbol in closes.columns else closes.columns[0]
        for idx, val in closes[col].dropna().items():
            d = idx.date() if hasattr(idx, "date") else idx
            key = d.isoformat() if hasattr(d, "isoformat") else str(d)[:10]
            try:
                points.append({"date": key, "close": float(val)})
            except (TypeError, ValueError):
                continue
        if points:
            return points

    # Fallback: period-based single-ticker history (also never raises).
    period = "3mo" if (date.today() - start).days > 25 else "1mo"
    return _fetch_history_points(symbol, period, "1d")


def refresh_nifty_history(db: Session, *, symbol: str = NIFTY_SYMBOL) -> dict[str, Any]:
    """Top up daily ``index_history_cache`` rows for ``symbol`` (default ``^NSEI``).

    Idempotent. Never raises.

    Returns::
        {status, rows_added, latest_bar, error?}
    """
    symbol = (symbol or NIFTY_SYMBOL).strip() or NIFTY_SYMBOL
    latest_bar: Optional[str] = None
    try:
        rows = list(
            db.scalars(
                select(IndexHistoryCache).where(
                    IndexHistoryCache.symbol == symbol,
                    IndexHistoryCache.range_key.in_(DAILY_RANGE_KEYS),
                )
            ).all()
        )
        by_range: dict[str, IndexHistoryCache] = {r.range_key: r for r in rows}

        merged: dict[str, float] = {}
        for r in rows:
            merged.update(_parse_points(r.data_json))
        if merged:
            latest_bar = max(merged.keys())

        today = date.today()
        if latest_bar is not None:
            tip = date.fromisoformat(latest_bar)
            if (today - tip).days <= 1:
                return {
                    "status": "ok",
                    "rows_added": 0,
                    "latest_bar": latest_bar,
                }
            fetch_from = tip  # inclusive overlap so tip close can refresh
        else:
            fetch_from = today - timedelta(days=400)

        new_points = _fetch_missing_daily(symbol, fetch_from)
        if not new_points:
            return {
                "status": "error",
                "rows_added": 0,
                "latest_bar": latest_bar,
                "error": "yahoo_returned_no_points",
            }

        if latest_bar is not None:
            new_points = [p for p in new_points if p["date"] >= latest_bar]
        if not new_points:
            return {
                "status": "ok",
                "rows_added": 0,
                "latest_bar": latest_bar,
            }

        now = datetime.now(timezone.utc)
        prev_dates = set(merged.keys())

        for rk in DAILY_RANGE_KEYS:
            row = by_range.get(rk)
            existing = _parse_points(row.data_json if row else None)
            for p in new_points:
                existing[p["date"]] = float(p["close"])
            payload = json.dumps(_points_list(existing))
            if row is None:
                # Seed missing daily range so regime merge stays complete.
                if rk != "1Y" and not existing:
                    continue
                row = IndexHistoryCache(
                    symbol=symbol,
                    range_key=rk,
                    data_json=payload,
                    fetched_at=now,
                )
                db.add(row)
                by_range[rk] = row
            else:
                row.data_json = payload
                row.fetched_at = now
            for p in new_points:
                merged[p["date"]] = float(p["close"])

        new_dates = set(merged.keys()) - prev_dates
        rows_added = len(new_dates)
        new_tip = max(merged.keys()) if merged else latest_bar

        db.commit()
        return {
            "status": "ok",
            "rows_added": rows_added,
            "latest_bar": new_tip,
        }
    except Exception as exc:  # noqa: BLE001 — never raise
        logger.warning("refresh_nifty_history failed for %s: %s", symbol, exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return {
            "status": "error",
            "rows_added": 0,
            "latest_bar": latest_bar,
            "error": f"{type(exc).__name__}: {exc}",
        }
