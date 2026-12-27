> **Next session: start with [`next-steps/README.md`](next-steps/README.md)** (open tasks, ground rules, commands).

# Simplification Audit (2026-12-18)

A read-only audit of the whole app (backend + frontend, ~100k lines) to find duplicated logic, inconsistent formulas, low-value features and dead code. **Nothing has been implemented yet** — this is the to-do reference.

Legend: ✅ = verified by hand against the code; others are findings from automated code sweeps (re-check before acting).

---

## TL;DR

- Analyze page: **13 tabs**, 6 of which are the same "filtered watchlist" screen.
- **~8 overlapping stock scores** built from the same inputs.
- **~29 scheduled jobs**, 4 daily-portfolio-value tables, 3 daily-price (OHLC) tables.
- Small helpers copy-pasted 4–44 times.
- **Biggest risk: the same number is computed differently on different screens.**

---

## 1. Real bugs — same number, different formulas (fix first)

| What | Problem | Status |
|---|---|---|
| **Portfolio PE** | Home summary uses arithmetic weighted PE (`backend/app/services/portfolio.py:301` via `_weighted`); Fundamentals panel uses harmonic PE (`portfolio_fundamentals.py:66`). Harmonic is correct for a portfolio. | ✅ |
| **Realized P&L** | Three separate FIFO engines: `tradebook.py:184` (`_fifo_core`), `realized_pnl_report.py:103`, `tax_report.py:172`. Tax report vs realized-P&L screen can disagree. | ✅ |
| **Percentile ranks** | 4 definitions: `momentum._percentile_rank` (idx/(n-1), no ties), `fundamental_score._pct_rank_in_group` ((below+0.5·equal)/n), `sector_ranking._percentile_and_rank` (fraction ≤ self), `basket_reshuffle._pct_rank` (pandas). | |
| **52-week high/low** | Close-based (momentum.py:229, yfinance_client.py:1296, regime_detector) vs high/low-based (trend_template_scanner). `252` hard-coded in most places. | |
| **N-day returns** | `yfinance_client._pct_return` (:1188, percent, base `iloc[-(N+1)]`) vs `momentum._pct_return_from_current` (:273, fraction, base `refs.iloc[-lookback]` vs live price) vs `regime_detector._pct_return` vs `sector_rotation._ret_at`. May coincide in practice — risk, not proven bug. | ⚠️ partially |
| **Day P&L / sector weights in alerts** | `portfolio_alerts.py:142-240` re-aggregates holdings itself; sector weights computed in 4 places (portfolio.py, portfolio_optimizer.py:759, basket_fundamental_aggregates.py:206, portfolio_alerts.py:256). | |
| **Two different "beta"** | `portfolio.py:235` value-weighted Yahoo beta vs `portfolio_risk_metrics.py:180` regression beta. Label them distinctly. | |
| **Formulas living in the frontend** | `lib/momentumModes.ts` (Short momentum re-scored client-side), `lib/decisionSignal.ts` + local `decisionSignal()` in CustomWatchlistPanel.tsx:170, `lib/portfolioWtd.ts` (WTD with a `MAX_SANE_WTD_PCT` guard), `lib/lifecycle.ts` (mirrors `rerating_service._lifecycle_coords`). Tooltip strings hard-code pillar weights (CustomWatchlistPanel.tsx:459-478). Telegram/PDF/alerts can't see these values. | |
| **No tests** | for `performance.py`, `nav_daily.py`, `compute_summary` — the most important numbers. | |

---

## 2. Too many things for the user

