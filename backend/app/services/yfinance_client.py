"""Thin wrapper around yfinance with DB-backed caching.

yfinance is free but rate-limited and occasionally flaky. We cache results in
SQLite so repeated requests within a TTL don't hit the network.

Symbol convention:
- Indian equities use the '.NS' suffix on Yahoo (NSE). BSE uses '.BO'.
- We assume NSE by default. Known ETFs that only list on BSE may need '.BO'.
- Indices use Yahoo's '^' prefix (e.g. ^NSEI).
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
import yfinance as yf
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import IndexCache, IndexHistoryCache, PriceCache
from ..schemas.common import IndexHistory, IndexHistoryPoint, SymbolSearchResult, WatchlistMetric
from .background_refresh import BackgroundRefresh
from .symbol_search_supplement import search_nse_equity_master, search_screener
from .nse_data import (
    get_bhavcopy_latest_close,
    get_bhavcopy_series,
    is_nse_listed,
)
from .symbols import plain_symbol, yf_symbol
from .price_math import pct_return

logger = logging.getLogger(__name__)

# ── Yahoo session crumb management ───────────────────────────────────────────
# yfinance uses a crumb+cookie pair that expires after several hours.
# When 401 "Invalid Crumb" is returned, we must clear the session cache and
# force a fresh crumb before retrying — otherwise every subsequent call fails.
_CRUMB_LOCK = threading.Lock()
_crumb_refresh_count = 0


def _reset_yf_session() -> None:
    """Force yfinance to fetch a fresh crumb and cookie pair.

    Called once when a 401 'Invalid Crumb' response is detected.
    yfinance ≥ 0.2.x caches the crumb in yfinance.utils._curlopt / requests
    session. Clearing it forces a new crumb fetch on the next call.
    """
    global _crumb_refresh_count
    with _CRUMB_LOCK:
        try:
            # yfinance 0.2.x+ uses a module-level session; clear it so next
            # Ticker() call fetches a fresh crumb automatically.
            import yfinance.utils as _yfu
            if hasattr(_yfu, "_requests_cache_session"):
                _yfu._requests_cache_session = None  # type: ignore[attr-defined]
            if hasattr(yf, "shared") and hasattr(yf.shared, "_ERRORS"):
                yf.shared._ERRORS.clear()
            # curl_cffi based sessions (yfinance ≥ 0.2.54)
            if hasattr(_yfu, "_curlopt"):
                _yfu._curlopt = {}  # type: ignore[attr-defined]
        except Exception as e:
            logger.debug("_reset_yf_session: partial reset — %s", e)
        _crumb_refresh_count += 1
        logger.info(
            "yfinance: session crumb reset #%d — 401 crumb expiry detected, refreshing",
            _crumb_refresh_count,
        )


def _is_crumb_error(exc: Exception) -> bool:
    """Return True if the exception indicates an expired/invalid Yahoo crumb."""
    msg = str(exc).lower()
    return "401" in msg or "invalid crumb" in msg or "unauthorized" in msg


# In-process set of symbols confirmed delisted/not-found on Yahoo.
# Once a symbol 404s AND is not in NSE master, it goes here and is never retried
# for the lifetime of the process — eliminates repeated Yahoo error log spam.
_CONFIRMED_DELISTED: set[str] = set()
_DELISTED_LOCK = threading.Lock()


def seed_delisted_skipset(symbols: list[str]) -> None:
    """Pre-populate the skip-set at startup so we never attempt Yahoo for these.

    Call this from db.py startup with symbols confirmed not in NSE master.
    Silences 404 errors before the first request even happens.
    """
    with _DELISTED_LOCK:
        for sym in symbols:
            plain = plain_symbol(sym)
            _CONFIRMED_DELISTED.add(plain)
            _CONFIRMED_DELISTED.add(f"{plain}.NS")
    if symbols:
        logger.info(
            "yfinance: pre-seeded delisted skip-set with %d symbol(s): %s",
            len(symbols), [s.replace(".NS", "") for s in symbols],
        )
YAHOO_SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
_IST = ZoneInfo("Asia/Kolkata")


def _yf_reference_closes(series: pd.Series) -> pd.Series:
    """Completed session closes only (exclude today's bar in IST), sorted."""
    if series.empty:
        return series
    s = series.dropna()
    if not s.index.is_monotonic_increasing:
        s = s.sort_index()
    today_ist = pd.Timestamp(datetime.now(_IST).date())
    return s[s.index < today_ist]


INDEX_DEFINITIONS: list[tuple[str, str]] = [
    ("^NSEI", "NIFTY 50"),
    ("^BSESN", "SENSEX"),
    ("^NSEBANK", "BANK NIFTY"),
    ("^CNXIT", "NIFTY IT"),
    ("^CNX100", "NIFTY 100"),
]


@dataclass
class QuoteInfo:
    symbol: str
    price: Optional[float] = None
    previous_close: Optional[float] = None
    pe: Optional[float] = None
    peg: Optional[float] = None
    beta: Optional[float] = None
    roe: Optional[float] = None
    roce: Optional[float] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    market_cap: Optional[float] = None
    long_name: Optional[str] = None


to_yf_symbol = yf_symbol


from_yf_symbol = plain_symbol


def _yahoo_search_variants(raw: str) -> list[str]:
    """Try Yahoo with progressively normalized queries (Ltd suffix, stray punctuation)."""
    q = (raw or "").strip()
    q2 = re.sub(r"^[^\w]+", "", q)
    q3 = re.sub(
        r"\s*,?\s*\b(ltd|limited|plc|inc\.?|corp\.?|corporation|pvt\.?\s*ltd\.?|private\s+limited)\s*\.?\s*$",
        "",
        q2,
        flags=re.I,
    ).strip()
    q4 = re.sub(r"\s+", " ", q3).strip()
    out: list[str] = []
    for s in (q4, q3, q2, q):
        if len(s) >= 2 and s not in out:
            out.append(s)
    return out


def _search_yahoo_india(query: str, limit: int) -> list[SymbolSearchResult]:
    """Single Yahoo Finance search call; India-listed symbols only."""
    q = (query or "").strip()
    if len(q) < 2:
        return []
    try:
        with httpx.Client(timeout=8.0) as client:
            res = client.get(
                YAHOO_SEARCH_URL,
                params={
                    "q": q,
                    "quotesCount": max(limit * 2, 10),
                    "newsCount": 0,
                    "listsCount": 0,
                    "region": "IN",
                    "lang": "en-IN",
                },
                headers={
                    "User-Agent": "Mozilla/5.0 (AlphaNeuron symbol search)",
                    "Accept": "application/json",
                },
            )
            res.raise_for_status()
            payload = res.json()
    except Exception as e:
        logger.warning("Yahoo symbol search failed for %r: %s", q, e)
        return []

    quotes = payload.get("quotes")
    if not isinstance(quotes, list):
        return []

    results: list[SymbolSearchResult] = []
    seen: set[str] = set()
    allowed_types = {"EQUITY", "ETF", "INDEX", "MUTUALFUND"}
    for item in quotes:
        if not isinstance(item, dict):
            continue
        yahoo_symbol = str(item.get("symbol") or "").upper()
        quote_type = str(item.get("quoteType") or "").upper() or None
        if not yahoo_symbol or (quote_type and quote_type not in allowed_types):
            continue

        exchange = str(item.get("exchange") or item.get("exchDisp") or "").upper() or None
        is_india = yahoo_symbol.endswith((".NS", ".BO")) or exchange in {
            "NSI",
            "NSE",
            "BSE",
            "BOM",
            "NATIONAL STOCK EXCHANGE OF INDIA",
            "BOMBAY STOCK EXCHANGE",
        }
        if not is_india:
            continue

        symbol = from_yf_symbol(yahoo_symbol)
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        name = (
            item.get("longname")
            or item.get("shortname")
            or item.get("name")
            or symbol
        )
        results.append(
            SymbolSearchResult(
                symbol=symbol,
                yahoo_symbol=yahoo_symbol,
                name=str(name),
                exchange=exchange,
                quote_type=quote_type,
            )
        )
        if len(results) >= limit:
            break

    return results


def search_symbols(query: str, limit: int = 10) -> list[SymbolSearchResult]:
    """Watchlist symbol search: Yahoo first, then NSE equity master CSV, then Screener.in."""
    q0 = (query or "").strip()
    if len(q0) < 2:
        return []
    limit = max(1, min(limit, 25))

    qu = q0.strip().upper()
    ticker_mode = bool(re.fullmatch(r"[A-Z0-9&]{2,12}", qu))

    seen_syms: set[str] = set()
    results: list[SymbolSearchResult] = []

    for yq in _yahoo_search_variants(q0):
        batch = _search_yahoo_india(yq, limit)
        if ticker_mode:
            batch = [b for b in batch if b.symbol == qu]
        for r in batch:
            if r.symbol not in seen_syms:
                seen_syms.add(r.symbol)
                results.append(r)
                if len(results) >= limit:
                    return results[:limit]

    if results:
        return results[:limit]

    for r in search_nse_equity_master(q0, limit=limit, exclude_symbols=seen_syms):
        if r.symbol not in seen_syms:
            seen_syms.add(r.symbol)
            results.append(r)
            if len(results) >= limit:
                return results[:limit]

    for r in search_screener(q0, limit=limit, exclude_symbols=seen_syms):
        if r.symbol not in seen_syms:
            seen_syms.add(r.symbol)
            results.append(r)
            if len(results) >= limit:
                return results[:limit]

    return results


def _cache_fresh(fetched_at: Optional[datetime], ttl_seconds: int) -> bool:
    if fetched_at is None:
        return False
    now = datetime.now(timezone.utc)
    ft = fetched_at if fetched_at.tzinfo else fetched_at.replace(tzinfo=timezone.utc)
    return (now - ft).total_seconds() < ttl_seconds


def _safe_info(ticker: yf.Ticker) -> dict:
    for attempt in range(2):
        try:
            info = ticker.info or {}
            return info if isinstance(info, dict) else {}
        except Exception as e:
            if attempt == 0 and _is_crumb_error(e):
                _reset_yf_session()
                # Recreate ticker after session reset so it picks up fresh crumb
                ticker = yf.Ticker(ticker.ticker)
                continue
            logger.debug("yfinance .info failed: %s", e)
        return {}


def _safe_fast_info(ticker: yf.Ticker) -> dict:
    try:
        fi = ticker.fast_info
        if fi is None:
            return {}
        # fast_info is a dict-like; coerce to dict
        try:
            return dict(fi)
        except Exception:
            return {
                k: getattr(fi, k, None)
                for k in (
                    "last_price",
                    "regular_market_previous_close",
                    "previous_close",
                    "market_cap",
                )
            }
    except Exception as e:
        logger.debug("yfinance .fast_info failed: %s", e)
        return {}


def _indian_yahoo_quote_candidates(symbol: str) -> list[str]:
    """Yahoo tickers to try for one logical Indian equity (NSE then BSE, or reverse)."""
    sym = (symbol or "").strip().upper()
    if not sym or sym.startswith("^"):
        return [sym]
    if sym.endswith(".NS"):
        base = from_yf_symbol(sym)
        alt = f"{base}.BO"
        return [sym, alt] if alt != sym else [sym]
    if sym.endswith(".BO"):
        base = from_yf_symbol(sym)
        alt = f"{base}.NS"
        return [sym, alt] if alt != sym else [sym]
    if "." in sym:
        return [sym]
    return [f"{sym}.NS", f"{sym}.BO"]


def _quote_has_price(q: QuoteInfo) -> bool:
    return q.price is not None or q.previous_close is not None


def _quote_with_requested_symbol(q: QuoteInfo, requested: str) -> QuoteInfo:
    """Use Yahoo response fields but keep the caller's dict key (e.g. always RELIANCE.NS)."""
    return QuoteInfo(
        symbol=requested,
        price=q.price,
        previous_close=q.previous_close,
        pe=q.pe,
        peg=q.peg,
        beta=q.beta,
        roe=q.roe,
        roce=q.roce,
        sector=q.sector,
        industry=q.industry,
        market_cap=q.market_cap,
        long_name=q.long_name,
    )


def _merge_two_quotes(primary: QuoteInfo, secondary: QuoteInfo) -> QuoteInfo:
    """Prefer non-null fields from primary, then fill from secondary (same logical symbol)."""
    sym = primary.symbol

    def pick(a, b):
        return a if a is not None else b

    return QuoteInfo(
        symbol=sym,
        price=pick(primary.price, secondary.price),
        previous_close=pick(primary.previous_close, secondary.previous_close),
        pe=pick(primary.pe, secondary.pe),
        peg=pick(primary.peg, secondary.peg),
        beta=pick(primary.beta, secondary.beta),
        roe=pick(primary.roe, secondary.roe),
        roce=pick(primary.roce, secondary.roce),
        sector=pick(primary.sector, secondary.sector),
        industry=pick(primary.industry, secondary.industry),
        market_cap=pick(primary.market_cap, secondary.market_cap),
        long_name=pick(primary.long_name, secondary.long_name),
    )


def _fetch_quote_single(symbol: str) -> QuoteInfo:
    """Fetch one Yahoo ticker via yfinance. Never raises; returns best-effort."""
    t = yf.Ticker(symbol)
    info = _safe_info(t)
    fast = _safe_fast_info(t)

    price = (
        fast.get("last_price")
        or fast.get("lastPrice")
        or info.get("currentPrice")
        or info.get("regularMarketPrice")
    )
    prev_close = (
        fast.get("previous_close")
        or fast.get("regular_market_previous_close")
        or info.get("previousClose")
        or info.get("regularMarketPreviousClose")
    )

    pe = info.get("trailingPE")
    peg_raw = info.get("pegRatio") or info.get("trailingPegRatio")
    beta = info.get("beta")
    sector = info.get("sector")
    industry = info.get("industry")
    market_cap = info.get("marketCap") or fast.get("market_cap")
    long_name = info.get("longName") or info.get("shortName")

    peg: Optional[float] = None
    try:
        peg = float(peg_raw) if peg_raw is not None else None
    except (TypeError, ValueError):
        peg = None

    # Compute PEG locally if missing but PE + earningsGrowth available
    if peg is None and pe is not None:
        eg = info.get("earningsGrowth") or info.get("earningsQuarterlyGrowth")
        try:
            if eg is not None and float(eg) != 0:
                # earningsGrowth is a decimal fraction (e.g. 0.12 for 12%).
                peg = float(pe) / (float(eg) * 100.0)
        except (TypeError, ValueError):
            peg = None

    def _fnum(x) -> Optional[float]:
        try:
            return float(x) if x is not None else None
        except (TypeError, ValueError):
            return None

    def _return_ratio_as_pct(val) -> Optional[float]:
        """Yahoo often sends ROE/ROIC as decimals (0.18 = 18%); sometimes as 18.0."""
        x = _fnum(val)
        if x is None:
            return None
        if abs(x) <= 2.0:
            return x * 100.0
        return x

    roe_raw = info.get("returnOnEquity")
    roce_raw = (
        info.get("returnOnCapitalEmployed")
        or info.get("returnOnInvestedCapital")
    )

    return QuoteInfo(
        symbol=symbol,
        price=_fnum(price),
        previous_close=_fnum(prev_close),
        pe=_fnum(pe),
        peg=peg,
        beta=_fnum(beta),
        roe=_return_ratio_as_pct(roe_raw),
        roce=_return_ratio_as_pct(roce_raw),
        sector=sector if isinstance(sector, str) else None,
        industry=industry if isinstance(industry, str) else None,
        market_cap=_fnum(market_cap),
        long_name=long_name if isinstance(long_name, str) else None,
    )


def _fetch_quote(symbol: str) -> QuoteInfo:
    """Fetch quote for the requested Yahoo key; for India equities try .NS then .BO (or reverse).

    Fallback chain:
      1. Yahoo Finance NSE (.NS) then BSE (.BO) — or reverse if .BO requested
      2. NSE bhavcopy (latest close) — used when Yahoo returns no price and the
         symbol is still listed on NSE
      3. Return QuoteInfo with all-None fields (caller renders NA)
    """
    sym = (symbol or "").strip().upper()

    # Skip confirmed-delisted symbols immediately — no Yahoo call, no log spam.
    plain = plain_symbol(sym)
    with _DELISTED_LOCK:
        if plain in _CONFIRMED_DELISTED or sym in _CONFIRMED_DELISTED:
            return QuoteInfo(symbol=sym)

    candidates = _indian_yahoo_quote_candidates(sym)
    if len(candidates) == 1:
        q = _quote_with_requested_symbol(_fetch_quote_single(candidates[0]), sym)
        if _quote_has_price(q):
            return q
        # Fall through to bhavcopy below
    else:
        merged = QuoteInfo(
            symbol=sym,
            price=None,
            previous_close=None,
            pe=None,
            peg=None,
            beta=None,
            roe=None,
            roce=None,
            sector=None,
            industry=None,
            market_cap=None,
            long_name=None,
        )
        for cand in candidates:
            try:
                raw = _fetch_quote_single(cand)
            except Exception as e:
                logger.debug("quote single fetch %s: %s", cand, e)
                continue
            raw_norm = _quote_with_requested_symbol(raw, sym)
            merged = _merge_two_quotes(merged, raw_norm)
            if _quote_has_price(merged) and merged.long_name:
                break
        if _quote_has_price(merged):
            return merged
        # Fall through to bhavcopy below
        q = merged  # keep whatever was accumulated (pe/sector etc.)

    # ── Bhavcopy fallback: get latest close when Yahoo has no price ──────────
    plain = from_yf_symbol(sym)
    listed = is_nse_listed(plain)
    if listed is False:
        # Add to process-level skip set so future calls for this symbol are instant
        with _DELISTED_LOCK:
            _CONFIRMED_DELISTED.add(plain)
            _CONFIRMED_DELISTED.add(sym)
        logger.info("_fetch_quote: %s confirmed delisted (not in NSE master) — suppressing future retries", plain)
        return q  # type: ignore[possibly-undefined]
    if listed is True or listed is None:
        bh_close = get_bhavcopy_latest_close(plain, lookback_days=10)
        if bh_close is not None:
            logger.info(
                "_fetch_quote: %s price from NSE bhavcopy: %.2f", plain, bh_close
            )
            # We only have close price, not live LTP; use it as both price and prev_close
            return QuoteInfo(
                symbol=sym,
                price=bh_close,
                previous_close=q.previous_close,  # type: ignore[possibly-undefined]
                pe=q.pe,  # type: ignore[possibly-undefined]
                peg=q.peg,  # type: ignore[possibly-undefined]
                beta=q.beta,  # type: ignore[possibly-undefined]
                roe=q.roe,  # type: ignore[possibly-undefined]
                roce=q.roce,  # type: ignore[possibly-undefined]
                sector=q.sector,  # type: ignore[possibly-undefined]
                industry=q.industry,  # type: ignore[possibly-undefined]
                market_cap=q.market_cap,  # type: ignore[possibly-undefined]
                long_name=q.long_name,  # type: ignore[possibly-undefined]
            )

    return q  # type: ignore[possibly-undefined]


def _merge_quote_with_stale_row(raw: QuoteInfo, row: Optional[PriceCache]) -> QuoteInfo:
    """Prefer live Yahoo fields; fill gaps from SQLite so offline/TTL refresh never wipes LTP."""
    if row is None:
        return raw
    return QuoteInfo(
        symbol=raw.symbol,
        price=raw.price if raw.price is not None else row.price,
        previous_close=(
            raw.previous_close
            if raw.previous_close is not None
            else row.previous_close
        ),
        pe=raw.pe if raw.pe is not None else row.pe,
        peg=raw.peg if raw.peg is not None else row.peg,
        beta=raw.beta if raw.beta is not None else row.beta,
        roe=raw.roe if raw.roe is not None else row.roe,
        roce=raw.roce if raw.roce is not None else row.roce,
        sector=raw.sector if raw.sector is not None else row.sector,
        industry=raw.industry if raw.industry is not None else row.industry,
        market_cap=raw.market_cap if raw.market_cap is not None else row.market_cap,
        long_name=raw.long_name if raw.long_name is not None else row.long_name,
    )


def get_quotes(db: Session, symbols: Iterable[str], force_refresh: bool = False, serve_stale: bool = False) -> dict[str, QuoteInfo]:
    """Return latest quote+fundamental info for each symbol, using DB cache.

    `symbols` must already be in Yahoo format (e.g. RELIANCE.NS).

    When Yahoo is unreachable or returns empty (e.g. offline), rows in
    ``price_cache`` are merged in: last-known prices are served and are **not**
    overwritten with nulls, so Summary and performance charts stay coherent.

    When ``serve_stale=True`` the function returns whatever is in the DB cache
    immediately for symbols that have a row (even beyond TTL). Stale rows are
    refreshed via ``refresh_quotes_background`` without blocking this call.
    Symbols with **no** cache row still trigger a synchronous Yahoo fetch.
    """
    symbols = list({s for s in symbols if s})
    if not symbols:
        return {}

    # Pre-filter confirmed-delisted symbols to avoid any Yahoo calls or log noise.
    with _DELISTED_LOCK:
        skipped = {s for s in symbols if plain_symbol(s) in _CONFIRMED_DELISTED or s in _CONFIRMED_DELISTED}
    if skipped:
        symbols = [s for s in symbols if s not in skipped]

    cached_rows = {
        row.symbol: row
        for row in db.scalars(select(PriceCache).where(PriceCache.symbol.in_(symbols))).all()
    }

    result: dict[str, QuoteInfo] = {}
    sync_fetch: list[str] = []
    stale_for_background: list[str] = []

    for sym in symbols:
        row = cached_rows.get(sym)
        fresh = (
            row is not None
            and _cache_fresh(row.fetched_at, settings.price_cache_ttl_seconds)
        )
        if not force_refresh and fresh:
            result[sym] = QuoteInfo(
                symbol=sym,
                price=row.price,
                previous_close=row.previous_close,
                pe=row.pe,
                peg=row.peg,
                beta=row.beta,
                roe=row.roe,
                roce=row.roce,
                sector=row.sector,
                industry=row.industry,
                market_cap=row.market_cap,
                long_name=row.long_name,
            )
        elif serve_stale and not force_refresh and row is not None:
            # Stale-while-revalidate: return DB row immediately; do NOT block on Yahoo
            # here (that was the bug — stale symbols were still in sync_fetch).
            result[sym] = QuoteInfo(
                symbol=sym,
                price=row.price,
                previous_close=row.previous_close,
                pe=row.pe,
                peg=row.peg,
                beta=row.beta,
                roe=row.roe,
                roce=row.roce,
                sector=row.sector,
                industry=row.industry,
                market_cap=row.market_cap,
                long_name=row.long_name,
            )
            if not fresh:
                stale_for_background.append(sym)
        else:
            sync_fetch.append(sym)

    upsert_rows: list[dict] = []
    for sym in sync_fetch:
        try:
            raw = _fetch_quote(sym)
        except Exception as e:
            logger.warning("Failed fetching %s: %s", sym, e)
            raw = QuoteInfo(
                symbol=sym,
                price=None,
                previous_close=None,
                pe=None,
                peg=None,
                beta=None,
                roe=None,
                roce=None,
                sector=None,
                industry=None,
                market_cap=None,
                long_name=None,
            )
        row = cached_rows.get(sym)
        merged = _merge_quote_with_stale_row(raw, row)
        got_network_prices = raw.price is not None or raw.previous_close is not None

        if merged.price is None and merged.previous_close is None:
            result[sym] = merged
            continue

        if got_network_prices:
            upsert_rows.append(
                {
                    "symbol": sym,
                    "price": merged.price,
                    "previous_close": merged.previous_close,
                    "pe": merged.pe,
                    "peg": merged.peg,
                    "beta": merged.beta,
                    "roe": merged.roe,
                    "roce": merged.roce,
                    "sector": merged.sector,
                    "industry": merged.industry,
                    "market_cap": merged.market_cap,
                    "long_name": merged.long_name,
                    "fetched_at": datetime.now(timezone.utc),
                }
            )
        result[sym] = merged

    if upsert_rows:
        # Atomic SQLite upsert avoids UNIQUE constraint races when concurrent
        # requests (or refresh_quotes_background) fetch the same uncached symbol.
        deduped = {r["symbol"]: r for r in upsert_rows}
        stmt = sqlite_insert(PriceCache).values(list(deduped.values()))
        stmt = stmt.on_conflict_do_update(
            index_elements=[PriceCache.symbol],
            set_={
                "price": stmt.excluded.price,
                "previous_close": stmt.excluded.previous_close,
                "pe": stmt.excluded.pe,
                "peg": stmt.excluded.peg,
                "beta": stmt.excluded.beta,
                "roe": stmt.excluded.roe,
                "roce": stmt.excluded.roce,
                "sector": stmt.excluded.sector,
                "industry": stmt.excluded.industry,
                "market_cap": stmt.excluded.market_cap,
                "long_name": stmt.excluded.long_name,
                "fetched_at": stmt.excluded.fetched_at,
            },
        )
        db.execute(stmt)
        db.commit()

    if stale_for_background:
        refresh_quotes_background(stale_for_background)

    return result


def _refresh_quotes(yahoo_symbols: list[str]) -> None:
    with SessionLocal() as db:
        get_quotes(db, yahoo_symbols, force_refresh=True)


# short wait: during market hours a price should be asked for again soon
_quote_refresh = BackgroundRefresh("price-quote-refresh", _refresh_quotes, wait_seconds=5 * 60, workers=3, batch=10)


def refresh_quotes_background(yahoo_symbols: list[str]) -> None:
    """Fetch fresh prices behind the screen (yahoo-format symbols); the saved prices were already returned."""
    _quote_refresh.add(list(yahoo_symbols))


def refresh_tracked_price_cache(
    db: Session,
    plain_symbols: Iterable[str],
    *,
    max_age_seconds: int = 30 * 60,
    batch_size: int = 20,
) -> dict[str, int]:
    """Refresh ``price_cache`` for tracked (watchlist + holdings) symbols.

    Keys are written in the canonical ``SYMBOL.NS`` form (``to_yf_symbol``) — the
    same key the live path uses. Only rows that are missing or older than
    ``max_age_seconds`` are re-fetched, in small batches; a failed batch is logged
    and does not stop the remaining ones. Price semantics are unchanged: this calls
    ``get_quotes(force_refresh=True)``, which never overwrites prices with nulls.
    """
    keys = sorted({to_yf_symbol(s) for s in plain_symbols if s and s.strip()})
    if not keys:
        return {"tracked": 0, "stale": 0, "refreshed": 0, "failed_batches": 0}
    rows = {
        r.symbol: r
        for r in db.scalars(select(PriceCache).where(PriceCache.symbol.in_(keys))).all()
    }
    stale = [
        k for k in keys
        if k not in rows or not _cache_fresh(rows[k].fetched_at, max_age_seconds)
    ]
    refreshed = 0
    failed = 0
    step = max(1, batch_size)
    for i in range(0, len(stale), step):
        chunk = stale[i : i + step]
        try:
            get_quotes(db, chunk, force_refresh=True)
            refreshed += len(chunk)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            db.rollback()
            logger.warning("tracked price refresh batch failed (%d symbols): %s", len(chunk), exc)
    return {
        "tracked": len(keys),
        "stale": len(stale),
        "refreshed": refreshed,
        "failed_batches": failed,
    }


def _refresh_indices(_symbols: list[str]) -> None:
    with SessionLocal() as db:
        get_indices(db)


def _refresh_index_history(_symbols: list[str], range_key: str) -> None:
    with SessionLocal() as db:
        get_indices_history(db, range_key)


_index_refresh = BackgroundRefresh("index-refresh", _refresh_indices, wait_seconds=settings.index_cache_ttl_seconds)
_index_history_refresh = BackgroundRefresh("index-history-refresh", _refresh_index_history, wait_seconds=5 * 60,
                                           workers=2)


def get_indices(db: Session, force_refresh: bool = False, *, wait: bool = True) -> list[IndexCache]:
    """Return the set of index tiles, refreshing cache if needed."""
    existing = {row.symbol: row for row in db.scalars(select(IndexCache)).all()}

    to_fetch: list[tuple[str, str]] = []
    for sym, name in INDEX_DEFINITIONS:
        row = existing.get(sym)
        if force_refresh or row is None or not _cache_fresh(
            row.fetched_at, settings.index_cache_ttl_seconds
        ):
            to_fetch.append((sym, name))
    if to_fetch and not (wait or force_refresh):
        _index_refresh.add([sym for sym, _ in to_fetch])
        to_fetch = []

    for sym, name in to_fetch:
        try:
            t = yf.Ticker(sym)
            fast = _safe_fast_info(t)
            info = _safe_info(t)
            price = (
                fast.get("last_price")
                or info.get("regularMarketPrice")
                or info.get("currentPrice")
            )
            prev = (
                fast.get("previous_close")
                or fast.get("regular_market_previous_close")
                or info.get("previousClose")
                or info.get("regularMarketPreviousClose")
            )
            # Fallback: use a 2-day history if both missing
            if price is None or prev is None:
                try:
                    hist = t.history(period="5d", interval="1d", auto_adjust=False)
                    if len(hist) >= 2:
                        price = float(hist["Close"].iloc[-1]) if price is None else price
                        prev = float(hist["Close"].iloc[-2]) if prev is None else prev
                    elif len(hist) == 1:
                        price = float(hist["Close"].iloc[-1]) if price is None else price
                except Exception as _hist_err:
                    logger.debug("index %s history fallback failed: %s", sym, _hist_err)

            price_f = float(price) if price is not None else None
            prev_f = float(prev) if prev is not None else None
            if price_f is None and sym in existing:
                continue  # the download failed: what is saved stays
            change = (price_f - prev_f) if (price_f is not None and prev_f is not None) else None
            change_pct = (
                (change / prev_f * 100.0) if (change is not None and prev_f) else None
            )

            row = existing.get(sym)
            if row is None:
                row = IndexCache(symbol=sym, display_name=name)
                db.add(row)
            row.display_name = name
            row.last_price = price_f
            row.previous_close = prev_f
            row.day_change = change
            row.day_change_pct = change_pct
            row.fetched_at = datetime.now(timezone.utc)
            existing[sym] = row
        except Exception as e:
            logger.warning("Failed fetching index %s: %s", sym, e)

    if to_fetch:
        db.commit()

    # Return them in the order defined
    return [existing[sym] for sym, _ in INDEX_DEFINITIONS if sym in existing]


# Mapping of range -> (yfinance period, interval). Weekly intervals for long
# ranges keep the payload size reasonable without sacrificing shape of the
# trend line.
HIST_RANGE_MAP: dict[str, tuple[str, str]] = {
    "1M": ("1mo", "1d"),
    "3M": ("3mo", "1d"),
    "6M": ("6mo", "1d"),
    "1Y": ("1y", "1d"),
    "3Y": ("3y", "1wk"),
    "5Y": ("5y", "1wk"),
}
HIST_CACHE_TTL_SECONDS = 6 * 60 * 60  # 6 hours


def _fetch_history_points(symbol: str, period: str, interval: str) -> list[dict]:
    """Fetch close-price series for a symbol from yfinance. Returns [] on error."""
    try:
        t = yf.Ticker(symbol)
        hist = t.history(period=period, interval=interval, auto_adjust=False)
    except Exception as e:
        logger.warning("yfinance history failed for %s: %s", symbol, e)
        return []
    if hist.empty or "Close" not in hist.columns:
        return []
    points: list[dict] = []
    for idx, close in zip(hist.index, hist["Close"]):
        if pd.isna(close):
            continue
        d = idx.date() if hasattr(idx, "date") else idx
        points.append({"date": d.isoformat(), "close": float(close)})
    return points


def get_indices_history(db: Session, range_key: str, *, wait: bool = True) -> list[IndexHistory]:
    """Return close-price history for each tracked index over the given range.

    Uses `index_history_cache` as a DB-backed cache with 6h TTL so range
    switches in the UI are fast and polite to yfinance.
    """
    range_key = (range_key or "3M").upper()
    if range_key not in HIST_RANGE_MAP:
        range_key = "3M"
    period, interval = HIST_RANGE_MAP[range_key]

    existing = {
        row.symbol: row
        for row in db.scalars(
            select(IndexHistoryCache).where(IndexHistoryCache.range_key == range_key)
        ).all()
    }

    results: list[IndexHistory] = []
    any_writes = False
    behind: list[str] = []

    for symbol, name in INDEX_DEFINITIONS:
        row = existing.get(symbol)
        fresh = row is not None and _cache_fresh(row.fetched_at, HIST_CACHE_TTL_SECONDS)

        try:
            saved = json.loads(row.data_json) if row is not None else []
        except (TypeError, ValueError):
            saved = []
        raw = saved
        if not fresh and not wait:
            behind.append(symbol)
        elif not fresh:
            raw = _fetch_history_points(symbol, period, interval) or saved  # a failed download keeps what is saved
            if raw is not saved or row is None:
                if row is None:
                    row = IndexHistoryCache(symbol=symbol, range_key=range_key, data_json="[]")
                    db.add(row)
                row.data_json = json.dumps(raw)
                row.fetched_at = datetime.now(timezone.utc)
                any_writes = True

        points = [
            IndexHistoryPoint(date=date.fromisoformat(p["date"]), close=p["close"])
            for p in raw
        ]

        start_val = points[0].close if points else None
        end_val = points[-1].close if points else None
        change = (end_val - start_val) if (start_val is not None and end_val is not None) else None
        change_pct = (change / start_val * 100.0) if (change is not None and start_val) else None

        results.append(
            IndexHistory(
                symbol=symbol,
                display_name=name,
                range=range_key,
                start_value=start_val,
                end_value=end_val,
                change=change,
                change_pct=change_pct,
                points=points,
            )
        )

    if any_writes:
        db.commit()
    if behind:
        _index_history_refresh.add(behind, range_key)
    return results


def _alt_exchange_symbol(yf_symbol: str) -> Optional[str]:
    """Return the alternate-exchange Yahoo symbol (NSE↔️BSE) for Indian equities."""
    s = (yf_symbol or "").strip().upper()
    if s.endswith(".NS"):
        return s[:-3] + ".BO"
    if s.endswith(".BO"):
        return s[:-3] + ".NS"
    return None


def _yf_download_closes(syms: list[str], start: datetime, end: Optional[datetime]) -> pd.DataFrame:
    """Raw yfinance.download → Close DataFrame, or empty on error.

    Auto-retries once on 401/crumb expiry by resetting the yfinance session.
    Circuit-trips after 3 consecutive non-crumb failures; blocks for 30 min.
    """
    from ..errors import get_breaker
    breaker = get_breaker("yahoo_download", max_failures=3, cooldown_minutes=30)
    if breaker.is_open:
        logger.debug("yfinance: yahoo_download breaker OPEN — skipping batch download")
        return pd.DataFrame()

    for attempt in range(2):
        try:
            data = yf.download(
                tickers=" ".join(syms),
                start=start.strftime("%Y-%m-%d"),
                end=end.strftime("%Y-%m-%d") if end else None,
                progress=False,
                auto_adjust=False,
                group_by="column",
                threads=True,
            )
            breaker.record_success()
            break
        except Exception as e:
            if attempt == 0 and _is_crumb_error(e):
                _reset_yf_session()
                continue
            logger.warning("yfinance.download failed: %s", e)
            breaker.record_failure()
            return pd.DataFrame()
    else:
        return pd.DataFrame()

    if data.empty:
        from ..logging_setup import log_throttled
        log_throttled(
            logger, "yf-empty", 600, logging.WARNING,
            "Yahoo returned no price data for %d symbol(s) (e.g. %s). Usually the network/DNS is down; "
            "otherwise the symbols are unavailable on Yahoo. Will retry on the next refresh.",
            len(syms), ", ".join(sorted(syms)[:3]),
        )
        return pd.DataFrame()

    if isinstance(data.columns, pd.MultiIndex):
        lv0 = set(data.columns.get_level_values(0))
        lv1 = set(data.columns.get_level_values(1))
        if "Close" in lv0:
            closes = data["Close"].copy()
        elif "Close" in lv1:
            closes = data.xs("Close", axis=1, level=1).copy()
        else:
            return pd.DataFrame()
    else:
        if "Close" not in data.columns:
            return pd.DataFrame()
        closes = data[["Close"]].rename(columns={"Close": syms[0]})

    closes = closes.dropna(how="all")
    closes.index = pd.to_datetime(closes.index).tz_localize(None).normalize()
    return closes


def get_historical_closes(
    symbols: Iterable[str], start: datetime, end: Optional[datetime] = None
) -> pd.DataFrame:
    """Download daily closes for multiple symbols. Returns a DataFrame indexed by date.

    Columns are symbols; missing data is NaN. On error, returns an empty DataFrame.

    Fallback chain (Indian equities only):
      1. Yahoo Finance NSE (.NS) — primary
      2. Yahoo Finance BSE (.BO) — retry for all-NaN columns (e.g. NSE-delisted,
         still trading on BSE)
      3. NSE bhavcopy (archives.nseindia.com) — last-resort for symbols that
         completely fail both Yahoo exchanges.  Only used for ranges ≤ 90 calendar
         days to keep download count reasonable.  Symbols confirmed absent from
         NSE equity list are skipped (they are delisted) and left as NaN (NA).

    The result column is always the *original* requested symbol so callers
    never need to know which exchange provided the data.
    """
    syms = list({s for s in symbols if s})
    if not syms:
        return pd.DataFrame()

    # ── Step 1: Yahoo NSE (.NS) ──────────────────────────────────────────────
    closes = _yf_download_closes(syms, start, end)

    # ── Step 2: Yahoo BSE (.BO) fallback ────────────────────────────────────
    failed_after_nse: list[str] = []
    for s in syms:
        if closes.empty or s not in closes.columns or closes[s].isna().all():
            alt = _alt_exchange_symbol(s)
            # Skip BSE retry for symbols confirmed to have no BSE data
            plain = plain_symbol(s)
            with _DELISTED_LOCK:
                alt_dead = alt and (alt in _CONFIRMED_DELISTED or plain in _CONFIRMED_DELISTED)
            if alt and not alt_dead:
                failed_after_nse.append(s)

    if failed_after_nse:
        alt_map: dict[str, str] = {}
        for s in failed_after_nse:
            alt = _alt_exchange_symbol(s)
            if alt:
                alt_map[s] = alt

        alt_syms = list(alt_map.values())
        logger.info(
            "get_historical_closes: retrying %d symbol(s) on alternate exchange: %s",
            len(alt_syms),
            ", ".join(alt_syms),
        )
        alt_closes = _yf_download_closes(alt_syms, start, end)

        if not alt_closes.empty:
            if closes.empty:
                closes = alt_closes.rename(columns={v: k for k, v in alt_map.items()})
            else:
                for orig, alt_sym in alt_map.items():
                    if alt_sym in alt_closes.columns and not alt_closes[alt_sym].isna().all():
                        closes = closes.reindex(closes.index.union(alt_closes.index))
                        closes[orig] = alt_closes[alt_sym].reindex(closes.index)
                        logger.debug(
                            "get_historical_closes: %s recovered via %s (%d rows)",
                            orig,
                            alt_sym,
                            alt_closes[alt_sym].notna().sum(),
                        )
                    elif alt_sym in alt_closes.columns and alt_closes[alt_sym].isna().all():
                        # BSE ticker returned all-NaN — mark it so we never retry
                        with _DELISTED_LOCK:
                            _CONFIRMED_DELISTED.add(alt_sym)
                        logger.debug("get_historical_closes: %s all-NaN on BSE — added to skip-set", alt_sym)

    # ── Step 3: NSE bhavcopy — last resort ─────────────────────────────────
    # Only feasible for short date ranges; skip confirmed-delisted symbols.
    still_failed: list[str] = [
        s for s in syms
        if (closes.empty or s not in closes.columns or closes[s].isna().all())
    ]

    if still_failed:
        start_date = start.date() if isinstance(start, datetime) else start
        end_date = (end.date() if isinstance(end, datetime) else end) or date.today()
        range_days = (end_date - start_date).days

        bhavcopy_candidates: list[str] = []
        for s in still_failed:
            plain = from_yf_symbol(s)
            listed = is_nse_listed(plain)
            if listed is False:
                logger.info(
                    "get_historical_closes: %s is not in NSE equity list "
                    "(confirmed delisted) — marking NA",
                    plain,
                )
            else:
                bhavcopy_candidates.append(plain)

        if bhavcopy_candidates and range_days <= 90:
            logger.info(
                "get_historical_closes: fetching NSE bhavcopy for %d symbol(s) "
                "over %d days: %s",
                len(bhavcopy_candidates),
                range_days,
                ", ".join(bhavcopy_candidates),
            )
            bh = get_bhavcopy_series(bhavcopy_candidates, start_date, end_date)
            if not bh.empty:
                if closes.empty:
                    # Build yf-keyed columns from plain symbol names
                    bh.columns = [f"{c}.NS" for c in bh.columns]
                    closes = bh
                else:
                    for plain in bhavcopy_candidates:
                        yf_key = f"{plain}.NS"
                        if plain in bh.columns and not bh[plain].isna().all():
                            closes = closes.reindex(
                                closes.index.union(bh.index)
                            )
                            if yf_key in closes.columns:
                                closes[yf_key] = bh[plain].reindex(closes.index)
                            logger.info(
                                "get_historical_closes: %s recovered via NSE bhavcopy (%d rows)",
                                plain,
                                bh[plain].notna().sum(),
                            )
        elif bhavcopy_candidates and range_days > 90:
            logger.info(
                "get_historical_closes: skipping bhavcopy for %s — range %d days "
                "> 90 day limit (Yahoo should cover most active stocks)",
                ", ".join(bhavcopy_candidates),
                range_days,
            )

    return closes


def _pct_return(series: pd.Series, lookback: int) -> Optional[float]:
    """Percent return over `lookback` intervals, or None when insufficient data."""
    r = pct_return(series.tolist(), lookback)
    return None if r is None else r * 100.0


def _annualized_vol_pct(series: pd.Series, lookback: int = 63) -> Optional[float]:
    """Annualized volatility (%) from close-to-close returns."""
    if len(series) < (lookback + 1):
        return None
    returns = series.pct_change().dropna().iloc[-lookback:]
    if returns.empty:
        return None
    return float(returns.std() * (252**0.5) * 100.0)


def _momentum_score(
    ret_1m: Optional[float], ret_3m: Optional[float], ret_6m: Optional[float], vol_3m: Optional[float]
) -> Optional[float]:
    """Simple momentum blend: trend weighted by 1M/3M/6M with a volatility penalty."""
    weighted = 0.0
    used = 0.0
    for value, w in ((ret_1m, 0.40), (ret_3m, 0.40), (ret_6m, 0.20)):
        if value is None:
            continue
        weighted += value * w
        used += w
    if used == 0:
        return None
    score = weighted / used
    if vol_3m is not None:
        score -= min(vol_3m, 120.0) * 0.10
    return score


def get_watchlist_metrics(
    db: Session,
    symbols: Iterable[str],
    *,
    force_refresh: bool = False,
) -> list[WatchlistMetric]:
    """Compute quote + trend + momentum metrics for a custom watchlist."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in symbols:
        s = (raw or "").strip().upper()
        if not s or s in seen:
            continue
        seen.add(s)
        cleaned.append(s)
    if not cleaned:
        return []

    yahoo_by_plain = {sym: to_yf_symbol(sym) for sym in cleaned}
    yahoo_symbols = list(yahoo_by_plain.values())

    quotes = get_quotes(db, yahoo_symbols, force_refresh=force_refresh)
    # Need ~252 completed sessions for 52W ceiling + buffer for holidays.
    hist_start = datetime.now(timezone.utc) - timedelta(days=450)
    closes = get_historical_closes(yahoo_symbols, hist_start)
    now = datetime.now(timezone.utc)

    result: list[WatchlistMetric] = []
    for plain in cleaned:
        ysym = yahoo_by_plain[plain]
        q = quotes.get(ysym)
        series = (
            closes[ysym].dropna()
            if not closes.empty and ysym in closes.columns
            else pd.Series(dtype=float)
        )

        ret_1m = _pct_return(series, 21)
        ret_3m = _pct_return(series, 63)
        ret_6m = _pct_return(series, 126)
        vol_3m = _annualized_vol_pct(series, 63)
        score = _momentum_score(ret_1m, ret_3m, ret_6m, vol_3m)

        trend_3m = [float(v) for v in series.iloc[-63:].tolist()] if len(series) > 0 else []

        last_price = q.price if q else None
        ret_from_52w_low_pct: Optional[float] = None
        if last_price is not None and len(series) >= 252:
            low52 = float(series.iloc[-252:].min())
            if low52 > 0:
                ret_from_52w_low_pct = (float(last_price) / low52 - 1.0) * 100.0
        prev_close = q.previous_close if q else None
        day_change = (
            (last_price - prev_close)
            if (last_price is not None and prev_close is not None)
            else None
        )
        day_change_pct = (
            (day_change / prev_close * 100.0)
            if (day_change is not None and prev_close not in (None, 0))
            else None
        )

        ref = _yf_reference_closes(series)
        prior_52w_high_completed: Optional[float] = None
        if len(ref) >= 252:
            prior_52w_high_completed = float(ref.iloc[-252:].max())

        result.append(
            WatchlistMetric(
                symbol=plain,
                display_name=q.long_name if q and q.long_name else plain,
                last_price=last_price,
                previous_close=prev_close,
                day_change=day_change,
                day_change_pct=day_change_pct,
                momentum_score=score,
                return_1m_pct=ret_1m,
                return_3m_pct=ret_3m,
                return_6m_pct=ret_6m,
                return_from_52w_low_pct=ret_from_52w_low_pct,
                sessions_near_52w_high=None,
                pullback_from_local_peak_60d_pct=None,
                max_drawdown_vs_trailing_52w_high_126d_pct=None,
                prior_52w_high_completed=prior_52w_high_completed,
                fundamental_score=None,
                quality_score=None,
                valuation_score=None,
                growth_score=None,
                governance_score=None,
                trend_3m=trend_3m,
                fetched_at=now,
            )
        )

    return result