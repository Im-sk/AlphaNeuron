"""Scheduled jobs. Daily 16:00 job: holdings snapshot per account, then the NAV row."""

from __future__ import annotations

import logging
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from ..config import settings
from ..db import SessionLocal
from ..errors import safe_job
from ..models import Account
from .holdings_snapshot import write_holdings_snapshot_for_account
from .performance import invalidate_performance_cache
from .delivery import refresh_cached_delivery_batch
from .fundamentals import refresh_stale_fundamentals, refill_data_gaps
from .kite_job import run_eod_kite_sync, run_scheduled_kite_sync
from .momentum import refresh_cached_momentum_batch
from .rerating_service import refresh_rerating_kpis as _refresh_rerating
from .screener_refresh import refresh_screener_data as _screener_refresh
from .unified_snapshot import build_unified_snapshot as _build_unified


@safe_job("rerating_kpis")
def _refresh_rerating_in_session() -> None:
    from ..db import SessionLocal
    with SessionLocal() as db:
        _refresh_rerating(db)


@safe_job("unified_snapshot")
def _build_unified_in_session() -> None:
    """Nightly stock_unified_snapshot rebuild — runs after rerating refresh."""
    from ..db import SessionLocal
    with SessionLocal() as db:
        result = _build_unified(db)
    logger.info("stock_unified_snapshot nightly rebuild: %s", result)


@safe_job("tracked_price_refresh")
def refresh_tracked_prices_job() -> dict:
    """Keep price_cache fresh for watchlist + holdings (SYMBOL.NS keys), batched."""
    from sqlalchemy import select as sa_select
    from ..models import Holding, WatchlistItem
    from .yfinance_client import refresh_tracked_price_cache
    with SessionLocal() as db:
        syms = {r[0] for r in db.execute(sa_select(Holding.symbol)).all()}
        syms |= {r[0] for r in db.execute(sa_select(WatchlistItem.symbol)).all()}
        result = refresh_tracked_price_cache(db, syms)
    logger.info("tracked price_cache refresh: %s", result)
    return result




@safe_job("symbol_cleanup")
def _run_cleanup_in_session() -> None:
    from .symbol_cleanup import cleanup_delisted_symbols
    from ..db import SessionLocal
    with SessionLocal() as db:
        result = cleanup_delisted_symbols(db)
    logger.info("Weekly symbol cleanup: %s", result)


@safe_job("results_calendar_sync")
def _sync_results_calendar_in_session() -> None:
    """Fetch NSE event calendar, mark recently-reported symbols dirty for refresh."""
    from .results_calendar import sync_results_calendar
    from ..db import SessionLocal
    with SessionLocal() as db:
        result = sync_results_calendar(db)
    logger.info("NSE results calendar sync: %s", result)


@safe_job("nse_universe_seed")
def _seed_nse_universe_in_session(batch: int = 200) -> None:
    """Seed stock_fundamentals for the full NSE universe (Yahoo only, in batches)."""
    from .fundamentals import seed_nse_universe_fundamentals
    from ..db import SessionLocal
    while True:
        with SessionLocal() as db:
            result = seed_nse_universe_fundamentals(batch_size=batch)
        remaining = result.get("remaining", 0)
        logger.info("NSE universe seed batch: %s", result)
        if not remaining:
            break


@safe_job("screener_refresh")
def _screener_refresh_in_session() -> None:
    """Weekly Screener fundamentals refresh — runs Sunday 08:00 IST."""
    from ..db import SessionLocal
    with SessionLocal() as db:
        result = _screener_refresh(db)
    # After Screener refresh, rebuild unified snapshot immediately
    with SessionLocal() as db:
        _build_unified(db)
    logger.info("Weekly Screener refresh + unified rebuild: %s", result)


@safe_job("nifty_history_refresh")
def _refresh_nifty_history_in_session() -> None:
    """Refresh Nifty index OHLC history used by regime / basket charts."""
    from .index_history_refresh import refresh_nifty_history
    from ..db import SessionLocal
    with SessionLocal() as db:
        result = refresh_nifty_history(db)
    logger.info("Nifty history refresh: %s", result)


