"""Screener.in data refresh service.

ARCHITECTURE
============
screener_cache table (raw, weekly TTL)
    ↓ merges into
stock_fundamentals (reconciled from all sources)
    ↓ feeds
stock_momentum, rerating_kpi, portfolio_score_snapshots (computed)
    ↓ serves
Watchlist, Portfolio Optimizer, Multibagger, Rerating KPIs

The screener_cache acts as an independent raw-source store.
Even when Screener.in is blocked, the last fetched values are available.
The reconciler in fundamentals.py picks Screener data first (Tier 1)
when available and fresh.

Refresh cadence:
  - Manual:    POST /api/screener/refresh  (button in Watchlist page)
  - Automatic: Sunday 08:30 IST weekly     (snapshot_job.py scheduler)

UNIT SCALE (intentional — safer option)
=======================================
Percent-like fields (roe, roce, dividend_yield, margins, sales_growth,
profit_growth) are stored as RATIOS (e.g. 0.24 for 24% ROE) because
``_parse_number(..., is_pct=True)`` divides by 100. debt_to_equity is a
plain ratio. Downstream readers must normalise via
``units.normalize_pct(..., source="screener"|"screener_cache")`` —
``unified_snapshot`` already does this. Do NOT change stored scale
without updating every screener_cache consumer.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Holding, ScreenerCache, StockFundamentals, WatchlistItem

logger = logging.getLogger(__name__)

# How long Screener cache rows are considered fresh (no refetch needed)
SCREENER_CACHE_TTL_DAYS = 7

_SCREENER_HEADERS = {"User-Agent": "Mozilla/5.0 (AlphaNeuron fundamentals)"}

# Compounded growth: prefer 3 Years, then TTM (document choice for INT-3).
_GROWTH_PERIOD_PREFERENCE = ("3 Years", "TTM", "3 Year", "3 Yrs")


def _parse_number(text: str, is_pct: bool = False) -> Optional[float]:
    """Parse a number from Screener HTML text.

    When is_pct=True, store as RATIO (12% → 0.12) for screener_cache
    consistency with historical rows and units._RATIO_SOURCES.
    """
    clean = re.sub(r"[₹,% ]", "", text.strip())
    try:
        v = float(clean)
        return v / 100.0 if is_pct else v
    except (ValueError, TypeError):
        return None


def _after_label(text: str, labels: list[str]) -> Optional[str]:
    """Return the first number-like token after any label (top-card metrics)."""
    for label in labels:
        m = re.search(rf"{re.escape(label)}\s*([₹\d,.\-%]+)", text, flags=re.IGNORECASE)
        if m:
            return m.group(1)
    return None


def _parse_compounded_growth(text: str, section_labels: tuple[str, ...]) -> Optional[float]:
    """Extract compounded growth as a RATIO (is_pct scale).

    Screener flattens to text like::

        Compounded Sales Growth 10 Years 25% 5 Years 30% 3 Years 45% TTM 50%

    A naive ``label + next number`` match wrongly captures ``10`` from
    ``10 Years`` → 0.10 for every symbol. Prefer **3 Years**, then **TTM**.
    """
    section = None
    for label in section_labels:
        m = re.search(re.escape(label), text, flags=re.IGNORECASE)
        if m:
            section = text[m.end() : m.end() + 400]
            break
    if not section:
        return None

    # Stop at the next major compounded block if present.
    for stopper in (
        "Compounded Profit Growth",
        "Compounded Sales Growth",
        "Stock Price CAGR",
        "Return on Equity",
    ):
        cut = re.search(re.escape(stopper), section, flags=re.IGNORECASE)
        if cut and cut.start() > 0:
            section = section[: cut.start()]
            break

    for period in _GROWTH_PERIOD_PREFERENCE:
        # "3 Years" / "3 Years:" / "3 Years 45%" / "TTM: 12.5 %"
        pat = rf"{re.escape(period)}\s*:?\s*([-+]?\d[\d,]*(?:\.\d+)?)\s*%?"
        m = re.search(pat, section, flags=re.IGNORECASE)
        if m:
            return _parse_number(m.group(1), is_pct=True)
    return None


def parse_screener_page_text(text: str) -> dict[str, Optional[float]]:
    """Parse flattened Screener page text into screener_cache field dict.

    Public for unit tests (no network). Growth fields use 3Y then TTM.
    """
    def _after(labels: list[str]) -> Optional[str]:
        return _after_label(text, labels)

    return {
        "pe":               _parse_number(_after(["Stock P/E", "P/E"]) or ""),
        "roe":              _parse_number(_after(["ROE", "Return on equity"]) or "", is_pct=True),
        "roce":             _parse_number(_after(["ROCE", "Return on capital employed"]) or "", is_pct=True),
        "eps":              _parse_number(_after(["EPS"]) or ""),
        "book_value":       _parse_number(_after(["Book Value"]) or ""),
        "market_cap":       _parse_number(_after(["Market Cap"]) or ""),
        "dividend_yield":   _parse_number(_after(["Dividend Yield"]) or "", is_pct=True),
        "debt_to_equity":   _parse_number(_after(["Debt to equity", "Debt / Equity"]) or ""),
        "operating_margin": _parse_number(_after(["OPM", "Operating Profit Margin"]) or "", is_pct=True),
        "net_profit_margin": _parse_number(_after(["NPM", "Net Profit Margin"]) or "", is_pct=True),
        # 3-year compounded (fallback TTM); stored as ratio via is_pct=True
        "sales_growth":     _parse_compounded_growth(
            text, ("Compounded Sales Growth", "Sales Growth")
        ),
        "profit_growth":    _parse_compounded_growth(
            text, ("Compounded Profit Growth", "Profit Growth")
        ),
    }


def _fetch_screener_one(symbol: str) -> tuple[dict, str]:
    """Fetch one symbol from Screener. Returns (data_dict, status)."""
    urls = [
        f"https://www.screener.in/company/{symbol}/consolidated/",
        f"https://www.screener.in/company/{symbol}/",
    ]
    from .fundamentals import screener_get, screener_page_rank

    best = ""
    for url in urls:
        try:
            with httpx.Client(timeout=15.0, follow_redirects=True, headers=_SCREENER_HEADERS) as client:
                resp = screener_get(client, url)
                if resp.status_code == 404:
                    continue
                if resp.status_code != 200:
                    logger.warning("Screener %s: HTTP %d", symbol, resp.status_code)
                    if best:
                        break
                    return {}, "error"
                text = BeautifulSoup(resp.text, "html.parser").get_text(" ", strip=True)
        except Exception as exc:
            logger.info("Screener %s fetch failed: %s", symbol, exc)
            if best:
                break
            return {}, "error"

        if screener_page_rank(text) > screener_page_rank(best):
            best = text
        if screener_page_rank(best) == 2:
            break

    if not best:
        return {}, "not_found"
    data = parse_screener_page_text(best)
    has_data = any(v is not None for v in data.values())
    return data, ("ok" if has_data else "not_found")


def _all_symbols(db: Session) -> list[str]:
    wl = {s.strip().upper() for s in db.scalars(select(WatchlistItem.symbol)).all() if s}
    hl = {h.symbol.strip().upper() for h in db.scalars(select(Holding)).all()}
    return sorted(wl | hl)


def is_screener_fresh(db: Session, symbol: str) -> bool:
    """True if screener_cache has a recent enough row for this symbol."""
    row = db.get(ScreenerCache, symbol.upper())
    if row is None:
        return False
    age = datetime.now(timezone.utc) - row.fetched_at.replace(tzinfo=timezone.utc)
    return age < timedelta(days=SCREENER_CACHE_TTL_DAYS) and row.fetch_status == "ok"


def get_screener_cached(db: Session, symbol: str) -> Optional[ScreenerCache]:
    """Return cached Screener row if it exists (regardless of freshness)."""
    return db.get(ScreenerCache, symbol.upper())


def refresh_screener_symbol(db: Session, symbol: str) -> str:
    """Fetch one symbol from Screener and upsert into screener_cache. Returns status."""
    if not settings.screener_api_enabled:
        return "disabled"
    data, status = _fetch_screener_one(symbol.upper())
    now = datetime.now(timezone.utc)
    row = db.get(ScreenerCache, symbol.upper())
    if row is None:
        row = ScreenerCache(symbol=symbol.upper())
        db.add(row)
    row.fetch_status = status
    row.fetched_at = now
    if status == "ok":
        for field, value in data.items():
            if value is not None:
                setattr(row, field, value)
    db.commit()
    return status


def refresh_screener_data(
    db: Session,
    *,
    symbols: Optional[list[str]] = None,
    skip_fresh: bool = True,
) -> dict:
    """Fetch Screener data for all (or specified) symbols → screener_cache → stock_fundamentals.

    Args:
        skip_fresh: If True, skip symbols whose screener_cache row is within TTL.
                    Set False for a forced full refresh.

    Returns summary dict.
    """
    if not settings.screener_api_enabled:
        return {
            "status": "disabled",
            "message": "Screener API disabled. Set SCREENER_API_ENABLED=true in .env.",
        }

    target = symbols or _all_symbols(db)
    if not target:
        return {"status": "no_symbols", "fetched": 0}

    if skip_fresh:
        target = [s for s in target if not is_screener_fresh(db, s)]
        if not target:
            return {"status": "all_fresh", "skipped": len(_all_symbols(db))}

    logger.info("Screener refresh: %d symbols to fetch", len(target))
    started = datetime.now(timezone.utc)
    counts = {"ok": 0, "not_found": 0, "error": 0}

    for symbol in target:
        status = refresh_screener_symbol(db, symbol)
        counts[status if status in counts else "error"] += 1
        logger.debug("Screener %s: %s", symbol, status)

    # After populating screener_cache, refresh stock_fundamentals for symbols that got data
    enriched_syms = [
        r.symbol for r in db.scalars(
            select(ScreenerCache).where(ScreenerCache.symbol.in_(target), ScreenerCache.fetch_status == "ok")
        ).all()
    ]
    if enriched_syms:
        from .fundamentals import get_fundamentals
        get_fundamentals(db, enriched_syms, force_refresh=True)
        logger.info("Screener: refreshed stock_fundamentals for %d symbols", len(enriched_syms))

    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    return {
        "status": "ok",
        "symbols_requested": len(target),
        "screener_ok": counts["ok"],
        "not_found": counts["not_found"],
        "errors": counts["error"],
        "elapsed_seconds": round(elapsed, 1),
        "refreshed_at": started.isoformat(),
    }


def get_screener_coverage(db: Session) -> dict:
    """Current Screener coverage stats."""
    all_syms = _all_symbols(db)
    cached_rows = db.scalars(
        select(ScreenerCache).where(ScreenerCache.symbol.in_(all_syms))
    ).all()
    ok_rows = [r for r in cached_rows if r.fetch_status == "ok"]
    fresh_rows = [r for r in ok_rows if is_screener_fresh(db, r.symbol)]
    latest = max((r.fetched_at for r in cached_rows), default=None)

    return {
        "total_symbols": len(all_syms),
        "screener_cached": len(ok_rows),
        "screener_fresh": len(fresh_rows),
        "screener_enabled": settings.screener_api_enabled,
        "cache_ttl_days": SCREENER_CACHE_TTL_DAYS,
        "last_refresh": latest.isoformat() if latest else None,
        "symbols_with_data": sorted(r.symbol for r in ok_rows),
    }
