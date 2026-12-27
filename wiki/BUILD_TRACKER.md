# Build Tracker — AlphaNeuron feature status

Legend: ✅ Delivered · ⬜ Not started · 🟡 Delivered, data source fallback pending

> **Where to look first.** Shipped features are documented in **[wiki/features/](features/README.md)** — what was built, the files, formulas,
> constants, data sources, decisions and why, caveats, and how to change each one safely. The **status canvas**
> (`wiki/kpi-backlog.canvas.tsx`) lists only what is *not* fully done. This file is the dated delivery log + index.

| Doc | Covers |
|---|---|
| [01_portfolio_intelligence](features/01_portfolio_intelligence.md) | Optimizer, GV/MPS/conviction, recommendation matrix (gates, vetoes, coverage), position ranges, exit logic, decision history, explanations, recommendation log, pie_config |
| [02_scoring_momentum_rerating](features/02_scoring_momentum_rerating.md) | Momentum, sector rank, regime, NMS/EGR/FRGS/Phase, NMS-MB, fundamental score, units, unified snapshot, What's Changed |
| [03_portfolio_money](features/03_portfolio_money.md) | Tradebook FIFO/XIRR, realized P&L, tax report, corporate actions, portfolio fundamentals, portfolio alerts |
| [04_research_scanners](features/04_research_scanners.md) | Trend template, turnaround, IPO U-turn, Canon, quality scores, similar stocks, sector rotation, scenarios, baskets, health, signals, earnings thesis |
| [05_data_pipeline](features/05_data_pipeline.md) | Scheduler table, DB tables, Screener/fundamentals, backfills, IPO source, price refresh, shareholding adapters, Telegram, runbook |
| [06_frontend_map](features/06_frontend_map.md) | Where each feature appears in the UI, components, API helpers, labels, mobile status |
| [07_decisions_and_calibration](features/07_decisions_and_calibration.md) | User decisions and why, GPT review findings, backtest verdict, open issues, change checklist |
| [REVIEWER_BRIEF](REVIEWER_BRIEF.md) | Brief for the GPT logic/formula reviewer (formula map, rules, output format) |

**Rule for future work:** before changing a formula, threshold, job or table, read its entry in `wiki/features/`, update tests, update that entry
(and log the decision in doc 07), bump the score version when scoring logic changes, and re-run the validation checklist in doc 05/07.

---

## Delivery timeline (newest first; details live in wiki/features)

- **2026-10-01 (night) — Documentation + cleanup:** wiki/features/ docs written from the code; status canvas reduced to open items; mobile fixes applied (B1–B7: touch popovers/bottom sheet, dvh modals, collapsing header, watchlist card view below 768px, tables min-width, tab-strip affordance, font/touch-target sweep); wiring of earnings thesis, Telegram (disabled until configured), OHLCV/sector backfill jobs.
- **2026-10-01 — Data correctness:** Screener parser fixed (3Y/TTM growth; was reading "10 Years"), fundamentals `_ratio_pct` fixed, unit normalisation, corporate actions loaded (808 rows), units migration in growth_pillars/exit_logic; Screener refresh + fundamentals refresh + snapshot rebuild + optimizer run.
- **2026-10-01 — GPT review fixes (K1–K6, L1, M1):** FIFO per account; Altman market-cap units; Piotroski gaps; capital-allocation valuation term; ACCUMULATE gates + vetoes + coverage rule; promotion-only one-step clamp; observed-channel renormalisation; exit-logic recalibration boundaries; rerating/turnaround unit bugs; display-only softer labels + advisory note; recommendation_log; institutional backtest rewritten (verdict: 40% not validated).
- **2026-10-01 — Rounds 2–5 (parallel lanes):** decision history, exit logic, score explain, event refresh, position ranges/config, stock deep dive, signal timeline/alerts, portfolio fundamentals, IPO U-turn, Piotroski/Altman, basket aggregates, trend template, turnaround, watchlist health, similar stocks, sector rotation, realized P&L report, tax report, Canon score, portfolio alerts, OHLCV + sector backfill, price refresh job.
- **2026-09-30:** What's Changed, Decision Signal (Phase · Action), tradebook XIRR, growth scenarios, sector ranking, lifecycle scatter, regime detector.
- **Earlier (2026-07 … 2026-08):** original delivered log below.

