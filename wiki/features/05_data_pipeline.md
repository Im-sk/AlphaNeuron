> **2026-12-18:** EOD chain is now one ordered `eod_pipeline` job (17:00 IST) and `price_ohlc_daily` / `eod_price_store` were retired — see `wiki/SIMPLIFICATION_AUDIT.md` (Phase 4). Job table rows below for those are historical.

# 05 — Data pipeline: scheduler, DB tables, source pipelines, runbook

Written 2026-10-01 from the code as it stood on that date (file:line refs are to that snapshot and WILL drift; grep the
job id / constant instead). Format follows `README.md` in this folder. Items marked **(wired by W-5, verify)** were not
yet observed in the code when this was written. At the time of writing, all routers named below WERE registered in
`backend/app/main.py:251-294` and all `models_*.py` modules WERE imported in `db.init_db()` (`backend/app/db.py:341-349`).

Sections: **A** scheduler · **B** DB tables · **C** pipelines · **D** operations runbook · **E** discrepancies found.

---

## A. Scheduler  (status: live)

### APScheduler job table
- **Purpose:** one in-process `BackgroundScheduler(timezone="Asia/Kolkata")` (`backend/app/services/snapshot_job.py:334`) runs
  every recurring data job. Started from FastAPI `lifespan` (`main.py:127-135`). It lives inside the uvicorn process:
  **if the backend is down, nothing runs and missed cron slots are NOT replayed** (only the startup warm-ups below catch up).
- **Files:** `backend/app/services/snapshot_job.py` (all registrations + the `_..._in_session` wrappers), `backend/app/errors.py`
  (`safe_job` decorator wraps each job: a failing job logs and never kills the scheduler), `backend/app/config.py` (intervals).
- **Endpoints / tables / jobs:** all jobs use `replace_existing=True, max_instances=1, coalesce=True` (a slow run is never run
  twice in parallel and piled-up triggers collapse into one). Times: jobs registered with `timezone="UTC"` are converted below;
  all others use IST. Line refs are the `id=` line.

| # | Job id | Trigger (as coded) | IST time | Purpose / what it writes | Ref |
|---|---|---|---|---|---|
| 1 | `daily_portfolio_snapshot` | cron Mon-Fri, `snapshot_hour_ist=16`, `snapshot_minute_ist=0` (`config.py:58-59`) | 16:00 | `run_eod_kite_sync` then `portfolio_snapshots`, `holdings_snapshot_daily`, `portfolio_value_daily`, `portfolio_nav_daily`; invalidates + pre-warms performance cache | `snapshot_job.py:342` |
| 2 | `nav_morning_reconcile` | cron Mon-Fri 09:00 | 09:00 | gap-fills missing EOD NAV (backend was down at 16:00) + portfolio data-health check | `:351` |
| 3 | `kite_holdings_auto_sync_interval` | interval `kite_auto_sync_interval_minutes` (default **1**, `config.py:71`) if >0, else | every 1 min (market-hours gated by `kite_auto_sync_market_hours_only`, 09:20-15:45) | Kite holdings -> `holdings` | `:360` |
| 3b | `kite_holdings_auto_sync_daily` | only if interval is 0: cron Mon-Fri 10:15 (`config.py:79-80`) | 10:15 | same | `:373` |
| 4 | `stock_momentum_auto_refresh` | interval `momentum_auto_refresh_minutes`=15 (`config.py:22`) | every 15 min | `stock_momentum`, `momentum_score_history` | `:382` |
| 5 | `kpi_basket_cache_refresh` | interval `kpi_basket_cache_refresh_minutes`=60 (`config.py:44`; market-hours-only 09:15-15:30) | hourly | `kpi_basket_*` tables | `:391` |
| 5b | `kpi_basket_cache_eod_force_refresh` | cron Mon-Fri 17:15 (`config.py:52-54`) | 17:15 | forced basket cache rebuild | `:404` |
| 6 | `delivery_metrics_auto_refresh` | interval 60 min (`config.py:24`) | hourly | `delivery_daily_metrics`, `delivery_metrics` | `:413` |
| 7 | `fundamentals_auto_refresh` | interval 360 min (`config.py:26`) | every 6 h | `refresh_stale_fundamentals` (Yahoo-only, 90-day TTL or results-dirty); gap-fill chained inside | `:422` |
| 8 | `shareholding_weekly_refresh` | cron Sun 03:30 **UTC** | Sun 09:00 | `refresh_stale_shareholding` (90-day TTL) -> `shareholding_history` | `:434` |
| 9 | `sqlite_light_maintenance` | interval `sqlite_maintenance_minutes`=1440 (`config.py:41`) | daily-ish | `run_sqlite_maintenance` | `:443` |
| 10 | `ipo_universe_weekly_refresh` | cron Sun 02:30 UTC | Sun 08:00 | `refresh_ipo_listings` -> `ipo_listings` | `:453` |
| 11 | `nse_universe_fund_seed` | cron **Sat 21:30 UTC** | **Sun 03:00** | `_seed_nse_universe_in_session(batch=200)` loops until `remaining==0`; seeds `stock_fundamentals` for the full NSE universe (Yahoo only; ~20+ min) | `:465` |
| 12 | `eod_price_store` | cron Mon-Fri 11:30 UTC | 17:00 | NSE bhavcopy -> `price_ohlc_daily` | `:477` |
| 13 | `tracked_price_cache_refresh` | cron `hour="9-16", minute="*/15"` Mon-Fri, IST | 09:00 ... 16:45 (last slot 16:45) | `refresh_tracked_prices_job`: holdings+watchlist symbols -> `price_cache` (`SYMBOL.NS` keys), only rows older than 30 min | `:489` |
| 13b | `tracked_price_cache_startup_warmup` | DateTrigger +45 s after start | start+45 s | same function, catch-up after downtime | `:660` |
| 14 | `symbol_cleanup_weekly` | cron Sun 02:30 UTC | Sun 08:00 | drop delisted symbols from watchlist/caches (also runs at every startup from `init_db`, `db.py:374-390`) | `:498` |
| 15 | `results_calendar_morning` | cron Mon-Sat 02:30 UTC | 08:00 | NSE event calendar -> `stock_results_calendar` (`needs_refresh=True` if meeting date <= today) | `:511` |
| 15b | `results_calendar_evening` | cron Mon-Sat 14:30 UTC | 20:00 | same, catches same-day results | `:511` |
| 16 | `screener_weekly_refresh` | cron Sun 03:00 UTC | Sun 08:30 | `refresh_screener_data` -> `screener_cache` -> `stock_fundamentals`, then full `build_unified_snapshot` | `:522` |
| 17 | `nifty_history_refresh` | cron Mon-Fri 02:45 UTC | 08:15 | `refresh_nifty_history` -> `index_history_cache` (`^NSEI`) | `:530` |
| 18 | `event_refresh_dirty` | cron Mon-Fri `hour="3-11", minute="15,45"` UTC | 08:45, 09:15 ... 17:15 | `refresh_dirty_symbols(max_symbols=25)`: fundamentals + screener + rerating + unified for results-dirty symbols, then clears `needs_refresh` only if the unified step succeeded | `:547` |
| 19 | `rerating_kpis_eod` | cron Mon-Fri 12:00 UTC | 17:30 | `refresh_rerating_kpis` -> `rerating_kpi` | `:554` |
| 20 | `unified_snapshot_nightly` | cron Mon-Fri 12:15 UTC | 17:45 | `build_unified_snapshot` -> `stock_unified_snapshot` | `:564` |
| 21 | `signal_alerts_scan` | cron Mon-Fri 12:25 UTC | 17:55 | `scan_for_alerts(since_hours=24)` -> `signal_alerts` | `:574` |
| 22 | `telegram_alerts_notify` | cron Mon-Fri 18:00 IST | 18:00 | `notify_new_alerts(db)` (no-op unless Telegram configured) | `:609` |
| 23 | `sector_backfill_nightly` | cron Mon-Fri 19:30 IST | 19:30 | `backfill_sectors(max_symbols=400)`; takes `sector_backfill.RUN_LOCK` non-blocking, skips if held | `:601` |
| 24 | `financials_ingest_weekly` | cron Sun 21:00 UTC | **Mon 02:30** | `ingest_financials(holdings, max_symbols=40)` -> `financial_statement_year` | `:583` |
| 25 | `ohlcv_backfill_weekly` | cron Sun 06:00 IST | Sun 06:00 | `run_backfill` scope `ipos` (cap 60) then `tracked_history` (cap 40), `pause_s=1.5`; takes `routers.ohlcv_backfill._RUN_LOCK` non-blocking | `:593` |
| 26 | `telegram_morning_digest` | cron Mon-Fri 08:50 IST | 08:50 | `notify_new_alerts(include_digest=True)`; 08:50 chosen because 08:45 is an `event_refresh_dirty` slot. **Not in the original brief.** | `:620` |
| 27 | `fundamentals_startup_warmup` | DateTrigger +90 s | start+90 s | `refill_data_gaps` | `:653` |
| 28 | `ipo_startup_warmup` | DateTrigger +120 s | start+120 s | `refresh_ipo_listings` | `:669` |
| 29 | `kpi_basket_cache_startup_warmup` | DateTrigger +150 s (if basket refresh >0) | start+150 s | `refresh_kpi_basket_cache_warmup_if_empty` | `:679` |
| 30 | `performance_cache_startup_warmup` | DateTrigger +30 s | start+30 s | `_prewarm_performance_cache` (all ranges) | `:689` |