@safe_job("event_refresh_dirty")
def _refresh_event_dirty_in_session() -> None:
    """Refresh symbols marked dirty by results calendar (max 25 per run)."""
    from .event_refresh import refresh_dirty_symbols
    from ..db import SessionLocal
    with SessionLocal() as db:
        result = refresh_dirty_symbols(db, max_symbols=25)
    logger.info("Event refresh dirty symbols: %s", result)


@safe_job("signal_track")
def _signal_track_in_session() -> None:
    """Daily: record scanner lists, setups and holding recommendations for the track record."""
    from .signal_track import record_signals
    with SessionLocal() as db:
        logger.info("signal track: %s", record_signals(db))


@safe_job("signal_alerts_scan")
def _signal_alerts_scan_in_session() -> None:
    """Daily signal-alert scan — after unified snapshot (17:45 IST)."""
    from .signal_alerts import scan_for_alerts
    from ..db import SessionLocal
    with SessionLocal() as db:
        result = scan_for_alerts(db, since_hours=24)
    logger.info("signal_alerts scan: %s", result)


@safe_job("financials_ingest_weekly")
def _financials_ingest_weekly_in_session() -> None:
    """Weekly Yahoo financials ingest for quality scores (holdings, max 40)."""
    from sqlalchemy import select as sa_select
    from ..models import Holding
    from .financials_ingest import ingest_financials
    from ..db import SessionLocal
    with SessionLocal() as db:
        syms = [r[0] for r in db.execute(sa_select(Holding.symbol).distinct()).all()]
        result = ingest_financials(db, syms, max_symbols=40)
    logger.info(
        "financials_ingest weekly: %s",
        {
            k: result.get(k)
            for k in ("success_count", "fail_count", "elapsed_s", "stopped_early")
        },
    )


@safe_job("ohlcv_backfill_weekly")
def _ohlcv_backfill_weekly_in_session() -> None:
    """Weekly OHLCV backfill (IPOs, then tracked history). Skips if a manual run holds the lock."""
    from ..routers.ohlcv_backfill import _RUN_LOCK
    from .ohlcv_backfill import run_backfill
    if not _RUN_LOCK.acquire(blocking=False):
        logger.info("ohlcv_backfill_weekly: manual run in progress, skipping")
        return
    try:
        for scope, cap in (("ipos", 60), ("tracked_history", 40)):
            with SessionLocal() as db:
                result = run_backfill(db, scope=scope, max_symbols=cap, pause_s=1.5)
            logger.info(
                "ohlcv_backfill weekly [%s]: %s", scope,
                {k: result.get(k) for k in ("symbols_planned", "ok", "failed", "rows_inserted", "stopped_early")},
            )
    finally:
        _RUN_LOCK.release()


@safe_job("sector_backfill_nightly")
def _sector_backfill_nightly_in_session() -> None:
    """Nightly sector backfill for OHLCV symbols lacking a sector (skips if lock held)."""
    from .sector_backfill import RUN_LOCK, backfill_sectors
    if not RUN_LOCK.acquire(blocking=False):
        logger.info("sector_backfill_nightly: run in progress, skipping")
        return
    try:
        with SessionLocal() as db:
            result = backfill_sectors(db, max_symbols=400)
        logger.info(
            "sector_backfill nightly: %s",
            {k: result.get(k) for k in ("attempted", "updated", "remaining", "stopped_early", "error")},
        )
    finally:
        RUN_LOCK.release()


@safe_job("ohlcv_eod_refresh")
def _ohlcv_eod_refresh_in_session() -> None:
    """Re-download the last 10 daily candles for watchlist + holdings after the close.

    get_daily_ohlcv only refetches when the latest bar is 2+ days old, so a bar saved
    intraday (partial volume, mid-session close) otherwise stays until the day after next
    and skews the Trend Template scanner and the scanner digest (relative volume, 52W high).
    """
    from .market_data import get_daily_ohlcv
    from .turnaround_detector import _all_symbols
    with SessionLocal() as db:
        symbols = _all_symbols(db)
        frames = get_daily_ohlcv(db, symbols, lookback_days=10, force_refresh=True)
    logger.info("ohlcv_eod_refresh: %d symbols requested, %d returned", len(symbols), len(frames))


