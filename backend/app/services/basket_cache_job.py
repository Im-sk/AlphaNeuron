"""Background refresh for KPI basket cache (Analyze page).

Each refresh: (1) records today's top-N per KPI into the append-only membership
log **only when it is a review day** (≥5 trading days since the last write for
that top_n), then (2) recomputes the reshuffling basket curves for every
range × top_n × cadence combination.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..config import settings
from ..db import SessionLocal
from .basket_reshuffle import CADENCE_TRADING_DAYS
from .basket_health import check_basket_data_health, snapshot_has_errors, validate_basket_snapshot
from .basket_service import (
    BASKET_RANGE_DAYS,
    _benchmark_series_list,
    any_kpi_basket_cache_exists,
    backfill_basket_membership_log,
    compute_reshuffled_basket_performance,
    current_top_n_by_kpi,
    load_basket_cache,
    load_membership_log,
    membership_log_entry_count,
    record_membership_log,
    store_basket_cache,
)
from .market_data import clean_symbols, get_daily_ohlcv

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

# Minimum trading days between membership log writes (weekly review cadence).
REVIEW_INTERVAL_TRADING_DAYS = CADENCE_TRADING_DAYS["W"]  # 5


def _trading_days_since(last_date: date, today: date) -> int:
    """Count Mon–Fri calendar days between last_date and today (exclusive of last_date)."""
    count = 0
    d = last_date + timedelta(days=1)
    while d <= today:
        if d.weekday() < 5:
            count += 1
        d += timedelta(days=1)
    return count


def _is_review_day(db, top_n: int) -> bool:
    """Return True if today is a review day for this top_n.

    Review day = no log entry exists yet, OR the last entry was ≥ REVIEW_INTERVAL
    trading days ago.  Forces a review so the basket is never stale beyond one cycle.
    """
    today = date.today()
    rows = load_membership_log(db, "momentum", top_n)  # any series; dates are the same
    if not rows:
        return True  # first ever write
    last_date = max(r[0] for r in rows)
    if last_date == today:
        return False  # already written today
    return _trading_days_since(last_date, today) >= REVIEW_INTERVAL_TRADING_DAYS

RANGES = ("1M", "3M", "6M", "1Y")
TOP_NS = (5, 7)
CADENCES = tuple(CADENCE_TRADING_DAYS.keys())  # ("W", "2W", "M")


def _in_kpi_basket_cache_window(now_ist: datetime) -> bool:
    if not settings.kpi_basket_cache_market_hours_only:
        return True
    if now_ist.weekday() >= 5:
        return False
    start = time(
        settings.kpi_basket_cache_start_hour_ist,
        settings.kpi_basket_cache_start_minute_ist,
    )
    end = time(
        settings.kpi_basket_cache_end_hour_ist,
        settings.kpi_basket_cache_end_minute_ist,
    )
    cur = now_ist.time().replace(tzinfo=None)
    return start <= cur <= end


def refresh_kpi_basket_cache(*, force: bool = False) -> dict[str, object]:
    """Record membership + recompute every (range × top_n × cadence) cache."""
    # Interval ≤ 0 disables the *scheduler* only; manual POST /refresh still passes
    # force=True and must rebuild so Analyze tiles and ``cached_at`` stay honest.
    if settings.kpi_basket_cache_refresh_minutes <= 0 and not force:
        return {"status": "disabled"}

    now_ist = datetime.now(IST)
    if not force and not _in_kpi_basket_cache_window(now_ist):
        with SessionLocal() as db:
            if any_kpi_basket_cache_exists(db):
                return {"status": "skipped", "reason": "outside_market_hours"}

    # When called with force=True (EOD rebuild), always fetch fresh OHLCV for
    # all basket/watchlist symbols so the curves use actual closing prices.
    if force:
        logger.info("KPI basket EOD refresh: force-fetching OHLCV for basket symbols")
        try:
            from ..models import WatchlistItem
            from sqlalchemy import select as sa_select
            with SessionLocal() as db:
                raw = db.scalars(sa_select(WatchlistItem.symbol)).all()
                syms = clean_symbols(sorted({(s or "").strip().upper() for s in raw if (s or "").strip()}))
            if syms:
                with SessionLocal() as db:
                    get_daily_ohlcv(
                        db,
                        syms,
                        lookback_days=400,
                        source="yahoo",
                        force_refresh=True,
                        serve_stale=False,
                    )
                    db.commit()
                logger.info(
                    "KPI basket EOD refresh: OHLCV refreshed for %d symbols", len(syms)
                )
        except Exception:  # noqa: BLE001
            logger.exception("KPI basket EOD: OHLCV pre-refresh failed — continuing with cached data")

    summary: dict[str, object] = {"status": "ok", "combinations": 0, "errors": []}
    combos = 0
    with SessionLocal() as db:
        universe_top = {}
        try:
            for tn in TOP_NS:
                if not _is_review_day(db, tn):
                    logger.info(
                        "KPI basket: top-%s review not due yet — skipping membership log write", tn
                    )
                    continue
                tops = current_top_n_by_kpi(db, tn)
                universe_top[tn] = tops
                record_membership_log(
                    db,
                    momentum=tops["momentum"],
                    trend=tops["trend"],
                    fundamental=tops["fundamental"],
                    top_n=tn,
                )
                logger.info("KPI basket: wrote review-day membership log for top-%s", tn)
            db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("KPI basket membership log update failed")
            db.rollback()

        if not universe_top or all(
            not any(v) for tops in universe_top.values() for v in tops.values()
        ):
            logger.info("KPI basket cache refresh: no scored watchlist symbols")

        for rk in RANGES:
            if rk not in BASKET_RANGE_DAYS:
                continue
            # Pre-fetch benchmark series once per range — reused for all
            # (top_n × cadence) combinations so Yahoo is only called once
            # per range instead of 6 times, preventing stale/partial data.
            from datetime import timedelta as _td
            _end = date.today()
            _start = _end - _td(days=BASKET_RANGE_DAYS[rk])
            _bench_warnings: list[str] = []
            bench_series = _benchmark_series_list(_start, _end, _bench_warnings)
            if _bench_warnings:
                logger.warning("Benchmark pre-fetch warnings for %s: %s", rk, _bench_warnings)

            for tn in TOP_NS:
                for cad in CADENCES:
                    try:
                        out = compute_reshuffled_basket_performance(
                            db, tn, rk, cad, benchmark_series=bench_series
                        )
                        if _bench_warnings:
                            merged = list(out.warnings) + [
                                w for w in _bench_warnings if w not in out.warnings
                            ]
                            out = out.model_copy(update={"warnings": merged})
                        snap_issues = validate_basket_snapshot(out)
                        if snapshot_has_errors(snap_issues):
                            existing = load_basket_cache(db, rk, tn, cad)
                            if existing is not None:
                                logger.warning(
                                    "KPI basket: skipping broken cache write for %s top-%s %s — keeping prior snapshot (%s)",
                                    rk,
                                    tn,
                                    cad,
                                    "; ".join(i.message for i in snap_issues if i.severity == "error"),
                                )
                                continue
                        store_basket_cache(db, out)
                        db.commit()
                        combos += 1
                    except Exception as exc:  # noqa: BLE001
                        db.rollback()
                        logger.exception(
                            "KPI basket cache failed for %s top-%s %s", rk, tn, cad
                        )
                        errs = summary["errors"]
                        if isinstance(errs, list):
                            errs.append(f"{rk}/top{tn}/{cad}: {exc!s}")

    summary["combinations"] = combos

    try:
        with SessionLocal() as db:
            health = check_basket_data_health(db)
        summary["health_ok"] = health.ok
        if not health.ok:
            logger.error(
                "KPI basket data health check failed: %s",
                "; ".join(i.message for i in health.issues if i.severity == "error"),
            )
        elif any(i.severity == "warning" for i in health.issues):
            logger.warning(
                "KPI basket data health warnings: %s",
                "; ".join(i.message for i in health.issues if i.severity == "warning")[:500],
            )
    except Exception:  # noqa: BLE001
        logger.exception("KPI basket data health check failed")

    return summary


def refresh_kpi_basket_cache_warmup_if_empty() -> dict[str, object]:
    """Startup helper: run backfill + populate cache if needed.

    1. If the membership log is sparse (< 20 entries), run a historical
       backfill so the chart shows data from day one.
    2. Then populate the cache if empty.
    """
    with SessionLocal() as db:
        log_count = membership_log_entry_count(db)

    if log_count < 20:
        logger.info(
            "KPI basket membership log has %s entries — running historical backfill.", log_count
        )
        run_historical_backfill()

    with SessionLocal() as db:
        if any_kpi_basket_cache_exists(db):
            return {"status": "warmup_skipped", "reason": "cache_present"}
    return refresh_kpi_basket_cache(force=True)


def run_historical_backfill() -> dict[str, object]:
    """Populate the membership log with historical data for all top_n variants.

    Safe to call multiple times — all inserts are idempotent (existing entries
    for a given date/series/top_n are never overwritten).
    """
    summary: dict[str, object] = {"status": "ok", "inserted": {}, "errors": []}
    for tn in TOP_NS:
        try:
            with SessionLocal() as db:
                inserted = backfill_basket_membership_log(db, top_n=tn)
            summary["inserted"][f"top{tn}"] = inserted  # type: ignore[index]
            logger.info("Historical backfill top-%s: %s", tn, inserted)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Historical backfill failed for top-%s", tn)
            errs = summary["errors"]
            if isinstance(errs, list):
                errs.append(f"top{tn}: {exc!s}")
            summary["status"] = "partial"

    # Rebuild the cache with the newly populated log
    cache_result = refresh_kpi_basket_cache(force=True)
    summary["cache_refresh"] = cache_result.get("combinations", 0)  # type: ignore[union-attr]
    return summary
