"""Backfill daily candles for recent IPOs / SME listings from the NSE bhavcopy (all series).

Why: Yahoo has no data for most NSE-Emerge (SME) listings, so ~half of ``ipo_listings`` has zero rows in
``ohlcv_daily`` and the IPO U-turn scanner (and anything else reading candles) is blind to them. NSE's own daily
file (``sec_bhavdata_full``) carries every series — EQ, SM/ST (SME), BE ... — with open/high/low/close/volume.
(``nse_data._fetch_bhavcopy`` keeps only series EQ, which is why SME names never showed up.)

Which symbols: IPO listings that have NO Yahoo-sourced adjusted candle (zero rows, or only rows this module /
the gap-fill wrote, which carry ``corporate_action_adjusted=False``). Symbols Yahoo already serves are never touched.

Safety rules (additive only, like candle_gap_fill.py):
  * Never updates or deletes anything: ``INSERT ... ON CONFLICT DO NOTHING``; stored as ``source="yahoo"``,
    ``corporate_action_adjusted=False`` (= raw NSE print), so a later Yahoo candle simply replaces it.
  * Nothing before the listing date; each day extends the symbol's series from its last stored candle.
  * Corporate-action guard: the symbol is STOPPED (reported) when (a) a day's ``PREV_CLOSE`` differs from our last
    stored close by more than 3 % (a hole in our history) or (b) the close moves more than 25 % vs our last close in
    one day - beyond any exchange price band, so it is a split/bonus/demerger. That avoids a fake -50 % day that
    would show up as a "Broken" IPO.
  * A network/parse failure on a day aborts the run (resumable: the next run continues from the last stored candle).
    A 404 or a stale previous-session file (holiday/weekend) is normal and just skipped; weekend dates are
    tried because NSE runs special Saturday/Sunday sessions (Budget, Muhurat).
  * Never raises; returns a summary.

Nightly use (``lookback_days``): only a short window, and zero-row symbols only if the IPO is recent, so a symbol
NSE never publishes does not cause hundreds of downloads every night. The full one-time backfill passes
``lookback_days=None``.
"""

from __future__ import annotations

import io
import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..models import IPOListing, OhlcvDaily

logger = logging.getLogger(__name__)

PREV_CLOSE_TOLERANCE = 0.03
# Exchange price bands are at most 20 %; a bigger one-day move vs our last close is a split/bonus/demerger
# (NSE's PREV_CLOSE in this file is NOT adjusted for them, so the PREV_CLOSE check alone cannot see it).
MAX_DAILY_MOVE = 0.25
NIGHTLY_LOOKBACK_DAYS = 15
NIGHTLY_NEW_IPO_DAYS = 45

# fetch(day) -> (DataFrame | None, status) with status "ok" | "none" (holiday/404) | "error" (abort)
Fetch = Callable[[date], tuple[Optional[pd.DataFrame], str]]


def file_is_for_day(df: pd.DataFrame, day: date) -> bool:
    """True when the file's own DATE1 column says ``day``. On holidays NSE returns the previous session's
    file under the holiday's URL (e.g. 25-Dec returns 24-Dec data) - using it would fake a candle."""
    if "DATE1" not in df.columns:
        return True  # unknown layout: keep the old behaviour
    dates = pd.to_datetime(df["DATE1"].astype(str).str.strip(), format="%d-%b-%Y", errors="coerce").dt.date.dropna().unique()
    return len(dates) == 1 and dates[0] == day


def _default_fetch(day: date) -> tuple[Optional[pd.DataFrame], str]:
    import httpx

    from .nse_data import _NSE_BHAVCOPY_URL, _UA

    try:
        r = httpx.get(_NSE_BHAVCOPY_URL.format(ds=day.strftime("%d%m%Y")), headers={"User-Agent": _UA},
                      timeout=30.0, follow_redirects=True)
    except Exception:  # noqa: BLE001
        return None, "error"
    if r.status_code == 404:
        return None, "none"
    if r.status_code != 200:
        return None, "error"
    try:
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = df.columns.str.strip()
        df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip().str.upper()
        if "SERIES" in df.columns:
            df["SERIES"] = df["SERIES"].astype(str).str.strip()
        if not file_is_for_day(df, day):
            return None, "none"  # NSE serves the PREVIOUS session's file under a holiday's date
        return df, "ok"
    except Exception:  # noqa: BLE001
        return None, "error"


def _num(v: Any) -> Optional[float]:
    x = pd.to_numeric(v, errors="coerce")
    return None if pd.isna(x) else float(x)


def _valid_bar(o, h, l, c) -> bool:
    if any(v is None for v in (h, l, c)) or c <= 0 or h <= 0 or l <= 0:
        return False
    return h >= l and l <= c * 1.0001 and c <= h * 1.0001


def find_targets(db: Session) -> dict[str, dict[str, Any]]:
    """IPO symbols that Yahoo does not serve: {symbol: {listing_date, last_date, last_close}}."""
    listings = {s.upper(): ld for s, ld in db.execute(
        select(IPOListing.symbol, IPOListing.listing_date).where(IPOListing.listing_date.isnot(None))).all()}
    if not listings:
        return {}
    adjusted = {s for (s,) in db.execute(
        select(OhlcvDaily.symbol).where(OhlcvDaily.symbol.in_(list(listings)),
                                        OhlcvDaily.corporate_action_adjusted.is_(True)).distinct()).all()}
    last = {s: d for s, d in db.execute(
        select(OhlcvDaily.symbol, func.max(OhlcvDaily.trade_date))
        .where(OhlcvDaily.symbol.in_(list(listings))).group_by(OhlcvDaily.symbol)).all()}
    out: dict[str, dict[str, Any]] = {}
    for sym, ld in listings.items():
        if sym in adjusted:
            continue  # Yahoo serves it
        last_close = None
        if sym in last:
            last_close = db.scalar(select(OhlcvDaily.close).where(
                OhlcvDaily.symbol == sym, OhlcvDaily.trade_date == last[sym]))
        out[sym] = {"listing_date": ld, "last_date": last.get(sym), "last_close": last_close}
    return out