@safe_job("holdings_quarterlies")
def _holdings_quarterlies_in_session() -> None:
    """Weekly: refresh quarterly results of held stocks (feeds the repeated-earnings-misses exit signal)."""
    from .financials_quarterly import refresh_holdings_quarterlies
    with SessionLocal() as db:
        refresh_holdings_quarterlies(db)


@safe_job("corporate_actions")
def _corporate_actions_weekly_in_session() -> None:
    """Weekly: record new splits/bonuses and re-download the price history of stocks that had one."""
    from .corporate_actions import refresh_and_repair
    with SessionLocal() as db:
        refresh_and_repair(db)


@safe_job("analyst_view")
def _analyst_view_weekly_in_session() -> None:
    """Weekly: analyst targets and counts for held and watched stocks (Analyze > Analyst View)."""
    from .analyst_view import refresh
    with SessionLocal() as db:
        refresh(db)


@safe_job("ohlcv_gap_fill")
def _ohlcv_gap_fill_in_session() -> None:
    """Fallback: add candles Yahoo did not provide (last 10 sessions) from the NSE bhavcopy.

    Only inserts rows that are completely missing; never touches existing candles (candle_gap_fill.py).
    """
    from .candle_gap_fill import fill_candle_gaps_from_bhavcopy, fill_index_candle_gaps
    from .ipo_history_backfill import NIGHTLY_LOOKBACK_DAYS, backfill_ipo_history
    with SessionLocal() as db:
        fill_candle_gaps_from_bhavcopy(db)
    with SessionLocal() as db:
        fill_index_candle_gaps(db)
    # IPO/SME names Yahoo does not carry (series SM/ST): extend them from NSE's file, short nightly window.
    with SessionLocal() as db:
        backfill_ipo_history(db, lookback_days=NIGHTLY_LOOKBACK_DAYS, dry_run=False, pause_s=0.1)


@safe_job("scanner_data_guard")
def _scanner_data_guard_in_session() -> None:
    """Automatic scanner data checks (candles, volume, fundamentals, units, benchmark).

    Heals stale/partial candles by re-fetching once; anything left is logged and shown in
    the Telegram digest's "Data check" line (scanner_data_guard.py).
    """
    from .scanner_data_guard import run_scanner_data_guard
    with SessionLocal() as db:
        run_scanner_data_guard(db, heal=True)


@safe_job("db_copy")
def _db_copy_in_session() -> None:
    """Evening refresh of the one restore copy of portfolio.db (tools/backup_and_cleanup.sh copies and checks it)."""
    script = Path(__file__).resolve().parents[3] / "tools/backup_and_cleanup.sh"
    if not script.exists():
        return
    res = subprocess.run([str(script), "--db-copy"], capture_output=True, text=True, timeout=1800)
    if res.returncode:
        raise RuntimeError(f"data copy failed: {res.stderr.strip()[-300:]}")
    logger.info("db copy: %s", res.stdout.strip())


@safe_job("telegram_filings")
def _telegram_filings_in_session() -> None:
    """Own message "Latest corporate movements": the last week of company filings of followed stocks.

    Separate from the scanner digest; new ones are marked. Sends nothing only when the week has none.
    """
    from .corporate_filings import notify_filings
    with SessionLocal() as db:
        result = notify_filings(db)
    logger.info("corporate filings: %s", {k: v for k, v in result.items() if k != "preview"})


@safe_job("telegram_urgent")
def _telegram_urgent_in_session() -> None:
    """Immediate stop-loss / target hits on trade plans only (deduped weekly per stock)."""
    from .telegram_notifier import notify_new_alerts
    with SessionLocal() as db:
        result = notify_new_alerts(db, urgent_only=True)
    if result.get("messages_sent") or result.get("errors"):
        logger.info("telegram urgent: %s", result)