---


## Data architecture (as of 2026-08-21)

```
TIER 1 — SOURCE CACHES (per-source TTLs)
  screener_cache         ← Screener.in  (7-day TTL, weekly cron)
  stock_fundamentals     ← Yahoo > Screener (blended, 6-hr smart TTL)
  price_cache            ← Kite / Yahoo (live quotes)
  price_ohlc_daily       ← RETIRED 2026-12-18 (dropped; candles now live in ohlcv_daily — see SIMPLIFICATION_AUDIT 4c)
  institutional_momentum ← NSE shareholding filings (quarterly)
  mmi_cache              ← Tickertape MMI (30min, fallback to last valid)

TIER 2 — DOWNSTREAM UNIFIED TABLE (stock_unified_snapshot)
  113 rows · one per symbol · rebuilt nightly 17:45 IST
  All source data merged: price + fundamentals + scores + NMS + PIE

TIER 3 — COMPUTED (derived from source tables)
  stock_momentum         → momentum/trend/delivery scores (15-min scheduler)
  rerating_kpi           → NMS / EGR / FRGS / Phase / Risk (nightly 17:30 IST)
  portfolio_score_snapshots → GV / MPS / conviction (on refresh)
  holding_thesis_states  → thesis health per holding
  portfolio_value_daily  → EOD portfolio ₹ value (4 PM IST only, no backfill)
```

Data toggles: `SCREENER_API_ENABLED=true` in `.env` activates Screener.

---

## ✅ Delivered

### 2026-08-21 — Error handling + self-healing

- **Yahoo 401 crumb expiry fix** — auto-detects `Invalid Crumb`, resets yfinance session, retries silently (no more 50-line ERROR flood)
- **Value chart backfill removed** — `portfolio_value_daily` now records only real EOD snapshots at 4 PM IST; no synthetic history that creates false V-shaped dips
- **Misleading rows deleted** — Jun 18–19 (wrong backfill values) and Aug 20 (10:33 AM intraday snapshot) removed from chart history
- **Deep dive modal theme fix** — `HoldingDeepDive` now uses `GlassModal` so it respects light/dark theme exactly like all other modals
- **TransitionsList crash fix** — renamed to `TransitionsTimeline` in all call-sites; "Can't find variable" error eliminated

### 2026-08-21 — EOD Price Store (price_ohlc_daily)

> **Superseded:** this table was retired and dropped on 2026-12-18 (it only ever held one day). Daily candles are in `ohlcv_daily` (Yahoo, with an NSE-bhavcopy gap-fill added 2026-12-25: `services/candle_gap_fill.py`). The notes below are history.

- **New table:** `price_ohlc_daily` — one row per symbol per trading date (OHLCV)
- **EOD cron:** Mon–Fri at 17:00 IST — ONE NSE bhavcopy call downloads all 2,630 listed equities and stores locally
- **DB-first lookups:** `get_bhavcopy_latest_close()` and `get_bhavcopy_series()` now read from local DB first — zero network if data exists
- **API:** `GET /api/eod-prices/status` (public), `POST /api/eod-prices/refresh` (manual trigger)
- **First run:** 2,630 symbols stored for 2026-08-20 on day of delivery

### 2026-08-21 — API call reduction (scanner pages)

- **Recovery Rally + Breakout** scanners no longer auto-fetch on page open — serve stale DB data, refresh only on explicit ↺ button click
- `staleTime: 60min`, `refetchOnWindowFocus: false` on metrics queries
- **Momentum background refresh disabled for UI calls** — `bg_refresh_stale=False` by default; only scheduler uses `bg_refresh_stale=True`

### 2026-08-21 — Multibagger Research CRM improvements

