"""Rebuild daily holdings snapshots + the NAV chain from Zerodha Console tradebook(s).

Shared by the in-app upload (``POST /api/portfolio/tradebook/upload``) and the CLI
(``scripts/rebuild_history_from_tradebook.py`` / ``./tools/import_tradebook.sh``).

How (validated on real data):
  * Truth anchor = live holdings (Kite sync). Each day's basket = live holdings minus the
    net *delivery* trades after that day (same-day buy/sell nets out).
  * Cost (invested) = Kite-style weighted average cost. Positions held before the files
    start are costed at the last close before the window (approximation).
  * NAV row d = previous row × (1 + value-weighted price return of the previous day's
    basket) — same helpers, price source and sanity cap as nav_daily.write_nav_for_scope.
Safety: if any stock would go negative on some day the files don't reconcile with live
holdings and nothing is written.
"""

from __future__ import annotations

import csv
import glob
import hashlib
import io
import logging
import os
import sqlite3
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import Account, Holding, HoldingsSnapshotDaily, PortfolioNavDaily, Trade
from .nav_daily import MAX_SANE_DAILY_RETURN_PCT
from .performance import LOOKBACK_CALENDAR_DAYS, NIFTY_YF_SYMBOL, _mtm_on_date, _weighted_price_return
from .symbols import plain_symbol
from .tradebook import import_tradebook, parse_tradebook_csv
from .yfinance_client import get_historical_closes, to_yf_symbol

log = logging.getLogger(__name__)

METHOD = "tradebook_rebuild"
DATA_DIR = Path(__file__).resolve().parents[2] / "data"
TRADEBOOK_DIR = DATA_DIR / "tradebooks"
BACKUP_DIR = DATA_DIR / "backups"
KEEP_DB_BACKUPS = 2


class RebuildError(Exception):
    """Validation failed — nothing was written."""


def read_csv_files(path: str | Path) -> list[tuple[str, str]]:
    """[(filename, text)] for one CSV or every *.csv in a folder."""
    path = str(path)
    files = sorted(glob.glob(os.path.join(path, "*.csv"))) if os.path.isdir(path) else [path]
    return [(os.path.basename(f), open(f, encoding="utf-8-sig").read()) for f in files]


def collect_trades(db: Session, account_id: int, texts: list[str]) -> tuple[list[dict], dict[str, str]]:
    """File trades ∪ trades already in the DB (Kite sync), de-duplicated by (trade_id, symbol)."""
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    exch: dict[str, str] = {}
    for text in texts:
        rows, _errors = parse_tradebook_csv(text)
        for raw in csv.DictReader(io.StringIO(text)):
            if raw.get("symbol"):
                exch[plain_symbol(raw["symbol"])] = (raw.get("exchange") or "NSE").strip().upper() or "NSE"
        for r in rows:
            key = (str(r["trade_id"]), r["symbol"])
            if key not in seen:
                seen.add(key)
                out.append(r)
    for t in db.scalars(select(Trade).where(Trade.account_id == account_id)).all():
        key = (str(t.trade_id), t.symbol)
        if t.trade_id and key not in seen:
            seen.add(key)
            out.append({"symbol": t.symbol, "trade_date": t.trade_date, "side": t.side,
                        "quantity": float(t.quantity), "price": float(t.price), "trade_id": t.trade_id})
    return out, exch


def load_day_nets(trades: list[dict]) -> dict[tuple[date, str], dict]:
    """(trade_date, symbol) -> buy/sell qty & buy value (intraday nets out later)."""
    day: dict[tuple[date, str], dict] = defaultdict(lambda: {"bq": 0.0, "bv": 0.0, "sq": 0.0})
    for r in trades:
        k = (r["trade_date"], r["symbol"])
        q, p = float(r["quantity"]), float(r["price"])
        if r["side"] == "BUY":
            day[k]["bq"] += q
            day[k]["bv"] += q * p
        else:
            day[k]["sq"] += q
    return day


