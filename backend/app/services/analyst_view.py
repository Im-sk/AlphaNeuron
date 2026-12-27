"""Where analysts and the app disagree (V2-5), for held and watched stocks.

Analysts: Yahoo's average target price against the latest close. App: the saved recommendation for a holding;
otherwise the stock's phase and price trend. A flag needs at least ``MIN_ANALYSTS`` analysts. Information only —
no score or recommendation reads this.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import Holding, HoldingThesisState, OhlcvDaily, StockMomentum, StockUnifiedSnapshot, WatchlistItem
from ..models_financials import ForwardEstimateCache, ensure_table
from .forward_estimates import get_forward_estimates
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

DIVERGENCE_VERSION = "div_v1"
MIN_ANALYSTS = 3
POSITIVE_GAP = 0.15    # average targets usually sit above the price, so "positive" needs a clear margin
NEGATIVE_GAP = -0.05
STALE_DAYS = 21        # older estimates are shown but not recorded as signals

POSITIVE, NEUTRAL, NEGATIVE = "positive", "neutral", "negative"
APP_KEENER, ANALYSTS_KEENER = "app_keener", "analysts_keener"

_REC_STANCE = {"ACCUMULATE": POSITIVE, "CORE HOLD": POSITIVE, "HOLD": NEUTRAL,
               "CONSOLIDATE": NEGATIVE, "EXIT WATCH": NEGATIVE}


def analyst_stance(gap: Optional[float]) -> Optional[str]:
    if gap is None:
        return None
    if gap >= POSITIVE_GAP:
        return POSITIVE
    return NEGATIVE if gap <= NEGATIVE_GAP else NEUTRAL


def app_view(recommendation: Optional[str], phase: Optional[str], trend: Optional[str]) -> tuple[str, Optional[str]]:
    """(text shown in the table, stance)."""
    if recommendation:
        return recommendation, _REC_STANCE.get(recommendation)
    parts = [f"{phase} phase" if phase else "", f"{trend.lower()} trend" if trend else ""]
    label = ", ".join(p for p in parts if p)
    if not label:
        return "No view yet", None
    rising, falling = phase in ("Recognition", "Momentum"), trend == "Bearish"
    if phase in ("Euphoric", "Post-Mania") or (falling and not rising):
        return label, NEGATIVE
    return label, POSITIVE if rising and not falling else NEUTRAL


def flag_for(app_stance: Optional[str], analysts_stance: Optional[str], analysts: int) -> Optional[str]:
    if analysts < MIN_ANALYSTS or app_stance is None or analysts_stance is None:
        return None
    if app_stance == POSITIVE and analysts_stance != POSITIVE:
        return APP_KEENER
    if app_stance == NEGATIVE and analysts_stance == POSITIVE:
        return ANALYSTS_KEENER
    return None


def followed(db: Session) -> tuple[list[str], set[str]]:
    held = {plain_symbol(s) for s in db.scalars(select(Holding.symbol)) if s}
    watched = {plain_symbol(s) for s in db.scalars(select(WatchlistItem.symbol)) if s}
    return sorted(s for s in held | watched if s), held


def _latest_closes(db: Session, symbols: list[str]) -> dict[str, float]:
    last = (select(OhlcvDaily.symbol, func.max(OhlcvDaily.trade_date).label("d"))
            .where(OhlcvDaily.symbol.in_(symbols), OhlcvDaily.close.isnot(None))
            .group_by(OhlcvDaily.symbol).subquery())
    return {s: c for s, c in db.execute(
        select(OhlcvDaily.symbol, OhlcvDaily.close)
        .join(last, (OhlcvDaily.symbol == last.c.symbol) & (OhlcvDaily.trade_date == last.c.d)))}


def build_rows(db: Session) -> list[dict[str, Any]]:
    ensure_table(db)
    symbols, held = followed(db)
    if not symbols:
        return []
    estimates = {r.symbol: r for r in db.scalars(
        select(ForwardEstimateCache).where(ForwardEstimateCache.symbol.in_(symbols)))}
    recs = dict(db.execute(select(HoldingThesisState.symbol, HoldingThesisState.recommendation)
                           .where(HoldingThesisState.account_scope == "all")).all())
    phases = dict(db.execute(select(StockUnifiedSnapshot.symbol, StockUnifiedSnapshot.phase_label)).all())
    trends = dict(db.execute(select(StockMomentum.symbol, StockMomentum.classification)).all())
    closes = _latest_closes(db, symbols)

    rows = []
    for sym in symbols:
        est = estimates.get(sym)
        checked = est is not None and est.analyst_count is not None
        usable = est if est is not None and est.source != "unavailable" else None
        analysts = int(usable.analyst_count or 0) if usable else 0
        target = usable.target_mean_price if usable and analysts else None
        price = closes.get(sym)
        gap = target / price - 1.0 if target and price else None
        label, stance = app_view(recs.get(sym) if sym in held else None, phases.get(sym), trends.get(sym))
        a_stance = analyst_stance(gap)
        rows.append({
            "symbol": sym, "held": sym in held, "app_view": label, "app_stance": stance,
            "price": price, "target": target, "gap_pct": None if gap is None else round(gap * 100, 1),
            "analysts": analysts, "analyst_stance": a_stance,
            "profit_growth_next_pct": None if not usable or usable.consensus_eps_growth_1y is None
            else round(usable.consensus_eps_growth_1y * 100, 1),
            "checked": checked or (est is not None and est.source == "unavailable"),
            "as_of": est.fetched_at.date().isoformat() if est and est.fetched_at else None,
            "flag": flag_for(stance, a_stance, analysts),
        })
    rows.sort(key=lambda r: (r["flag"] is None, not r["held"], -r["analysts"], r["symbol"]))
    return rows


def signal_rows(db: Session) -> list[dict[str, Any]]:
    """Current flags, for the track record."""
    oldest = (datetime.now(timezone.utc) - timedelta(days=STALE_DAYS)).date().isoformat()
    return [{"source": "analyst", "signal_type": f"div_{r['flag']}", "symbol": r["symbol"],
             "score_version": DIVERGENCE_VERSION, "meta": {"gap_pct": r["gap_pct"], "analysts": r["analysts"]}}
            for r in build_rows(db) if r["flag"] and r["as_of"] and r["as_of"] >= oldest]


# ── refresh (slow: one Yahoo lookup per stock, so it runs in the background) ──
_lock = threading.Lock()
_progress: dict[str, Any] = {"running": False, "done": 0, "total": 0}


def progress() -> dict[str, Any]:
    return dict(_progress)


def refresh(db: Session) -> dict[str, Any]:
    """Fetch analyst data for every held and watched stock. One run at a time."""
    if not _lock.acquire(blocking=False):
        return progress()
    try:
        symbols, _ = followed(db)
        _progress.update(running=True, done=0, total=len(symbols))
        for sym in symbols:
            get_forward_estimates(db, sym, force_refresh=True)  # never raises
            _progress["done"] += 1
        logger.info("analyst view: %d stocks checked", len(symbols))
    finally:
        _progress["running"] = False
        _lock.release()
    return progress()


def refresh_in_background() -> None:
    def _run() -> None:
        try:
            with SessionLocal() as db:
                refresh(db)
        except Exception as e:  # noqa: BLE001
            logger.warning("analyst view refresh failed: %s", type(e).__name__)

    if not _progress["running"]:
        _progress.update(running=True, done=0, total=0)
        threading.Thread(target=_run, daemon=True, name="analyst-view-refresh").start()