1. **Analyze — 13 tabs** (`frontend/src/pages/AnalyzePage.tsx:38-51`). Breakout, IPO Trading, IPO U-Turn, Recovery Rally, Trend Template, Turnaround are all "watchlist filtered by rules", each with its own table/fetch code (~2.9k lines). → **One Screener with preset chips** on a shared `ScannerShell`. Fold Exit Planner + Earnings Thesis into Intelligence Engine. Target ~5 tabs.
2. **~8 overlapping scores**: Fundamental Score, Canon Score, Piotroski, Multibagger legacy, NMS-MB, Growth Visibility, MPS, Rerating (FRGS/EGR/NMS).
   - Legacy multibagger weights are a verbatim copy: `multibagger_service.py:34` == `growth_pillars.py:19`. ✅ Pillar functions also copy-pasted (multibagger_service.py:105-170 vs growth_pillars.py:87-170); `tier_from_score` duplicated.
   - Canon Score (1,047 lines) is mostly a re-skin: Piotroski (from quality_scores), stage_trend (duplicates trend_template_scanner), growth_momentum (0.6·momentum + 0.4·growth visibility).
   - "NMS" means two things (Narrative Momentum vs Next Multibagger) — rename one.
   - → Show **one Fundamental score + one Momentum score + one signal**; everything else behind "details". One generic `ScorePopover` instead of KpiPopover / FundScorePopover / ScoreExplainPopover / MomentumScorePopover.
3. **17 placeholder `soon: true` tabs** in `WatchlistSectionNav.tsx` rendering nothing. ✅ Delete.
4. **Three alert panels on Home** (WhatsChanged, DailyDelta, PortfolioAlerts) and **four backend alert producers** (portfolio_alerts, signal_alerts, whats_changed, telegram_notifier). → One `Alert` model + one severity table; Telegram is just a sink; fold `whats_changed` into `signal_alerts._from_metric_changes`.
5. **Home vs Watchlist "Portfolio" section** duplicate KPIs, accounts, indices, holdings.
6. Technicals / Valuation / Portfolio views = same `WatchlistHoldingsTable` with different columns (WatchlistPage.tsx:264/301/334).
7. Two PDF paths: frontend `generatePortfolioReportPdf.ts` (html2canvas) and backend `report_pdf.py`. Pick one.

---

## 3. Backend duplication

### Data sources
- **Yahoo via 4 code paths**: yfinance_client, market_data._download_daily, ohlcv_backfill (own breaker), direct `yf.Ticker` in corporate_actions / financials_ingest / quality_scores:472 / fundamentals:614 / errors.py:176.
- **Fundamentals: 5 fetchers / 4 storage layers**: `stock_fundamentals`, `screener_cache`, `stock_unified_snapshot`, plus pe/peg/beta/roe columns in `price_cache` (wiki itself marks those legacy).
- **OHLC: 3 tables**: `ohlcv_daily` (main, ~12 consumers), `price_ohlc_daily` (only read by ipo_uturn + market router), `index_history_cache`.
- **Shareholding: 7 adapters** (bse_pdf 895 lines, nse_xbrl 618, official_filings 473, tickertape, screener, nse, bse). NSE official + Screener fallback likely enough; dropping PDF adapters removes pdfplumber / pdfminer.six / pypdfium2.