def backfill_ipo_history(
    db: Session,
    *,
    today: Optional[date] = None,
    lookback_days: Optional[int] = None,
    dry_run: bool = True,
    fetch: Optional[Fetch] = None,
    pause_s: float = 0.25,
    progress: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "dry_run": dry_run, "targets": 0, "files": 0, "holidays": 0, "inserted": 0,
        "symbols_filled": 0, "stopped_corporate_action": [], "not_in_nse_file": 0, "invalid_bars": 0,
        "aborted_on": None, "error": None,
    }
    try:
        today = today or date.today()
        fetch = fetch or _default_fetch
        targets = find_targets(db)
        state: dict[str, dict[str, Any]] = {}
        floor = today - timedelta(days=lookback_days) if lookback_days is not None else None
        for sym, t in targets.items():
            start = t["listing_date"] if t["last_date"] is None else t["last_date"] + timedelta(days=1)
            if t["last_date"] is None and lookback_days is not None \
                    and t["listing_date"] < today - timedelta(days=NIGHTLY_NEW_IPO_DAYS):
                continue  # nightly: skip old IPOs NSE never published, full backfill handles those
            if floor is not None:
                start = max(start, floor)
            if start > today:
                continue
            state[sym] = {"start": start, "last_close": t["last_close"] if t["last_date"] is not None else None,
                          "stopped": False, "inserted": 0, "seen": False}
        summary["targets"] = len(state)
        if not state:
            return summary

        day = min(s["start"] for s in state.values())
        now = datetime.now(timezone.utc)
        filled: set[str] = set()
        while day <= today:
            # Weekends are tried too: NSE holds special sessions on Saturdays/Sundays (Budget day, Diwali
            # Muhurat). Skipping them would look like a price jump the next day. A normal weekend is a 404 or a
            # stale file (rejected by the DATE1 check), both treated as "no session".
            active = {s: st for s, st in state.items() if not st["stopped"] and st["start"] <= day}
            if not active:
                day += timedelta(days=1)
                continue
            df, status = fetch(day)
            if status == "error":
                summary["aborted_on"] = day.isoformat()
                summary["error"] = "download_failed"
                break
            if status == "none" or df is None or df.empty:
                summary["holidays"] += 1
                day += timedelta(days=1)
                continue
            summary["files"] += 1
            sub = df[df["SYMBOL"].isin(list(active))]
            if "TTL_TRD_QNTY" in sub.columns:
                sub = sub.assign(_q=pd.to_numeric(sub["TTL_TRD_QNTY"], errors="coerce").fillna(0)) \
                         .sort_values("_q", ascending=False)
            sub = sub.drop_duplicates("SYMBOL").set_index("SYMBOL")
            rows: list[dict[str, Any]] = []
            for sym, r in sub.iterrows():
                st = active[sym]
                o, h, l, c, v, pc = (_num(r.get(k)) for k in (
                    "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY", "PREV_CLOSE"))
                if not _valid_bar(o, h, l, c):
                    summary["invalid_bars"] += 1
                    continue
                big_move = bool(st["last_close"]) and abs(c / st["last_close"] - 1.0) > MAX_DAILY_MOVE
                if big_move or (st["last_close"] and pc and pc > 0
                                and abs(st["last_close"] / pc - 1.0) > PREV_CLOSE_TOLERANCE):
                    st["stopped"] = True  # corporate action (or a hole in our history): do not guess
                    summary["stopped_corporate_action"].append({"symbol": sym, "date": day.isoformat()})
                    continue
                st["last_close"], st["seen"] = c, True
                st["inserted"] += 1
                filled.add(sym)
                rows.append({"symbol": sym, "trade_date": day, "open": o, "high": h, "low": l, "close": c,
                             "adjusted_close": c, "volume": v, "source": "yahoo",
                             "corporate_action_adjusted": False, "fetched_at": now})
            if rows:
                summary["inserted"] += len(rows)
                if not dry_run:
                    for i in range(0, len(rows), 200):
                        db.execute(sqlite_insert(OhlcvDaily).values(rows[i:i + 200]).on_conflict_do_nothing())
                    db.commit()
            if progress and summary["files"] % 25 == 0:
                progress(f"{day} files={summary['files']} rows={summary['inserted']}")
            day += timedelta(days=1)
            if pause_s:
                time.sleep(pause_s)
        summary["symbols_filled"] = len(filled)
        summary["not_in_nse_file"] = sum(1 for s in state.values() if not s["seen"] and not s["stopped"])
        if summary["inserted"] and not dry_run:
            logger.info("IPO history backfill: %d candle(s) for %d symbol(s) from NSE bhavcopy; %d stopped at a "
                        "corporate action", summary["inserted"], summary["symbols_filled"],
                        len(summary["stopped_corporate_action"]))
    except Exception as e:  # noqa: BLE001 - never break the pipeline
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        summary["error"] = type(e).__name__
        logger.warning("IPO history backfill failed (non-fatal): %s: %s", type(e).__name__, e)
    return summary