- **How it works — the intended Mon-Fri evening chain (each step reads the output of the previous one):**
  `16:00 daily snapshot` -> `17:00 eod_price_store` -> `17:15 last event_refresh_dirty slot (+ basket EOD force)` ->
  `17:30 rerating_kpis_eod` -> `17:45 unified_snapshot_nightly` -> `17:55 signal_alerts_scan` -> `18:00 telegram_alerts_notify` ->
  `19:30 sector_backfill_nightly`. Morning chain: `08:00 results_calendar_morning` -> `08:15 nifty_history_refresh` ->
  `08:45.. event_refresh_dirty` (consumes the `needs_refresh` flags set at 08:00 and 20:00 the day before) -> `08:50 telegram_morning_digest`
  -> `09:00 nav_morning_reconcile + first tracked_price slot`.
  Sunday: `03:00 nse_universe_fund_seed (starts Sat 21:30 UTC)` -> `06:00 ohlcv_backfill_weekly` -> `08:00 ipo_universe + symbol_cleanup`
  -> `08:30 screener_weekly_refresh` -> `09:00 shareholding_weekly_refresh`; Mon 02:30 `financials_ingest_weekly`.
- **SQLite write-overlap reasoning:** the DB is one SQLite file in WAL mode with `synchronous=NORMAL` and `busy_timeout=5000` ms
  (`db.py:120-123`): readers never block, but there is ONE writer at a time and a second writer waits at most 5 s then fails with
  "database is locked". So the schedule is deliberately staggered: the 17:30 / 17:45 / 17:55 / 18:00 chain is each 10-15 min apart and
  `event_refresh_dirty` stops at 17:15 (comment at `snapshot_job.py:536-538`) so it never overlaps rerating/unified;
  `sector_backfill_nightly` runs at 19:30 "after the 17:30-18:00 chain" (`:596`); `ohlcv_backfill_weekly` runs Sun 06:00 "before 08:00 Sunday jobs" (`:587`).
  The two long-running bulk writers (OHLCV and sector backfill) commit per symbol (short write transactions) and have their own
  non-blocking locks so a manual run and the scheduled run can't collide. Known same-minute collisions that are tolerated because
  each job commits in small batches: Sun 08:00 (`ipo_universe_weekly_refresh` + `symbol_cleanup_weekly`), Mon-Fri 17:15
  (`event_refresh_dirty` :15 slot + `kpi_basket_cache_eod_force_refresh`), Mon-Fri 09:00 (`nav_morning_reconcile` + first price slot +
  possibly a Kite sync tick), Mon-Fri 16:00 (snapshot + price slot). The always-on 1-min Kite sync, 15-min momentum and 15-min price
  jobs mean the DB is never idle during market hours: a long single-transaction job is the thing to avoid.
- **Data sources & units:** n/a (see section C per pipeline).
- **Decisions & why:** weekly (not 12-hourly) shareholding because the data is quarterly (comment `:427-430`); Yahoo-only in scheduled
  fundamentals jobs to avoid Screener/FinCrux SSL noise (`fundamentals.py` `_YAHOO_ONLY_MODE`, `refresh_stale_fundamentals` docstring);
  results-calendar-driven refresh instead of fixed-interval scanning of every stock.
- **Caveats / known limits:** in-process scheduler = no catch-up for missed cron slots; jobs only run while uvicorn is up
  (`start.sh` restarts it on crash, see D). Stale comments in code: see section E.
- **Tests:** `test_integration_wiring.py` (router/job wiring), `test_event_refresh.py`, `test_price_refresh.py`, `test_ohlcv_backfill.py`, `test_sector_backfill.py`, `test_telegram_notifier.py`.
- **To change it safely:** add a job by copying a `@safe_job` wrapper + `add_job(... replace_existing=True, max_instances=1, coalesce=True)`;
  pick a slot that does not overlap the evening chain; use `timezone="UTC"` or `"Asia/Kolkata"` explicitly (the scheduler default is IST,
  and several jobs pass UTC and annotate IST in a comment). Restart the backend for any scheduler change.

---

## B. Database tables  (status: live)

### DB layout and how tables are created
- **Purpose:** single SQLite DB `backend/data/portfolio.db` (~1.1 GB at 2026-10-01). `backend/portfolio.db` is an unused empty file.
  URL comes from `settings.finalized_database_url()` (`db.py:19`).
- **Files:** `backend/app/db.py`, `backend/app/models.py`, `models_decisions.py`, `models_alerts.py`, `models_financials.py`,
  `models_reco_log.py`, `models_thesis_tracker.py`.