- **Auto-suggest manual pillar scores** — `GET /api/multibagger/research/{id}/suggest-scores` computes smart starting points for all 5 manual pillars from fundamentals + momentum data already in DB
- **Sliders pre-filled** — Management Execution, Order Book, Capex, Moat, Industry Tailwind show computed values with reasoning text (e.g. "sector +41% vs benchmark — strong tailwind: 7.0")
- **Override tracking** — sliders show "overridden (suggested X.X)" if user changes from computed value
- **Modal background fixed** — dark/light scrim opacity increased (0.28→0.65 dark, 0.12→0.55 light); panel fully opaque (0.86→0.98 dark); backdrop blur added to scrim

### 2026-08-21 — Symbol auto-cleanup

- **`symbol_cleanup.py`** — on every startup, checks all watchlist symbols against live NSE equity master; removes confirmed-delisted symbols from watchlist + all cache tables in one transaction
- **4 delisted symbols removed:** CIGNITITEC, TANFACIND, VMARCIND, ADCINDIA
- **Yahoo skip-set** seeded at startup with removed symbols → zero API calls ever attempted for delisted symbols
- **Weekly cron:** Sunday 08:00 IST
- **API:** `GET /api/watchlist/health/delisted`, `POST /api/watchlist/health/cleanup`

### 2026-08-20 — Portfolio Intelligence Engine formula fix

- **Market Validation signal** wired into thesis health (15% weight) — reads `rank_52w`, `ema_alignment`, `return_3m` from `stock_momentum`; was hardcoded 50 (neutral stub)
- **Guard 2:** Market `Confirming` + label `Weakening` → auto-upgrades to `Stable` (market is truth)
- **Guard 3:** Market `Diverging` + label `Stable` → downgrades to `Weakening`
- **Result:** NETWEB (99% 52W, +41% 3M), SGFIN, KMEW now correctly show `Stable → ACCUMULATE` instead of `Weakening → CONSOLIDATE`
- **Recommendation matrix recalibrated** — thresholds tier-aware (Tier 1 gets benefit of doubt), CONSOLIDATE only fires when market not confirming
- **`StockMomentum` loaded** in `analyze_portfolio()` and passed to both scoring passes

### 2026-08-20 — Portfolio Intelligence Engine UI (tabs 2/3/4)