@safe_job("telegram_morning_digest")
def _telegram_morning_digest_in_session() -> None:
    """The one scheduled scanner digest: the full message, before the open (no-op when not configured).

    It reports the last completed session, so it first re-fetches the last candles (any close filled
    from the live quote is replaced by the official one), then sends and saves the new/dropped
    baseline. On an NSE trading holiday it sends one short "market closed, next session, setups to
    watch" announcer instead (market_calendar; unknown list = normal send).
    """
    from .market_calendar import is_trading_day
    from .scanner_digest import notify_scanner_digest
    if is_trading_day() is not False:
        _ohlcv_eod_refresh_in_session()
        _ohlcv_gap_fill_in_session()  # Yahoo still missing yesterday? use NSE's own file
    with SessionLocal() as db:
        result = notify_scanner_digest(db)
    logger.info("telegram scanner digest: %s",
                {k: v for k, v in result.items() if k not in ("preview", "preview_rich")})


from .nav_daily import reconcile_missed_eod, write_nav_snapshots_for_today
from .shareholding import refresh_stale_shareholding
from .sqlite_maintenance import run_sqlite_maintenance
from .ipo_fetcher import refresh_ipo_listings
from .basket_cache_job import refresh_kpi_basket_cache, refresh_kpi_basket_cache_warmup_if_empty

logger = logging.getLogger(__name__)


def _prewarm_performance_cache() -> None:
    """Warm performance cache for all timeframes in background (no-op if already warm)."""
    from .performance import compute_performance, RANGE_TO_DAYS
    try:
        with SessionLocal() as db:
            for rng in RANGE_TO_DAYS:
                try:
                    compute_performance(db, "all", rng)
                except Exception as e:  # noqa: BLE001
                    logger.debug("Performance cache warmup %s: %s", rng, e)
        logger.info("Performance cache pre-warmed for all timeframes")
    except Exception as e:  # noqa: BLE001
        logger.warning("Performance cache warmup failed: %s", e)


@safe_job("daily_snapshot")
def write_snapshots_for_today() -> dict[str, int]:
    """Run EOD snapshot + NAV (mutual-fund style) for today."""
    try:
        kite_sync = run_eod_kite_sync()
    except Exception as e:  # noqa: BLE001 — a Kite problem must not skip the snapshots
        logger.exception("EOD Kite sync failed; continuing with stored holdings")
        kite_sync = {"error": str(e)}
    today = date.today()
    snapshots_written = 0
    with SessionLocal() as db:
        accounts = db.scalars(select(Account)).all()
        for acc in accounts:
            # Today's basket (qty + avg price) — the NAV row written below reads
            # value (holdings_mtm) and invested from it.
            write_holdings_snapshot_for_account(db, acc.id, today)
            snapshots_written += 1
        db.commit()
    invalidate_performance_cache()
    logger.info("Wrote %d portfolio snapshots for %s", snapshots_written, today)
    # Pre-warm performance cache in background so timeframe switches are instant
    # after the EOD snapshot (avoids first-request delays for each range).
    import threading
    threading.Thread(target=_prewarm_performance_cache, daemon=True, name="perf-cache-warmup").start()

    nav_written = write_nav_snapshots_for_today()
    nav_reconcile = reconcile_missed_eod()
    if nav_reconcile.get("nav_filled", 0) > 0:
        invalidate_performance_cache()
    return {
        "snapshots_written": snapshots_written,
        "nav_written": nav_written,
        "nav_reconcile": nav_reconcile,
        "kite_sync": kite_sync,
    }


@safe_job("nav_reconcile")
def run_nav_reconcile() -> dict[str, int]:
    """Gap-fill any missing EOD NAV rows (e.g. backend was down at 4pm snapshot)."""
    result = reconcile_missed_eod()
    if result.get("nav_filled", 0) > 0:
        invalidate_performance_cache()
        import threading
        threading.Thread(
            target=_prewarm_performance_cache, daemon=True, name="perf-cache-warmup"
        ).start()
    try:
        from .portfolio_health import check_portfolio_data_health
        with SessionLocal() as db:
            health = check_portfolio_data_health(db, "all")
        if not health.ok:
            logger.warning(
                "Portfolio data health check failed: %s",
                "; ".join(i.message for i in health.issues if i.severity == "error"),
            )
        elif any(i.severity == "warning" for i in health.issues):
            logger.info(
                "Portfolio data health warnings: %s",
                "; ".join(i.message for i in health.issues if i.severity == "warning"),
            )
    except Exception:
        logger.exception("Portfolio data health check failed")
    return result