- **How it works — `init_db()` (`db.py:341-390`):** (1) imports `models`, `models_decisions`, `models_alerts`, `models_financials`,
  `models_reco_log`, `models_thesis_tracker` so they register on the shared `Base`; (2) `Base.metadata.create_all()` creates any MISSING
  table (never alters existing ones); (3) `_migrate_schema()` (`db.py:51`) adds late columns with `ALTER TABLE ADD COLUMN` if missing
  (Kite account fields, `price_cache.roe/roce`, many `stock_momentum` columns, `stock_fundamentals.validation_status/reconciliation_json`,
  `delivery_metrics` spike fields, `shareholding_history/institutional_momentum.pledged_*`), sets WAL pragmas, creates `IF NOT EXISTS` indexes,
  and does the multi-list watchlist rebuild; (4) seeds `portfolio_value_daily` from snapshots if empty; (5) runs `cleanup_delisted_symbols`
  (non-fatal). **New column on an existing table => add a line to `_migrate_schema`; `create_all` will not add it.**
  **New tables only appear after a backend restart.** As of 2026-10-01 the live DB did not yet contain `guidance_items` and `thesis_notes`
  (`models_thesis_tracker.py`), so they are created on the next restart (or lazily by `models_thesis_tracker.ensure_table`).
- **Tests:** `test_integration_wiring.py`.
- **To change it safely:** new tables go in their own `models_*.py` and must be imported in `init_db` (README convention); copy the
  real DB and test on the copy first (D).

### Table catalogue (row counts from the live DB read read-only on 2026-10-01)
Writers are the module that performs the INSERT/UPDATE, found by grep.

**Portfolio / accounts** (`models.py`)
| Table | Key columns / uniqueness | Writer |
|---|---|---|
| `accounts` (1) | `name` unique; Kite token/key/user columns | accounts router, `kite_sync`/`kite_job` |
| `holdings` (22) | unique (`account_id`,`symbol`); `kite_last_price`, `kite_close_price`, `kite_quote_at` | `kite_sync`, upload |
| `trades` (1471) | unique constraint at `models.py:114` (incl. trade/order id) | tradebook upload / Kite |
| `portfolio_snapshots` (2) | unique (`account_id`,`snapshot_date`) | `snapshot_job.write_snapshots_for_today` |
| `portfolio_value_daily` (240) | unique (`account_scope`,`value_date`) | `portfolio_value_daily.py` |
| `portfolio_nav_daily` (300) | unique (`account_scope`,`nav_date`); `nifty_nav`, `return_method` | `nav_daily.py` |
| `holdings_snapshot_daily` (1662) | unique per (account, date, symbol) | `holdings_snapshot.py` |
| `watchlist_lists` (5) / `watchlist_items` (114) | items unique (`list_id`,`symbol`) | watchlist router, `symbol_cleanup` |
| `trade_plans` (2) | entry/stop/target/risk | `routers/trade_plans.py` |
| `portfolio_optimizer_settings` (1) | `account_scope`, `target_holdings` | `portfolio_optimizer.py` |

**Prices / market**
| Table | Key columns / uniqueness | Writer |
|---|---|---|
| `price_cache` (579) | PK `symbol` = Yahoo form; price, previous_close, pe, peg, beta, roe, roce, **sector, industry**, market_cap, long_name, `fetched_at` | `yfinance_client.get_quotes` / `refresh_tracked_price_cache`; `sector_backfill` |
| `price_ohlc_daily` (2630) | unique (`symbol`,`trade_date`); `source` bhavcopy/yahoo; max date 2026-08-20 | `eod_price_store.py` (bhavcopy) |
| `ohlcv_daily` (283,126; 551 symbols; 2021-01-01..2026-09-30) | **unique (`symbol`,`trade_date`,`source`)** `uq_ohlcv_symbol_date_source`; plain symbol (no suffix); `close`, `adjusted_close`, `corporate_action_adjusted` | `ohlcv_backfill.py`, `market_data._upsert_downloaded` |
| `index_cache` (5) | PK symbol; tile prices | `yfinance_client.get_indices` |
| `index_history_cache` (30) | unique (`symbol`,`range_key`); `data_json` = `[{date,close}]` | history reader + `index_history_refresh` |
| `mmi_cache` (278) | value, zone | `mmi_scraper.py` |

**Fundamentals / events**
| Table | Key columns / uniqueness | Writer |
|---|---|---|
| `stock_fundamentals` (123) | PK symbol; 14 metrics, `source`, `confidence_score`, `validation_status`, `reconciliation_json` | `fundamentals.py` |
| `fundamentals_source_values` (2,979,285) | unique (`symbol`,`metric`,`source`,`as_of`); one row per source observation; `payload_json` | `fundamentals._upsert_source_values` (also the "historical Screener fallback" source) |
| `screener_cache` (115: 99 ok, 14 not_found, 2 error; last fetch 2026-09-30 20:09) | PK symbol; raw Screener fields as RATIOS; `fetch_status` | `screener_refresh.py` |
| `stock_results_calendar` (2) | PK symbol; `needs_refresh`, `results_date`, `latest_quarter` | `results_calendar.py`; cleared by `event_refresh` |
| `stock_unified_snapshot` (111) | PK symbol; merged price+fundamentals+momentum+rerating+pie | `unified_snapshot.py` |
| `stock_metric_changes` (15) | per-quarter change headlines | `whats_changed.py` |
| `financial_statement_year` (434) — **singular** | unique (`symbol`,`fiscal_year`) `uq_financial_statement_symbol_year`; net_income, total_assets, OCF, LTD, current assets/liabs, shares, revenue, gross_profit, retained_earnings, ebit, total_liabilities | `financials_ingest.py` (Yahoo annual statements; used by Piotroski/Altman quality scores) |
| `corporate_actions` (808) | symbol, `action_date`, `action_type`, `ratio`, `source` | `corporate_actions.py` (yfinance) |
| `symbol_aliases` (0) | old_symbol -> new_symbol | nothing writes it yet (read by `resolve_symbol_alias`) |
| `shareholding_history` (1576) | unique (`symbol`,`quarter`,`source`) | `shareholding/service.py` |
| `institutional_momentum` (128) | PK symbol; latest quarter + changes + scores | `institutional_momentum.py` |
| `delivery_daily_metrics` (11,311) / `delivery_metrics` (111) | unique (`symbol`,`trade_date`) / PK symbol | `delivery.py` |
| `ipo_listings` (439) | PK symbol; listing_date, issue_price, source | `ipo_fetcher.py` |

