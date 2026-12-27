"""Sector/industry tag backfill for ohlcv_daily symbols (Yahoo quote info).

Sources of sector in the app (same resolution order as sector_rotation):
  1. stock_unified_snapshot.sector   (tracked symbols)
  2. price_cache.sector              (keyed SYMBOL.NS / SYMBOL.BO)

This module finds ohlcv symbols with neither and fills price_cache.

Write strategy (why stubs are made "price-safe"):
  price_cache.price is nullable, but get_quotes(serve_stale=True) returns an
  existing row as-is, so a price-less stub would surface a None LTP instead of
  triggering a synchronous Yahoo fetch. Therefore a new row is only created with
  a *real* price (Yahoo price, else last ohlcv close with an old fetched_at so
  the TTL treats it as stale). Existing rows only get sector/industry filled when
  empty; price/pe/etc. are never modified.

Reuses yfinance_client._fetch_quote_single (existing Yahoo path, no new HTTP)
and respects the shared ``yahoo_download`` circuit breaker plus its own
stop-after-5-consecutive-failures rule. Never raises.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import OhlcvDaily, PriceCache, StockUnifiedSnapshot
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

CANON_SECTORS = (
    "Technology", "Healthcare", "Industrials", "Basic Materials",
    "Consumer Cyclical", "Consumer Defensive", "Financial Services",
    "Energy", "Utilities", "Real Estate", "Communication Services",
)
_CANON_LOWER = {s.lower(): s for s in CANON_SECTORS}
_ALIASES = {
    "information technology": "Technology", "it": "Technology", "tech": "Technology",
    "health care": "Healthcare", "pharmaceuticals": "Healthcare",
    "industrial": "Industrials", "capital goods": "Industrials",
    "materials": "Basic Materials", "basic material": "Basic Materials",
    "consumer discretionary": "Consumer Cyclical", "consumer cyclicals": "Consumer Cyclical",
    "consumer staples": "Consumer Defensive", "consumer non-cyclical": "Consumer Defensive",
    "financials": "Financial Services", "financial": "Financial Services",
    "utility": "Utilities", "telecommunication services": "Communication Services",
    "communication": "Communication Services", "telecom": "Communication Services",
    "realty": "Real Estate",
}
MAX_CONSECUTIVE_FAILURES = 5
_STALE_TS = datetime(2000, 1, 1, tzinfo=timezone.utc)

RUN_LOCK = threading.Lock()


def normalize_sector(raw: Optional[str]) -> Optional[str]:
    """Map a Yahoo/other sector label onto the DB vocabulary; None if unmapped."""
    s = (raw or "").strip()
    if not s:
        return None
    k = s.lower()
    return _CANON_LOWER.get(k) or _ALIASES.get(k)


_plain = plain_symbol


def _sector_maps(db: Session) -> tuple[dict[str, str], dict[str, str]]:
    snap: dict[str, str] = {}
    for sym, sec in db.execute(select(StockUnifiedSnapshot.symbol, StockUnifiedSnapshot.sector)).all():
        if sym and (sec or "").strip():
            snap[_plain(sym)] = sec.strip()
    pc: dict[str, str] = {}
    for sym, sec in db.execute(select(PriceCache.symbol, PriceCache.sector)).all():
        if sym and (sec or "").strip():
            pc.setdefault(_plain(sym), sec.strip())
    return snap, pc


def _ohlcv_symbols(db: Session) -> list[str]:
    return sorted({_plain(s) for s in db.scalars(select(OhlcvDaily.symbol).distinct()).all() if s})


def missing_sector_symbols(db: Session) -> list[str]:
    """Bare ohlcv symbols with no sector in snapshot or price_cache."""
    snap, pc = _sector_maps(db)
    return [s for s in _ohlcv_symbols(db) if s not in snap and s not in pc]


def coverage_status(db: Session) -> dict[str, Any]:
    syms = _ohlcv_symbols(db)
    snap, pc = _sector_maps(db)
    by_source: Counter = Counter()
    by_sector: Counter = Counter()
    missing: list[str] = []
    for s in syms:
        if s in snap:
            by_source["stock_unified_snapshot"] += 1
            by_sector[snap[s]] += 1
        elif s in pc:
            by_source["price_cache"] += 1
            by_sector[pc[s]] += 1
        else:
            missing.append(s)
    total = len(syms)
    with_sec = total - len(missing)
    return {
        "ohlcv_symbols": total,
        "with_sector": with_sec,
        "without_sector": len(missing),
        "coverage_pct": round(100.0 * with_sec / total, 2) if total else 0.0,
        "by_source": dict(by_source),
        "by_sector": dict(sorted(by_sector.items(), key=lambda kv: -kv[1])),
        "missing_sample": missing[:25],
    }


def _last_closes(db: Session, bare: str) -> tuple[Optional[float], Optional[float]]:
    rows = db.execute(
        select(OhlcvDaily.close)
        .where(OhlcvDaily.symbol == bare, OhlcvDaily.close.is_not(None))
        .order_by(OhlcvDaily.trade_date.desc())
        .limit(2)
    ).all()
    closes = [float(r[0]) for r in rows]
    return (closes[0] if closes else None, closes[1] if len(closes) > 1 else None)


def _yahoo_quote(bare: str):
    """Fetch via the app's Yahoo helper: .NS first, then .BO if no sector."""
    from . import yfinance_client as yc

    best = None
    for suffix in (".NS", ".BO"):
        yf_sym = yc.to_yf_symbol(bare, "NSE" if suffix == ".NS" else "BSE")
        q = yc._fetch_quote_single(yf_sym)
        if best is None:
            best = q
        if q is not None and (q.sector or "").strip():
            return q
    return best