# Ordered evening chain (Mon–Fri 17:00 IST). Each step starts only after the previous
# one has finished, instead of being staggered by clock (17:30/17:45/17:55/18:00),
# so a slow step can no longer leave the next one working on stale data. Every step is
# a @safe_job: a failure is logged and the remaining steps still run.
last_eod_pipeline_run: dict = {}


def eod_pipeline() -> dict:
    import time as _time
    from datetime import datetime as _dt, timezone as _tz

    steps = (
        ("ohlcv_eod_refresh", _ohlcv_eod_refresh_in_session),  # final candles for today
        ("ohlcv_gap_fill", _ohlcv_gap_fill_in_session),        # NSE bhavcopy fills what Yahoo missed
        ("scanner_data_guard", _scanner_data_guard_in_session),  # checks + heals inputs
        ("rerating_kpis", _refresh_rerating_in_session),       # -> rerating_kpi
        ("unified_snapshot", _build_unified_in_session),       # -> stock_unified_snapshot
        ("signal_alerts_scan", _signal_alerts_scan_in_session),  # -> signal_alerts
        ("signal_track", _signal_track_in_session),            # -> signal_episode
    )
    run = {"started_at": _dt.now(_tz.utc).isoformat(), "steps": []}
    for name, fn in steps:
        t0 = _time.perf_counter()
        fn()
        run["steps"].append({"step": name, "seconds": round(_time.perf_counter() - t0, 1)})
    run["finished_at"] = _dt.now(_tz.utc).isoformat()
    last_eod_pipeline_run.clear()
    last_eod_pipeline_run.update(run)
    logger.info("eod_pipeline finished: %s", run["steps"])
    return run