**Scores / engine**
| Table | Key columns / uniqueness | Writer |
|---|---|---|
| `stock_momentum` (109) / `momentum_score_history` (362,691) | PK symbol / append-only | `momentum.py` |
| `rerating_kpi` (105) | PK symbol; NMS/EGR/FRGS/phase/risk | `rerating_service.py` |
| `portfolio_score_snapshots` (142) | unique per (scope, symbol, score_date); GV/MPS/NMS-MB/allocation | `portfolio_optimizer.py` |
| `holding_thesis_states` (28), `state_transitions` (68) | thesis state and transitions | `portfolio_optimizer.py` |
| `decision_history` (68) — `models_decisions.py` | unique (`account_scope`,`symbol`,`decision_date`,`previous_state`,`new_state`) `uq_decision_history_day_states` | `decision_history.py`, `portfolio_optimizer.py` |
| `recommendation_log` (22) — `models_reco_log.py` | unique (`log_date`,`account_scope`,`symbol`) `uq_reco_log_day_scope_symbol`; rec_raw -> after_vetoes -> final; close_price/benchmark_close for forward-return calibration | `recommendation_log.py` |
| `signal_alerts` (0) — `models_alerts.py` | `dedupe_key` unique (`uq_signal_alerts_dedupe`); `read_at` | `signal_alerts.py` |
| `guidance_items`, `thesis_notes` — `models_thesis_tracker.py` (not yet in live DB) | guidance: per symbol/metric/period; notes: PK symbol | `earnings_thesis.py` |
| `multibagger_research` (13) / `multibagger_quarterly_scores` (1) | unique symbol / unique (`research_id`,`quarter_label`) | `multibagger_service.py` |
| `kpi_basket_cache_snapshots` (24) / `_points` / `_holdings` / `_membership_log` / `_index_daily` | unique constraints per snapshot/series/date | `basket_service.py`, `basket_cache_job.py` |
| `data_audit_log` (22,253) | event_type, symbol, source, severity, payload_json | `services/audit.py` `log_event` |
| `analytics_snapshots` (0), `feature_store` (0), `signal_history` (0) | defined but unused (no writer found) | none |

- **Decisions & why / caveats that cost us time:**
  - **`price_cache` keys are Yahoo-form `SYMBOL.NS` / `SYMBOL.BO`.** The live path (`to_yf_symbol`, `get_quotes`,
    `refresh_tracked_price_cache`) writes `.NS` only. Old `.BO` duplicates and orphan rows (symbols no longer tracked) never get
    refreshed, which is what made "average cache age" look stale. On 2026-10-01: 579 rows = 542 `.NS` + 37 `.BO`; 34 of the 37 `.BO` have a
    live `.NS` twin (the other 3 are orphan `.BO`-only). When measuring freshness, filter to tracked `.NS` keys.
  - `ohlcv_daily` symbols are PLAIN (`RELIANCE`), `price_cache`/`get_quotes` symbols are suffixed — every cross-table join needs
    `_plain()` (see `sector_backfill._plain`).
  - `financial_statement_year` is singular (the model class is `FinancialStatementYear`); querying `financial_statement_years` fails.
  - `screener_cache` stores percent-like fields as RATIOS, `stock_fundamentals` as PERCENT points; see `units.py` before mixing.
  - `sqlite_stat1/stat4` exist (ANALYZE ran) — harmless.

---

## C. Pipelines

### Screener fundamentals  (status: live-flagged-off by default; `SCREENER_API_ENABLED` exists in `backend/.env` — check its value)
- **Purpose:** Tier-1 Indian fundamentals (PE, ROE, ROCE, margins, 3-year compounded growth, D/E) from screener.in.
- **Files:** `backend/app/services/screener_refresh.py`, `fundamentals.py` (`ScreenerSource`, ~line 236-330), `routers/screener.py`,
  `models.py` (`ScreenerCache` ~line 1051), tests `tests/test_screener_parse.py`.
- **Endpoints / tables / jobs:** `POST /api/screener/refresh` (manual, Watchlist button); job `screener_weekly_refresh` Sun 08:30 IST; table `screener_cache`.
- **How it works:** `settings.screener_api_enabled` (`config.py:35`, default **False**) gates everything: `refresh_screener_symbol` returns
  `"disabled"`, `refresh_screener_data` returns `{"status":"disabled"}`. Fetch `https://www.screener.in/company/{SYM}/consolidated/` then
  `/company/{SYM}/` (404 -> next), `httpx` timeout 15 s, UA `Mozilla/5.0 (AlphaNeuron fundamentals)`; HTML -> flattened text ->
  `parse_screener_page_text`. **TTL:** `SCREENER_CACHE_TTL_DAYS = 7` (`screener_refresh.py:51`); `is_screener_fresh` needs `fetch_status=="ok"`
  and age < 7 d; `skip_fresh=True` skips fresh rows. After the loop, symbols that got `ok` are pushed through
  `get_fundamentals(force_refresh=True)`; the weekly job then calls `build_unified_snapshot` for everything.
  **Parser fix (growth):** a naive "label + next number" captured `10` from "10 Years" so EVERY symbol got 0.10 growth.
  `_parse_compounded_growth` (`:82-119`) now slices the text after "Compounded Sales/Profit Growth", cuts at the next block heading, and prefers
  **"3 Years", then "TTM"** (`_GROWTH_PERIOD_PREFERENCE`, `:54`). Percent fields are stored as RATIOS (`is_pct=True` divides by 100, `:61-70`).
- **Data sources & units:** RATIOS in `screener_cache` (0.24 = 24%), plain ratio for D/E. Readers must call `units.normalize_pct(..., "screener")`.
- **Decisions & why:** ratio scale kept "intentionally — safer option" (docstring `:23-31`) because historical rows and several consumers depend on it.
- **Caveats / known limits:** SSL-EOF history — live fetches from the office network / some ISPs fail with SSL EOF / connection reset
  (`BUILD_TRACKER.md:174,181`: cached growth stayed 0.1 until a fetch succeeded). `ScreenerSource.fetch` has a session breaker: after 2 consecutive
  SSL/EOF/reset failures it skips the remaining symbols (`fundamentals.py:251-301`), and the gap-filler re-injects the last known Screener values from
  `fundamentals_source_values` (`:817-850`). The last live fetch in this DB was 2026-09-30 20:09 (99 ok / 14 not_found / 2 error), i.e. it DID succeed
  once the refresh was re-run (from a network where screener.in is reachable). `not_found` symbols (SME / renamed) are retried every run.
- **Refresh procedure (do this, in order):** (1) `sqlite3 backend/data/portfolio.db ".backup /tmp/pf_backup.db"`; (2) set `SCREENER_API_ENABLED=true` in
  `backend/.env` and restart; (3) from a network that can reach screener.in, `POST /api/screener/refresh` (or call
  `refresh_screener_data(db, skip_fresh=False)` from a script); (4) check the summary (`screener_ok` vs `errors`) and
  `GET /api/screener/status`; (5) rebuild unified (`POST /api/stock/unified/refresh`, async ~30 s); (6) delete the backup.
- **Tests:** `test_screener_parse.py` (offline parse incl. growth regression). `cd backend && .venv/bin/python -c "import tests.test_screener_parse as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]"`.
- **To change it safely:** never change the stored ratio scale without updating `units._RATIO_SOURCES`, `unified_snapshot._s`, `basket_fundamental_aggregates`, `portfolio_fundamentals`.