def baskets_and_costs(
    live: dict[str, float],
    day: dict[tuple[date, str], dict],
    sessions: list[date],
    first_close: dict[str, float],
) -> tuple[dict[date, dict[str, float]], dict[date, dict[str, float]], dict[str, float]]:
    """End-of-day basket and weighted-average cost per session; plus pre-file basket."""
    net_by_day: dict[date, dict[str, float]] = defaultdict(dict)
    for (d, s), v in day.items():
        net_by_day[d][s] = v["bq"] - v["sq"]
    pre = defaultdict(float, live)
    for d in net_by_day:
        for s, n in net_by_day[d].items():
            pre[s] -= n
    pre = {s: q for s, q in pre.items() if q > 1e-6}

    qty = dict(pre)
    avg = {s: first_close.get(s, 0.0) for s in pre}
    trade_days = sorted(net_by_day)
    baskets: dict[date, dict[str, float]] = {}
    costs: dict[date, dict[str, float]] = {}
    ti = 0
    for sd in sessions:
        while ti < len(trade_days) and trade_days[ti] <= sd:
            td = trade_days[ti]
            for s, n in net_by_day[td].items():
                if n > 1e-9:
                    v = day[(td, s)]
                    px = v["bv"] / v["bq"]
                    q0, a0 = qty.get(s, 0.0), avg.get(s, 0.0)
                    qty[s] = q0 + n
                    avg[s] = (q0 * a0 + n * px) / (q0 + n)
                elif n < -1e-9:
                    qty[s] = qty.get(s, 0.0) + n
            ti += 1
        b = {s: round(q, 6) for s, q in qty.items() if q > 1e-6}
        baskets[sd] = b
        costs[sd] = {s: avg.get(s, 0.0) for s in b}
    return baskets, costs, pre