_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    _scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
    from .job_health import install as _install_job_health

    _install_job_health(_scheduler)  # per-job last run / status / error for the health summary
    _scheduler.add_job(
        write_snapshots_for_today,
        trigger=CronTrigger(
            hour=settings.snapshot_hour_ist,
            minute=settings.snapshot_minute_ist,
            day_of_week="mon-fri",
        ),
        id="daily_portfolio_snapshot",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=4 * 3600,  # still run if the machine wakes up after 16:00
    )
    # Catch up NAV if the 4pm EOD job was missed while the process stayed up.
    _scheduler.add_job(
        run_nav_reconcile,
        trigger=CronTrigger(hour=9, minute=0, day_of_week="mon-fri"),
        id="nav_morning_reconcile",
        misfire_grace_time=3 * 3600,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    if settings.kite_auto_sync_interval_minutes > 0:
        _scheduler.add_job(
            run_scheduled_kite_sync,
            trigger=IntervalTrigger(minutes=settings.kite_auto_sync_interval_minutes),
            id="kite_holdings_auto_sync_interval",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    else:
        _scheduler.add_job(
            run_scheduled_kite_sync,
            trigger=CronTrigger(
                hour=settings.kite_auto_sync_hour_ist,
                minute=settings.kite_auto_sync_minute_ist,
                day_of_week="mon-fri",
            ),
            id="kite_holdings_auto_sync_daily",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    if settings.momentum_auto_refresh_minutes > 0:
        _scheduler.add_job(
            refresh_cached_momentum_batch,
            trigger=IntervalTrigger(minutes=settings.momentum_auto_refresh_minutes),
            id="stock_momentum_auto_refresh",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    if settings.kpi_basket_cache_refresh_minutes > 0:
        _scheduler.add_job(
            refresh_kpi_basket_cache,
            trigger=IntervalTrigger(minutes=settings.kpi_basket_cache_refresh_minutes),
            id="kpi_basket_cache_refresh",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        if settings.kpi_basket_cache_eod_force_enabled:
            _scheduler.add_job(
                lambda: refresh_kpi_basket_cache(force=True),
                trigger=CronTrigger(
                    hour=settings.kpi_basket_cache_eod_force_hour_ist,
                    minute=settings.kpi_basket_cache_eod_force_minute_ist,
                    day_of_week="mon-fri",
                ),
                id="kpi_basket_cache_eod_force_refresh",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
    if settings.delivery_auto_refresh_minutes > 0:
        _scheduler.add_job(
            refresh_cached_delivery_batch,
            trigger=IntervalTrigger(minutes=settings.delivery_auto_refresh_minutes),
            id="delivery_metrics_auto_refresh",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    if settings.fundamentals_auto_refresh_minutes > 0:
        _scheduler.add_job(
            refresh_stale_fundamentals,
            trigger=IntervalTrigger(minutes=settings.fundamentals_auto_refresh_minutes),
            id="fundamentals_auto_refresh",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # gap_fill is chained inside refresh_stale_fundamentals — no separate job needed.
    # Shareholding refreshes WEEKLY on Sunday — data is quarterly (SEBI filings).
    # 90-day TTL means only symbols with genuinely stale data get re-fetched.
    # This replaces the wasteful every-12h interval that checked 182×/quarter.
    _scheduler.add_job(
        refresh_stale_shareholding,
        trigger=CronTrigger(day_of_week="sun", hour=3, minute=30, timezone="UTC"),  # 09:00 IST
        id="shareholding_weekly_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    if settings.sqlite_maintenance_minutes > 0:
        _scheduler.add_job(
            run_sqlite_maintenance,
            trigger=IntervalTrigger(minutes=settings.sqlite_maintenance_minutes),
            id="sqlite_light_maintenance",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    # Weekly IPO universe refresh — every Sunday at 08:00 IST.
    _scheduler.add_job(
        refresh_ipo_listings,
        trigger=CronTrigger(day_of_week="sun", hour=2, minute=30, timezone="UTC"),  # 08:00 IST
        id="ipo_universe_weekly_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Weekly NSE universe fundamentals seed — Saturday 03:00 UTC = 08:30 IST.
    # Seeds stock_fundamentals for ALL 2,553 NSE symbols so the Multibagger scanner
    # can screen the full universe, not just watchlist symbols.
    # Runs in batches of 100 symbols — takes ~20 min for full universe.
    _scheduler.add_job(
        lambda: _seed_nse_universe_in_session(batch=200),
        trigger=CronTrigger(day_of_week="sat", hour=21, minute=30, timezone="UTC"),  # 03:00 IST Sun
        id="nse_universe_fund_seed",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Evening EOD chain — Mon–Fri 17:00 IST, one ordered job (see eod_pipeline):
    # rerating KPIs -> unified snapshot -> signal alerts -> Telegram.
    _scheduler.add_job(
        eod_pipeline,
        trigger=CronTrigger(day_of_week="mon-fri", hour=17, minute=0, timezone="Asia/Kolkata"),
        id="eod_pipeline",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=4 * 3600,  # still run (digest included) if the Mac wakes up by 21:00
    )
    # Company filings message — every day (results are often filed on Saturdays), 08:30 IST, before the market opens.
    from .corporate_filings import enabled as _filings_enabled, send_time as _filings_time

    if _filings_enabled():
        hour, minute = _filings_time()
        _scheduler.add_job(
            _telegram_filings_in_session,
            trigger=CronTrigger(hour=hour, minute=minute, timezone="Asia/Kolkata"),
            id="telegram_filings",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3 * 3600,
        )
    # Tracked-symbol price_cache refresh — Mon–Fri every 15 min, 09:00–16:45 IST
    # (market hours + close). Only rows older than 30 min are re-fetched.
    _scheduler.add_job(
        refresh_tracked_prices_job,
        trigger=CronTrigger(
            hour="9-16", minute="*/15", day_of_week="mon-fri", timezone="Asia/Kolkata"
        ),
        id="tracked_price_cache_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Weekly symbol cleanup — Sunday 08:00 IST: removes delisted symbols from watchlist.
    _scheduler.add_job(
        lambda: _run_cleanup_in_session(),
        trigger=CronTrigger(day_of_week="sun", hour=2, minute=30, timezone="UTC"),  # 08:00 IST
        id="symbol_cleanup_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # NSE Results Calendar sync — twice daily Mon–Sat:
    #   08:00 IST (02:30 UTC) — catch overnight NSE calendar updates
    #   20:00 IST (14:30 UTC) — post-market, marks same-day results dirty
    # Results that came in → set needs_refresh=True → next 6-hr fundamentals job
    # re-fetches those symbols so scores update automatically after Q results.
    for hour_utc, jid in ((2, "results_calendar_morning"), (14, "results_calendar_evening")):
        _scheduler.add_job(
            lambda: _sync_results_calendar_in_session(),
            trigger=CronTrigger(day_of_week="mon-sat", hour=hour_utc, minute=30, timezone="UTC"),
            id=jid,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    # Weekly Screener fundamentals refresh — Sunday 08:30 IST (after IPO refresh).
    _scheduler.add_job(
        _screener_refresh_in_session,
        trigger=CronTrigger(day_of_week="sun", hour=3, minute=0, timezone="UTC"),  # 08:30 IST
        id="screener_weekly_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Nifty history refresh — Mon–Fri 08:15 IST (02:45 UTC).
    _scheduler.add_job(
        _refresh_nifty_history_in_session,
        trigger=CronTrigger(hour=2, minute=45, day_of_week="mon-fri", timezone="UTC"),  # 08:15 IST
        id="nifty_history_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Event-driven dirty-symbol refresh — Mon–Fri every :15/:45 from 08:45–17:15 IST.
    # UTC hour 3–11 covers 08:45–17:15 IST; last slot is 17:15 so this does NOT
    # overlap the 17:30–17:45 IST rerating + unified window.
    _scheduler.add_job(
        _refresh_event_dirty_in_session,
        trigger=CronTrigger(
            hour="3-11",
            minute="15,45",
            day_of_week="mon-fri",
            timezone="UTC",
        ),
        id="event_refresh_dirty",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Weekly financials ingest for quality scores — Sunday 21:00 UTC (~02:30 IST Mon).
    _scheduler.add_job(
        _financials_ingest_weekly_in_session,
        trigger=CronTrigger(day_of_week="sun", hour=21, minute=0, timezone="UTC"),
        id="financials_ingest_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Weekly OHLCV backfill — Sunday 06:00 IST (before 08:00 Sunday jobs; own lock).
    _scheduler.add_job(
        _ohlcv_backfill_weekly_in_session,
        trigger=CronTrigger(day_of_week="sun", hour=6, minute=0, timezone="Asia/Kolkata"),
        id="ohlcv_backfill_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Nightly sector backfill — Mon–Fri 19:30 IST (after the 17:00 eod_pipeline).
    _scheduler.add_job(
        _sector_backfill_nightly_in_session,
        trigger=CronTrigger(day_of_week="mon-fri", hour=19, minute=30, timezone="Asia/Kolkata"),
        id="sector_backfill_nightly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    # Candle gap-fill — Mon–Fri 19:45 IST: NSE usually publishes today's bhavcopy after the 17:00 pipeline.
    _scheduler.add_job(
        _ohlcv_gap_fill_in_session,
        trigger=CronTrigger(day_of_week="mon-fri", hour=19, minute=45, timezone="Asia/Kolkata"),
        id="ohlcv_gap_fill_evening",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=2 * 3600,
    )
    # Quarterly results of held stocks — Sundays 10:30 IST (cache TTL is 7 days; low load).
    _scheduler.add_job(
        _holdings_quarterlies_in_session,
        trigger=CronTrigger(day_of_week="sun", hour=10, minute=30, timezone="Asia/Kolkata"),
        id="holdings_quarterlies_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=6 * 3600,
    )
    _scheduler.add_job(
        _corporate_actions_weekly_in_session,
        trigger=CronTrigger(day_of_week="sun", hour=11, minute=0, timezone="Asia/Kolkata"),
        id="corporate_actions_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=6 * 3600,
    )
    _scheduler.add_job(
        _analyst_view_weekly_in_session,
        trigger=CronTrigger(day_of_week="sun", hour=11, minute=30, timezone="Asia/Kolkata"),
        id="analyst_view_weekly",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=6 * 3600,
    )
    # Scanner digest — 08:40 IST, 10 min after the filings message so the two do not hit the AI together.
    _scheduler.add_job(
        _telegram_morning_digest_in_session,
        trigger=CronTrigger(day_of_week="mon-fri", hour=8, minute=40, timezone="Asia/Kolkata"),
        id="telegram_morning_digest",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        # 2026-12-21 the Mac woke at 08:58 and the job was skipped (no grace) -> allow 2 h
        misfire_grace_time=2 * 3600,
    )
    # Data copy — every day 20:15 IST, after the evening updates. A long grace so a sleeping Mac still makes it.
    _scheduler.add_job(
        _db_copy_in_session,
        trigger=CronTrigger(hour=20, minute=15, timezone="Asia/Kolkata"),
        id="db_copy_daily",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=12 * 3600,
    )
    # Urgent stop/target alerts — every 5 min during market hours (IST), deduped per week.
    _scheduler.add_job(
        _telegram_urgent_in_session,
        trigger=CronTrigger(day_of_week="mon-fri", hour="9-15", minute="*/5", timezone="Asia/Kolkata"),
        id="telegram_urgent",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    _scheduler.start()
    logger.info("Scheduler started with %d jobs (see /api/system/summary or python3 start.py logs for job health)", len(_scheduler.get_jobs()))
    if settings.kite_auto_sync_interval_minutes > 0:
        logger.info(
            "APScheduler started: daily snapshot+NAV at %02d:%02d IST (Mon-Fri); "
            "Kite auto-sync every %d minute(s) (market-hours gating=%s, if enabled)",
            settings.snapshot_hour_ist,
            settings.snapshot_minute_ist,
            settings.kite_auto_sync_interval_minutes,
            settings.kite_auto_sync_market_hours_only,
        )
    else:
        logger.info(
            "APScheduler started: daily snapshot+NAV at %02d:%02d IST (Mon-Fri); "
            "Kite auto-sync at %02d:%02d IST (Mon-Fri, if enabled)",
            settings.snapshot_hour_ist,
            settings.snapshot_minute_ist,
            settings.kite_auto_sync_hour_ist,
            settings.kite_auto_sync_minute_ist,
        )

    # ── Startup warm-up (one-shot, 90s after start) ──────────────────────────
    # Immediately fills fundamentals for any new stocks added to the watchlist
    # since the last run, without waiting up to 6 hours for the normal cycle.
    from apscheduler.triggers.date import DateTrigger
    _scheduler.add_job(
        refill_data_gaps,
        trigger=DateTrigger(run_date=datetime.now(timezone.utc) + timedelta(seconds=90)),
        id="fundamentals_startup_warmup",
        replace_existing=True,
        max_instances=1,
    )

    # Catch-up after downtime: refresh stale tracked prices shortly after start.
    _scheduler.add_job(
        refresh_tracked_prices_job,
        trigger=DateTrigger(run_date=datetime.now(timezone.utc) + timedelta(seconds=45)),
        id="tracked_price_cache_startup_warmup",
        replace_existing=True,
        max_instances=1,
    )

    # One-shot IPO refresh at startup if DB has no listings yet.
    _scheduler.add_job(
        refresh_ipo_listings,
        trigger=DateTrigger(run_date=datetime.now(timezone.utc) + timedelta(seconds=120)),
        id="ipo_startup_warmup",
        replace_existing=True,
        max_instances=1,
    )

    if settings.kpi_basket_cache_refresh_minutes > 0:
        _scheduler.add_job(
            refresh_kpi_basket_cache_warmup_if_empty,
            trigger=DateTrigger(run_date=datetime.now(timezone.utc) + timedelta(seconds=150)),
            id="kpi_basket_cache_startup_warmup",
            replace_existing=True,
            max_instances=1,
        )

    # Pre-warm performance cache for all timeframes so every range switch is instant.
    _scheduler.add_job(
        _prewarm_performance_cache,
        trigger=DateTrigger(run_date=datetime.now(timezone.utc) + timedelta(seconds=30)),
        id="performance_cache_startup_warmup",
        replace_existing=True,
        max_instances=1,
    )

    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def trigger_data_refresh() -> dict:
    """Manually trigger a full fundamentals refresh + gap-fill right now.

    Safe to call at any time — APScheduler's ``max_instances=1`` and
    ``coalesce=True`` guards prevent double-runs.
    Returns a summary of what was refreshed/filled.
    """
    logger.info("Manual data refresh triggered")
    stale_result = refresh_stale_fundamentals()
    # gap_fill is already chained inside refresh_stale_fundamentals; no need to
    # call it again separately.
    return {
        "status": "ok",
        "fundamentals": stale_result,
    }
