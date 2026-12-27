"""Fill MISSING daily candles from the NSE bhavcopy when Yahoo did not provide them.

Why: the scanners, charts and the Telegram digest read daily candles from ``ohlcv_daily``, which only
Yahoo feeds. If Yahoo is down / rate-limited at the evening refresh, that day's candle is simply absent
and everything downstream runs on stale data. NSE publishes every trading day's open/high/low/close/volume
in the bhavcopy file, so we can fill the hole.

Safety rules (this must only ever ADD information, never disturb existing data):
  * Only inserts a candle when there is NO row at all for (symbol, date) — any source. Existing rows are
    never touched. The insert is ``ON CONFLICT DO NOTHING`` (safe against a concurrent writer).
  * Stored as ``source="yahoo"`` so every reader (momentum, scanners, charts, scanner_data_guard) treats it
    like any other candle and no duplicate (symbol, date) ever exists; ``corporate_action_adjusted=False``
    marks "raw NSE print". When Yahoo later returns that day, ``market_data._upsert_downloaded`` updates the row
    in place and flips the flag back to True — the evening job re-downloads the last 10 days, so this self-heals.
  * Only extends an unbroken series: the symbol must have a stored close within the last ``ANCHOR_MAX_AGE_DAYS``
    days that agrees (±3 %) with NSE's own ``PREV_CLOSE``. A split/bonus/demerger or a hole in history makes the two
    disagree, and then that symbol/day is skipped rather than creating a price jump.
  * Never raises; returns a summary dict.

Indices are not in the bhavcopy: ``fill_index_candle_gaps`` reads NSE's daily index file, same rules.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional

import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..models import OhlcvDaily

logger = logging.getLogger(__name__)

MAX_DAYS_DEFAULT = 10
ANCHOR_MAX_AGE_DAYS = 10
PREV_CLOSE_TOLERANCE = 0.03

Fetch = Callable[[date], Optional[pd.DataFrame]]

# Candle symbol -> the name NSE uses in its daily index file.
INDEX_NAMES = {"^NSEI": "Nifty 50", "^NSEBANK": "Nifty Bank", "^CNXIT": "Nifty IT", "^CNX100": "Nifty 100"}
INDEX_FILE_URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{ds}.csv"


def _fetch_index_file(day: date) -> Optional[pd.DataFrame]:
    """NSE's open/high/low/close of every index for one day. None on holiday or network failure."""
    import io

    import httpx

    try:
        r = httpx.get(INDEX_FILE_URL.format(ds=day.strftime("%d%m%Y")), headers={"User-Agent": "Mozilla/5.0"},
                      timeout=20, follow_redirects=True)
        if r.status_code != 200:
            return None
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = df.columns.str.strip()
        return df
    except Exception as e:  # noqa: BLE001
        logger.debug("NSE index file fetch failed for %s: %s", day, e)
        return None


def _default_fetch(day: date) -> Optional[pd.DataFrame]:
    from .nse_data import _fetch_bhavcopy

    df = _fetch_bhavcopy(day)  # None on holiday / weekend / network failure (has its own circuit breaker)
    if df is not None and not df.empty:
        from .ipo_history_backfill import file_is_for_day

        if not file_is_for_day(df, day):
            return None  # holiday: NSE serves the previous session's file under this date - never fake a candle
    return df


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    if col in df.columns:
        return pd.to_numeric(df[col], errors="coerce")
    return pd.Series(float("nan"), index=df.index)


def _valid_bar(o, h, l, c) -> bool:
    if any(v is None or pd.isna(v) for v in (h, l, c)) or c <= 0 or h <= 0 or l <= 0:
        return False
    return h >= l and l <= c * 1.0001 and c <= h * 1.0001


