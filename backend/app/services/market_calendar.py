"""NSE session timing and trading-holiday calendar (IST).

Used by
- momentum.relative_volume: during market hours today's volume is partial, so it is projected to a
  full-day estimate (volume / elapsed share of the 375-minute session, elapsed floored at 20 %).
  Without this, volume scores read ~0.1-0.3x in the morning and the Breakout tab under-ranked volume.
- the 08:40 scanner digest job: skip NSE trading holidays.

Holiday list: NSE's official API (https://www.nseindia.com/api/holiday-master?type=trading), cached in
backend/data/nse_holidays.json and refreshed when older than HOLIDAY_TTL_DAYS. The API needs a browser
session cookie and is blocked on some networks (403); then is_trading_day() returns None ("unknown") and
callers must treat unknown as a trading day (fail-safe: send rather than miss).
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
SESSION_MINUTES = 375
MIN_ELAPSED_SHARE = 0.2  # avoid absurd projections in the first minutes
HOLIDAY_TTL_DAYS = 7
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
_HOME = "https://www.nseindia.com/"
_API = "https://www.nseindia.com/api/holiday-master?type=trading"


def now_ist() -> datetime:
    return datetime.now(IST)


# ── session timing / volume projection ───────────────────────────────────────
def session_elapsed_share(at: Optional[datetime] = None) -> Optional[float]:
    """Share of today's session elapsed (0-1) while the market is open, else None."""
    t = (at or now_ist()).astimezone(IST)
    if t.weekday() >= 5:
        return None
    start = datetime.combine(t.date(), SESSION_OPEN, IST)
    end = datetime.combine(t.date(), SESSION_CLOSE, IST)
    if not (start <= t < end):
        return None
    return (t - start).total_seconds() / 60.0 / SESSION_MINUTES


def projected_day_volume(volume: Optional[float], bar_date: Optional[date],
                         at: Optional[datetime] = None) -> Optional[float]:
    """Full-day volume estimate for an in-progress bar; other bars are returned unchanged.

    ``at`` = when the volume was observed (the bar's fetch time); defaults to now.
    """
    if volume is None or bar_date is None:
        return volume
    t = (at or now_ist()).astimezone(IST)
    if bar_date != t.date():
        return volume
    share = session_elapsed_share(t)
    if share is None:
        return volume
    return volume / max(share, MIN_ELAPSED_SHARE)


# ── holidays ─────────────────────────────────────────────────────────────────
def _cache_path() -> Path:
    return Path(__file__).resolve().parents[2] / "data" / "nse_holidays.json"


def _load_cache() -> Optional[dict[str, Any]]:
    try:
        data = json.loads(_cache_path().read_text())
        if isinstance(data.get("dates"), list):
            return data
    except Exception:  # noqa: BLE001
        pass
    return None


def parse_holiday_payload(payload: dict[str, Any]) -> list[str]:
    """NSE payload {"CM": [{"tradingDate": "26-Jan-2026", ...}, ...]} -> sorted ISO dates (equity segment)."""
    out = set()
    for row in payload.get("CM") or []:
        raw = (row or {}).get("tradingDate")
        try:
            out.add(datetime.strptime(raw, "%d-%b-%Y").date().isoformat())
        except (TypeError, ValueError):
            continue
    return sorted(out)


def _fetch_holidays() -> Optional[list[str]]:
    import httpx

    try:
        with httpx.Client(headers={"User-Agent": _UA, "Accept": "application/json",
                                   "Referer": _HOME}, timeout=12.0, follow_redirects=True) as c:
            c.get(_HOME)  # sets the session cookies the API requires
            r = c.get(_API)
            if r.status_code != 200:
                logger.info("NSE holiday API unavailable: http_%s", r.status_code)
                return None
            dates = parse_holiday_payload(r.json())
            return dates or None
    except Exception as e:  # noqa: BLE001 - network may be blocked; fail-safe
        logger.info("NSE holiday API unavailable: %s", type(e).__name__)
        return None


def holidays(refresh: bool = False) -> Optional[set[str]]:
    """Cached NSE trading holidays (ISO dates) or None when never fetched successfully."""
    cache = _load_cache()
    fresh = False
    if cache:
        try:
            fresh = (datetime.now() - datetime.fromisoformat(cache["fetched_at"])).days < HOLIDAY_TTL_DAYS
        except Exception:  # noqa: BLE001
            fresh = False
    if refresh or not fresh:
        dates = _fetch_holidays()
        if dates:
            # NSE lists the current year only; keep earlier years so past holidays stay known.
            first_year = min(dates)[:4]
            dates = sorted({d for d in (cache or {}).get("dates", []) if d[:4] < first_year} | set(dates))
            cache = {"fetched_at": datetime.now().isoformat(timespec="seconds"), "dates": dates}
            try:
                _cache_path().parent.mkdir(parents=True, exist_ok=True)
                _cache_path().write_text(json.dumps(cache, indent=1))
            except Exception as e:  # noqa: BLE001
                logger.warning("NSE holiday cache write failed: %s", type(e).__name__)
    return set(cache["dates"]) if cache else None


def next_trading_day(after: Optional[date] = None) -> date:
    """First date after ``after`` (default today IST) that is not a weekend/known holiday."""
    d = (after or now_ist().date()) + timedelta(days=1)
    for _ in range(14):
        if is_trading_day(d) is not False:
            return d
        d += timedelta(days=1)
    return d


def current_session_date(at: Optional[datetime] = None) -> date:
    """The trading day being scored: today once the market has opened, else the last one before it.

    Smoothed scores take one step per session, however often they are recalculated.
    """
    now = (at or now_ist()).astimezone(IST)
    d = now.date()
    if now.time() < time(9, 15):
        d -= timedelta(days=1)
    for _ in range(15):
        if is_trading_day(d) is not False:
            break
        d -= timedelta(days=1)
    return d


def is_trading_day(d: Optional[date] = None) -> Optional[bool]:
    """True / False, or None when the holiday list is unknown (treat as trading day)."""
    d = d or now_ist().date()
    if d.weekday() >= 5:
        return False
    hs = holidays()
    if hs is None:
        return None
    return d.isoformat() not in hs

