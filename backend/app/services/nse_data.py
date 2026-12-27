"""NSE public data utilities: equity list and daily bhavcopy.

Two free, public, no-auth data sources from NSE India archives:

1. Equity list (EQUITY_L.csv) — refreshed once per day; used to determine
   whether a symbol is currently listed on NSE.  If a symbol is NOT listed we
   can immediately return NA without burning Yahoo Finance / rate limits.

2. Daily bhavcopy (sec_bhavdata_full_DDMMYYYY.csv) — per-trading-day file
   containing OHLCV for all NSE equities.  Used as a last-resort fallback to
   recover the most-recent close for symbols that Yahoo Finance misses (e.g.
   very recently listed stocks whose Yahoo ticker is not yet active).

Both files are fetched in the background and cached in-process (dict + TTL)
so repeated calls within the same process pay no I/O cost.
"""

from __future__ import annotations

import io
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Optional

import httpx
import pandas as pd

logger = logging.getLogger(__name__)

_UA = "Mozilla/5.0 (AlphaNeuron NSE data fetcher)"
_TIMEOUT = 12.0

# ── in-process cache ─────────────────────────────────────────────────────────
_equity_list: Optional[set[str]] = None
_equity_list_fetched_at: Optional[datetime] = None
_EQUITY_LIST_TTL = 24 * 3600  # 1 day

_bhavcopy_cache: Dict[date, pd.DataFrame] = {}  # date → full bhavcopy df
_BHAVCOPY_CACHE_MAX = 5  # keep last 5 trading-day files in memory

# ── equity list ──────────────────────────────────────────────────────────────

_NSE_EQUITY_LIST_URL = (
    "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
)


def _fetch_equity_list() -> Optional[set[str]]:
    from ..errors import get_breaker
    breaker = get_breaker("nse_equity_list", max_failures=3, cooldown_minutes=30)
    if breaker.is_open:
        logger.debug("nse_data: equity list breaker OPEN — serving cached list")
        return _equity_list  # return last-known list if available, else None

    try:
        r = httpx.get(
            _NSE_EQUITY_LIST_URL,
            headers={"User-Agent": _UA},
            timeout=_TIMEOUT,
            follow_redirects=True,
        )
        if r.status_code != 200:
            logger.warning("NSE equity list: HTTP %s", r.status_code)
            breaker.record_failure()
            return None
        df = pd.read_csv(io.StringIO(r.text))
        df["SYMBOL"] = df["SYMBOL"].str.strip().str.upper()
        result = set(df["SYMBOL"].dropna().tolist())
        breaker.record_success()
        return result
    except Exception as e:
        logger.warning("NSE equity list fetch failed: %s", e)
        breaker.record_failure()
        return None


def get_nse_listed_symbols() -> Optional[set[str]]:
    """Return the set of currently NSE-listed equity symbols (upper-case).

    Returns None only if the list cannot be fetched (network error, etc.).
    The list is cached in-process for 24 hours.
    """
    global _equity_list, _equity_list_fetched_at
    now = datetime.now(timezone.utc)
    if (
        _equity_list is not None
        and _equity_list_fetched_at is not None
        and (now - _equity_list_fetched_at).total_seconds() < _EQUITY_LIST_TTL
    ):
        return _equity_list

    fresh = _fetch_equity_list()
    if fresh is not None:
        _equity_list = fresh
        _equity_list_fetched_at = now
        logger.info("NSE equity list loaded: %d symbols", len(fresh))
    return _equity_list  # may still be stale from a previous load


def is_nse_listed(plain_symbol: str) -> Optional[bool]:
    """Check whether *plain_symbol* (e.g. 'RELIANCE') is currently NSE-listed.

    Returns:
        True   – confirmed listed
        False  – confirmed NOT listed (delisted / never listed)
        None   – equity list unavailable; assume active
    """
    listed = get_nse_listed_symbols()
    if listed is None:
        return None
    return plain_symbol.strip().upper() in listed


# ── bhavcopy ─────────────────────────────────────────────────────────────────

_NSE_BHAVCOPY_URL = (
    "https://archives.nseindia.com/products/content/sec_bhavdata_full_{ds}.csv"
)


