# 07 — Decisions, Review, Backtest, Open Issues, Change Checklist

Purpose: one place that records **why things are the way they are**, what was reviewed, what is still open,
and how to validate any change. Feature mechanics live in `01`–`06`; this file is the rationale and the gate.

Conventions: dates are IST, `2026-09-30` / `2026-10-01`. "Provisional" = to be calibrated from forward
returns (see the `recommendation_log` table). Nothing here is investment advice.

---

## 1. User decisions log

| Date | Decision | Rationale / where it lives |
|---|---|---|
| 2026-09-30 | **File-list approval rule for all edits** | Agent must ask what the user wants and list every file to be touched, then wait for approval. `.cursor/rules/ask-before-execute.mdc`. |
| 2026-09-30 | **Status canvas lives in the repo** | `wiki/kpi-backlog.canvas.tsx` (copy kept in `~/.cursor/projects/Users-skumar1094-Documents-Saurav-Project/canvases/`). Shipped items leave the canvas and are recorded in `wiki/features/`. |
| 2026-09-30 | **Parallel lanes, strict file ownership, lead integrates** | Speed without merge collisions; see §6. |
| 2026-10-01 | **ACCUMULATE hard gates GV >= 60 and MPS >= 60 (provisional)** | `pie_config.py`: `accumulate_min_gv=60.0`, `accumulate_min_mps=60.0`. To be calibrated by forward returns. |
| 2026-10-01 | **Min coverage 0.20** (was 0.5) | `min_coverage_for_accumulate=0.2`. GV coverage is ~20% from automatic data alone, so at 0.5 no candidate could ever exist. Raise toward 0.5 as manual inputs (order book, capex, moat...) are filled. ACCUMULATE with min(GV, MPS) coverage below `COVERAGE_NOTE_BELOW=0.5` carries the "auto data only" chip/note. |
| 2026-10-01 | **Allocation-score floor is advisory** | `tier_score_accumulate {1:55, 2:62, 3:65}` no longer gates ACCUMULATE; it is noted in reasons and still ranks the "Next Rs.1" queue. Rationale: allocation score is ~60% GV/MPS (correlations: conviction 0.93, thesis 0.89, MPS 0.86, GV 0.82) so it largely double-counts the hard gates. |
| 2026-10-01 | **Vetoes cap ACCUMULATE at HOLD** | (i) exit_logic state Watch / Approaching Exit, (ii) governance_concern signal, (iii) market validation "Diverging" AND drawdown from 52w high > 20% (`veto_drawdown_pct`). Flags `veto_on_*` in `pie_config.py`. Vetoes never upgrade. |
| 2026-10-01 | **One-step clamp on promotions only; deterioration is immediate** | Avoids whipsaw upward while never delaying a downgrade. (GPT found an asymmetry bug here; fixed — §2.) |
| 2026-10-01 | **Missing manual inputs are renormalised over observed channels** | No neutral 5.0 default silently counting as evidence; coverage reported alongside. |
| 2026-10-01 | **Labels are display-only, less directive, plus an advisory note** | Stored state strings (ACCUMULATE, CORE HOLD, HOLD, CONSOLIDATE, EXIT WATCH) stay as keys; wording in `frontend/src/lib/stateLabels.ts`. |
| 2026-10-01 | **Tax rates configurable and dated; "estimate, not tax advice"** | `tax_report.py`; rates are data, not code constants. |
| 2026-10-01 | **Regime weights behind flag, default OFF** | Env `MOMENTUM_REGIME_WEIGHTS` (default false) in `momentum.py`. Live composite unchanged unless switched on. |
| 2026-10-01 | **Keep 40% institutional weight (not validated, not changed)** | Backtest inconclusive (§3); no evidence to justify a change either way. |
| 2026-10-01 | **Momentum smoothing / weights deferred until a walk-forward backtest** | Needs persisted channel splits + EWMA state (§3 data needs). |
| 2026-10-01 | **Telegram disabled until configured** | `telegram_notifier.py` is inert unless `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are set (`TELEGRAM_ALERTS_ENABLED=false` is a master off). |
| 2026-10-01 | **Mobile decisions** | Card view on small screens, bottom sheet for popovers, long-press for theme, collapsible header, no safe-area handling. Fixes still pending (§4). |
| 2026-10-01 | **`recommendation_log` table** | Logs every recommendation with `score_version` for future calibration against forward returns (`models_reco_log.py`, `services/recommendation_log.py`). |
| 2026-10-01 | **Keep the large tabbed momentum popover** | Existing `MomentumScorePopover` retained rather than simplified. |
| 2026-10-01 | **GlowTile skipped where SpotlightCard exists** | Avoid stacking two glow effects. |
| 2026-10-01 | **Delete backups after validation** | `/tmp` DB copies and any temp backups are removed once checks pass. |

---

## 2. GPT review (model gpt-5.6-sol-medium, 2026-10-01)

Brief given to the reviewer: `wiki/REVIEWER_BRIEF.md` (read-only; returns findings; lead applies after user approval).
17 findings in total.

### FIXED (13)
1. FIFO matching now **per account** (`tradebook.py`).
2. **Altman Z units** (percent vs ratio) corrected (`quality_scores.py`).
3. **Capital-allocation valuation term** fixed (`growth_pillars.py`).
4. **Clamp asymmetry** (promotion one-step vs immediate deterioration).
5. **Recommendation gates** (hard GV/MPS gates, coverage, floor advisory, vetoes).
6. **Observed-channel renormalisation** for missing manual inputs.
7. **Excess-holding position ranges** (`position_ranges.py`).
8. **Rerating 52-week ratio** (`rerating_service.py`).
9. **Turnaround units** (`turnaround_detector.py`).
10. **Exit logic**: GV recalibration boundary handling + independence of `repeated_earnings_misses` (never reuses the GV series; `exit_logic.py`).
11. **Short-history XIRR / period return** behaviour.
12. **Tax**: calendar rule, mixed-rate handling, caveats (`tax_report.py`).
13. **Piotroski gaps** (missing tests no longer scored as failures).

### OPEN / DEFERRED (7 groups; 4 of the 17 findings are counted inside these)
- **Momentum smoothing** depends on refresh frequency; **penalties are diluted** by the composite weights.
- **40% weight / channel cap** and **thin-sector benchmark double count** (sector falls back to benchmark rank, so the benchmark is counted twice).
- **Regime votes are correlated**, and the meaning of "confidence" is unclear.
- **Watchlist-health dispersion** (blend behaviour).
- **Sector-rotation coverage requirement**.
- **Trend-template RS proxy** `max(rank_1y, rank_benchmark)` flatters names.
- **Turnaround threshold tightening proposal** (stages ~90% of watchlist at low thresholds).

### Floor / coverage review (same session)
Allocation score is ~60% GV/MPS, hence highly collinear (conviction 0.93, thesis 0.89, MPS 0.86, GV 0.82).
Recommended: make the floor advisory, add explicit vetoes, and log forward returns — all adopted (§1).

---

## 3. Institutional-weight backtest

- **Script:** `backend/scripts/backtest_balanced_weights.py` (fixed 2026-10-01: direct weights, common universe, adjusted close, Newey-West and non-overlapping t-stats, honest conclusion). Test: `backend/tests/test_backtest_balanced_weights.py`.
- **Report:** `backend/data/backtest_institutional_report.json` (generated 2026-09-30T20:57Z). `production_weights_unchanged` is recorded in it.
- **Window:** 2023-11-21 .. 2026-06-10; 31 rebalance dates, **11 independent** at 60d. NIFTY over 2023-11-27..2026-09-02: +18.0% cumulative, max drawdown -15.5%.

| fwd 60d | Rank IC |
|---|---|
| 0% institutional | 0.0734 |
| 20% | 0.0696 |
| 40% | 0.0600 |
| 60% | 0.0457 |
| institutional only | -0.0114 |
| price only | 0.0728 |

Paired delta 40% vs 0%: **-0.0133, NW t -1.58** (spread -0.0457). No tested weight beats 0% with support (needs paired NW t > 1.96 and spread > 0).

**Verdict:** 40% is **NOT validated; inconclusive** (`keep_40pct = None`). Production unchanged.

**Caveats:** reconstruction, not the production composite (no delivery, EWMA, penalties, relative factors); filing as-of = quarter_end + 45d proxy; currently-tracked universe (survivorship); current sector/cap classes (look-ahead, exploratory).

**Data that would settle it:** true filing dates; delisted/merged names; longer shareholding history (>=12 quarters/name) and >=24 independent rebalances across regimes; point-in-time delivery history; persisted production channel splits + EWMA state for a production-composite backtest.

---

## 4. Known open issues and risks

- Screener SSL failures (earlier); BSE WAF returns 403 (PDF adapter).
- SME IPOs without Yahoo data (232 of 469 listings have no candles as of 2026-12-25; the IPO source is now NSE `public-past-issues`).
- 7 corporate-action symbols with no price rows.
- GV recalibration boundary (2026-08-19 -> 08-20 drop of 20–30 pts is a scoring change, not thesis change); history-based logic must respect it.
- Ratio/percent legacy values in old rows (canonical is percent via `services/units.py`; `debt_to_equity` is a plain ratio).
- (fixed 2026-12-25) realized P&L now shares `tradebook.is_long_term`; `GET /api/quality-scores` reads stored statements; watchlist-health price lookup handles `.NS` keys; Kite `order_id` no longer 'None'.
- Basket aggregates use a 60s cache **per process** (multi-worker can disagree briefly).
- `repeated_earnings_misses` exit signal is **unfed** (no independent data source).
- Mobile: batches B1–B7 are applied; the real-device follow-ups (tap propagation on popover cells, 16px inputs for iOS zoom, 390px overflow, nested-modal scroll lock) are still open — see the backlog (O7).
- Also from the reviewer brief: sector tags cover only ~37% of OHLCV symbols; `price_cache` staleness; residual `10.0` growth values after the parser fix should be verified.

---

## 5. Change checklist

When changing any formula, threshold or weight:
1. Update/add the test in `backend/tests/` (plain `test_*` functions).
2. Update the matching entry in `wiki/features/0x_*.md` (and this file's decision log).
3. Re-run validation (below) and compare to baselines.
4. Consider a **score version bump**: `SCORE_VERSION` in `backend/app/services/pie_config.py` (currently `k3_v1`, stamped on `recommendation_log` rows) and `QUALITY_SCORES_VERSION` in `quality_scores.py` (currently `k2_units_v1`, also resets caches).
5. **Rerun the refresh on a DB copy first**: `sqlite3 backend/data/portfolio.db ".backup /tmp/pf_copy.db"`, point experiments at the copy, delete it afterwards. Never write to the real DB from reviews; open read-only (`mode=ro`).
6. If a data correction creates artefacts, **clear today's what's-changed rows** (and review decision history) before the next run.
7. Log the decision in §1.

**Validation commands** (from repo root):
```
# one plain-test module
cd backend && .venv/bin/python -c "import tests.test_x as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]"
# unittest modules
cd backend && .venv/bin/python -m unittest tests.test_growth_pillars tests.test_basket_health
# frontend
cd frontend && npx tsc --noEmit -p tsconfig.app.json
cd frontend && npm run build        # vite build
```
**Baselines at 2026-10-01 (final, after all lanes):** 49 test modules, 453 plain tests passing (run one module per process, see the runner note below) plus the `growth_pillars`/`basket_health` unittest modules; 48 GET endpoints checked with a JWT (all 200); `tsc` reports **20 errors** (pre-existing; must not increase); `vite build` succeeds.

---

## 6. How this was built

- **Parallel lanes:** work was split into lanes (backend scoring, money/tax, scanners, data pipeline, frontend), each agent owning a disjoint file set so no two agents edited the same file.
- **Integration by the lead:** shared files (`main.py`, `db.py`, `models.py`, `AppShell.tsx`, `client.ts`) were touched only by the lead in integration passes, wiring routers/models/jobs after lanes finished.
- **Review/sync agent:** a documentation/sync agent reconciled code with `wiki/features/` and the status canvas; shipped items were removed from the canvas.
- **GPT reviewer:** an independent read-only reviewer (brief: `wiki/REVIEWER_BRIEF.md`) produced the 17 findings in §2; the lead applied fixes only after user approval, per the file-list rule.
- Every edit round followed the approval rule (§1, first row).

---

## Test-runner note (learned 2026-10-01)
Running every test module in ONE Python process aborted silently at a module that makes a live network call (the NSE XBRL adapter test
touches nseindia.com) — the process exited without a summary. Run **one module per process** (this is what the final validation did):

```
cd backend && .venv/bin/python -c "import importlib; m=importlib.import_module('tests.test_x'); [getattr(m,n)() for n in dir(m) if n.startswith('test_') and callable(getattr(m,n))]; print('ok')"
```
`growth_pillars` and `basket_health` are `unittest` modules: `.venv/bin/python -m unittest tests.test_growth_pillars tests.test_basket_health`.
Tests that hit the network should be mocked or marked; see open item "test hygiene" below.

## What was and was not independently verified
- **Verified (final validation 2026-10-01):** 48 GET endpoints return 200 with data; 49 test modules pass individually (453 plain tests); `tsc` = 20 pre-existing errors (no new ones); `npx vite build --mode development` succeeds; backend import and route table have no duplicate (method, path) pairs.
- **Taken from agent/brief reports, not re-run by the doc author:** details of each of the 13 fixed review findings, the SME-IPO and sector-coverage counts (later re-checked by the data agents), the BSE 403 and Screener SSL history.
- **Not verified in a browser:** every mobile change (reasoned for a 390x844 viewport only) and all new UI components.
- **Open test hygiene:** some tests call live network endpoints (NSE XBRL adapter); `test_recommendation_log` prints an expected `TypeError` line from a negative case.