### Daily portfolio value — 4 tables
`portfolio_snapshots`, `portfolio_value_daily`, `portfolio_nav_daily`, `holdings_snapshot_daily`. `performance.py` has 4 series builders (trades / holdings MTM / snapshots / NAV) merged at :1139-1268. → Fold `portfolio_value_daily` into `portfolio_nav_daily` (note: still read by performance.py — migrate, don't just drop); keep holdings_snapshot; NAV + live tail as the single series.

### Scheduled jobs (~29, all in `snapshot_job.py:326-716`, one ~370-line function)
- EOD chain staggered by clock: eod_price_store 17:00 → rerating_kpis_eod 17:30 → unified_snapshot 17:45 → signal_alerts 17:55 → telegram 18:00 → sector_backfill 19:30. A late job means stale data downstream. → **One ordered `eod_pipeline` job.**
- Fundamentals refreshed by 5 jobs; prices by 3 (tracked_price 15m, momentum 15m, fundamentals 6h).
- Kite sync every **1 minute** (`config.py:71`) *and* daily. → 5 min, market hours only.

### Duplicated helpers
- `.replace(".NS", "")` inlined **44 times** ✅; plus `plain or f"{plain}.NS"` double lookups (price_cache keyed by Yahoo form, others by plain form). Also `normalize_symbol` / `_normalize_symbol` / `_clean_symbol` variants.
- `_safe_float` / `_f` / `_parse_number` ×~6; `_clamp` ×6 (with different defaults); `_safe_div` ×2; `_utcnow` ×3; 16 ad-hoc IST/ZoneInfo usages.
- SMA ×4 (canon_score:195, regime_detector:232, sector_rotation:159, trend_template_scanner:161 — only one rejects bad values); EMA ×3; RSI uses simple mean, not Wilder (differs from charting tools).
- `_resolve_account_ids` duplicated (portfolio.py:31, realized_pnl_report.py:41).
- `portfolio_fundamentals.py` and `basket_fundamental_aggregates.py` share copy-pasted `_plain/_iso/_extract_*/_metric_block`.
- Frontend: ~25 local `fmt*` formatters instead of `lib/format.ts`; 106 inline `toFixed`; 11 hand-rolled modal overlays instead of `GlassModal`; 4 table implementations (HoldingsTable, WatchlistHoldingsTable, WatchlistCardList, ui/DataTable); `watchlistMetrics` query duplicated in 5+ components (react-query exists — add shared hooks).

### Config sprawl
Weights, tier cutoffs, PE/PEG/ROE bands (three notions of "cheap": multibagger 12/20/35, canon 15/25/40, fundamental = percentile), and cache TTLs scattered across files. → `scoring_config.py` + all TTLs in `config.py`.

### Dependencies
`requirements.txt` is a full `pip freeze` (~70 pkgs). Direct-unused: PyYAML, peewee/pytz/curl_cffi (transitive only). `requests` used in 1 file (ipo_fetcher) vs httpx in 18.

---

## 4. Dead / low-value code

| Item | Status |
|---|---|
| `frontend/src/components/MomentumScorePopover.tsx` (302 lines) — orphan; the used one is a different same-named component in `KpiPopover.tsx:647` | ✅ |
| `frontend/src/components/GlowTile.tsx` — only mentioned in a comment | ✅ |
| `analytics_snapshots` table (only in models.py/db.py) | ✅ |
| 9 unused API client methods: basketPerformance, deliveryMetric, fundamentals, fundamentalsForSymbol, momentum, portfolioOptimizerScoreHistory, portfolioOptimizerTransitions, screenerRefreshStatus, triggerReratingRefresh | re-check |
| Unused functions: `multibagger_service._research_symbols`, `growth_pillars.legacy_institutional_for_multibagger`, `momentum._normalize`, `institutional_momentum.get_institutional_rows`, alias `compute_legacy_multibagger_score` | re-check |
| `exit_logic._eval_cash_conversion` (:480) always returns None but is wired in | |
| Regime-tilted momentum weights (momentum.py:163-200) — off by default, ~100 dormant lines | |
| `recommendation_log` router/table — no frontend consumer | |
| Duplicate routes: sector_rotation `""` and `"/"`; multibagger `/universe/status` and `/universe-status`; momentum at both `/api/portfolio/momentum/{symbol}` and `/api/momentum/{symbol}` | |
| Endpoints with no frontend caller (may be admin/curl): watchlist health delisted/cleanup, stock/unified/refresh(+status), audit/events, data-quality/summary, maintenance/sqlite | |
| 9 one-off `backend/scripts/backtest_*.py` — archive | |

**Not dead (corrected):** `feature_store` (used by exit_logic.py), `portfolio_value_daily` (read by performance.py).

---

## 5. Implementation plan

| Phase | Work | Effort |
|---|---|---|
| **1. Quick wins** | Delete dead code + 17 placeholder tabs. Add shared `symbols.py`, `numeric.py`, `timeutil.py` (backend) and use `lib/format.ts` everywhere (frontend). Remove legacy multibagger weights/pillar copies. | Low |
| **2. Fix the numbers** | `compute_summary` as single source for portfolio numbers (harmonic PE). One FIFO engine in tradebook feeding realized P&L + tax. One shared module: percentile (average ties), 52w high/low, pct_return, SMA/EMA, Wilder RSI. Move Short momentum / decision signal / WTD / lifecycle to backend. Add tests for performance, nav_daily, compute_summary. | Medium |
| **3. Simplify the UI** | 6 scanners → 1 Screener with presets. 1–2 scores per stock + details. One alerts feed. Analyze 13 → ~5 tabs. Merge Home vs Watchlist-Portfolio overlap. Shared ScorePopover / GlassModal / DataTable. | Medium |
| **4. Backend cleanup** | One ordered EOD pipeline job. Single OHLC table. Merge daily-value tables. Cut shareholding adapters to 2–3. Central `scoring_config.py` + TTLs in config. Prune requirements.txt. | Medium–High |

**Recommendation:** pause new features from `new ideas/` until Phases 1–2 are done, otherwise the duplication keeps growing.

---

## Progress log

### 2026-12-18 — Phase 1 (quick wins) done
- Frontend: removed 17 placeholder "soon" nav items, the empty Updates and Relative Performance sections, `WatchlistPlaceholderPanel`, orphan `MomentumScorePopover.tsx`, `GlowTile.tsx` + `lib/glow.ts`, and 9 unused `api.*` client methods. Report menu now defaults to Summary. **Analyze page untouched — all 13 tracking tabs kept.**
- Backend: new `app/services/symbols.py` (`plain_symbol`, `yf_symbol`) — replaced 43 inline `.replace(".NS", "")` chains, 13 private `_plain` copies, and made `yfinance_client.to_yf_symbol/from_yf_symbol` delegate to it. Tests in `tests/test_symbols.py`.
- Multibagger: dropped duplicate weights/pillar functions/`tier_from_score` in `multibagger_service.py`; sub-score breakdown now derived from the same normalized pillars as the total (fixes breakdown ≠ total) via `growth_pillars.legacy_multibagger_sub_scores`.
- Bug fix found on the way: `routers/fundamentals.py` was missing `from sqlalchemy import select` (results-calendar/status endpoint always crashed).
- Verification: backend 486 passed (1 pre-existing failure `test_signal_timeline` unchanged), frontend build OK, no new TS errors (11 pre-existing).
- Safety: most of the app is untracked by git. Full snapshots incl. untracked files are stored as refs `refs/backups/phase1-mid` and `refs/backups/phase1-done` (`git checkout <ref> -- <path>` to restore a file).

### 2026-12-18 — Phase 2a: one portfolio PE rule ✅
- Decision (user): **harmonic PE, skip only PE ≤ 0, no outlier cap**, per-stock data = unified snapshot first.
- New `app/services/portfolio_math.py` (`harmonic_pe`, `weighted_mean`, `load_stock_metrics`, `pick_metrics`) used by Home summary (`portfolio.compute_summary`), Fundamentals panel, and KPI baskets. Removed the 100 / 150 PE outlier caps and the `pe_outliers` / `excluded_outliers` fields (backend + frontend types/panels). Home PE tooltip updated.
- Result on real holdings: Home PE was 71.4 vs panel 57.7 → both now **62.8**; weighted ROE also identical (18.42).

### 2026-12-18 — Phase 2b: one FIFO engine ✅
- `tradebook.match_fifo` is now the only lot matcher; `_fifo_core`, `realized_pnl_report.fifo_closed_lots`, `tax_report.fifo_closed_lots` are thin wrappers. `is_long_term` lives in tradebook (Indian rule: long iff held > 12 calendar months) — the realized-P&L screen previously used ≥365 days and could disagree with the tax report on exact anniversaries.
- Removed duplicate `_resolve_account_ids` in realized_pnl_report.
- Verified: realized / tradebook / tax outputs on the real 1,482-trade ledger are **byte-identical** before vs after (₹25,904.15 realized, 961 closed lots).
- Backups: `refs/backups/phase2a-before`, `refs/backups/phase2b-before`, `refs/backups/phase2b-done`.

### 2026-12-18 — Phase 2c: shared price math ✅
- New `app/services/price_math.py`: `sma`, `ema_series`, `pct_return`, `percentile_ranks`, `rsi_wilder` (tests: `tests/test_price_math.py`).
- Pure merges (no output change on real data — 297k OHLCV bars have no null/zero closes): 4 SMA copies (canon_score, regime_detector, sector_rotation, trend_template_scanner), 2 EMA copies (ipo_uturn, trend_template_scanner), 2 return copies (regime_detector, yfinance_client). N-day returns were found to be *consistent* (both "N completed sessions back"), not a bug.
- **Bug fixed — momentum ties:** `ema_alignment` has only 4 values, so all 103 stocks tied and got ranks spread by list order (up to 19.6 rank pts). Now tie-aware. Composite impact ≤0.41 pts; SRF and GVT&D (50.1–50.2) drop Neutral→Weak.
- **RSI → Wilder** (user decision; matches Kite/TradingView). Avg 6.4 pts different; 20 stocks change overbought/oversold colour; AZAD, DATAPATTNS, EICHERMOT, MTARTECH no longer blocked by the RSI<75 Strong-Buy gate. Values update on the next momentum refresh.
- Momentum EMAs (alignment, EMA-220/EMA-50 stop-loss anchors) now SMA-seeded like charts: EMA-50 unchanged; EMA-220 avg 0.08% (ATLANTAELE 3.2%, short history).
- **Kept different on purpose (documented, not changed):** 52-week high uses daily *highs* in the Trend Template scanner (Minervini convention) and *closes* in momentum; fundamental_score / sector_ranking / basket percentiles were already tie-aware and use scales suited to their screens. `basket_reshuffle` backtest EMAs left on pandas to keep historical basket charts stable.
- Backups: `refs/backups/phase2c-before`, `refs/backups/phase2c-done`.

### 2026-12-18 — Phase 2d: tests for the core numbers ✅
- `tests/test_portfolio_summary.py` (Home KPIs: totals, day P&L, sector %, multi-account merge, harmonic PE == Fundamentals panel, missing-price handling) and `tests/test_nav_performance.py` (value-weighted session return, trade replay, NAV compounding from 100, weekend bridging, idempotent rewrite, >12% sanity cap, broken-chain detection). All offline (network stubbed).

### 2026-12-18 — Phase 3: screen de-duplication ✅ (no tracking page removed)
- **3a Scanner parts:** `components/scanner/ScannerParts.tsx` (Sparkline, DistBar, StopRiskBar, stopRiskMeta) shared by Breakout (StrategyScanner), IPO Trading, Recovery Rally (NearLowScanner) and IPO U-Turn; `fmtShortDate` added to `lib/format.ts`. All four Analyze tabs re-checked by screenshot.
- **3b Home "Updates" card:** Daily delta, What's changed and Portfolio alerts are now tabs inside one `HomeUpdatesCard` (Alerts / Since yesterday / After results, with counts; last tab remembered). The three panels still exist and export their hooks (`useDailyDelta`, `useWhatsChanged`, `usePortfolioAlerts`) plus an `embedded` mode.
- **3c Watchlist Compact / Full toggle:** `CustomWatchlistPanel` desktop table defaults to **Compact** (Stock, LTP, Day %, 1M, 3M, RSI, Fund. score, Momentum, Decision signal, Note, Action — 11 columns). **Full** shows all 26 columns as before. Choice is saved in localStorage `watchlist-table-view`. Nothing removed; mobile card list unchanged.
- Observation (not fixed): Home "Since yesterday" compared Oct 6 → Dec 18, which suggests a gap in stored momentum history.
- Backups: `refs/backups/phase3a-done`, `refs/backups/phase3-done`.

### 2026-12-18 — Smooth restart process + numeric helpers ✅
- **Restart process:** `./restart_backend.sh` (add `--backup` to snapshot the DB into `backend/data/backups/` first). It checks the new code imports cleanly (if not, the old backend keeps running), stops uvicorn gracefully, and lets the supervising loop bring it back; if nothing is supervising it starts a detached loop (`alphaneuron-backend-loop`, log `/tmp/alpha_backend.log`). Frontend is never touched.
- `start.sh` fixed: its `set -e` made the backend loop exit instead of restarting after a stop (`|| true` added); it now also stops a detached `alphaneuron-backend-loop` so the two never fight over port 8000.
- First restart onto the new code: pre-restart DB copy at `/tmp/alpha_db_backups/portfolio_pre_restart_20261218.db`. Home PE now 62.8 live. The usual startup clean-up removed old `stock_momentum` rows for symbols that are in neither holdings nor watchlist (mostly IPO-scanner leftovers); verified no tracked stock lost its row.
- New `app/services/numeric.py` (`safe_float`, `clamp`, `safe_div`) replaces 16 copies (`_safe_float`×4, `_fnum`, `_f`×2, `_num`, `_clamp`×6, `_safe_div`×2). Behaviour kept exactly: flags `reject_nan` / `reject_inf` reproduce each old variant. Tests: `tests/test_numeric.py`.
- `timeutil.py` **dropped on purpose**: only identical one-line `IST = ZoneInfo(...)` constants and 3 one-line `_utcnow()`s — a new module would add more than it removes.
- Backups: `refs/backups/pre-restart`, `refs/backups/restart-scripts`, `refs/backups/numeric-done`.

### 2026-12-18 — Phase 4a/4b/4c: ordered EOD job, Kite cadence, one OHLC table ✅
- **4a:** the 17:00 / 17:30 / 17:45 / 17:55 / 18:00 clock jobs are now one `eod_pipeline` (Mon–Fri 17:00 IST, `misfire_grace_time` 1 h so a briefly sleeping laptop still runs it): rerating KPIs → unified snapshot → signal alerts → Telegram, each step after the previous finishes; a failing step is logged and the rest still run. Last run kept in `snapshot_job.last_eod_pipeline_run`. Test: `tests/test_eod_pipeline.py`.
- **4b:** no change — Kite sync is already market-hours-only (09:20–15:45); 1-minute cadence kept for live P&L.
- **4c:** `price_ohlc_daily` (NSE bhavcopy store) retired. It held **one day (2026-08-20)** — the 17:00 job only fetched "today" and APScheduler dropped runs missed by >1 s, so it silently stored nothing for ~4 months. Worse, `nse_data.get_bhavcopy_series` served that single day as a whole "series" for any range covering it. Now: `ohlcv_daily` is the only daily-bar table; the Yahoo-failure fallback downloads bhavcopy directly (in-memory cache), which works. Removed `eod_price_store.py` (copy at `/tmp/eod_price_store.py.retired` + backup ref), the unused `/api/eod-prices/status|refresh` endpoints and the model. The DB table itself is left in place (not dropped).
- Verified IPO U-Turn scan output identical before/after (187 IPOs, 97 candidates, same stages, 0 changed rows).
- Backups: `refs/backups/phase4a-before`, `phase4a-done`, `phase4c-done`; DB copy `/tmp/alpha_db_backups/pre_4c.db`.

### 2026-12-18 — Phase 4d: one daily portfolio table + frozen-basket bug ✅
- **Bug found — NAV tracked an old portfolio since Aug 20.** Only the 16:00 job wrote the day's holdings snapshot; it stopped succeeding ~Aug 19 (any non-Kite exception in the EOD Kite step aborted it, and APScheduler skipped runs missed by >1 s). NAV gap-fill then copied the Aug-19 basket (19 stocks) forward every day, so NAV %, daily returns and holdings value since Aug 20 were computed on that basket, not the real one (6 stocks now; Dec 17 value ₹6.44 L frozen vs ₹6.25 L real). Kite sync itself was fine (holdings table current).
- **Fixes (forward):** every successful Kite sync on a weekday rewrites today's holdings snapshot from live holdings; the 16:00 job survives Kite errors and has a 4 h misfire window (09:00 reconcile 3 h). Verified today's snapshot = real 6 holdings, basket cost ₹5,51,698 = Home invested. Tests: `test_daily_snapshot_job.py`.
- **History Aug 20 → Dec 17 not rewritten** — the real day-by-day holdings are unknown (tradebook ends Oct 5 and doesn't reconcile with holdings: FIFO open cost ₹10.5 L vs ₹5.5 L held). Can be rebuilt if a full Zerodha Console tradebook for that period is imported.
- **One daily table:** `portfolio_nav_daily` now also stores `invested`; `holdings_snapshot_daily` stores `avg_price` (invested = Σ qty × avg price; carried forward on gap days). Recorded invested copied from `portfolio_value_daily` (90 rows) by an idempotent startup migration. Value chart reads only NAV rows (+ today's live point). Stopped writing `portfolio_value_daily` and `portfolio_snapshots` (stale since Aug 19 / only 2 rows); removed their models, `portfolio_value_daily.py` (copy in `/tmp/…retired`), seed/sync code. **Tables left in the DB untouched.**
- Before/after on a DB copy, all 5 ranges: same dates, identical return index, identical invested; only change is Jun 18–19 value (old stray snapshot ₹6.28 L → NAV ₹7.99 L / ₹8.07 L, matching neighbouring days). Previously the Value chart's invested for Aug→today came from a June snapshot; it is now the carried last-recorded amount, and correct from today on.
- **Also fixed:** the 15-min momentum refresh deleted every untracked `stock_momentum` row (IPO/scanner symbols), which those pages recreated — 98–183 rows per restart and `ObjectDeletedError` on `/watchlist/metrics` mid-request. Now only rows not refreshed for 14 days are removed (`test_momentum_stale_cleanup.py`).
- `restart_backend.sh` now detects a supervising loop from the process tree (a slow startup had made it start a second loop).
- Backups: `refs/backups/phase4d-before`, `phase4d-code`, `phase4d-done`; DB copies `/tmp/alpha_db_backups/pre_4d.db`, `pre_4d_migration.db`.

### 2026-12-18 — Phase 4e/4f: shareholding sources, dependencies ✅
- **4e:** every stored shareholding row (May → today) comes from **NSE XBRL (221 stocks)** or **Screener (266 stocks, multi-quarter)**. Removed the adapters that never produced a row: `nse_adapter.py` (NSE + BSE JSON, hard-disabled), `tickertape_adapter.py` (disabled, 403) and `bse_pdf_adapter.py` (enabled, called for every stock, returned 0 rows — re-tested live on APOLLO/SYRMA/KMEW) + its test. Copies in `/tmp/retired_adapters/`. `official_filings` (filings view) untouched, so the PDF libraries stay. Live: `/api/shareholding/KMEW/refresh` → nse_xbrl+screener, 12 quarters.
- **4f requirements:** dropped only pins nothing imports and nothing else needs: `frozendict` (yfinance vendors its own), `h2` + `hpack` + `hyperframe` (no HTTP/2 use). Kept uvicorn extras and `python-multipart` (tradebook upload). Old file: `/tmp/requirements.before_4f.txt`.
- **`scoring_config.py` dropped on purpose:** the PE/PEG/ROE bands differ per screen by design (multibagger vs canon vs percentile); moving constants into one file wouldn't remove that and would touch many scorers for no behaviour gain.
- **Not done / for later:** rebuilding NAV history Aug 20 → Dec 17 needs a full Zerodha Console tradebook for that period. The retired tables `price_ohlc_daily`, `portfolio_value_daily`, `portfolio_snapshots` are still in the DB (unused) and can be dropped once you're happy.
- Backups: `refs/backups/phase4e-before`, `phase4e-done`, `phase4-done`.

### 2026-12-18 — Tradebook-based history rebuild ✅ applied
- Input: Console tradebook (now in `backend/data/tradebooks/`) (client id = connected Kite account; 3,622 EQ trades, 2026-04-01 → 2026-12-04). **Contains personal financial data — keep it out of git** (excluded from backup refs).
- Validation: live holdings minus net delivery trades (same-day buys/sells netted) never goes negative on any of 143 trade days and reproduces the real 2026-05-21 snapshot exactly. All 1,482 existing trades are in the file with identical trade ids (import adds 2,140, no duplicates). Weighted-average cost ends within 0.3 % of Kite's invested.
- Finding (corrects the 4d note): stored snapshots were right only on the few days the 16:00 job ran (May 21, May 27, Jun 18); from **June 1** most days were a copied stale basket. The production ledger path can't repair history either (it only prices currently-held symbols).
- Script: `backend/scripts/rebuild_history_from_tradebook.py` (`--dry-run` / `--apply`). Dry run on a DB copy: 187 sessions Apr 1 → Dec 17, 87 symbols all priced, no day over the 12 % cap. Dec 17: NAV 156.32 → **131.69**, value ₹6,44,346 → ₹6,25,984, invested → ₹5,53,507. Old value line was far off (e.g. Apr 30 ₹6.67 L vs real ₹2.58 L).
- Approximation: positions held before Apr 1 (19 stocks) are costed at their last close before Apr 1 (affects invested only while they were held).
- Backups: DB `backend/data/backups/portfolio_20261218_before_tradebook_rebuild.db`; ref `refs/backups/pre-tradebook-rebuild`.

- **Applied 15:25 IST:** imported 2,140 trades (1,482 duplicates skipped), rewrote 187 days of holdings snapshots + NAV (both scopes, `return_method = tradebook_rebuild`). Chart inception moved to 2026-04-01 (`portfolio_trusted_nav_start`). Live ALL range: Apr 1 → Dec 17 portfolio +38.1 % vs Nifty +13.1 %. Re-running the dry run reproduces every number (idempotent).
- Dropped the retired tables `price_ohlc_daily` (2,630 rows), `portfolio_value_daily` (240), `portfolio_snapshots` (2) and the now-pointless copy migration. Their data remains in the pre-rebuild DB copy.

#### Process from now on — new tradebooks
1. Console → Reports → Tradebook → Equity → CSV (any range; overlaps fine).
2. Put it in `backend/data/tradebooks/` (git-ignored).
3. `./update_tradebook.sh` (dry run: old vs new NAV) → `./update_tradebook.sh --apply` (validates first, backs up the DB keeping the latest 2, imports, rebuilds from the earliest date covered, restarts the backend).
Adding last FY's tradebook (Apr 2025 – Mar 2026) removes the "pre-Apr cost = Mar-31 close" approximation.

#### ~~Open issue~~ RESOLVED — realized P&L / Tax report with intraday trades
> **Resolved:** `tradebook.match_fifo` now matches a day's sells against THAT day's buys first (`LotMatch.intraday`, speculative income), then older lots — see `tradebook.py` (~L260-320). Realized P&L and the tax report share it. The text below is the original problem statement.
`tradebook.match_fifo` processes a day's trades in id order, so a same-day sell can come before that day's buy: the sell is treated as "pre-tradebook" and the buy stays open forever. Effect now: tradebook summary shows open-lot cost ₹9.25 L vs ₹5.52 L held and an unrealistic XIRR. Buys-first ordering fixes the open lots (₹5.75 L; only ACUTAAS pre-Apr shares differ) but realized P&L then moves ₹26,582 → ₹2,936 because intraday sells match old delivery lots. Correct fix: match same-day buy/sell pairs as intraday (speculative) first, FIFO only the net delivery quantity — verify against Console's Tax P&L statement before changing. Not changed yet.

### Next
- ~~Fix intraday handling in `tradebook.match_fifo`~~ — **done**. Still worth verifying against a Console Tax P&L statement when you upload one.
- Optional: add last FY's tradebook to `backend/data/tradebooks/` and run `./update_tradebook.sh --apply`.
- Remaining frontend de-dup: modal / popover shells, local number formatters.