- **Next ₹1 tab** — priority cards with rank circles (#1 gold, #2 green, #3 blue), recommendation + thesis badges, score trio with mini bars, allocation gap progress bar, reason line
- **Transitions tab** — vertical timeline spine, colored dots (green=upgrade, red=downgrade), GV/MPS before→after delta arrows, date stamp
- **Replace tab** — comparison cards with score vs median grid, gap severity bar, tier-aware color coding, "Portfolio at target" empty state

### 2026-08-20 — Structured error handling

- **`backend/app/errors.py`** — `AlphaError` hierarchy: `DataNotAvailableError`, `SourceUnavailableError`, `InvalidSymbolError`, `ValidationError`; all return clean `{"error": "...", "message": "..."}` JSON
- **`RequestLoggingMiddleware`** — logs any request taking >3s as `SLOW GET /api/...`
- **`@safe_job` decorator** — wraps all APScheduler jobs; logs `ERROR job[name] FAILED` with full traceback, never swallows silently
- **`GET /api/health/detailed`** — public endpoint: NSE master status, row counts for every table, delisted symbols count

### 2026-08-20 — Data architecture layer

- **`screener_cache`** table — raw Screener data, 7-day TTL
- **`stock_unified_snapshot`** table — downstream aggregated table (113 symbols, all data merged)
- **`POST /api/screener/refresh`** — manual Screener refresh
- **`POST /api/stock/unified/refresh`** — manual unified snapshot rebuild
- **Weekly Screener scheduler** — Sunday 08:30 IST
- **Nightly unified rebuild** — Mon–Fri 17:45 IST
- **MMI fallback fix** — serves last valid value when Tickertape returns 403

### 2026-08-19 — Analyze page + UI polish

- Tab-strip navigation (KPI Baskets / Breakout / IPO / Recovery / Multibagger / Exit Planner / Intelligence Engine)
- Cards open directly in tab view, no expand/collapse
- ⓘ info buttons on all KPI columns + all card headers
- Dark mode row separators fixed (`rgba(255,255,255,0.04)`)
- **Portfolio Optimizer renamed → Portfolio Intelligence Engine**
- Tiered allocation targets (Top 1/3 = 40% pool, Mid = 35%, Bottom = 25%)
- Thesis Health capped at "Stable" for sparse-data stocks
- Sticky table headers on all scanners

### 2026-08-19 — Portfolio Intelligence Engine (D1–D10)

**Where:** Analyze → Intelligence Engine tab
- Conviction Score, Growth Visibility, MPS, Thesis Health, Capital Allocation Score
- 5 tabs: Rankings · Next ₹1 · Transitions · Sectors · Replace
- Tiered weights, state transitions, replacement queue, sector overlap
- **DB:** `portfolio_optimizer_settings`, `portfolio_score_snapshots`, `holding_thesis_states`, `state_transitions`

### 2026-08-19 — B1+B2+B3 Rerating KPIs

**Where:** Portfolio → Watchlist tab → 5 new columns after Trend Score
- NMS (Narrative Momentum), Phase, EGR, FRGS, Risk
- **DB:** `rerating_kpi` (107 symbols)
- Nightly 17:30 IST + manual refresh

### 2026-08-19 — C1 NMS-MB (Next Multibagger Score)

**Where:** Analyze → Multibagger → Scanner tab
- Reweighted pillars + Promoter Quality (5%)

### 2026-08-03 — KPI Basket Cache Health

**Where:** Analyze → KPI Baskets panel → health chip

### 2026-07-27 — Extended Portfolio Risk KPIs

**Where:** Home → KPI grid
- Sharpe, Sortino, Treynor, Calmar, Max DD, Beta, Jensen's Alpha, Capture ratios

### 2026-07-27 — Position & Exit Planner

**Where:** Analyze → Exit Planner tab

---

### 2026-09-30 — D12 What's Changed, B5 Decision Signal, A1 Tradebook XIRR (+ D6, B4 confirmed done)

**D12:** `stock_metric_changes` table; `unified_snapshot` records material GV/MPS/NMS/FRGS (±5) and Phase/NMS-band/EGR/Risk flips on each rebuild, tagged with the results quarter. API: `GET /api/stock/unified/changes/recent`. UI: `WhatsChangedPanel` on Home.
**B5:** Watchlist signal shows "Phase · Action" (e.g. Recognition · Accumulate); Euphoric/Post-Mania cap Accumulate to Hold. Popover shows Phase + NMS.
**A1:** `services/tradebook.py` — Kite tradebook CSV import into `trades`, FIFO realized P&L, XIRR. API: `POST /api/portfolio/tradebook/upload`, `GET /api/portfolio/tradebook/summary`. UI: `TradebookUpload` on Home. Caveat: no split/bonus adjustment.

---

### 2026-09-30 — Parallel build: D11, A3, B6, A2

Built by 3 parallel lanes with strict file ownership, integrated by the lead.
- **D11** growth scenarios: `services/growth_scenarios.py`, `GET /api/scenarios/growth/{symbol}`, `GrowthScenariosCard` (Analyze → Stock Research). Rule-based bear/base/bull (0.5x/1x/1.5x growth); CAGR clamped at 50%.
- **A3** sector ranking: `services/sector_ranking.py`, `GET /api/scenarios/sector-ranking[/{symbol}]`, `SectorRankingCard`. Falls back to price_cache sector (unified snapshot sector is empty).
- **B6** lifecycle scatter: `LifecycleScatter` under the watchlist table (x = expectations priced in, y = business acceleration, both 0–1).
- **A2** regime detector: `services/regime_detector.py`, `GET /api/regime/current`, `RegimeBadge` under the MMI gauge on Home. Advisory only. Reads NIFTY history from DB (tip 2026-09-02, stale).

---

### 2026-10-01 — Round 2/3 parallel build + integration

- **Decision history + thesis log** (`models_decisions.py`, `GET /api/decision-history`), **exit logic** (`GET /api/exit-logic`), **score explain** (`GET /api/explain/{symbol}`), **event refresh** (`POST /api/event-refresh/run`), **position ranges + config** (`GET /api/pie/*`), **stock deep dive modal**, **unit normalisation** (`services/units.py`), **watchlist reads unified snapshot first**.
- **Optimizer fixes:** stepwise state clamp (one step/update), 10% position cap, targets only for top-N holdings, real prior GV/MPS in transitions, DecisionHistory sync on same-day updates.
- **Scheduler:** rerating 17:30 IST, unified 17:45, nifty history 08:15, event refresh :15/:45 08:45–17:15 IST.
- **Known open:** Screener live refresh blocked (SSL EOF) so cached growth still 0.1 until it succeeds; 3 old edge-case tests assert pre-fix behaviour (test_pie_edge_cases: jump levels, hold->accumulate, sum>100).

---

### 2026-10-01 — Round 4: F-lanes wired

- **F1** `/api/signal-timeline` (DailyDeltaPanel on Home, timeline in deep dive). **F2** `/api/signal-alerts` + AlertsBell (header) + RelativeStrengthHeatmap (watchlist); scan 17:55 IST. **F3** `/api/portfolio-fundamentals` (Portfolio > Fundamentals > Portfolio Fundamentals). **F4** `/api/ipo-uturn` (Analyze > IPO U-Turn). **F5** `/api/quality-scores` (financial_statement_year; weekly ingest Sun).
- **Open (history — since changed):** NSE `allIpo` returned 404 so `ipo_listings` was empty. The source was later switched to `public-past-issues` (`services/ipo_fetcher.py`); 469 listings now, but 232 of them still have no price history (Yahoo lacks most SME data). Screener live refresh SSL EOF.

---

### 2026-10-01 — Round 5: G/H lanes wired (14 + 2 features)

- **New Analyze tabs:** IPO U-Turn, Trend Template, Turnaround (min score 60), Sector Rotation. **Baskets:** fundamentals strip. **Watchlist:** health score card. **Home:** portfolio alerts. **Portfolio > Report:** Realized P&L, Tax Report; **Fundamentals:** Portfolio Fundamentals. **Deep dive / Stock Research:** Similar Stocks, Canon Score.
- **Backend:** `rank_sector` uses a 122-symbol peer pool (live); regime weights behind `MOMENTUM_REGIME_WEIGHTS` (default OFF). Shareholding preference: nse_xbrl > nse > bse_pdf > bse > tickertape > screener. IPO source now NSE public-past-issues (439 rows). Quality scores ingested for all 109 tracked symbols.
- **Validated 2026-10-01:** 38/38 new GET endpoints 200; 37 test modules (334 tests) + 6 unittest pass; tsc 20 (baseline), vite build OK.
- **Findings:** 40% institutional weight cannot be validated yet (insufficient data); BSE live blocked (403); basket aggregates first call ~10s.

---

## Open items (see the status canvas and doc 07 for detail)

- **Follow-ups:** scoring integrity (SCORE_VERSION bump, per-day clamp, recalibration-aware history), coverage gate robustness + manual research inputs, pie_config wiring completeness, momentum calibration (needs walk-forward backtest), price_ohlc_daily stopped at 2026-08-20, data gaps (SME IPO history, corporate actions, rerating covers watchlist only, BSE WAF), mobile follow-ups after a real-device test, code hygiene list.
- **Needs you:** Telegram bot token/chat id in backend/.env; tax professional review; upload the full tradebook CSV (35 unmatched sells); real-device mobile test.
- **Deferred / partial:** institutional-weight backtest (inconclusive), BSE PDF adapter (WAF), GlowTile (unmounted), IPO U-turn history coverage.
- **AI items (discuss separately):** news sentiment, management confidence score, Alpha Signals, Canon LLM/RAG, summaries, briefings.
- **Not started (need direction):** Postgres + Alembic, multi-user auth, cloud deploy, CAS import.

---

## Naming guide

| Term | Meaning |
|------|---------|
| **NMS** (Watchlist/Portfolio page) | Narrative Momentum Score — §12.13 — price/narrative rerating |
| **NMS-MB** (Analyze/Multibagger) | Next Multibagger Score — fundamental scalability |
| **MPS** (Intelligence Engine) | Multibagger Potential Score — 5–10Y scalability |
| **Multibagger Score** | Legacy score on scanner — same pillars, old weights |
| **GV** | Growth Visibility — how clearly future growth is visible |
| **PIE** | Portfolio Intelligence Engine |