def rebuild_history(
    db: Session,
    texts: list[tuple[str, str]],
    *,
    apply: bool,
    start: Optional[date] = None,
    through: Optional[date] = None,
    say: Callable[[str], None] = lambda _m: None,
) -> dict[str, Any]:
    """Validate (and with ``apply`` write) the rebuild. Raises RebuildError on validation failure."""
    accounts = db.scalars(select(Account)).all()
    if len(accounts) != 1:
        raise RebuildError(f"History rebuild supports a single account; found {len(accounts)}")
    acc = accounts[0]
    scopes = sorted({"all", str(acc.id)})

    trades, exch = collect_trades(db, acc.id, [t for _, t in texts])
    if not trades:
        raise RebuildError("No trades parsed from the file(s)")
    nav_dates = [
        r for (r,) in db.execute(
            select(PortfolioNavDaily.nav_date)
            .where(PortfolioNavDaily.account_scope == "all")
            .order_by(PortfolioNavDaily.nav_date)
        )
    ]
    if len(nav_dates) < 2:
        raise RebuildError("Not enough stored NAV history to rebuild from")
    through = through or max(nav_dates)
    start = start or min(t["trade_date"] for t in trades)
    if start <= nav_dates[0]:  # need one stored NAV row before the window as the base
        start = nav_dates[1]
    sessions = [d for d in nav_dates if start <= d <= through]
    if not sessions:
        raise RebuildError("No NAV sessions inside the tradebook window")
    anchor = max(d for d in nav_dates if d < start)
    say(f"anchor {anchor} | sessions {sessions[0]} .. {sessions[-1]} ({len(sessions)})")

    day = load_day_nets(trades)
    live: dict[str, float] = defaultdict(float)
    for h in db.scalars(select(Holding).where(Holding.account_id == acc.id)).all():
        live[h.symbol] += float(h.quantity)
        exch.setdefault(h.symbol, (h.exchange or "NSE").upper())

    all_syms = sorted(set(live) | {s for (_, s) in day})
    yf_map = {s: to_yf_symbol(s, exch.get(s, "NSE")) for s in all_syms}
    buf = anchor - timedelta(days=LOOKBACK_CALENDAR_DAYS)
    raw = get_historical_closes(
        list(yf_map.values()) + [NIFTY_YF_SYMBOL],
        datetime.combine(buf, datetime.min.time()),
        datetime.combine(through, datetime.min.time()) + timedelta(days=1),
    )
    closes = raw.reindex(pd.date_range(start=buf, end=through, freq="D").normalize()).ffill()
    priced = {s for s, y in yf_map.items() if y in closes.columns and closes[y].notna().any()}
    unpriced = sorted(set(all_syms) - priced)
    say(f"symbols {len(all_syms)} | priced {len(priced)} | unpriced {unpriced}")

    first_close: dict[str, float] = {}
    for s, y in yf_map.items():
        if y in closes.columns:
            ser = closes[y].dropna()
            before = ser[ser.index < pd.Timestamp(start)]
            first_close[s] = float(before.iloc[-1] if len(before) else (ser.iloc[0] if len(ser) else 0.0))

    baskets, costs, pre = baskets_and_costs(dict(live), day, [anchor] + sessions, first_close)
    neg = [(d, s) for d, b in baskets.items() for s, q in b.items() if q < -1e-6]
    if neg:
        raise RebuildError(
            "Tradebook does not reconcile with live holdings (a stock goes negative): "
            + ", ".join(f"{s} on {d}" for d, s in neg[:10])
        )
    say(f"pre-file basket: {pre}")

    def nifty_r(p: date, d: date) -> Optional[float]:
        if NIFTY_YF_SYMBOL not in closes.columns:
            return None
        p0, p1 = closes.at[pd.Timestamp(p), NIFTY_YF_SYMBOL], closes.at[pd.Timestamp(d), NIFTY_YF_SYMBOL]
        return None if pd.isna(p0) or pd.isna(p1) or p0 <= 0 else float(p1) / float(p0) - 1.0

    new_rows: dict[str, list[dict]] = {}
    capped_all: list = []
    for scope in scopes:
        base = db.scalar(
            select(PortfolioNavDaily).where(
                PortfolioNavDaily.account_scope == scope, PortfolioNavDaily.nav_date == anchor
            )
        )
        if base is None:
            raise RebuildError(f"No base NAV row for scope {scope} on {anchor}")
        port, nifty = float(base.portfolio_nav), float(base.nifty_nav)
        out, prev, capped = [], anchor, []
        for d in sessions:
            bp, be = baskets[prev], baskets[d]
            m = {s: yf_map[s] for s in set(bp) | set(be)}
            r = _weighted_price_return(bp, m, closes, prev, d)
            if r is None:
                v0, v1 = _mtm_on_date(bp, m, closes, prev), _mtm_on_date(bp, m, closes, d)
                r = (v1 / v0 - 1.0) if v0 > 0 else 0.0
            if abs(r * 100.0) > MAX_SANE_DAILY_RETURN_PCT:
                capped.append((d, round(r * 100, 2)))
                r = 0.0
            nr = nifty_r(prev, d) or 0.0
            port, nifty = round(port * (1 + r), 6), round(nifty * (1 + nr), 6)
            out.append({
                "nav_date": d, "portfolio_nav": port, "nifty_nav": nifty,
                "daily_return_pct": round(r * 100, 4), "nifty_daily_return_pct": round(nr * 100, 4),
                "holdings_mtm": round(_mtm_on_date(be, m, closes, d), 2),
                "invested": round(sum(q * costs[d][s] for s, q in be.items()), 2),
            })
            prev = d
        new_rows[scope] = out
        if capped:
            capped_all.append({"scope": scope, "days": [(str(d), p) for d, p in capped]})
            say(f"[{scope}] days over the {MAX_SANE_DAILY_RETURN_PCT}% sanity cap (set to 0): {capped}")

    old = {
        r.nav_date: r for r in db.scalars(
            select(PortfolioNavDaily).where(PortfolioNavDaily.account_scope == "all",
                                            PortfolioNavDaily.nav_date.between(start, through))
        )
    }
    month_ends: list[dict] = []
    rows_all = new_rows["all"]
    for i, row in enumerate(rows_all):
        d = row["nav_date"]
        last_of_month = i == len(rows_all) - 1 or (rows_all[i + 1]["nav_date"].month != d.month)
        if last_of_month:
            o = old.get(d)
            month_ends.append({
                "date": d.isoformat(),
                "old_nav": round(o.portfolio_nav, 2) if o else None, "new_nav": round(row["portfolio_nav"], 2),
                "old_value": round(o.holdings_mtm or 0, 0) if o else None, "new_value": round(row["holdings_mtm"], 0),
                "old_invested": round(o.invested or 0, 0) if o else None, "new_invested": round(row["invested"], 0),
                "stocks": len(baskets[d]),
            })

    result: dict[str, Any] = {
        "applied": False,
        "files": [n for n, _ in texts],
        "trade_count": len(trades),
        "window": {"anchor": anchor.isoformat(), "from": sessions[0].isoformat(),
                   "through": sessions[-1].isoformat(), "days": len(sessions)},
        "pre_file_basket": {s: round(q, 4) for s, q in pre.items()},
        "unpriced_symbols": unpriced,
        "capped_days": capped_all,
        "month_ends": month_ends,
        "imports": [],
    }
    if not apply:
        return result

    for name, text in texts:
        imp = import_tradebook(db, acc.id, text)
        result["imports"].append({"file": name, **{k: imp[k] for k in ("parsed", "inserted", "duplicates_skipped", "error_count")}})
        say(f"import {name}: {result['imports'][-1]}")
    for d in sessions:
        db.execute(delete(HoldingsSnapshotDaily).where(
            HoldingsSnapshotDaily.account_id == acc.id, HoldingsSnapshotDaily.snapshot_date == d))
        for s, q in baskets[d].items():
            db.add(HoldingsSnapshotDaily(account_id=acc.id, snapshot_date=d, symbol=s, quantity=q,
                                         exchange=exch.get(s, "NSE"), avg_price=round(costs[d][s], 6)))
    for scope, rows in new_rows.items():
        for row in rows:
            ex = db.scalar(select(PortfolioNavDaily).where(
                PortfolioNavDaily.account_scope == scope, PortfolioNavDaily.nav_date == row["nav_date"]))
            if ex is None:
                ex = PortfolioNavDaily(account_scope=scope, nav_date=row["nav_date"])
                db.add(ex)
            for k, v in row.items():
                setattr(ex, k, v)
            ex.return_method = METHOD
    db.commit()
    result["applied"] = True
    say(f"APPLIED: {len(sessions)} days of snapshots + NAV rows for scopes {scopes}.")
    return result