### Fundamentals chain  (status: live)
- **Purpose:** one reconciled row per symbol in `stock_fundamentals` with per-field provenance.
- **Files:** `backend/app/services/fundamentals.py` (`SOURCES` list ~line 626, `_ratio_pct` :102, `_reconcile` :717, `get_fundamentals` :752,
  `refresh_stale_fundamentals` ~:970), `event_refresh.py`, `units.py`.
- **Endpoints / tables / jobs:** `fundamentals_auto_refresh` (6 h), `fundamentals_startup_warmup`, `nse_universe_fund_seed`, `event_refresh_dirty`, `POST /api/fundamentals/results-calendar/sync`;
  tables `stock_fundamentals`, `fundamentals_source_values`.
- **How it works:** sources sorted by `quality_tier` (lower = better): Screener **1** (`enabled` = the flag), Fincrux **2** (`enabled = False`, site returns HTTP 500),
  Tickertape **3** (`enabled = False`, API 403), Yahoo **4** (`enabled = True`; no ROCE, growth unreliable). Trendlyne (tier 2) and `nse_bse` (tier 1) are stubs, disabled. Sources
  tier >= 3 only run for symbols whose critical fields are still gapped. `_reconcile` picks, PER FIELD, the value from the lowest `quality_tier`
  (ties: higher `confidence_score`); if the spread among available values is > 30% of the picked value it marks the field `source*`, cuts confidence by 0.15 and sets
  `validation_status="disagreement"`. `reconciliation_json` (`{field: "screener"|"yahoo"|"yahoo*"}`) is that provenance map and `source` is the `+`-joined set.
  **`_ratio_pct(value, scale)`** normalises to PERCENT points: `"ratio"` -> x100 (Yahoo `returnOnEquity`, margins, growth), `"percent"` -> as is (Screener / Fincrux numbers),
  `"auto"` -> x100 only when |v| < 1 (values in [1,2] are deliberately left alone after the STLTECH 1.24% -> 124 bug). `_yahoo_dividend_yield_pct` treats |v| <= 1 as a ratio.
  Scheduled jobs set `_YAHOO_ONLY_MODE`, so Screener is only used by the explicit button / weekly Screener job / event refresh.
  TTLs in `refresh_stale_fundamentals`: quarterly fields 90 d, refresh only when never fetched, results-dirty, or > 90 d old; `fundamentals_cache_ttl_seconds` = 24 h (`config.py:25`).
- **Data sources & units:** PERCENT points (except `debt_to_equity` plain ratio). `units.py` is the canonical normaliser.
- **Caveats / known limits:** the brief listed "Yahoo/Tickertape/Screener/Fincrux" as sources — in code only Yahoo is always on; Screener is flag-gated; Tickertape and Fincrux are hard-disabled.
- **Tests:** `test_units.py`, `test_event_refresh.py`. **To change it safely:** add sources via `SOURCES` with a `quality_tier`; anything that changes a scale must be mirrored in `units.py`.

### Unified snapshot build  (status: live)
- **Purpose:** `stock_unified_snapshot` = one row per tracked symbol that every feature reads instead of joining 6+ tables.
- **Files:** `backend/app/services/unified_snapshot.py`, `routers/unified.py` (`POST /api/stock/unified/refresh` async), job `unified_snapshot_nightly` 17:45 IST, also called from `screener_weekly_refresh` and `event_refresh`.
- **How it works (real source priority, `_build_one`):** price = Kite holding price (`kite_last_price`) > `price_cache.price` (`price_source` = `kite`/`price_cache`);
  fundamentals per field = `screener_cache` (when `fetch_status=="ok"`, normalised with `normalize_pct(...,"screener")`) > `stock_fundamentals` (normalised by its `source`);
  `fundamentals_source` = `screener` or the fund row's source; sector = `price_cache.sector`; momentum from `stock_momentum`, re-rating from `rerating_kpi`,
  institutional from `institutional_momentum`, PIE from latest `portfolio_score_snapshots`; trend and fundamental scores computed at build. Symbol set = holdings ∪ watchlist (111 rows on 2026-10-01).
  It also records metric changes via `whats_changed.record_change`.
- **Caveats:** the module docstring says "Kite > NSE bhavcopy > Yahoo" but the code has no bhavcopy step (see E). Because `sector` comes from `price_cache`, a symbol with no `price_cache` row has no sector in the snapshot — that is why `sector_backfill` writes to `price_cache`.
- **Tests:** `test_watchlist_metrics_unified.py`, `test_whats_changed.py`, `test_integration_wiring.py`.
- **To change it safely:** run order matters: rerating (17:30) must precede the snapshot (17:45) because the snapshot copies rerating fields.

### Price refresh and circuit breaker  (status: live)
- **Purpose:** keep `price_cache` warm for holdings + watchlist without blocking requests.
- **Files:** `backend/app/services/yfinance_client.py` (`get_quotes` :612, `refresh_quotes_background` :746, `refresh_tracked_price_cache` :766, `_yf_download_closes` :~996), `snapshot_job.refresh_tracked_prices_job`, `errors.py` (`CircuitBreaker`, `get_breaker`), `config.py:18` (`price_cache_ttl_seconds` = 3600).
- **Endpoints / tables / jobs:** `tracked_price_cache_refresh` (every 15 min 09:00-16:45 IST) + `tracked_price_cache_startup_warmup` (+45 s); table `price_cache`.
- **How it works:** `refresh_tracked_price_cache(db, symbols, max_age_seconds=30*60, batch_size=20)` maps plain symbols to canonical `SYMBOL.NS` via `to_yf_symbol`, finds keys missing or older than 30 min,
  and calls `get_quotes(force_refresh=True)` in batches of 20; a failed batch is logged and skipped (others continue). `get_quotes` never overwrites a price with null
  (`_merge_quote_with_stale_row`) and only stamps `fetched_at` when a network price arrived. API reads use `serve_stale=True` (return the DB row instantly, refresh in a daemon thread).
  **Circuit breaker behaviour:** `get_breaker("yahoo_download", max_failures=3, cooldown_minutes=30)` trips after 3 consecutive non-crumb failures and blocks for 30 min, then half-opens with one probe.
  It guards ONLY the batch `yf.download` paths: `_yf_download_closes` (`yfinance_client.py`), `ohlcv_backfill.yahoo_download_ohlcv`, `sector_backfill._breaker_open` (read-only check), `index_history_refresh` (via `_yf_download_closes`).
  **`get_quotes` / `_fetch_quote` is NOT guarded** by any breaker, so the 15-min price job and the stale-row background refresh keep hitting Yahoo even while the `yahoo_download` breaker is open (and a breaker trip from an OHLCV backfill does not stop price refresh).
- **Caveats:** `.BO`-only rows are never touched by this job (see B). Delisted symbols are suppressed via `_CONFIRMED_DELISTED` (seeded at startup by `seed_delisted_skipset`). A crumb/401 error resets the yfinance session and retries once before counting as a failure.
- **Tests:** `test_price_refresh.py`, `test_stale_while_revalidate_quotes.py`, `test_indian_yahoo_quote_candidates.py`.