def fill_candle_gaps_from_bhavcopy(
    db: Session,
    symbols: Optional[Iterable[str]] = None,
    *,
    max_days: int = MAX_DAYS_DEFAULT,
    today: Optional[date] = None,
    fetch: Optional[Fetch] = None,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "sessions_checked": 0, "inserted": 0, "dates_filled": [],
        "skipped_no_history": 0, "skipped_mismatch": 0, "skipped_invalid": 0, "error": None,
    }
    try:
        today = today or date.today()
        fetch = fetch or _default_fetch
        if symbols is None:
            from .turnaround_detector import _all_symbols

            symbols = _all_symbols(db)
        plain = sorted({s.strip().upper() for s in symbols if s and not s.strip().startswith("^")})
        if not plain:
            return summary
        now = datetime.now(timezone.utc)
        days = [d for d in (today - timedelta(days=i) for i in range(max_days, -1, -1)) if d.weekday() < 5]
        filled_dates: list[str] = []

        for day in days:  # oldest -> newest, so a filled day anchors the next one
            df = fetch(day)
            if df is None or df.empty:
                continue  # holiday / not published yet / network down
            summary["sessions_checked"] += 1
            bh = df.assign(SYMBOL=df["SYMBOL"].astype(str).str.strip().str.upper()).drop_duplicates("SYMBOL").set_index("SYMBOL")
            o, h, l, c, v, pc = (_num(bh, k) for k in ("OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY", "PREV_CLOSE"))

            have = {s for (s,) in db.execute(
                select(OhlcvDaily.symbol).where(OhlcvDaily.trade_date == day, OhlcvDaily.symbol.in_(plain))).all()}
            missing = [s for s in plain if s not in have and s in bh.index]
            if not missing:
                continue
            prev_close: dict[str, float] = {}
            for sym, _d, cl in db.execute(
                select(OhlcvDaily.symbol, OhlcvDaily.trade_date, OhlcvDaily.close)
                .where(OhlcvDaily.symbol.in_(missing), OhlcvDaily.trade_date < day,
                       OhlcvDaily.trade_date >= day - timedelta(days=ANCHOR_MAX_AGE_DAYS), OhlcvDaily.close.isnot(None))
                .order_by(OhlcvDaily.symbol, OhlcvDaily.trade_date)
            ).all():
                prev_close[sym] = float(cl)  # ascending, so the last assignment is the most recent

            rows: list[dict[str, Any]] = []
            for sym in missing:
                if sym not in prev_close:
                    summary["skipped_no_history"] += 1
                    continue
                oo, hh, ll, cc, vv, pp = (float(x[sym]) if pd.notna(x[sym]) else None for x in (o, h, l, c, v, pc))
                if not _valid_bar(oo, hh, ll, cc):
                    summary["skipped_invalid"] += 1
                    continue
                if pp and pp > 0 and abs(prev_close[sym] / pp - 1.0) > PREV_CLOSE_TOLERANCE:
                    summary["skipped_mismatch"] += 1  # corporate action or a hole in our history: don't guess
                    continue
                rows.append({
                    "symbol": sym, "trade_date": day, "open": oo, "high": hh, "low": ll, "close": cc,
                    "adjusted_close": cc, "volume": vv, "source": "yahoo",
                    "corporate_action_adjusted": False, "fetched_at": now,
                })
            inserted = 0
            for i in range(0, len(rows), 200):
                res = db.execute(sqlite_insert(OhlcvDaily).values(rows[i:i + 200]).on_conflict_do_nothing())
                inserted += res.rowcount if res.rowcount is not None and res.rowcount >= 0 else len(rows[i:i + 200])
            if rows:
                db.commit()
            if inserted:
                summary["inserted"] += inserted
                filled_dates.append(day.isoformat())
        summary["dates_filled"] = filled_dates
        if summary["inserted"]:
            logger.info(
                "Candle gap-fill: added %d candle(s) from NSE bhavcopy for %s (Yahoo had none). Yahoo's version "
                "replaces them automatically once it returns that day. Skipped: %d no-history, %d price-mismatch (corporate action?).",
                summary["inserted"], ", ".join(filled_dates), summary["skipped_no_history"], summary["skipped_mismatch"],
            )
    except Exception as e:  # noqa: BLE001 - never break the pipeline
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        summary["error"] = type(e).__name__
        logger.warning("Candle gap-fill failed (non-fatal): %s: %s", type(e).__name__, e)
    return summary


def fill_index_candle_gaps(
    db: Session,
    *,
    max_days: int = MAX_DAYS_DEFAULT,
    today: Optional[date] = None,
    fetch: Optional[Fetch] = None,
) -> dict[str, Any]:
    """Add index candles Yahoo did not provide. Only indices that already have recent history.

    The file is downloaded only for days that have a hole. Never raises.
    """
    summary: dict[str, Any] = {"inserted": 0, "dates_filled": [], "skipped_mismatch": 0, "error": None}
    try:
        today = today or date.today()
        fetch = fetch or _fetch_index_file
        now = datetime.now(timezone.utc)
        for day in (today - timedelta(days=i) for i in range(max_days, -1, -1)):  # oldest first
            if day.weekday() >= 5:
                continue
            anchors: dict[str, float] = {}
            for sym in INDEX_NAMES:
                if db.scalar(select(OhlcvDaily.symbol).where(OhlcvDaily.symbol == sym, OhlcvDaily.trade_date == day)):
                    continue
                last = db.scalar(
                    select(OhlcvDaily.close)
                    .where(OhlcvDaily.symbol == sym, OhlcvDaily.trade_date < day,
                           OhlcvDaily.trade_date >= day - timedelta(days=ANCHOR_MAX_AGE_DAYS),
                           OhlcvDaily.close.isnot(None))
                    .order_by(OhlcvDaily.trade_date.desc())
                    .limit(1)
                )
                if last:
                    anchors[sym] = float(last)
            if not anchors:
                continue
            df = fetch(day)
            if df is None or df.empty or str(df["Index Date"].iloc[0]).strip() != day.strftime("%d-%m-%Y"):
                continue  # holiday, not published yet, or NSE served another day's file
            names = df["Index Name"].astype(str).str.strip().str.lower()
            rows = []
            for sym, anchor in anchors.items():
                line = df[names == INDEX_NAMES[sym].lower()]
                if line.empty:
                    continue
                o, h, l, c, change = (
                    float(pd.to_numeric(line[k], errors="coerce").iloc[0])
                    for k in ("Open Index Value", "High Index Value", "Low Index Value",
                              "Closing Index Value", "Points Change")
                )
                if not _valid_bar(o, h, l, c):
                    continue
                previous = c - change
                if previous > 0 and abs(anchor / previous - 1.0) > PREV_CLOSE_TOLERANCE:
                    summary["skipped_mismatch"] += 1  # a hole in our history: don't guess
                    continue
                rows.append({
                    "symbol": sym, "trade_date": day, "open": o, "high": h, "low": l, "close": c,
                    "adjusted_close": c, "volume": None, "source": "yahoo",
                    "corporate_action_adjusted": False, "fetched_at": now,
                })
            if rows:
                db.execute(sqlite_insert(OhlcvDaily).values(rows).on_conflict_do_nothing())
                db.commit()
                summary["inserted"] += len(rows)
                summary["dates_filled"].append(day.isoformat())
        if summary["inserted"]:
            logger.info("Index gap-fill: added %d candle(s) from NSE for %s", summary["inserted"],
                        ", ".join(summary["dates_filled"]))
    except Exception as e:  # noqa: BLE001 - never break the pipeline
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        summary["error"] = type(e).__name__
        logger.warning("Index gap-fill failed (non-fatal): %s: %s", type(e).__name__, e)
    return summary