# ── In-app upload job ───────────────────────────────────────────────────────

def backup_db(db: Session, label: str) -> str:
    """SQLite online backup into data/backups/ (keeps the latest KEEP_DB_BACKUPS)."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    src_path = db.get_bind().url.database
    dest = BACKUP_DIR / f"portfolio_{datetime.now():%Y%m%d_%H%M%S}_{label}.db"
    src, dst = sqlite3.connect(src_path), sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    olds = sorted(BACKUP_DIR.glob("portfolio_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in olds[KEEP_DB_BACKUPS:]:
        for extra in (p, Path(f"{p}-wal"), Path(f"{p}-shm")):
            extra.unlink(missing_ok=True)
    return str(dest)


def save_upload(content: bytes, filename: str) -> tuple[Path, bool]:
    """Store the CSV in data/tradebooks/ (deduped by content). Returns (path, already_present)."""
    TRADEBOOK_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(content).hexdigest()
    for p in TRADEBOOK_DIR.glob("*.csv"):
        if hashlib.sha256(p.read_bytes()).hexdigest() == digest:
            return p, True
    stem = Path(filename or "tradebook.csv").stem.replace(os.sep, "_")[:60] or "tradebook"
    dest = TRADEBOOK_DIR / f"{stem}_{datetime.now():%Y%m%d_%H%M%S}.csv"
    dest.write_bytes(content)
    return dest, False


_JOB_LOCK = threading.Lock()
_JOB: dict[str, Any] = {"state": "idle"}


def job_status() -> dict[str, Any]:
    return dict(_JOB)


def _invalidate_caches() -> None:
    try:
        from .performance import invalidate_performance_cache
        invalidate_performance_cache()
    except Exception:  # noqa: BLE001
        log.exception("perf cache invalidation failed")
    try:
        from .portfolio import invalidate_summary_cache
        invalidate_summary_cache()
    except Exception:  # noqa: BLE001
        log.exception("summary cache invalidation failed")


def run_upload_job(session_factory: Callable[[], Session], new_file: Path, was_new: bool) -> None:
    """Background: validate all tradebooks (incl. the new one) → backup → import + rebuild."""
    if not _JOB_LOCK.acquire(blocking=False):
        return
    _JOB.clear()
    _JOB.update({"state": "validating", "file": new_file.name, "started_at": datetime.now().isoformat(timespec="seconds"),
                 "log": []})
    say = lambda m: _JOB["log"].append(m)  # noqa: E731
    db = session_factory()
    try:
        texts = read_csv_files(TRADEBOOK_DIR)
        rebuild_history(db, texts, apply=False, say=say)  # raises RebuildError → nothing written
        _JOB["state"] = "applying"
        _JOB["backup"] = backup_db(db, "before_tradebook_upload")
        result = rebuild_history(db, texts, apply=True, say=say)
        _invalidate_caches()
        _JOB.update({"state": "done", "result": result})
    except RebuildError as e:
        db.rollback()
        if was_new:
            new_file.unlink(missing_ok=True)  # don't keep a file that breaks reconciliation
        _JOB.update({"state": "failed", "error": str(e), "file_removed": was_new})
    except Exception as e:  # noqa: BLE001
        db.rollback()
        log.exception("tradebook upload job failed")
        _JOB.update({"state": "failed", "error": f"{type(e).__name__}: {e}"})
    finally:
        _JOB["finished_at"] = datetime.now().isoformat(timespec="seconds")
        db.close()
        _JOB_LOCK.release()