### EOD bhavcopy store  (status: live)
- **Purpose:** one NSE bhavcopy CSV per trading day -> `price_ohlc_daily` (momentum reads from DB, not the network).
- **Files:** `services/eod_price_store.py`; job `eod_price_store` 17:00 IST Mon-Fri; manual endpoint: not found in `routers/market.py` (docstring claims `POST /api/market/eod-refresh`; verify).
- **Caveats:** `price_ohlc_daily` max date in the live DB is **2026-08-20** with 2630 rows — it is NOT current (verify whether the job is failing on the NSE download; this table is separate from `ohlcv_daily`). The `nse_bhavcopy` breaker name is used in `errors.py` docs.

### OHLCV backfill  (status: live)
- **Purpose:** fill `ohlcv_daily` for new IPOs and for tracked symbols back to 2021-01-01 (regime/momentum/backtests read it).
- **Files:** `backend/app/services/ohlcv_backfill.py`, `routers/ohlcv_backfill.py` (`_RUN_LOCK`), `backend/data/ohlcv_backfill_state.json`, `tests/test_ohlcv_backfill.py`; job `ohlcv_backfill_weekly`.
- **How it works:** scopes `ipos | tracked_history | all_missing` (`SCOPES`, `:39`). `plan_backfill` is read-only and recomputed from DB state on every run (=> resumable, idempotent):
  per symbol target start = `DEFAULT_TARGET_START` 2021-01-01 (or IPO listing date if later; IPO window `IPO_WINDOW_DAYS = 730`), `ranges` of kind `no_history`, `head` (earliest bar more than
  `HEAD_TOLERANCE_DAYS = 7` after target) or `tail` (latest bar older than `TAIL_STALE_DAYS = 10`; not for `tracked_history`). Download via `yf.download(auto_adjust=False)` in batches of 10
  (`batch_size`), `pause_s` between batches (default 1.0; weekly job 1.5), falling back to the `.BO` twin via `_alt_exchange_symbol`; commit per symbol; insert only dates not already present.
  **Stop rules:** `MAX_CONSEC_ERRORS = 5` (download/DB errors) -> `stopped_early`; `MAX_CONSEC_NO_DATA = 30` (delisted/SME/too-new) -> `stopped_early`. A breaker-open state raises `DownloadError("circuit_breaker_open")` which counts as an error.
  **State file** `backend/data/ohlcv_backfill_state.json`: per symbol `{"no_data_at": "YYYY-MM-DD"}` (skipped for `NO_DATA_RETRY_DAYS = 7`) or `{"yahoo_first_bar": "YYYY-MM-DD"}` (Yahoo has nothing earlier, so the target moves to that date and the symbol is not retried forever).
  **Price convention:** `close` = Yahoo "Close" (split-adjusted, NOT dividend-adjusted); `adjusted_close` = Yahoo "Adj Close" (also dividend-adjusted); `source = "yahoo"`, `corporate_action_adjusted = True` — identical to `market_data._upsert_downloaded`. Unique key `(symbol, trade_date, source)`.
- **Results on 2026-10-01 (verified against the live DB):** `ohlcv_daily` **165,830 -> 283,126 rows** (283,126 confirmed) and **328 -> 551 symbols** (551 confirmed), range 2021-01-01..2026-09-30.
- **Caveats:** many SME/new symbols are permanently `no_data_at` in the state file; that is expected. Weekly job is capped at 60 IPO + 40 tracked symbols per run.
- **To change it safely:** never change the close/adjusted_close mapping without re-auditing `market_data` and momentum/regime readers; keep the lock shared between router and scheduler.

### Sector backfill  (status: live)
- **Purpose:** give every `ohlcv_daily` symbol a sector so sector rotation/ranking coverage isn't limited to tracked symbols.
- **Files:** `services/sector_backfill.py`, `routers/sector_backfill.py`, `tests/test_sector_backfill.py`; job `sector_backfill_nightly` 19:30 IST.
- **How it works:** sector lookup order (same as `sector_rotation`) = `stock_unified_snapshot.sector`, then `price_cache.sector`. `missing_sector_symbols` = OHLCV symbols in neither.
  For each (max 400/run, `pause_s=0.5`): `_yahoo_quote` tries `.NS` then `.BO` via `yfinance_client._fetch_quote_single`; Yahoo sector normalised to the 11 DB labels (`CANON_SECTORS` + `_ALIASES`; unmapped -> reported in `unmapped`).
  `_write`: if any `price_cache` row exists for `SYM.NS/.BO/SYM` fill only empty sector/industry; else CREATE a row — with the real Yahoo price, or (no price) the last `ohlcv_daily.close` with
  `fetched_at = _STALE_TS` (**2000-01-01**) so TTL logic treats it as stale and re-fetches. This "price-safe stub" exists because `get_quotes(serve_stale=True)` returns an existing row as-is; a price-less row would surface a null LTP.
  Stops after `MAX_CONSECUTIVE_FAILURES = 5` empty/failed lookups or when the `yahoo_download` breaker is open; its own `RUN_LOCK`.
- **Results:** sector coverage of OHLCV symbols **37.2% -> 98.9%**, 6 unresolved including `^NSEI` (brief; `coverage_status()` recomputes it live via `GET` on the router). On 2026-10-01 `price_cache` had sector on 579/579 rows and 0 rows with the year-2000 stale stamp (none left as stubs).
- **Caveats:** unresolved symbols will be retried every night (cheap). The index `^NSEI` has no sector by nature — ignore.

### IPO source  (status: live)
- **Purpose:** `ipo_listings` (recent NSE listings) for IPO scanners and OHLCV `ipos` scope.
- **Files:** `services/ipo_fetcher.py`, `tests/test_ipo_fetcher.py`; jobs `ipo_universe_weekly_refresh` (Sun 08:00) + `ipo_startup_warmup`.
- **How it works:** primary NSE `/api/public-past-issues` (listing date + issue price) with cookie warm-up from the NSE homepage, browser headers, `_TIMEOUT=10`, `_MAX_ATTEMPTS=3`, `_LOOKBACK_DAYS=730`;
  secondary `nsearchives.../EQUITY_L.csv` (symbol, name, listing date only). On total failure existing rows are kept, never wiped.
- **Caveats:** the old `/api/allIpo` returns 404 (kept as `_NSE_LEGACY_ALL_IPO` for notes only) — `BUILD_TRACKER.md:181` says `ipo_listings` was empty before this fix; now 439 rows.

### NIFTY index history refresh  (status: live)
- **Purpose:** keep `^NSEI` daily closes current for the regime detector and basket charts.
- **Files:** `services/index_history_refresh.py`, `tests/test_index_history_refresh.py`; job `nifty_history_refresh` 08:15 IST Mon-Fri.
- **How it works:** `refresh_nifty_history(db, symbol="^NSEI")` tops up `index_history_cache` rows for `DAILY_RANGE_KEYS = ("1Y","6M","3M","1M")` (`regime_detector.py:99`) with only the missing recent daily candles via `_yf_download_closes` (breaker + crumb reset respected) and falls back to `_fetch_history_points`. Never raises; returns `{status, rows_added, latest_bar}`.

