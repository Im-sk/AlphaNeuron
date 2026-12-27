"""NSE Results Calendar — tracks upcoming and recently-published quarterly results.

Fetches NSE's board meeting event calendar, identifies "Financial Results" items,
parses the quarter label, and marks affected symbols dirty in StockResultsCalendar
so the next fundamentals refresh picks them up automatically.

Architecture:
  NSE /api/event-calendar (public, no auth)
    → parse "Financial Results" board meetings
    → detect quarter from bm_desc ("period ended Jun 30, 2026" → Q1FY27)
    → if meeting_date <= today → mark needs_refresh=True in StockResultsCalendar
    → if meeting_date > today → store as upcoming (display in UI)

Schedule: Daily at 08:00 IST (catches overnight NSE calendar updates)
          Daily at 20:00 IST (post market, catches same-day results)
Manual:   POST /api/fundamentals/results-calendar/sync

Error philosophy: never raise — always return a result dict with status field.
Every external call (NSE fetch, DB write per symbol) is individually guarded
so one bad symbol or transient network error never aborts the whole batch.
"""

from __future__ import annotations

import calendar as _calendar
import json
import logging
import time
import re
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import SessionLocal
from ..models import Holding, StockResultsCalendar, WatchlistItem
from .symbols import plain_symbol
from .background_refresh import BackgroundRefresh

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
NSE_EVENT_CALENDAR_URL = "https://www.nseindia.com/api/event-calendar?index=equities"
_TIMEOUT = 12.0
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"

# How far back to look — mark results from meetings in the last N days as dirty
_LOOKBACK_DAYS = 3
# How far ahead to show upcoming results
_LOOKAHEAD_DAYS = 30


# ── Quarter label parsing ─────────────────────────────────────────────────────

_MONTH_TO_QUARTER: dict[int, int] = {
    4: 1, 5: 1, 6: 1, 7: 2, 8: 2, 9: 2,
    10: 3, 11: 3, 12: 3, 1: 4, 2: 4, 3: 4,
}

_QUARTER_MONTHS = {1: 6, 2: 9, 3: 12, 4: 3}

_MONTH_NAMES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    "january": 1, "february": 2, "march": 3, "april": 4, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


def _fy_quarter_label(period_end_date: date) -> str:
    """Convert a period-end date to Indian FY quarter label.
    Jun 30 2026 → Q1FY27,  Sep 30 2026 → Q2FY27,  Mar 31 2027 → Q4FY27.
    """
    try:
        m, y = period_end_date.month, period_end_date.year
        q = _MONTH_TO_QUARTER.get(m, 0)
        if q == 0:
            return f"FY{y % 100:02d}"
        fy = (y + 1) if m >= 4 else y
        return f"Q{q}FY{fy % 100:02d}"
    except Exception:
        return "unknown"


def _parse_period_end(bm_desc: str) -> Optional[date]:
    """Extract the financial period end date from NSE board meeting description.
    Never raises — returns None on any parse failure.
    """
    if not bm_desc:
        return None
    try:
        desc = bm_desc.lower().strip()

        # Direct quarter mention: "Q1 FY2027", "Q1FY27"
        qm = re.search(r"q([1-4])\s*(?:fy)?\s*(\d{2,4})", desc, re.IGNORECASE)
        if qm:
            qnum = int(qm.group(1))
            yr_raw = int(qm.group(2))
            yr = yr_raw if yr_raw > 100 else 2000 + yr_raw
            end_month = _QUARTER_MONTHS.get(qnum, 3)
            end_year = yr if qnum == 4 else yr - 1
            last_day = _calendar.monthrange(end_year, end_month)[1]
            return date(end_year, end_month, last_day)

        # "period ended June 30, 2026"
        months_pattern = "|".join(_MONTH_NAMES.keys())
        m1 = re.search(
            rf"(?:ended|ending)\s+({months_pattern})\s+(\d{{1,2}}),?\s+(\d{{4}})",
            desc, re.IGNORECASE,
        )
        if m1:
            mon = _MONTH_NAMES.get(m1.group(1).lower()[:3])
            if mon:
                return date(int(m1.group(3)), mon, int(m1.group(2)))

        # "period ended 30 June 2026"
        m2 = re.search(
            rf"(?:ended|ending)\s+(\d{{1,2}})\s+({months_pattern}),?\s+(\d{{4}})",
            desc, re.IGNORECASE,
        )
        if m2:
            mon = _MONTH_NAMES.get(m2.group(2).lower()[:3])
            if mon:
                return date(int(m2.group(3)), mon, int(m2.group(1)))

    except Exception as exc:
        logger.debug("_parse_period_end: failed on %r: %s", bm_desc[:80], exc)
    return None


def _is_annual(bm_desc: str) -> bool:
    """Detect if this is an annual / full-year result rather than quarterly."""
    desc = (bm_desc or "").lower()
    return any(w in desc for w in ("annual", "full year", "full-year", "audited", "march 31"))


