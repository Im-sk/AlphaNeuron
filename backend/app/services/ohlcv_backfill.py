"""OHLCV price-history backfill for ``ohlcv_daily``.

Audit / conventions (matched to ``services/market_data._upsert_downloaded``):
  * Rows are keyed UNIQUE(symbol, trade_date, source); symbol is the PLAIN NSE symbol
    (``RELIANCE``), source ``"yahoo"``, ``corporate_action_adjusted=True``.
  * Downloaded with ``yf.download(auto_adjust=False)``: ``close`` is Yahoo's raw "Close"
    (split-adjusted, NOT dividend-adjusted); ``adjusted_close`` is Yahoo's "Adj Close"
    (also dividend-adjusted).  The backfill stores exactly the same two columns.
  * Yahoo access reuses ``yfinance_client.to_yf_symbol`` / ``_alt_exchange_symbol`` (.NS -> .BO
    fallback), ``_reset_yf_session`` / ``_is_crumb_error`` and the shared ``yahoo_download``
    circuit breaker (errors.get_breaker).  No new HTTP path.

Never raises from ``run_backfill``; idempotent (only inserts dates not already present);
resumable (plan is recomputed from DB state; an optional JSON state file remembers symbols
whose Yahoo history starts later than the target / had no data so they are not retried forever).
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Holding, IPOListing, OhlcvDaily, WatchlistItem
from .market_data import junk_bar_filter

logger = logging.getLogger(__name__)

SOURCE = "yahoo"
SCOPES = ("ipos", "tracked_history", "all_missing")
DEFAULT_TARGET_START = date(2021, 1, 1)
IPO_WINDOW_DAYS = 730
HEAD_TOLERANCE_DAYS = 7      # earliest bar within 7d of target counts as covered
TAIL_STALE_DAYS = 10         # latest bar older than this -> tail top-up
MAX_CONSEC_ERRORS = 5
MAX_CONSEC_NO_DATA = 30      # "no data" (delisted/SME) only aborts on very long streaks
NO_DATA_RETRY_DAYS = 7

DEFAULT_STATE_PATH = Path(__file__).resolve().parents[2] / "data" / "ohlcv_backfill_state.json"

# downloader(yahoo_symbols, start, end) -> DataFrame (yf MultiIndex/flat, auto_adjust=False)
Downloader = Callable[[list[str], date, Optional[date]], pd.DataFrame]


class DownloadError(Exception):
    pass


# ---------------------------------------------------------------- downloader
def yahoo_download_ohlcv(yahoo_symbols: list[str], start: date, end: Optional[date] = None) -> pd.DataFrame:
    """Default downloader: yf.download with the app's ``yahoo_download`` breaker."""
    import yfinance as yf

    from ..errors import get_breaker
    from .yfinance_client import _is_crumb_error, _reset_yf_session

    if not yahoo_symbols:
        return pd.DataFrame()
    breaker = get_breaker("yahoo_download", max_failures=3, cooldown_minutes=30)
    if breaker.is_open:
        raise DownloadError("circuit_breaker_open")
    for attempt in range(2):
        try:
            data = yf.download(
                tickers=" ".join(yahoo_symbols),
                start=start.isoformat(),
                end=end.isoformat() if end else None,
                progress=False,
                auto_adjust=False,
                group_by="column",
                threads=True,
            )
            breaker.record_success()
            break
        except Exception as e:  # noqa: BLE001
            if attempt == 0 and _is_crumb_error(e):
                _reset_yf_session()
                continue
            breaker.record_failure()
            raise DownloadError(f"download_error:{type(e).__name__}:{e}") from e
    else:
        raise DownloadError("download_error:exhausted")
    if data is None or data.empty:
        return pd.DataFrame()
    data.index = pd.to_datetime(data.index).tz_localize(None).normalize()
    return data


def _field(data: pd.DataFrame, ysym: str, field: str) -> pd.Series:
    if data is None or data.empty:
        return pd.Series(dtype=float)
    if isinstance(data.columns, pd.MultiIndex):
        lv0 = set(data.columns.get_level_values(0))
        lv1 = set(data.columns.get_level_values(1))
        if field in lv0 and ysym in lv1:
            return data[(field, ysym)].dropna()
        if ysym in lv0 and field in lv1:
            return data[(ysym, field)].dropna()
        return pd.Series(dtype=float)
    if field not in data.columns:
        return pd.Series(dtype=float)
    return data[field].dropna()