def _breaker_open() -> bool:
    try:
        from ..errors import get_breaker
        return bool(get_breaker("yahoo_download", max_failures=3, cooldown_minutes=30).is_open)
    except Exception:
        return False


def _write(db: Session, bare: str, q, sector: str) -> str:
    """Write sector/industry; returns 'updated_existing' | 'created_row'."""
    yf_sym = q.symbol if q is not None and q.symbol else f"{bare}.NS"
    rows = db.scalars(
        select(PriceCache).where(PriceCache.symbol.in_([f"{bare}.NS", f"{bare}.BO", bare]))
    ).all()
    if rows:
        for r in rows:
            if not (r.sector or "").strip():
                r.sector = sector
            if not (r.industry or "").strip() and q.industry:
                r.industry = q.industry[:80]
        db.commit()
        return "updated_existing"
    price, prev = q.price, q.previous_close
    fetched = datetime.now(timezone.utc)
    if price is None:
        price, prev2 = _last_closes(db, bare)
        prev = prev if prev is not None else prev2
        fetched = _STALE_TS  # stale => TTL logic refetches real quote
    db.add(PriceCache(
        symbol=yf_sym, price=price, previous_close=prev, pe=q.pe, peg=q.peg, beta=q.beta,
        roe=q.roe, roce=q.roce, sector=sector,
        industry=(q.industry or None) and q.industry[:80],
        market_cap=q.market_cap, long_name=(q.long_name or None) and q.long_name[:120],
        fetched_at=fetched,
    ))
    db.commit()
    return "created_row"


def backfill_sectors(db: Session, *, max_symbols: int = 400, pause_s: float = 0.5) -> dict[str, Any]:
    """Fill sector/industry for ohlcv symbols lacking one. Idempotent, resumable, never raises."""
    summary: dict[str, Any] = {
        "attempted": 0, "updated": 0, "created_rows": 0, "updated_existing": 0,
        "no_sector_from_yahoo": [], "unmapped": {}, "failed": [], "skipped_breaker": False,
        "stopped_early": False, "remaining": 0, "error": None,
    }
    try:
        todo = missing_sector_symbols(db)
        consecutive = 0
        for i, bare in enumerate(todo):
            if summary["attempted"] >= max_symbols:
                break
            if _breaker_open():
                summary["skipped_breaker"] = True
                summary["stopped_early"] = True
                break
            summary["attempted"] += 1
            try:
                q = _yahoo_quote(bare)
                raw = (q.sector if q is not None else None) or ""
                if not raw.strip():
                    summary["no_sector_from_yahoo"].append(bare)
                    empty = q is None or (q.price is None and not q.long_name)
                    consecutive = consecutive + 1 if empty else 0
                else:
                    consecutive = 0
                    sec = normalize_sector(raw)
                    if sec is None:
                        logger.warning("sector_backfill: unmapped Yahoo sector %r for %s", raw, bare)
                        summary["unmapped"][bare] = raw
                    else:
                        kind = _write(db, bare, q, sec)
                        summary["updated"] += 1
                        summary["created_rows" if kind == "created_row" else "updated_existing"] += 1
            except Exception as e:  # noqa: BLE001
                consecutive += 1
                try:
                    db.rollback()
                except Exception:
                    pass
                summary["failed"].append({"symbol": bare, "error": str(e)[:120]})
                logger.warning("sector_backfill: %s failed: %s", bare, e)
            if consecutive >= MAX_CONSECUTIVE_FAILURES:
                summary["stopped_early"] = True
                logger.warning("sector_backfill: stopping after %d consecutive failures", consecutive)
                break
            if pause_s > 0:
                time.sleep(pause_s)
        summary["remaining"] = len(missing_sector_symbols(db))
    except Exception as e:  # noqa: BLE001
        summary["error"] = str(e)[:200]
        logger.exception("sector_backfill failed")
    return summary