# ── NSE event calendar fetch ──────────────────────────────────────────────────

_EVENTS_FILE = settings.data_dir / "nse_event_calendar.json"
_EVENTS_MAX_AGE_SECONDS = 6 * 60 * 60


def _saved_events() -> list[dict]:
    """The last calendar NSE gave; asks for a newer one behind the screen when it is old or missing."""
    try:
        events = json.loads(_EVENTS_FILE.read_text())
        age = time.time() - _EVENTS_FILE.stat().st_mtime
    except (OSError, ValueError):
        events, age = [], None
    if age is None or age > _EVENTS_MAX_AGE_SECONDS:
        _calendar_refresh.add(["nse"])
    return events


def _refresh_events(_keys: list[str]) -> None:
    events = _fetch_nse_event_calendar()
    if events:
        _EVENTS_FILE.write_text(json.dumps(events))


_calendar_refresh = BackgroundRefresh("results-calendar-refresh", _refresh_events, wait_seconds=10 * 60)


def _fetch_nse_event_calendar() -> list[dict]:
    """Fetch NSE's board-meeting event calendar.

    Returns empty list on ANY network or parse error — callers must handle this
    gracefully (treat as 'no data today', not a fatal error).
    Circuit-trips after 3 consecutive failures, blocking calls for 30 min.
    """
    from ..errors import get_breaker
    breaker = get_breaker("nse_event_calendar", max_failures=3, cooldown_minutes=30)
    if breaker.is_open:
        logger.debug("results_calendar: nse_event_calendar breaker OPEN — skipping")
        return []

    try:
        with httpx.Client(
            timeout=_TIMEOUT,
            follow_redirects=True,
            headers={
                "User-Agent": _UA,
                "Accept": "application/json",
                "Referer": "https://www.nseindia.com/",
            },
        ) as client:
            try:
                client.get("https://www.nseindia.com/", timeout=5)
            except Exception:
                pass
            r = client.get(NSE_EVENT_CALENDAR_URL, timeout=_TIMEOUT)
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, list):
                logger.warning("results_calendar: NSE returned unexpected shape: %s", type(data).__name__)
                breaker.record_failure()
                return []
            breaker.record_success()
            return data
    except httpx.TimeoutException:
        logger.warning("results_calendar: NSE event calendar timed out — will retry next sync")
        breaker.record_failure()
        return []
    except httpx.HTTPStatusError as exc:
        logger.warning("results_calendar: NSE returned HTTP %s — skipping this sync", exc.response.status_code)
        breaker.record_failure()
        return []
    except Exception as exc:
        logger.warning("results_calendar: NSE event calendar fetch failed: %s", exc)
        breaker.record_failure()
        return []


def _parse_meeting_date(date_str: str) -> Optional[date]:
    """Parse NSE date strings like '25-Aug-2026'. Returns None on failure."""
    if not date_str:
        return None
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_str.strip(), fmt).date()
        except ValueError:
            continue
    logger.debug("results_calendar: could not parse meeting date %r", date_str)
    return None


def _now_ist_naive() -> datetime:
    """Current time as naive datetime (for DB fields that don't store timezone)."""
    return datetime.now(IST).replace(tzinfo=None)


# ── Main sync function ────────────────────────────────────────────────────────