# ---------------------------------------------------------------- state file
def _load_state(path: Optional[Path]) -> dict[str, Any]:
    if not path:
        return {}
    try:
        return json.loads(Path(path).read_text())
    except Exception:  # noqa: BLE001
        return {}


def _save_state(path: Optional[Path], state: dict[str, Any]) -> None:
    if not path:
        return
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(state, indent=0, sort_keys=True))
    except Exception:  # noqa: BLE001
        logger.debug("ohlcv_backfill: state save failed", exc_info=True)


# ---------------------------------------------------------------- planning
def _bounds(db: Session) -> dict[str, tuple[date, date, int]]:
    rows = db.execute(
        select(
            OhlcvDaily.symbol,
            func.min(OhlcvDaily.trade_date),
            func.max(OhlcvDaily.trade_date),
            func.count(),
        ).group_by(OhlcvDaily.symbol)
    ).all()
    return {r[0]: (r[1], r[2], int(r[3])) for r in rows}


def _tracked_symbols(db: Session) -> list[str]:
    out: set[str] = set()
    for model in (Holding, WatchlistItem):
        for (s,) in db.execute(select(model.symbol).distinct()).all():
            s = (s or "").strip().upper()
            if s:
                out.add(s)
    return sorted(out)


def _ipo_map(db: Session) -> dict[str, date]:
    rows = db.execute(
        select(IPOListing.symbol, IPOListing.listing_date).where(IPOListing.listing_date.isnot(None))
    ).all()
    return {(s or "").strip().upper(): d for s, d in rows if s}