### Event-driven refresh  (status: live)
- **Purpose:** after results are published, refresh only the affected symbols end-to-end (price-only changes do not trigger this).
- **Files:** `services/event_refresh.py`, `services/results_calendar.py`, `routers/event_refresh.py`, `tests/test_event_refresh.py`; jobs `results_calendar_morning/evening` + `event_refresh_dirty`.
- **How it works:** `results_calendar` reads NSE `/api/event-calendar`, parses "Financial Results" board meetings to a quarter label, sets `needs_refresh=True` when meeting date <= today. `refresh_dirty_symbols(max_symbols=25)` per symbol:
  fundamentals -> screener (skipped when the flag is off) -> rerating -> unified rebuild -> `clear_dirty` ONLY if unified succeeded; each step individually guarded. A module lock (`try_acquire_run_lock`) prevents API/scheduler overlap. `classify_update` / `PRICE_ONLY_FIELDS` define what is "price only".

### Corporate actions  (status: live)
- **Purpose:** splits/bonuses/dividends for FIFO tradebook, realized P&L, tax report and canon score.
- **Files:** `services/corporate_actions.py` (yfinance-based, `resolve_symbol_alias` via `symbol_aliases`), consumers `tradebook.py`, `tax_report.py`, `realized_pnl_report.py`, `canon_score.py`, `market_data.py`. Table `corporate_actions` (808 rows). See `03_portfolio_money.md` for how the consumers apply them.
- **Caveats:** no scheduled job refreshes corporate actions (grep of `snapshot_job.py` finds none) — refresh is on-demand. `symbol_aliases` is empty.

### Shareholding adapters  (status: live; BSE PDF adapter blocked)
- **Purpose:** quarterly promoter/FII/DII/MF/public/pledged % per symbol into `shareholding_history` -> `institutional_momentum`.
- **Files:** `backend/app/services/shareholding/` — `service.py`, `nse_xbrl_adapter.py`, `nse_adapter.py` (NSE + BSE JSON), `bse_pdf_adapter.py`, `tickertape_adapter.py`, `screener_adapter.py`, `normalizer.py`, `models.py`; tests `test_nse_xbrl_adapter.py`, `test_bse_pdf_adapter.py`.
- **How it works:** `service._ADAPTERS` order and `_SOURCE_PRIORITY` (`service.py:37-56`; lower wins per quarter): **`nse_xbrl` 0 > `nse` 1 > `bse_pdf` 2 > `bse` 3 > `tickertape` 4 > `screener` 5**; `_BASE_CONFIDENCE` 0.92 / 0.85 / 0.70 / 0.7 / 0.65 / 0.55. Rows are normalised, reconciled per quarter by priority, persisted one row per (`symbol`,`quarter`,`source`), and parse failures go to `data_audit_log`. Refresh job `refresh_stale_shareholding` (Sun 09:00 IST, 90-day TTL so only genuinely stale symbols refetch).
  **`NseXbrlAdapter`:** calls `https://www.nseindia.com/api/corporate-share-holdings-master` (fallbacks: `corporate-shareholdings-master`, `...-pattern-recent`), then downloads/parses the SEBI SHP XBRL (fractions 0-1 -> percent). It warms Akamai cookies by GETting the SHP page `.../companies-listing/corporate-filings-shareholding-pattern` first (the NSE home page often 403s; SHP page is reliable). Request headers send **`Accept-Encoding: gzip, deflate` only — no `br`** (some httpx builds leave brotli undecoded -> garbage JSON). `_TIMEOUT=10`, `_MAX_ATTEMPTS=3`, 403/429 treated as "blocked" (stop).
  **`BsePdfAdapter`:** BSE shareholding PDF parser; BSE's WAF returns 403/429 — the adapter warms a cookie session, caps at 3 attempts, stops immediately on 403/429 (`stop_status`). Per the brief it is **blocked by the BSE WAF (HTTP 403) as of 2026-10-01**; I did not re-probe the network, so treat that as reported, not verified here. Net effect: with `nse_xbrl` working, `bse_pdf` is only a fallback that currently yields nothing.
  `screener_adapter` is additionally gated by `SCREENER_API_ENABLED` (`screener_adapter.py:35-38`).
- **Caveats:** the `nse_xbrl_adapter.py` module docstring still says "intentionally not registered in service.py yet" — stale; it IS registered (`service.py:37-38`). Live XBRL depends on NSE anti-bot behaviour and may need cookie/header tweaks again.

### Telegram notifier  (status: built, disabled until configured)
- **Purpose:** batched, review-only push of new high/warn signal alerts, portfolio alerts and a morning digest to a Telegram chat.
- **Files:** `services/telegram_notifier.py`, `routers/telegram_alerts.py` (prefix `/api/telegram-alerts`: `GET /status`, `POST /notify`, `POST /test`; registered `main.py:293`), `tests/test_telegram_notifier.py`; jobs `telegram_alerts_notify` 18:00 IST and `telegram_morning_digest` 08:50 IST.
- **How it works:** config is read straight from `os.environ` (not pydantic settings): `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_ALERTS_ENABLED` (default true; master off switch), `TELEGRAM_APP_URL` (default `http://127.0.0.1:5173`), `TELEGRAM_MAX_MESSAGES` (default 10 per run, extra are "deferred"), `TELEGRAM_STATE_PATH` (override). `is_configured()` needs token AND chat id AND flag. **Env loading note:** pydantic `Settings` reads `.env` but does not export to `os.environ`, so `main.py:18-20` calls `load_dotenv(backend/.env, override=False)` at import (absolute path, real env wins) — without that the notifier would silently see nothing.
  Message building: signal alerts (severity warn/high, last 48 h, `SIGNAL_LOOKBACK_HOURS`), portfolio alerts (`high`, or `warn` of type `trade_plan_stop/target`, deduped per ISO week bucket), optional digest once/day (top momentum movers |delta| >= 5 + day P&L). MarkdownV2 via `escape_md`, hard caps `MAX_TEXT_LEN = 3800`, `MAX_ITEMS_PER_MESSAGE = 12`.
  **Dedupe/state:** `backend/data/telegram_state.json` (`{"sent": {key: iso_ts}, "last_run": ...}`, keys `sig:<dedupe_key>`, `pf:<type>:<sym>:<YYYY-Www>`, `digest:<date>`), pruned after `STATE_TTL_DAYS = 14`, atomic write via tmp+rename; keys are written only after a successful send and sending stops at the first failure so unsent keys retry next run. `send_message` retries up to `MAX_ATTEMPTS = 3` (429 honoured up to 30 s; other 4xx permanent). **The token is never logged or returned**: `_scrub` strips it from errors, `status()` only returns masked values.
  **`POST /api/telegram-alerts/notify` defaults to `dry_run=true`** (`routers/telegram_alerts.py:27`) — it previews without sending or writing state; pass `dry_run=false` to send.