def sync_results_calendar(db: Session, *, lookback_days: int = _LOOKBACK_DAYS) -> dict:
    """Fetch NSE event calendar, find Financial Results meetings, update StockResultsCalendar.

    Error contract: never raises. Returns dict with status field.
    Each symbol is written individually — one DB error doesn't abort the others.
    """
    today = date.today()
    cutoff_past = today - timedelta(days=lookback_days)
    cutoff_future = today + timedelta(days=_LOOKAHEAD_DAYS)

    events = _fetch_nse_event_calendar()
    if not events:
        return {"status": "nse_unavailable", "total_events": 0, "note": "NSE calendar fetch returned no data"}

    # Load tracked symbols safely
    try:
        watchlist_syms = {
            plain_symbol(r.symbol)
            for r in db.scalars(select(WatchlistItem)).all()
        }
        holding_syms = {
            plain_symbol(r.symbol)
            for r in db.scalars(select(Holding)).all()
        }
        tracked = watchlist_syms | holding_syms
    except Exception as exc:
        logger.error("results_calendar: could not load tracked symbols: %s", exc)
        tracked = set()

    results_events = [
        e for e in events
        if "financial results" in (e.get("purpose") or "").lower()
        or "result" in (e.get("purpose") or "").lower()
    ]

    marked_watchlist = 0
    marked_all = 0
    skipped = 0
    upcoming: list[dict] = []
    now_naive = _now_ist_naive()

    for event in results_events:
        try:
            symbol = (event.get("symbol") or "").strip().upper()
            company = event.get("company", "")
            date_str = event.get("date", "")
            bm_desc = event.get("bm_desc", "")

            if not symbol or not date_str:
                skipped += 1
                continue

            meeting_date = _parse_meeting_date(date_str)
            if meeting_date is None:
                skipped += 1
                continue

            period_end = _parse_period_end(bm_desc)
            quarter_label = _fy_quarter_label(period_end) if period_end else None
            results_type = "annual" if _is_annual(bm_desc) else "quarterly"

            # Upcoming board meetings — not yet published
            if meeting_date > today and meeting_date <= cutoff_future:
                upcoming.append({
                    "symbol": symbol,
                    "company": company,
                    "meeting_date": meeting_date.isoformat(),
                    "quarter": quarter_label,
                    "results_type": results_type,
                    "in_watchlist": symbol in tracked,
                })
                continue

            # Recent meetings — results published → mark dirty per symbol
            if cutoff_past <= meeting_date <= today:
                try:
                    row = db.scalars(
                        select(StockResultsCalendar).where(StockResultsCalendar.symbol == symbol)
                    ).first()
                    if row is None:
                        row = StockResultsCalendar(symbol=symbol)
                        db.add(row)
                    row.needs_refresh = True
                    row.results_date = meeting_date
                    row.latest_quarter = quarter_label
                    row.results_type = results_type
                    row.last_checked_at = now_naive
                    row.updated_at = now_naive
                    db.flush()  # flush per symbol — catch DB errors early, don't lose others
                    marked_all += 1
                    if symbol in tracked:
                        marked_watchlist += 1
                        logger.info(
                            "results_calendar: %s %s results on %s → marked for refresh",
                            symbol, quarter_label or results_type, meeting_date,
                        )
                except Exception as exc:
                    logger.error("results_calendar: failed to mark %s dirty: %s", symbol, exc)
                    db.rollback()  # rollback this symbol's write, continue with others

        except Exception as exc:
            logger.error("results_calendar: unexpected error processing event %r: %s", event, exc)
            skipped += 1
            continue

    # Single commit at the end for all successfully flushed rows
    try:
        db.commit()
    except Exception as exc:
        logger.error("results_calendar: final commit failed: %s", exc)
        try:
            db.rollback()
        except Exception:
            pass

    logger.info(
        "results_calendar: %d events | %d financial results | %d marked (%d watchlist) | %d upcoming | %d skipped",
        len(events), len(results_events), marked_all, marked_watchlist, len(upcoming), skipped,
    )
    return {
        "status": "ok",
        "total_events": len(events),
        "financial_results_events": len(results_events),
        "watchlist_symbols_marked": marked_watchlist,
        "all_symbols_marked": marked_all,
        "upcoming_count": len(upcoming),
        "skipped": skipped,
        "upcoming": sorted(upcoming, key=lambda x: (x["meeting_date"], not x.get("in_watchlist", False))),
    }


def get_upcoming_results(db: Session, watchlist_only: bool = False, *, wait: bool = True) -> list[dict]:
    """Return upcoming results schedule for the next 30 days.

    Never raises. Returns empty list on NSE fetch failure.
    """
    try:
        events = _fetch_nse_event_calendar() if wait else _saved_events()
    except Exception as exc:
        logger.warning("get_upcoming_results: fetch failed: %s", exc)
        return []

    today = date.today()
    upcoming: list[dict] = []

    try:
        watchlist_syms = {
            plain_symbol(r.symbol)
            for r in db.scalars(select(WatchlistItem)).all()
        }
        holding_syms = {
            plain_symbol(r.symbol)
            for r in db.scalars(select(Holding)).all()
        }
        tracked = watchlist_syms | holding_syms
    except Exception as exc:
        logger.warning("get_upcoming_results: could not load watchlist: %s", exc)
        tracked = set()

    for event in events:
        try:
            purpose = (event.get("purpose") or "").lower()
            if "financial results" not in purpose and "result" not in purpose:
                continue

            symbol = (event.get("symbol") or "").strip().upper()
            if not symbol:
                continue

            in_wl = symbol in tracked
            if watchlist_only and not in_wl:
                continue

            meeting_date = _parse_meeting_date(event.get("date", ""))
            if meeting_date is None or meeting_date < today:
                continue

            bm_desc = event.get("bm_desc", "")
            period_end = _parse_period_end(bm_desc)
            upcoming.append({
                "symbol": symbol,
                "company": event.get("company", ""),
                "meeting_date": meeting_date.isoformat(),
                "days_away": (meeting_date - today).days,
                "quarter": _fy_quarter_label(period_end) if period_end else None,
                "results_type": "annual" if _is_annual(bm_desc) else "quarterly",
                "in_watchlist": in_wl,
            })
        except Exception as exc:
            logger.debug("get_upcoming_results: skipping event %r: %s", event, exc)
            continue

    return sorted(upcoming, key=lambda x: x["meeting_date"])