def plan_backfill(
    db: Session,
    *,
    scope: str,
    start_date: date = DEFAULT_TARGET_START,
    today: Optional[date] = None,
    state: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Compute per-symbol missing ranges. Read-only.

    Returns {scope, items:[{symbol,target_start,earliest,latest,rows,ranges:[{start,end,kind}],reason}],
    symbols, total}. ``ranges`` are (start, end) inclusive; end=None means "through today".
    """
    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope!r}; expected one of {SCOPES}")
    today = today or date.today()
    state = state or {}
    bounds = _bounds(db)
    ipos = _ipo_map(db)
    ipo_cut = today - timedelta(days=IPO_WINDOW_DAYS)

    targets: dict[str, date] = {}
    if scope in ("ipos", "all_missing"):
        for sym, ld in ipos.items():
            if ld >= ipo_cut:
                targets[sym] = ld
    if scope in ("tracked_history", "all_missing"):
        for sym in _tracked_symbols(db):
            t = start_date
            if sym in ipos and ipos[sym] > t:
                t = ipos[sym]
            targets.setdefault(sym, t)
    if scope == "all_missing":
        for sym in bounds:
            t = max(start_date, ipos.get(sym, start_date))
            targets.setdefault(sym, t)

    items: list[dict[str, Any]] = []
    for sym in sorted(targets):
        target = targets[sym]
        st = state.get(sym) or {}
        # Yahoo's history starts later than target -> nothing earlier exists.
        fb = st.get("yahoo_first_bar")
        if fb:
            try:
                target = max(target, date.fromisoformat(fb))
            except ValueError:
                pass
        nd = st.get("no_data_at")
        if nd and sym not in bounds:
            try:
                if (today - date.fromisoformat(nd)).days < NO_DATA_RETRY_DAYS:
                    continue
            except ValueError:
                pass
        b = bounds.get(sym)
        ranges: list[dict[str, Any]] = []
        if b is None:
            ranges.append({"start": target, "end": None, "kind": "no_history"})
            reason = "no_history"
        else:
            earliest, latest, _n = b
            reason_parts = []
            if (earliest - target).days > HEAD_TOLERANCE_DAYS:
                ranges.append({"start": target, "end": earliest - timedelta(days=1), "kind": "head"})
                reason_parts.append("partial_head")
            if scope != "tracked_history" and (today - latest).days > TAIL_STALE_DAYS:
                ranges.append({"start": latest + timedelta(days=1), "end": None, "kind": "tail"})
                reason_parts.append("stale_tail")
            reason = "+".join(reason_parts)
        if not ranges:
            continue
        items.append(
            {
                "symbol": sym,
                "target_start": target,
                "earliest": b[0] if b else None,
                "latest": b[1] if b else None,
                "rows": b[2] if b else 0,
                "ranges": ranges,
                "reason": reason,
            }
        )
    return {"scope": scope, "start_date": start_date, "items": items, "symbols": [i["symbol"] for i in items], "total": len(items)}


# ---------------------------------------------------------------- running
def _existing_dates(db: Session, symbol: str, start: date) -> set[date]:
    rows = db.execute(
        select(OhlcvDaily.trade_date).where(
            OhlcvDaily.symbol == symbol,
            OhlcvDaily.source == SOURCE,
            OhlcvDaily.trade_date >= start,
        )
    ).all()
    return {r[0] for r in rows}


def _insert_missing(db: Session, symbol: str, data: pd.DataFrame, ysym: str, start: date) -> tuple[int, Optional[date]]:
    close = _field(data, ysym, "Close")
    if close.empty:
        return 0, None
    open_s, high_s, low_s = _field(data, ysym, "Open"), _field(data, ysym, "High"), _field(data, ysym, "Low")
    adj_s, vol_s = _field(data, ysym, "Adj Close"), _field(data, ysym, "Volume")
    first_bar = close.index.min().date()
    have = _existing_dates(db, symbol, min(start, first_bar))
    now = datetime.now(timezone.utc)
    n = 0
    skip = junk_bar_filter(close, vol_s)
    for idx, cv in close.items():
        td = idx.date() if hasattr(idx, "date") else idx
        if td in have or td < start or skip(symbol, idx, open_s.get(idx), high_s.get(idx), low_s.get(idx), cv, vol_s.get(idx, 0)):
            continue
        db.add(
            OhlcvDaily(
                symbol=symbol,
                trade_date=td,
                open=float(open_s[idx]) if idx in open_s.index else None,
                high=float(high_s[idx]) if idx in high_s.index else None,
                low=float(low_s[idx]) if idx in low_s.index else None,
                close=float(cv),
                adjusted_close=float(adj_s[idx]) if idx in adj_s.index else float(cv),
                volume=float(vol_s[idx]) if idx in vol_s.index else None,
                source=SOURCE,
                corporate_action_adjusted=True,
                fetched_at=now,
            )
        )
        have.add(td)
        n += 1
    return n, first_bar


def run_backfill(
    db: Session,
    *,
    scope: str,
    max_symbols: Optional[int] = None,
    start_date: date = DEFAULT_TARGET_START,
    batch_size: int = 10,
    pause_s: float = 1.0,
    downloader: Optional[Downloader] = None,
    state_path: Optional[Path] = DEFAULT_STATE_PATH,
    progress: Optional[Callable[[str], None]] = None,
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Backfill missing OHLCV. Never raises; commits per symbol; see module docstring."""
    t0 = time.time()
    summary: dict[str, Any] = {
        "scope": scope,
        "symbols_planned": 0,
        "symbols_attempted": 0,
        "ok": 0,
        "failed": 0,
        "rows_inserted": 0,
        "skipped": 0,
        "elapsed_s": 0.0,
        "failures": [],
        "stopped_early": None,
    }
    log = progress or (lambda m: logger.info(m))
    try:
        from .yfinance_client import _alt_exchange_symbol, to_yf_symbol

        dl = downloader or yahoo_download_ohlcv
        state = _load_state(state_path)
        plan = plan_backfill(db, scope=scope, start_date=start_date, today=today, state=state)
        items = plan["items"]
        if max_symbols is not None:
            summary["skipped"] = max(0, len(items) - max_symbols)
            items = items[: max(0, max_symbols)]
        summary["symbols_planned"] = len(items)
        batch_size = max(1, int(batch_size))
        consec_err = 0
        consec_nodata = 0
        stop = False
        for bi in range(0, len(items), batch_size):
            if stop:
                break
            batch = items[bi : bi + batch_size]
            ymap = {it["symbol"]: to_yf_symbol(it["symbol"]) for it in batch}
            bstart = min(it["ranges"][0]["start"] for it in batch)
            batch_err: Optional[str] = None
            data = pd.DataFrame()
            try:
                data = dl(list(ymap.values()), bstart, None)
            except Exception as e:  # noqa: BLE001
                batch_err = str(e) or type(e).__name__
            for it in batch:
                sym = it["symbol"]
                summary["symbols_attempted"] += 1
                try:
                    if batch_err is not None:
                        raise DownloadError(batch_err)
                    ysym = ymap[sym]
                    sdata, used = data, ysym
                    if _field(data, ysym, "Close").empty:
                        alt = _alt_exchange_symbol(ysym)
                        if alt:
                            try:
                                adata = dl([alt], it["ranges"][0]["start"], None)
                            except Exception as e:  # noqa: BLE001
                                raise DownloadError(str(e) or type(e).__name__) from e
                            if not _field(adata, alt, "Close").empty:
                                sdata, used = adata, alt
                    n, first_bar = _insert_missing(db, sym, sdata, used, it["ranges"][0]["start"])
                    if first_bar is None:
                        db.rollback()
                        summary["failed"] += 1
                        summary["failures"].append({"symbol": sym, "reason": "no_data (delisted/unknown/too new)"})
                        state[sym] = {**state.get(sym, {}), "no_data_at": (today or date.today()).isoformat()}
                        consec_nodata += 1
                        consec_err = 0
                        log(f"FAIL {sym}: no_data")
                        if consec_nodata >= MAX_CONSEC_NO_DATA:
                            summary["stopped_early"] = f"{consec_nodata} consecutive no-data symbols"
                            stop = True
                    else:
                        db.commit()
                        summary["ok"] += 1
                        summary["rows_inserted"] += n
                        consec_err = consec_nodata = 0
                        target = it["target_start"]
                        if (first_bar - target).days > HEAD_TOLERANCE_DAYS:
                            state[sym] = {**state.get(sym, {}), "yahoo_first_bar": first_bar.isoformat()}
                        log(f"OK {sym}: +{n} rows (first bar {first_bar})")
                except Exception as e:  # noqa: BLE001
                    try:
                        db.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    summary["failed"] += 1
                    summary["failures"].append({"symbol": sym, "reason": str(e) or type(e).__name__})
                    consec_err += 1
                    log(f"FAIL {sym}: {e}")
                    if consec_err >= MAX_CONSEC_ERRORS:
                        summary["stopped_early"] = f"{consec_err} consecutive errors (last: {e})"
                        stop = True
                if stop:
                    break
            _save_state(state_path, state)
            if not stop and bi + batch_size < len(items) and pause_s > 0:
                time.sleep(pause_s)
        _save_state(state_path, state)
    except Exception as e:  # noqa: BLE001
        logger.exception("ohlcv_backfill failed")
        summary["stopped_early"] = f"unexpected: {type(e).__name__}: {e}"
    summary["elapsed_s"] = round(time.time() - t0, 2)
    return summary


# ---------------------------------------------------------------- status
def backfill_status(db: Session, *, today: Optional[date] = None) -> dict[str, Any]:
    today = today or date.today()
    bounds = _bounds(db)

    def bucket(d: date) -> str:
        if d < date(2021, 1, 2):
            return "<=2021-01"
        if d < date(2022, 1, 1):
            return "2021"
        if d < date(2023, 1, 1):
            return "2022"
        if d < date(2024, 1, 1):
            return "2023"
        if d < date(2024, 6, 1):
            return "2024-H1"
        if d < date(2025, 1, 1):
            return "2024-H2"
        return "2025+"

    dist = Counter(bucket(b[0]) for b in bounds.values())
    ipos = _ipo_map(db)
    recent = {s: d for s, d in ipos.items() if d >= today - timedelta(days=365)}
    with_hist = [s for s in recent if s in bounds]
    full = [s for s in with_hist if (bounds[s][0] - recent[s]).days <= HEAD_TOLERANCE_DAYS]
    tracked = _tracked_symbols(db)
    tr_ok = [s for s in tracked if s in bounds and bounds[s][0] <= DEFAULT_TARGET_START + timedelta(days=HEAD_TOLERANCE_DAYS)]
    return {
        "symbols_total": len(bounds),
        "rows_total": sum(b[2] for b in bounds.values()),
        "earliest_bar_distribution": dict(sorted(dist.items())),
        "min_date": min((b[0] for b in bounds.values()), default=None),
        "max_date": max((b[1] for b in bounds.values()), default=None),
        "ipos_last_12m": {
            "total": len(recent),
            "with_any_history": len(with_hist),
            "with_full_history": len(full),
            "without_history": len(recent) - len(with_hist),
        },
        "tracked": {
            "total": len(tracked),
            "with_history_to_2021": len(tr_ok),
            "without_bars": len([s for s in tracked if s not in bounds]),
        },
    }
