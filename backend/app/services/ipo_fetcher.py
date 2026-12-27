"""
IPO listing fetcher — pulls recent NSE IPOs (listed in the last ~24 months).

Primary: NSE ``/api/public-past-issues`` (listing date + issue price + symbol).
Secondary: NSE archives ``EQUITY_L.csv`` (symbol + name + listing date only).

The old ``/api/allIpo`` endpoint returns 404. Session cookies are warmed via the
NSE homepage; browser-like headers are required. On total failure we keep
existing DB rows rather than wiping them.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import requests
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import IPOListing

logger = logging.getLogger(__name__)

_NSE_HOME = "https://www.nseindia.com"
_NSE_PAST_ISSUES_URL = "https://www.nseindia.com/api/public-past-issues"
_NSE_EQUITY_L_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
# Legacy (dead) — kept for documentation / probe notes only
_NSE_LEGACY_ALL_IPO = "https://www.nseindia.com/api/allIpo"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/market-data/ipos-at-nse",
    "X-Requested-With": "XMLHttpRequest",
}

_TIMEOUT = 10
_MAX_ATTEMPTS = 3
_LOOKBACK_DAYS = 730  # ~24 months; scanners typically use 12 months
_EQUITY_SECURITY_TYPES = frozenset({"EQ", "BE", "SME", "SM", "ST", "BZ"})
_BLOCK_STATUSES = frozenset({403, 429})


# ── Session / HTTP helpers ────────────────────────────────────────────────────

def _nse_session() -> requests.Session:
    session = requests.Session()
    try:
        session.get(_NSE_HOME, headers=_HEADERS, timeout=_TIMEOUT)
    except Exception as exc:
        logger.warning("ipo_fetcher: NSE homepage warm-up failed (%s)", exc)
    return session


def _get_with_retries(
    session: requests.Session,
    url: str,
    *,
    headers: dict | None = None,
    host_label: str = "nse",
) -> requests.Response | None:
    """GET with short retries. Returns None on failure / repeated blocks."""
    hdrs = headers or _HEADERS
    block_hits = 0
    last_exc: Exception | None = None
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            resp = session.get(url, headers=hdrs, timeout=_TIMEOUT)
            if resp.status_code in _BLOCK_STATUSES:
                block_hits += 1
                logger.warning(
                    "ipo_fetcher: %s blocked status=%s attempt=%d url=%s",
                    host_label,
                    resp.status_code,
                    attempt,
                    url,
                )
                if block_hits >= 2:
                    logger.warning(
                        "ipo_fetcher: stopping %s probes after repeated %s",
                        host_label,
                        resp.status_code,
                    )
                    return None
                time.sleep(0.6 * attempt)
                continue
            if resp.status_code >= 400:
                logger.warning(
                    "ipo_fetcher: %s HTTP %s attempt=%d url=%s",
                    host_label,
                    resp.status_code,
                    attempt,
                    url,
                )
                time.sleep(0.4 * attempt)
                continue
            return resp
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "ipo_fetcher: %s request error attempt=%d (%s) url=%s",
                host_label,
                attempt,
                exc,
                url,
            )
            time.sleep(0.4 * attempt)
    if last_exc:
        logger.warning("ipo_fetcher: %s exhausted retries (%s)", host_label, last_exc)
    return None


# ── Parsing helpers ───────────────────────────────────────────────────────────

def _parse_date(raw: str | None) -> Optional[date]:
    """Parse dd-Mon-yyyy / dd-MON-yyyy / dd-mm-yyyy / yyyy-mm-dd / dd/mm/yyyy."""
    if not raw:
        return None
    text = str(raw).strip()
    if text in ("-", "NA", "N/A", "", "######"):
        return None
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    # Tolerant: collapse whitespace / odd casing already covered by %b
    return None


def _extract(row: dict, *keys: str) -> str | None:
    for k in keys:
        v = row.get(k)
        if v not in (None, "", "NA", "N/A", "-", "######"):
            return str(v).strip()
    return None


def _parse_issue_price(row: dict) -> Optional[float]:
    """Parse issue / cutoff price; fall back to upper bound of a price band."""
    raw = _extract(
        row,
        "issuePrice",
        "issue_price",
        "IssuePrice",
        "cutOffPrice",
        "cutoffPrice",
        "finalIssuePrice",
    )
    parsed = _coerce_price(raw)
    if parsed is not None:
        return parsed

    band = _extract(row, "priceRange", "price_range", "PriceRange", "issuePriceRange")
    if not band:
        return None
    # e.g. "Rs.126 to Rs.134" / "126 - 134" / "₹100 to ₹110"
    nums = re.findall(r"(\d+(?:\.\d+)?)", band.replace(",", ""))
    if not nums:
        return None
    try:
        return float(nums[-1])  # upper / cutoff of band
    except ValueError:
        return None


def _coerce_price(raw: str | None) -> Optional[float]:
    if not raw:
        return None
    cleaned = (
        str(raw)
        .replace(",", "")
        .replace("₹", "")
        .replace("Rs.", "")
        .replace("Rs", "")
        .replace("\r", "")
        .replace("\n", "")
        .strip()
    )
    if not cleaned or cleaned in ("-", "NA", "N/A", "######"):
        return None
    # Ranges slipped into issuePrice: take last number
    if "to" in cleaned.lower() or "-" in cleaned:
        nums = re.findall(r"(\d+(?:\.\d+)?)", cleaned)
        if nums:
            try:
                return float(nums[-1])
            except ValueError:
                return None
    try:
        return float(cleaned)
    except ValueError:
        nums = re.findall(r"(\d+(?:\.\d+)?)", cleaned)
        if nums:
            try:
                return float(nums[-1])
            except ValueError:
                return None
        return None


def _normalize_symbol(raw: str | None) -> Optional[str]:
    if not raw:
        return None
    symbol = str(raw).upper().strip()
    # Strip exchange suffixes if present
    for suffix in (".NS", ".NSE", "-EQ", "-BE"):
        if symbol.endswith(suffix):
            symbol = symbol[: -len(suffix)]
    if not symbol or symbol in ("-", "NA", "N/A"):
        return None
    # Debt / NCD tickers often start with digits (e.g. 820TCHFL29)
    if symbol[0].isdigit():
        return None
    # Rights / special series markers
    if symbol.endswith("-RE") or symbol.endswith("-PP") or symbol.endswith("-W1"):
        return None
    return symbol


def _is_equity_issue(row: dict) -> bool:
    sec = (_extract(row, "securityType", "security_type", "series", "Series") or "").upper()
    if not sec:
        # Unknown type — keep if it looks like equity symbol
        return True
    if sec in _EQUITY_SECURITY_TYPES:
        return True
    # Explicit debt / non-equity
    if sec in {"DEBT", "N0", "IV", "RR", "NZ", "ND", "NF", "NE", "N7", "NM", "ZB", "YC"}:
        return False
    if sec.startswith("N") and sec[1:].isdigit():
        return False
    return False


def _within_lookback(listing_date: date | None, cutoff: date) -> bool:
    if listing_date is None:
        return False
    return listing_date >= cutoff


# ── Primary: NSE public-past-issues ───────────────────────────────────────────

def _normalize_past_issue_row(row: dict) -> dict | None:
    """Map NSE past-issue payload into a canonical upsert dict."""
    if not isinstance(row, dict):
        return None
    if not _is_equity_issue(row):
        return None
    symbol = _normalize_symbol(
        _extract(row, "symbol", "Symbol", "nseSymbol", "NSESymbol", "htmSym")
    )
    if not symbol:
        return None
    listing_date = _parse_date(
        _extract(
            row,
            "listingDate",
            "listing_date",
            "ListingDate",
            "dateOfListing",
            "ipoOpenDate",
        )
    )
    if listing_date is None:
        return None
    return {
        "symbol": symbol,
        "companyName": _extract(
            row, "company", "companyName", "company_name", "CompanyName", "name", "issuerName"
        ),
        "listingDate": listing_date.isoformat(),
        "issuePrice": _parse_issue_price(row),
        "source": "nse_past_issues",
    }


def _fetch_nse_past_issues(session: requests.Session) -> list[dict]:
    """Return normalized IPO dicts from NSE public-past-issues."""
    resp = _get_with_retries(session, _NSE_PAST_ISSUES_URL, host_label="nse")
    if resp is None:
        return []
    try:
        payload = resp.json()
    except Exception as exc:
        logger.warning("ipo_fetcher: past-issues JSON parse failed (%s)", exc)
        return []

    rows: list = []
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        for key in ("data", "ipoData", "pastIssues", "publicPastIssues", "ipo"):
            if isinstance(payload.get(key), list):
                rows = payload[key]
                break
        if not rows:
            logger.warning(
                "ipo_fetcher: unexpected past-issues shape, keys=%s",
                list(payload.keys()),
            )
            return []
    else:
        logger.warning("ipo_fetcher: unexpected past-issues type=%s", type(payload))
        return []

    cutoff = date.today() - timedelta(days=_LOOKBACK_DAYS)
    out: list[dict] = []
    for row in rows:
        norm = _normalize_past_issue_row(row)
        if not norm:
            continue
        ld = _parse_date(norm.get("listingDate"))
        if not _within_lookback(ld, cutoff):
            continue
        out.append(norm)
    logger.info(
        "ipo_fetcher: primary nse_past_issues raw=%d kept=%d (last %dd)",
        len(rows),
        len(out),
        _LOOKBACK_DAYS,
    )
    return out


# ── Secondary: NSE EQUITY_L.csv ───────────────────────────────────────────────

def _fetch_nse_equity_l(session: requests.Session) -> list[dict]:
    """Recent listings from EQUITY_L.csv (no issue price). Fallback only."""
    hdrs = {
        **_HEADERS,
        "Accept": "text/csv,text/plain,*/*",
        "Referer": "https://www.nseindia.com/",
    }
    resp = _get_with_retries(session, _NSE_EQUITY_L_URL, headers=hdrs, host_label="nsearchives")
    if resp is None:
        return []
    try:
        text = resp.content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        fieldnames = reader.fieldnames or []
        # CSV headers sometimes have leading spaces
        def _col(row: dict, *names: str) -> str | None:
            for name in names:
                for k, v in row.items():
                    if k is not None and k.strip().upper() == name.upper():
                        return None if v is None else str(v).strip()
            return None

        cutoff = date.today() - timedelta(days=_LOOKBACK_DAYS)
        out: list[dict] = []
        for row in reader:
            series = (_col(row, "SERIES") or "").upper()
            if series and series not in _EQUITY_SECURITY_TYPES and series not in {"EQ", "BE"}:
                # Keep EQ/BE; skip warrants etc. when series present
                if series in {"W1", "W2", "IL", "N1", "N2", "N3"}:
                    continue
            symbol = _normalize_symbol(_col(row, "SYMBOL"))
            if not symbol:
                continue
            listing_date = _parse_date(_col(row, "DATE OF LISTING"))
            if not _within_lookback(listing_date, cutoff):
                continue
            name = _col(row, "NAME OF COMPANY")
            out.append(
                {
                    "symbol": symbol,
                    "companyName": name,
                    "listingDate": listing_date.isoformat() if listing_date else None,
                    "issuePrice": None,
                    "source": "nse_equity_l",
                }
            )
        logger.info(
            "ipo_fetcher: secondary nse_equity_l fields=%s kept=%d (last %dd)",
            fieldnames,
            len(out),
            _LOOKBACK_DAYS,
        )
        return out
    except Exception as exc:
        logger.warning("ipo_fetcher: EQUITY_L parse failed (%s)", exc)
        return []


# ── Back-compat name used by older code / tests ───────────────────────────────

def _fetch_nse_ipos() -> list[dict]:
    """Fetch IPO rows via primary source, then secondary fallback.

    Returns normalized dicts ready for ``upsert_ipo_listings``.
    """
    session = _nse_session()
    try:
        primary = _fetch_nse_past_issues(session)
        if primary:
            logger.info("ipo_fetcher: using primary source nse_past_issues (%d rows)", len(primary))
            return primary
        logger.warning("ipo_fetcher: primary nse_past_issues empty — trying secondary EQUITY_L")
        secondary = _fetch_nse_equity_l(session)
        if secondary:
            logger.info("ipo_fetcher: using secondary source nse_equity_l (%d rows)", len(secondary))
            return secondary
        logger.warning("ipo_fetcher: all sources empty — keeping existing DB rows")
        return []
    finally:
        session.close()


# ── Upsert ────────────────────────────────────────────────────────────────────

def upsert_ipo_listings(db: Session, raw_rows: list[dict], *, source: str | None = None) -> int:
    """Parse raw / normalized rows, filter to lookback window, upsert. Returns count.

    NSE occasionally repeats a symbol; we collapse to one row per symbol (preferring
    the latest listing_date) before touching the DB so pending inserts don't collide.
    """
    cutoff = date.today() - timedelta(days=_LOOKBACK_DAYS)
    now = datetime.now(timezone.utc)

    # Collapse duplicates first (symbol -> best row fields)
    best: dict[str, dict] = {}
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        symbol = _normalize_symbol(
            _extract(row, "symbol", "Symbol", "nseSymbol", "NSESymbol", "htmSym")
        )
        if not symbol:
            continue

        listing_raw = _extract(
            row,
            "listingDate",
            "listing_date",
            "ListingDate",
            "dateOfListing",
            "ipoOpenDate",
        )
        listing_date = _parse_date(listing_raw)
        if listing_date is None or listing_date < cutoff:
            continue

        issue_price = row.get("issuePrice")
        if isinstance(issue_price, (int, float)):
            issue_price_f: Optional[float] = float(issue_price)
        else:
            issue_price_f = _parse_issue_price(row)

        company_name = _extract(
            row,
            "companyName",
            "company_name",
            "CompanyName",
            "company",
            "name",
            "issuerName",
        )
        row_source = source or _extract(row, "source") or "nse_api"
        cand = {
            "symbol": symbol,
            "company_name": company_name,
            "listing_date": listing_date,
            "issue_price": issue_price_f,
            "source": str(row_source)[:40],
        }
        prev = best.get(symbol)
        if prev is None or (cand["listing_date"] or date.min) >= (prev["listing_date"] or date.min):
            best[symbol] = cand

    upserted = 0
    for cand in best.values():
        symbol = cand["symbol"]
        existing = db.get(IPOListing, symbol)
        if existing is None:
            db.add(
                IPOListing(
                    symbol=symbol,
                    company_name=cand["company_name"],
                    listing_date=cand["listing_date"],
                    issue_price=cand["issue_price"],
                    exchange="NSE",
                    source=cand["source"],
                    fetched_at=now,
                )
            )
        else:
            if cand["company_name"]:
                existing.company_name = cand["company_name"]
            if cand["listing_date"]:
                existing.listing_date = cand["listing_date"]
            if cand["issue_price"]:
                existing.issue_price = cand["issue_price"]
            existing.source = cand["source"]
            existing.fetched_at = now
        upserted += 1

    db.commit()
    return upserted


# ── Public entry-points ───────────────────────────────────────────────────────

def refresh_ipo_listings() -> dict:
    """Fetch from NSE (primary → secondary) and upsert. Keeps DB on total failure."""
    session = _nse_session()
    used_source = "none"
    raw: list[dict] = []
    try:
        primary = _fetch_nse_past_issues(session)
        if primary:
            raw = primary
            used_source = "nse_past_issues"
            logger.info("ipo_fetcher: refresh primary source ok (%d rows)", len(raw))
        else:
            logger.warning("ipo_fetcher: primary failed/empty — falling back to nse_equity_l")
            secondary = _fetch_nse_equity_l(session)
            if secondary:
                raw = secondary
                used_source = "nse_equity_l"
                logger.info("ipo_fetcher: refresh secondary source ok (%d rows)", len(raw))
    finally:
        session.close()

    if not raw:
        logger.info("ipo_fetcher: no rows from any source — DB unchanged")
        return {
            "fetched": 0,
            "source": used_source,
            "note": "NSE returned no data or was unreachable; existing rows kept",
        }

    with SessionLocal() as db:
        count = upsert_ipo_listings(db, raw, source=used_source)

    logger.info("ipo_fetcher: upserted %d IPO listings from %s", count, used_source)
    return {"fetched": count, "source": used_source}


def get_recent_ipo_listings(months: int = 12) -> list[IPOListing]:
    """Return IPO listings from the last `months` months."""
    cutoff = date.today() - timedelta(days=months * 30)
    with SessionLocal() as db:
        from sqlalchemy import select

        rows = db.scalars(
            select(IPOListing)
            .where(IPOListing.listing_date >= cutoff)
            .order_by(IPOListing.listing_date.desc())
        ).all()
        return list(rows)