- **Status today:** `telegram_state.json` does not exist yet and there was no Telegram config checked in; jobs are no-ops until the env vars are set (note the job log line "telegram alerts notify" with `configured: False`).
- **To change it safely:** keep sends out of request paths; keep `_scrub` on every error string; if you add alert types, decide their dedupe key explicitly.

### Env loading (summary)
`backend/.env` -> pydantic `Settings` (`config.py:11`, `env_file=".env"`, relative to CWD — start the backend from `backend/`, which `start.sh` and `start_backend.sh` do) and `load_dotenv` for raw `os.getenv` consumers (Telegram). `.env.example` documents the keys.

---

## D. Operations runbook

### Start / stop
- `./start.sh` (repo root): kills anything on :8000/:5173, then runs two auto-restart loops — backend `cd backend && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` and frontend `npm run dev`; Ctrl+C stops the foreground script (the background loops are children of it).
- `backend/start_backend.sh`: backend only, `--host 0.0.0.0 --port 8000` (LAN-visible — note the difference from `start.sh`'s 127.0.0.1), no restart loop.
- Neither script uses `--reload`: **the backend does NOT auto-reload.** After any Python change (routes, services, models, scheduler) restart it: `lsof -ti:8000 | xargs kill` (under `start.sh` the loop relaunches it after 3 s; otherwise rerun `start_backend.sh`). New tables/columns appear only after this restart (`init_db`), and scheduler changes only take effect on restart. The frontend (vite dev) hot-reloads by itself.
- After a restart the startup warm-ups fire at +30 s performance cache, +45 s prices, +90 s fundamentals gaps, +120 s IPO, +150 s basket cache.

### Run a safe data refresh
1. Backup: `sqlite3 backend/data/portfolio.db ".backup /tmp/pf_backup.db"` (use `.backup`, not `cp`, because the DB is in WAL mode with live `-wal`/`-shm` files).
2. Experiments that persist data: point a script at the COPY or accept the risk; read-only inspection: open with `file:backend/data/portfolio.db?mode=ro` (`uri=True`).
3. Run the refresh: scripted (`run_backfill(db, scope=..., max_symbols=..., pause_s=...)`, `backfill_sectors(db, max_symbols=400)`, `refresh_screener_data(db, skip_fresh=False)`) or via the authenticated endpoints (`/api/ohlcv-backfill/{status,plan,run,job}`, `/api/sector-backfill/{status,run}`, `/api/screener/refresh`, `/api/stock/unified/refresh`). Don't run two writers of the same kind at once (the backfill locks enforce this for OHLCV and sector).
4. Verify: row/symbol counts (e.g. `ohlcv_daily` 283,126 / 551), `coverage_status()`, `GET /api/screener/status`, then rebuild unified.
5. Delete backups (see hygiene).

### Validation checklist used on 2026-10-01
1. **40+ GET endpoints via FastAPI `TestClient`** with a token from `create_access_token(sub=...)` (`backend/app/auth_util.py:30`) in the `Authorization: Bearer` header (the app has auth middleware, `auth_middleware.py`); all must return 200 (no 401/500).
2. **Test modules:** the brief says 45; `ls backend/tests` now shows **49** `test_*.py` modules (+ `fixtures_pie.py`). Run each as in the README (`python -c "import tests.test_x as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]"`); `growth_pillars`/`basket_health` via `python -m unittest`.
3. **Frontend:** `cd frontend && npx tsc --noEmit` — baseline is **20 pre-existing errors** (the count must not go up), then `npm run build` (vite) must succeed.
4. Spot-check the data numbers above (counts of `ohlcv_daily`, sector coverage, `screener_cache` statuses).

### Backup hygiene
- Delete your `.backup` copies from `/tmp` after use (they are GB-sized). When this doc was written `/tmp` still contained `pf_l1.db-shm` and `pf_l1.db-wal` leftovers (no matching `.db`) — harmless orphans of a previous test copy; remove them.
- Never commit `backend/data/portfolio.db*`; `backend/data/ohlcv_backfill_state.json` and `telegram_state.json` are small state files you may keep but should not be deleted casually (deleting the OHLCV state makes the next run retry every known-empty symbol).
- `backend/data/portfolio.db-wal` was ~48 MB at 02:28 — normal for WAL; `sqlite_light_maintenance` runs daily.

---

## E. Discrepancies found (code vs brief / vs its own comments)
1. **Fundamentals sources:** brief lists Yahoo/Tickertape/Screener/Fincrux; in code Tickertape (`fundamentals.py` ~line 351, `enabled=False`, API 403) and Fincrux (`:481`, `enabled=False`, HTTP 500) are disabled; Screener is gated by `SCREENER_API_ENABLED`. Only Yahoo is unconditionally active.
2. **Extra job not in brief:** `telegram_morning_digest` (08:50 IST, `snapshot_job.py:620`). Also `kpi_basket_cache_eod_force_refresh` (17:15) collides with the last `event_refresh_dirty` slot.
3. **Stale comments in `snapshot_job.py`:** `_screener_refresh_in_session` docstring says "Sunday 08:00 IST" (real 08:30, `:103`); the `nse_universe_fund_seed` comment says "Saturday 03:00 UTC = 08:30 IST" (real trigger is Sat 21:30 UTC = Sun 03:00 IST, `:459,465`); the `results_calendar` comment mentions a "next 6-hr fundamentals job" while the event-driven job now handles it.
4. **`nse_xbrl_adapter.py` docstring** says it is not registered in `service.py`; it is (priority 0).
5. **`unified_snapshot.py` docstring** lists "NSE bhavcopy" in the price priority; code only uses Kite > `price_cache`.
6. **Test module count:** brief 45, repo has 49 `test_*.py` (plus `fixtures_pie.py`).
7. **`price_ohlc_daily`** stops at 2026-08-20 (2630 rows) — the 17:00 `eod_price_store` job appears not to have succeeded for ~6 weeks (needs investigation; nothing in this doc's pipelines depends on it, but momentum docs may assume it is current).
8. **`price_cache` `.BO` rows:** 37 exist (34 duplicates of `.NS`, 3 `.BO`-only); the brief calls them dead duplicates + orphans — confirmed. No year-2000 stub rows remain.
9. **Not yet in DB:** `guidance_items` / `thesis_notes` tables (created on next restart). `telegram_state.json` absent. `analytics_snapshots`, `feature_store`, `signal_history`, `signal_alerts`, `symbol_aliases` are empty and (except alerts) have no writer.
10. **Unverified (taken from the brief, no network probe done):** BSE PDF WAF 403 today; sector coverage 37.2% -> 98.9% and "6 unresolved incl ^NSEI" (code confirms the mechanism; only `price_cache` 579/579 sector was measured).
11. **Wired by W-5, verify:** nothing from this doc was missing at write time (routers `main.py:251-294` incl. `ohlcv_backfill`, `sector_backfill`, `telegram_alerts`, `earnings_thesis`; all six model modules in `init_db`; jobs #22-26 in `snapshot_job.py`) — but other agents were editing these files concurrently, so re-grep `add_job` / `include_router` before relying on line numbers.