def _fetch_bhavcopy(trading_date: date) -> Optional[pd.DataFrame]:
    """Download and parse NSE bhavcopy for a given trading date.
    Returns None when the file is not available (holiday, weekend, future) or on repeated failures.
    """
    if trading_date in _bhavcopy_cache:
        return _bhavcopy_cache[trading_date]

    from ..errors import get_breaker
    breaker = get_breaker("nse_bhavcopy", max_failures=3, cooldown_minutes=30)
    if breaker.is_open:
        logger.debug("nse_data: bhavcopy breaker OPEN — skipping network call for %s", trading_date)
        return None

    ds = trading_date.strftime("%d%m%Y")
    url = _NSE_BHAVCOPY_URL.format(ds=ds)
    try:
        r = httpx.get(url, headers={"User-Agent": _UA}, timeout=_TIMEOUT, follow_redirects=True)
        if r.status_code != 200:
            # 404 is expected for holidays/weekends — don't count as failure
            return None
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = df.columns.str.strip()
        df["SYMBOL"] = df["SYMBOL"].str.strip().str.upper()
        df["CLOSE_PRICE"] = pd.to_numeric(df["CLOSE_PRICE"], errors="coerce")
        df["_date"] = trading_date
        df = df[df["SERIES"].str.strip() == "EQ"].copy()
        if len(_bhavcopy_cache) >= _BHAVCOPY_CACHE_MAX:
            oldest = min(_bhavcopy_cache)
            del _bhavcopy_cache[oldest]
        _bhavcopy_cache[trading_date] = df
        breaker.record_success()
        return df
    except Exception as e:
        logger.debug("NSE bhavcopy fetch failed for %s: %s", trading_date, e)
        breaker.record_failure()
        return None


def _trading_days_before(ref: date, n: int) -> list[date]:
    """Return up to *n* calendar days walking backward from *ref* (inclusive)."""
    days: list[date] = []
    d = ref
    while len(days) < n:
        # Skip Sundays (6) and Saturdays (5) to avoid guaranteed 404s
        if d.weekday() not in (5, 6):
            days.append(d)
        d -= timedelta(days=1)
    return days


def get_bhavcopy_latest_close(plain_symbol: str, lookback_days: int = 10) -> Optional[float]:
    """Return the most-recent NSE close price for *plain_symbol*.

    Uses the in-memory bhavcopy cache (already downloaded this session), else
    downloads the bhavcopy CSV for recent trading days.
    """
    sym = plain_symbol.strip().upper()

    # In-memory bhavcopy cache (already downloaded this session), else network download
    today = date.today()
    for d in _trading_days_before(today, lookback_days):
        df = _fetch_bhavcopy(d)
        if df is None:
            continue
        row = df[df["SYMBOL"] == sym]
        if not row.empty and not pd.isna(row.iloc[0]["CLOSE_PRICE"]):
            price = float(row.iloc[0]["CLOSE_PRICE"])
            logger.info(
                "NSE bhavcopy: %s close = %.2f (from %s, network)", sym, price, d
            )
            return price
    return None


def get_bhavcopy_series(
    plain_symbols: list[str],
    start: date,
    end: Optional[date] = None,
) -> pd.DataFrame:
    """Build a close-price DataFrame for the given symbols and date range.

    Downloads (and caches in memory) the bhavcopy CSV for each weekday in range.

    Returns a DataFrame indexed by date, one column per symbol.
    Missing data (holidays, symbol absent that day) is NaN.
    """
    if not plain_symbols:
        return pd.DataFrame()

    end = end or date.today()
    syms = [s.strip().upper() for s in plain_symbols if s]

    # Collect calendar days in range (weekdays only)
    days: list[date] = []
    d = start
    while d <= end:
        if d.weekday() not in (5, 6):
            days.append(d)
        d += timedelta(days=1)

    if not days:
        return pd.DataFrame()

    rows: list[dict] = []

    def _fetch_one(day: date) -> None:
        df = _fetch_bhavcopy(day)
        if df is None:
            return
        prices: dict = {"date": day}
        for sym in syms:
            row = df[df["SYMBOL"] == sym]
            if not row.empty:
                val = row.iloc[0]["CLOSE_PRICE"]
                prices[sym] = float(val) if not pd.isna(val) else float("nan")
            else:
                prices[sym] = float("nan")
        rows.append(prices)

    with ThreadPoolExecutor(max_workers=8) as exe:
        futures = {exe.submit(_fetch_one, day): day for day in days}
        for f in as_completed(futures):
            try:
                f.result()
            except Exception as exc:
                logger.debug("bhavcopy worker error: %s", exc)

    if not rows:
        return pd.DataFrame()

    result = pd.DataFrame(rows).set_index("date").sort_index()
    result.index = pd.to_datetime(result.index)
    return result
