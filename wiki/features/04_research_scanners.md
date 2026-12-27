# 04 — Research scanners & analytics (trend template, turnaround, IPO U-turn, Canon, quality, similar, rotation, scenarios, baskets, health, alerts, thesis)

Written from the actual code on 2026-10-01 (line refs are `path:line` in the working tree at that date; they drift).
Format per `wiki/features/README.md`. All services are read-only over the DB unless stated. Real DB was opened
`mode=ro` only for the counts quoted here (`backend/data/portfolio.db`).

Conventions common to this doc: paths are relative to repo root; backend services live in `backend/app/services/`,
routers in `backend/app/routers/`, tests in `backend/tests/`, components in `frontend/src/components/`, API helpers in
`frontend/src/api/`. Tests are plain `test_*` functions; run with
`cd backend && .venv/bin/python -c "import tests.test_x as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]"`.

---

## Discrepancies found (code vs. the brief) — read first

| # | Brief said | Code/DB says |
|---|---|---|
| D1 | Turnaround proposal "raise Early/Confirming/Re-rating floors 50/60/65" | Current floors are **Early 40 / Confirming 55 / Re-rating 70** (`turnaround_detector.py:1089-1097`). Proposed Re-rating 65 would *lower* the floor (70→65), not raise it. Proposal is NOT applied. |
| D2 | "~91% staged at min 40" | Verified read-only: universe 109, **100 staged** (Early 37, Confirming 54, Re-rating 1, Late 8; No signal 9) = 91.7%. At `min_score=60` (the default): 39 candidates. |
| D3 | `by_stage` | `by_stage` in the scan response is counted **before** the `min_score` filter (`turnaround_detector.py:1246`), so it is identical for min 40 and 60 while `candidate_count` changes (100 → 39). UI chips showing stage counts therefore do not match the list length. |
| D4 | "RANK_52W_EARLY=70.0 after K5" | Constant is `70.0` (`turnaround_detector.py:145`) and the test is `rank_52w <= 70` (`:789`). Module docstring (line 35) and RULES text agree. Note this means "price still early" fires for any stock NOT in the top 30% of 52w percentile. |
| D5 | "risk penalty 10" | `risk_penalty` is NOT subtracted. It is a 0-100 *safety* score (100 = no risk) multiplied by weight 0.10 and **added** (`:1040-1050`). A risk-free name therefore gets +10 points for free; max risk gets 0. Net effect equals a penalty only relative to baseline. |
| D6 | "Altman exclusion of banks/NBFCs" | Altman is `None` for financial-sector names (`quality_scores.py:577-593`) but **Piotroski is still computed and returned** (confidence forced to "Low"). The Z'' variant exists (`altman_z(variant="z_double_prime")`) but is never called by `get_quality_scores`. |
| D7 | "50% CAGR clamp" (growth scenarios) | The 0.50 cap `BULL_CAGR_CAP` is applied **only to the bull scenario** (`growth_scenarios.py:~349-353`). Bear/base are bounded only by the input clamps (sales −20..+40 %, profit −30..+50 %). |
| D8 | Sector ranking "percentile/rank" | Docstring says ties share average rank; code gives each tied symbol the rank of its sorted position (first occurrence wins per symbol, `sector_ranking.py:193-216`); percentile = share of peers with value ≤ own (so ties inflate percentile). |
| D9 | "86 of 218 recent IPOs lack OHLCV" | Live DB now (365-day window): **224 listings** in last 365 days, **88** with no `ohlcv_daily` rows. Total `ipo_listings` = 439, all `source='nse_past_issues'`. Numbers moved since the brief; same order of magnitude. |
| D10 | Earnings thesis tables (`guidance_items`, `thesis_notes`) | Imported in `db.init_db` (`backend/app/db.py:346-348`) but **do not exist in the current `portfolio.db`** (no backend restart since wiring). They are also created lazily by `ensure_table()` on first API use. `signal_alerts` exists (0 rows). |
| D11 | Sector rotation "11 eligible sectors" | Verified: 11 sectors, 0 thin sectors, 551 OHLCV symbols, 545 with sector (98.9 %); sector sources: `stock_unified_snapshot` 111, `price_cache` 434. (Unified snapshot alone only has 10 distinct sectors — price_cache fallback matters.) |
| D12 | Watchlist health "stale at 45 days" | Correct per code: fundamentals `FRESH` ≤ 14 d, `AGING` ≤ 45 d, stale > 45 d (`watchlist_health.py:44-55`). Screener cadence is 90 days, so most fundamentals rows are permanently "stale" — reviewer note still valid, unfixed. |
| D13 | Price-stale artefact | `price_cache` currently has 579 rows: 542 `.NS`, 37 `.BO`, 0 bare. `watchlist_health` looks up `PriceCache` by the **plain** symbol (`watchlist_health.py:~628-634, ~692`), so `.NS`/`.BO`-keyed rows never match → `freshness_price` can read "missing" for everyone. Not fixed in this code path. (Verify before relying on the price-freshness component.) |

---

## 1. Trend template + 52w-high + EMA scanners  (status: live)
- **Purpose:** Minervini Stage-2 8-criteria screen, near-52w-high proximity buckets, and EMA 20/50/100/200 alignment + relative volume, computed server-side from OHLCV.
- **Files:** `backend/app/services/trend_template_scanner.py`; `backend/app/routers/trend_template.py`; `backend/tests/test_trend_template_scanner.py` (14 tests); frontend `frontend/src/components/TrendTemplateScanner.tsx`, `frontend/src/api/trendTemplateApi.ts`. Complements client-side `StrategyScanner.tsx` / `NearLowScanner.tsx`.
- **Endpoints / tables / jobs:** `GET /api/trend-template/scan` (`mode=template|near-high|ema`, `scope=watchlist|all`, `min_criteria` default 7, `limit` default 100 max 500). Reads `ohlcv_daily`, `stock_momentum`, `watchlist_items`. No job, no writes.
- **How it works:**
  - Constants (`trend_template_scanner.py:89-100`): `SMA_50=50`, `SMA_150=150`, `SMA_200=200`, `EMA_PERIODS=(20,50,100,200)`, `RISING_LOOKBACK=22`, `WINDOW_52W=252`, `VOL_LOOKBACK=20`, `RS_MIN=70.0`, `PCT_ABOVE_LOW=0.30`, `WITHIN_25=0.25`, `WITHIN_5=0.05`, `WITHIN_2=0.02`.
  - 8 criteria (`:346-372`): (1) close > SMA150 and > SMA200; (2) SMA150 > SMA200; (3) SMA200 today > SMA200 22 sessions ago; (4) SMA50 > SMA150 and > SMA200; (5) close > SMA50; (6) close ≥ 1.30 × 52w low (daily lows); (7) close ≥ 0.75 × 52w high (daily highs); (8) RS proxy = `max(rank_1y, rank_benchmark) ≥ 70` from `stock_momentum` (missing both ⇒ fail).
  - Stage: 8/8 "Stage 2 (template met)"; 6-7 "Near-template (6-7/8)"; else "Not in template" (`:435-440`).
  - Proximity bucket, tightest wins (`:211-248`): `new_52w_high` (today's high ≥ trailing high or close == high) → `within_2pct` (close ≥ 0.98×H) → `within_5pct` (≥ 0.95) → `within_25pct` (≥ 0.75) → `beyond_25pct`. Also `days_since_high`.
  - EMA state (`:254-271`): `aligned_bull` = EMA20>EMA50>EMA100>EMA200 and close>EMA20; `partial_bull` = EMA20>EMA50>EMA200 and close>EMA50; `bearish` = EMA20<EMA50<EMA200 and close<EMA20; else `mixed`; `insufficient` if EMA20/50/200 missing. EMA seeded with SMA of first `period` closes, k=2/(n+1) (`:172-184`).
  - `relvol` = today volume / mean of last 20 session volumes (>0 only); `volume_up_day_ratio` = share of last 20 sessions with close>prior close AND volume>prior volume (`:276-308`).
  - Mode sort: template = criteria_passed desc; near-high = pct_of_high desc (within_25 or tighter); ema = prefer aligned/partial bull, relvol desc. Symbols with < 50 bars are skipped (`:~586`).
- **Data sources & units:** `ohlcv_daily` (yahoo source preferred on duplicate date, `:479-510`); ranks are 0-100 percentiles; proximity `pct_of_high` returned in percent (×100).
- **Decisions & why:** SMA (Minervini convention), NOT EMA, for the template; EMA only for the separate EMA tab. RS is a local percentile proxy because IBD RS Rating is not available (documented in `RULES.notes`, `:152-158`). Thresholds 2/5/25 % chosen to complement the older 0-15 % StrategyScanner.
- **Caveats / known limits:** 52w window is "last 252 bars present", so recent IPOs with < 252 bars get a shortened window (criteria 6/7 easier); criterion 3 needs ≥ 222 bars; 8th criterion uses the *max* of two ranks so it is lenient; bars are not adjusted (uses `close`, not `adjusted_close`); scope `all` scans every symbol in `ohlcv_daily` (slow, no caching).
- **Tests:** `test_trend_template_scanner.py` (synthetic bars via pure `evaluate_symbol`).
- **To change it safely:** `RULES` dict is echoed to the UI — keep it in sync with constants; `TrendTemplateScanner.tsx` renders `criteria` keys from `CRITERION_KEYS`; changing the bucket names breaks frontend badges.

---

## 2. Turnaround / re-rating detector  (status: live)
- **Purpose:** Deterministic (no AI) radar that scores watchlist ∪ holdings for turnaround / re-rating setups, using a thesis-document master blend (governance-heavy) and stage vocabulary.
- **Files:** `backend/app/services/turnaround_detector.py`; `backend/app/routers/turnaround.py`; `backend/tests/test_turnaround_detector.py` (11 tests); frontend `frontend/src/components/TurnaroundScanner.tsx`, `frontend/src/api/turnaroundApi.ts`. Source framework: `new ideas/turnaround thesis` (Part 2 master score).
- **Endpoints / tables / jobs:** `GET /api/turnaround/scan` (`min_score` default `DEFAULT_MIN_SCORE`=60, `limit` 50, `symbols`, `include_no_signal`); `GET /api/turnaround/{symbol}` (full `all_criteria` + rules). Reads `stock_unified_snapshot`, `institutional_momentum`, `stock_fundamentals`, `shareholding_history`, `financial_statement_year`, `ohlcv_daily`. No writes, engine tag `turnaround_detector_v1`.
- **How it works:**
  - Weights (`:175-183`): governance 0.25, financial_inflection 0.20, special_situation 0.15, valuation 0.15, business_relevance 0.10, momentum 0.05, risk_penalty 0.10 (sum 1.00).
  - Each category score 0-100 = weighted share of triggered criteria (`weight_hint` per criterion); untriggered criteria with some evidence get 12 credit, without 5; empty category = 15 baseline (`:983-1007`). Risk score starts at 100 and subtracts: OCF<0 −20, LTD up ≥10 % −15, pledged >40 % −25 (else >30 % −12), late flag −20, dilution −10, risk label high/elevated −8 (`:1014-1030`). Final `score = round(Σ weight×component)` clamped 0-100 (`:1040-1050`).
  - Thresholds (`:125-149`): margin Δ +1.0 pp; earnings-accel gap 5 pp and profit growth ≥ 10 %; revenue accel 5 pp; operating leverage 1.2×; debt reduce ≥ 15 %, restructure ≥ 30 %, rising ≥ 10 %; promoter/inst buy ≥ +0.5 pp, inst score ≥ 60; pledge OK ≤ 5 %, warn > 30 %, heavy > 40 %; PE cheap ≤ 25, PEG ≤ 1.5, PE late > 35, euphoric > 40; pct below 52w high early ≥ 15 %, late < 5 %; **`RANK_52W_EARLY=70.0`** (rank_52w is 0-100 percentile, "early" = `rank_52w <= 70`); **`EMA_ALIGN_CONFIRM=0.7`** (snapshot `ema_alignment`: 1.0 full bull, 0.7 = 20>50, 0.3 = 20<50, 0 bear; confirm when ≥ 0.7); 3M return confirm 5 %; relvol confirm 1.2; op margin floor 8 %.
  - `late_flag` (`:911-924`): nms_band/phase in {euphoric_risk, late_momentum, euphoric} OR (pct_below_52w < 5 AND PE > 40).
  - Stages (`:1080-1097`, first match wins): **Late / priced in** = late_flag OR (score ≥ 55 AND pct_below < 5 AND PE > 35) [and score ≥ 40 or late_flag]; **Re-rating underway** = score ≥ 70 AND momentum trigger AND ≥ 2 inflection hits AND not late_flag; **Confirming** = score ≥ 55 AND ≥ 3 fin/gov hits AND ≥ 2 inflection hits; **Early turnaround** = score ≥ 40 AND ≥ 2 positive hits AND ≥ 1 inflection hit; else No signal. Inflection keys: margin_inflection, earnings_acceleration, operating_leverage, debt_reduction, pat_recovery, promoter_buying, institutional_buying, pledge_improving, price_lag, debt_restructure_proxy.
  - Confidence: High ≥ 8 evaluable criteria (+ statements + shareholding), Medium ≥ 5, else Low (`:~1100-1120`).
  - Sort: stage priority (Re-rating 0, Confirming 1, Early 2, Late 3, No signal 4), then score desc, then symbol (`STAGE_PRIORITY`, `:113-119`).
- **Data sources & units:** growth/margins normalised via `units.normalize_pct` to percent; statements from `financial_statement_year` (only 109 symbols ingested, see §5); rank_52w/ema_alignment from `stock_unified_snapshot`.
- **Decisions & why:**
  - `DEFAULT_MIN_SCORE = 60` — **user decision 2026-10-01** (was lower); chosen because at min 40 ~92 % of the universe is staged and the list is useless as a filter.
  - K5 change: `RANK_52W_EARLY=70.0` and `EMA_ALIGN_CONFIRM=0.7` (snapshot fields are percentile / alignment score, not raw ratios — earlier ratio-style values never triggered).
  - Momentum weight deliberately low (0.05) so price never dominates fundamentals.
- **Criteria from the chat 'new ideas/turnaround thesis' that could NOT be implemented (no local data / NLP)** — `RULES_DOC.not_implementable` (`:225-234`): promoter quality/reputation; board/CEO/CFO change; auditor resignation/qualified remarks; M&A/demerger/PLI/order-book/litigation events; earnings-transcript NLP; peer-relative PE/PB; commodity-cycle filter; insider Form filings beyond shareholding deltas. These are proxied only by sector-theme match (`POSITIVE_SECTOR_THEMES`, `:151-172`), `rerating_phase_early` (phase/NMS band) and `debt_restructure_proxy` (LTD ↓ ≥ 30 %).
- **Caveats / known limits:**
  - **Stages are top-heavy** (verified): 109 symbols → Early 37, Confirming 54, Re-rating 1, Late 8, No signal 9 at min 40. Because `Confirming` needs only score ≥ 55, most stocks qualify. **Proposal (NOT applied):** raise floors (brief: Early/Confirming/Re-rating 50/60/65 — see D1, current 40/55/70).
  - D3 (`by_stage` unfiltered) and D5 (risk_penalty is additive safety score).
  - `price_early` fires for rank_52w ≤ 70, i.e. most stocks (see D4) — inflates "price_lag" inflection hits.
  - Score depends on fundamentals coverage; symbols without statements get baseline category values (15) and Low confidence.
- **Tests:** `test_turnaround_detector.py` (synthetic criteria).
- **To change it safely:** thresholds/weights are duplicated in `RULES_DOC` (`:185-235`) and the module docstring — update all three; `TurnaroundScanner.tsx` renders `by_stage` and `rules`; changing `DEFAULT_MIN_SCORE` also changes the router default (imported) and UI default; any stage-floor change needs recalibration (re-run the verification above) and a note in `07_decisions_and_calibration.md`.

---

## 3. IPO U-turn scanner + IPO data source  (status: live; OHLCV coverage partial)
- **Purpose:** Find recent IPOs that corrected 5-15 % from their since-listing ATH and classify recovery stage (Correcting → Turning → U-turn confirmed, or Broken).
- **Files:** `backend/app/services/ipo_uturn.py`; `backend/app/routers/ipo_uturn.py`; `backend/app/services/ipo_fetcher.py`; `backend/app/routers/ipo.py`; `backend/tests/test_ipo_uturn.py` (7), `backend/tests/test_ipo_fetcher.py` (9); frontend `frontend/src/components/IpoUturnScanner.tsx`, `frontend/src/api/ipoUturnApi.ts`; older client-side `IpoStrategyScanner.tsx`.
- **Endpoints / tables / jobs:** `GET /api/ipo-uturn/scan` (`lookback_days` 365, `min_corr` 5.0, `max_corr` 15.0, `limit` 50, `uturn_lookback` 20); `GET /api/ipo/listings`, `POST /api/ipo/refresh`, `GET /api/ipo/summary`. Table `ipo_listings` (symbol, company_name, listing_date, issue_price, source). Reads `ohlcv_daily`, `price_ohlc_daily`, `delivery_daily_metric`.
- **How it works (scanner):**
  - Constants (`ipo_uturn.py:75-83`): `DEFAULT_LOOKBACK_DAYS=365`, `DEFAULT_MIN_CORR=5.0`, `DEFAULT_MAX_CORR=15.0`, `DEFAULT_UTURN_LOOKBACK=20` sessions, `ATH_DIP_RATIO=0.95`, `ATH_RECLAIM_RATIO=0.98`, `EMA_PERIOD=5`, `VOL_SPIKE_RATIO=1.2`.
  - ATH = max high since listing (close if high missing). `max_dd` = (ATH − min low/close after ATH)/ATH. `had_dip` = any close ≤ 0.95×ATH in the last 20 bars; `rising` = EMA5[t] > EMA5[t−1].
  - Stage precedence (`:198-208`): **Broken (>15%)** if `max_dd > max_corr` (checked FIRST, so a stock that dipped > 15 % and fully recovered is still "Broken"); **U-turn confirmed** = had_dip AND last close ≥ 0.98×ATH AND rising; **Turning** = had_dip AND rising AND last < 0.98×ATH AND max_dd ≥ min_corr; **Correcting** = min_corr ≤ max_dd ≤ max_corr; else None (skipped). Needs ≥ 5 bars.
  - Volume confirmation: last-5-day avg ≥ 1.2 × prior-20 avg (needs ≥ 25 volume bars). Delivery confirmation: recent-5 delivery % ≥ prior (needs ≥ 10 rows, 60-day window). Confidence (`:367-384`): 0.55 base; +0.15 if ≥ 40 bars, −0.20 if < 15; +0.10 delivery data; +0.10 volume ok; −0.10 when only single-day bhavcopy; clamp [0.15, 0.95].
  - Sort: stage priority (U-turn 0, Turning 1, Correcting 2, Broken 3), confidence desc, current drawdown.
  - Bars merge `ohlcv_daily` and `price_ohlc_daily` by date keeping the max high (`:239-332`).
- **How it works (IPO source, `ipo_fetcher.py`):** NSE `/api/allIpo` is **404** (kept only as `_NSE_LEGACY_ALL_IPO`, `:34`). Primary now `https://www.nseindia.com/api/public-past-issues` (`:31`; listing date + issue price + symbol; payload key search `data|ipoData|pastIssues|publicPastIssues|ipo`); fallback `nsearchives.../EQUITY_L.csv` (symbol, name, listing date only, no issue price, `:32`). Session cookie warm-up from NSE home; `_TIMEOUT=10`, `_MAX_ATTEMPTS=3`, stops after 2 × 403/429; `_LOOKBACK_DAYS=730` (`:49-50`). Debt/NCD filtered: symbols starting with a digit, `-RE/-PP/-W1` suffixes, security types not in `{EQ,BE,SME,SM,ST,BZ}` (`_normalize_symbol` `:213-229`, `_is_equity_issue` `:232-244`). On total failure existing rows are kept (no wipe). Upsert collapses duplicate symbols to the latest listing date.
- **Data sources & units:** prices in rupees; drawdowns in percent; `ipo_listings` currently **439 rows, all `nse_past_issues`**.
- **Decisions & why:** ATH measured *since listing* (not 52w) because the IPO base is the thesis; 5-15 % band avoids "falling knives"; primary source swapped because allIpo died.
- **Caveats / known limits:**
  - **OHLCV coverage:** Yahoo has no SME history, so many recent IPOs can't be classified. Brief: "86 of 218 recent IPOs still lack history"; live DB today: 88 of 224 in the last 365 days have no `ohlcv_daily` rows (D9). These show up as `skipped_no_history`, not as candidates.
  - `EQUITY_L` fallback has no issue price → U-turn uses ATH only, `issue_price` null.
  - Bhavcopy store often holds just the latest session ⇒ short-history confidence penalty.
  - Order of stage checks means Broken masks a true U-turn for > 15 % dips (by design, but surprising).
- **Tests:** `test_ipo_uturn.py` (pure `classify_stage` on synthetic bars), `test_ipo_fetcher.py` (parsing, debt filtering).
- **To change it safely:** `IpoUturnScanner.tsx` depends on stage strings (`"Broken (>15%)"` contains a literal `>15%`); if `DEFAULT_MAX_CORR` changes, rename the stage label; fetcher refresh is driven from `POST /api/ipo/refresh` and the scheduler in `05_data_pipeline.md`.

---

## 4. Canon Library Score — phase 1  (status: live)
- **Purpose:** One 0-100 composite from five classic frameworks (Graham/Buffett, Piotroski, Weinstein/Minervini trend, breakout-base, growth/momentum) plus preset shortlist tags. No LLM/RAG.
- **Files:** `backend/app/services/canon_score.py`; `backend/app/routers/canon_score.py`; `backend/tests/test_canon_score.py` (10); frontend `frontend/src/components/CanonScoreCard.tsx`, `frontend/src/api/canonScoreApi.ts`.
- **Endpoints / tables / jobs:** `GET /api/canon-score` (scope list), `GET /api/canon-score/{symbol}`. Reads `ohlcv_daily` (last 320 bars), `stock_unified_snapshot`, `stock_fundamentals`, `corporate_actions`, `financial_statement_year`. No writes/jobs.
- **How it works:**
  - Weights (`canon_score.py:86-90`): value_quality 0.22, piotroski 0.20, stage_trend 0.22, breakout_base 0.18, growth_momentum 0.18 (sum 1.00). Bands (`:92-95`): Strong ≥ 75, Good ≥ 60, Mixed ≥ 45, Weak ≥ 25, else Insufficient.
  - Overall = Σ(weight×score)/Σ(weight) over **evaluable** channels only (missing channels renormalised away, `:921-933`).
  - **Piotroski channel** (`:555-602`): calls `get_quality_scores(db, symbol, allow_network=False)` (DB-only so list scans never hit Yahoo); channel score = passed / tests_evaluable × 100; **channel weight scaled** = `0.20 × min(tests_evaluable, 9)/9`, so 3/9 evaluable carries only 6.7 % before renormalisation. `MIN_PIOTROSKI_TESTS=5` adds a `piotroski_partial_tests` gap. EV/EBITDA gaps from the disabled network probe are dropped.
  - Value/quality checks (equal-weight among evaluable): PE ≤ 15/25/40 → 100/70/40 else 15; PB ≤ 1.5/3/5 → 100/65/35 else 10; earnings stability (stdev of NI YoY over ≥ 3 yrs); D/E ≤ 0.5/1.0/1.5 → 100/70/40 else 10; current ratio ≥ 2/1.5/1 → 100/80/50 else 15; ROE ≥ 20/15/10 → 100/80/50 else 20; dividend record (≥ 3 actions in `DIVIDEND_LOOKBACK_YEARS=5` or yield ≥ 1 % → 100; ≥ 1 or > 0 → 60; else 20).
  - Stage/trend: price > SMA150 (`SMA_30W=150`), > SMA200, SMA150 > SMA200, SMA200 slope over `SLOPE_LOOKBACK=20` bars; base tightness `BASE_TIGHT_PCT=12`. Breakout/base: distance from 52w high, volume dry-up `VOL_DRYUP_RATIO=0.75` then expansion `VOL_EXPANSION_RATIO=1.25`, range contraction `RANGE_CONTRACTION_RATIO=0.55`. Needs `OHLCV_MIN_BARS=60`.
  - Growth/momentum = 0.6 × momentum_score + 0.4 × growth_visibility (reweighted if one missing).
  - Presets (`:844-881`): Graham-style value (value_quality ≥ 70 and PE ≤ 25 or unknown PE); Quality compounder (piotroski ≥ 70 and ROE ≥ 15); Stage 2 breakout (stage_trend ≥ 70 and breakout_base ≥ 65); Weinstein Stage 2 (stage_trend ≥ 75 and price>SMA150>SMA200); Growth momentum (≥ 70).
  - Confidence: High if ≥ 5 scored channels and ≤ 3 gaps; Medium ≥ 3 channels; else Low.
- **Data sources & units:** percent fields normalised via `units.normalize_pct`; never raises — failure returns `overall=None, band="Insufficient", data_gaps=["compute_failed"]`.
- **Decisions & why:** Piotroski down-weighting for thin coverage (user/GPT review: don't let 3 tests count like 9); `allow_network=False` to keep list endpoints fast (quality EV lookup was the slow path).
- **Caveats / known limits:** only 109 symbols have statements (so Piotroski is missing for the rest → renormalised away, inflating weight of trend channels); phase 1 only — no RAG/qualitative canon. Piotroski `passed/evaluable` is not the same number as the headline F-score.
- **Tests:** `test_canon_score.py`.
- **To change it safely:** `RULES` (`:115`) is echoed to UI; weights must sum to 1; `CanonScoreCard.tsx` reads `sub_scores[].key`; any change to `quality_scores` output keys (`piotroski.tests_evaluable`) breaks this.

---

## 5. Quality scores — Piotroski / Altman / EV-EBITDA + statement ingest  (status: live)
- **Purpose:** F-score, Altman Z, EV/EBITDA from annual Yahoo statements stored in `financial_statement_year`.
- **Files:** `backend/app/services/quality_scores.py`; `backend/app/services/financials_ingest.py`; `backend/app/models_financials.py`; `backend/app/routers/quality_scores.py`; `backend/tests/test_quality_scores.py` (16); frontend `frontend/src/components/QualityScoresCard.tsx`, `frontend/src/api/qualityScoresApi.ts`.
- **Endpoints / tables / jobs:** `GET /api/quality-scores?symbols=A,B`, `GET /api/quality-scores/{symbol}`, `POST /api/quality-scores/ingest` (background, guarded by `_ingest_lock`). Table **`financial_statement_year`** (singular; unique `(symbol, fiscal_year)` constraint `uq_financial_statement_symbol_year`; columns net_income, total_assets, operating_cash_flow, long_term_debt, current_assets, current_liabilities, shares_outstanding, revenue, gross_profit, retained_earnings, ebit, total_liabilities, fetched_at). Job `financials_ingest_weekly`: Sunday 21:00 UTC (≈ 02:30 IST Monday), `max_symbols=40` (`backend/app/services/snapshot_job.py:144-156,~581-586`). Live DB: 434 rows, **109 symbols** (ingested 2026-10-01).
- **How it works:**
  - **Piotroski** (`quality_scores.py:94-231`), 9 tests: ROA>0, OCF>0, ΔROA>0, OCF>NI, ΔLeverage(LTD/TA)<0, ΔCurrent ratio>0, no dilution (shares_c ≤ shares_p), ΔGross margin>0, ΔAsset turnover>0. Fixes of 2026-10-01: (a) **missing debt ⇒ unevaluable**, never silently 0 — exception only when LTD absent in BOTH years while total_liabilities is reported in both (treated as debt-free, delta 0, no point); (b) YoY tests require **adjacent fiscal years** (`cur == prior+1`) else `None` + gap `non_adjacent_fiscal_years`; (c) **ROA and asset turnover use beginning-of-year total assets** (NI_t / TA_{t−1}) when a third adjacent year exists (`roa_denominator="beginning_total_assets"`), else ending assets for both years with gap `roa_denominator_ending_assets`. Returns `score` = count of passed among evaluable, `tests_evaluable`.
  - **Altman** (`:238-338`): classic Z = 1.2·WC/TA + 1.4·RE/TA + 3.3·EBIT/TA + 0.6·MVE/TL + 1.0·Sales/TA; zones Safe > 2.99, Grey 1.81-2.99, Distress < 1.81. Z'' (6.56·WC/TA + 3.26·RE/TA + 6.72·EBIT/TA + 1.05·BE/TL) exists but is unused by default. Banks/NBFCs detected by sector/industry keyword hints (`_BANK_NBFC_HINTS`, `:47-59`; "bank", "nbfc", "financial services", "insurance", …) → `altman=None`, `financial_exclusion` payload, gap `financial_sector_excluded`, confidence "Low" (D6).
  - **Market-cap unit provenance fix** (`:341-377`): `market_cap_rupees(value, source)` → Screener (`screener`, `screener_cache`, trailing `*` stripped) is **crore × 1e7**; Yahoo/yfinance/tickertape/nse/bse are **absolute rupees**; unknown provenance → heuristic (< 1e7 ⇒ crore) and `inferred=True` (gap `market_cap_unit_inferred`). Source read from `stock_fundamentals.reconciliation_json["market_cap"]` (`:380-412`). `MVE_TL_EXTREME=1000` flags unit errors (`mve_tl_extreme`). Statement values are absolute rupees, so MVE/TL now matches units.
  - `QUALITY_SCORES_VERSION = "k2_units_v1"` (`:350`) returned in every payload; Yahoo cache cleared at import so a version bump starts clean.
  - **EV/EBITDA** (`:435-540`): Yahoo `enterpriseValue`/`ebitda` via `yf.Ticker(...).info`, NSE then BSE; **hard timeouts** `_YAHOO_TIMEOUT_S=3.0` per exchange attempt and `_YAHOO_BUDGET_S=5.0` total, worker thread abandoned (`pool.shutdown(wait=False)`, not joined); results (incl. misses) cached `_YAHOO_TTL_S=600` s (10 min). Fallback EV ≈ mcap + LTD (no cash) only if EBITDA known (gap `ev_approx_mcap_plus_ltd_no_cash`).
  - **`allow_network`** flag (`:542`): `False` ⇒ no Yahoo call, gap `ev_skipped_no_network`; used by Canon score, basket aggregates and all list scans.
  - Confidence: Low for financials; High if 9 tests evaluable and Z present; Medium if ≥ 6; else Low (`:622-631`).
  - **Ingest** (`financials_ingest.py`): yfinance annual financials/balance_sheet/cashflow; exact-label aliases only (no substring match — avoids "EBIT" ⊂ "Non Operating"); tries `.NS` then `.BO`; `_PER_SYMBOL_TIMEOUT_S=25`, `_INTER_SYMBOL_DELAY_S=0.75`, stops after `_MAX_CONSECUTIVE_FAILURES=5`; idempotent upsert on (symbol, fiscal_year).
- **Decisions & why:** GPT review (see `07_*`) found silent-0 debt, non-adjacent YoY, ending-assets ROA and crore/rupee mixing in MVE/TL; all fixed 2026-10-01. Hard timeouts because yfinance `.info` can hang and was blocking request threads.
- **Caveats / known limits:** only 109 symbols covered; Yahoo gives ~4 fiscal years (third adjacent year may be missing ⇒ ending-asset ROA); `retained_earnings` and `ebit` often missing ⇒ Altman gaps; EBITDA cannot be derived from EBIT alone; Yahoo `.info` is the only EV source.
- **Tests:** `test_quality_scores.py` (Piotroski edge cases, unit normalisation, exclusions).
- **To change it safely:** `financial_statement_year` is also read by turnaround, earnings thesis, canon score and basket aggregates; changing column names/units breaks all four. Bump `QUALITY_SCORES_VERSION` on any formula change. Never call with `allow_network=True` inside list loops.

---

## 6. Similar stocks  (status: live)
- **Purpose:** "Stocks like this" peer list plus a flag: is the stock's momentum signal sector-wide or stock-specific.
- **Files:** `backend/app/services/similar_stocks.py`; `backend/app/routers/similar_stocks.py`; `backend/tests/test_similar_stocks.py` (10); frontend `frontend/src/components/SimilarStocksPanel.tsx`, `frontend/src/api/similarStocksApi.ts`.
- **Endpoints / tables / jobs:** `GET /api/similar-stocks/{symbol}` (`n` default 5, max 20). Reads `stock_unified_snapshot`, `stock_momentum`, watchlist ∪ holdings. No writes.
- **How it works:**
  - 19 weighted features (`similar_stocks.py:25-44`): momentum_score 1.20, trend_score 0.80, fundamental_score 1.00, growth_visibility 1.00, mps 0.90, nms 1.10, frgs 0.90, egr_ratio 0.80, pe 0.70, roe 0.80, sales_growth 0.90, profit_growth 0.90, rank_1m 0.60, rank_3m 0.80, rank_6m 0.80, rank_1y 0.70, rank_52w 0.70, rank_ema 0.60, market_cap_band 0.50.
  - Robust z-score per feature across the tracked universe: `(v − median)/(1.4826·MAD)`; `MAD≈0 ⇒ z=0`; features with < 2 values are dropped (`:213-260`).
  - Weighted cosine on overlapping features using √w scaling; **`MIN_FEATURE_OVERLAP = 5`** else no score (`:263-291`); both-zero vectors ⇒ cosine 1.0.
  - Similarity = `(cos + bonuses + 1)/2 × 100`, bonuses `SECTOR_MATCH_BONUS=0.08`, `PHASE_MATCH_BONUS=0.05`, clamp 0-100 (`:294-302`).
  - Market-cap band in ₹ Cr: mega ≥ 100 000, large ≥ 20 000, mid ≥ 5 000, small ≥ 500, micro (`:63-69`); absolute-rupee values > 1 000 000 are converted to crore (heuristic).
  - Signal scope flag (`:345-402`): among same-sector peers (≥ `SECTOR_WIDE_MIN_PEERS=2`), share with the same momentum classification ≥ `SECTOR_WIDE_SHARE=0.50` ⇒ "sector-wide", else "stock-specific", else "unknown".
  - Top 3 "similar" / "different" feature chips by |z-delta| (`TOP_FEATURE_CHIPS=3`).
- **Data sources & units:** universe = watchlist ∪ holdings only (peers outside tracked set are invisible).
- **Decisions & why:** robust z (median/MAD) because scores are skewed and PE has outliers; cosine instead of Euclidean to compare shape.
- **Caveats / known limits:** small universe (≈ 109 tracked names) ⇒ sector peer counts are tiny and "sector-wide" is noisy; bonuses are additive on cosine not on final score; pe/market-cap units are heuristic; `nms`/`frgs` missing for many names lowers overlap.
- **Tests:** `test_similar_stocks.py`.
- **To change it safely:** `_methodology()` (`:406`) echoes weights to the UI; adding features means updating `UNIFIED_NUMERIC`/`RANK_FIELDS` too.

---

## 7. Sector rotation  (status: live)
- **Purpose:** Rolling sector momentum vs NIFTY — RS at 5/10/20 sessions, breadth, rank change and RRG-like quadrants, with RS time series.
- **Files:** `backend/app/services/sector_rotation.py`; `backend/app/routers/sector_rotation.py`; `backend/tests/test_sector_rotation.py` (7); frontend `frontend/src/components/SectorRotationPanel.tsx`, `frontend/src/api/sectorRotationApi.ts`. Depends on the sector backfill (see `05_data_pipeline.md`).
- **Endpoints / tables / jobs:** `GET /api/sector-rotation` (+ `windows`), `GET /api/sector-rotation/series` (`sector`, `days` 5-252 default 60, `window`). Reads `ohlcv_daily`, `stock_unified_snapshot.sector`, `price_cache.sector`, `index_history_cache` (`^NSEI`).
- **How it works:**
  - Constants (`sector_rotation.py:93-102`): `NIFTY_SYMBOL="^NSEI"`, `MIN_SECTOR_MEMBERS=3`, `THIN_FLAG=5`, `DEFAULT_WINDOWS=(5,10,20)`, `SERIES_DAYS_DEFAULT=60`, `DMA_FAST=20`, `DMA_SLOW=50`, `PRIMARY_WINDOW=20`.
  - Member return over W sessions = `close[t]/close[t−W] − 1`; sector return = equal-weight mean (median also emitted); **RS(W) = sector EW return − NIFTY return over same W** (fraction, 0.02 = +2 pp). NIFTY series merges `index_history_cache` range keys 1Y/6M/3M/1M by date.
  - Breadth: % of members above own SMA20 / SMA50, % positive over each W.
  - Rank by RS(W) desc; rank change = rank_prev(W) − rank_now(W) (positive = improved).
  - **RRG-like quadrant** (primary window = 20 if present else max): X = RS level, Y = RS change vs W sessions earlier; Leading X>0,Y>0; Weakening X>0,Y≤0; Lagging X≤0,Y≤0; Improving X≤0,Y>0 (`_quadrant`, `:204-220`).
  - Sector resolution per symbol: unified snapshot sector, else `price_cache.sector` (`.NS/.BO/bare`). Sectors with < 3 members excluded (`thin_sectors`); 3-4 members included with `thin_coverage=true`.
- **Data sources & units:** RS and returns as fractions (not percent); coverage reported in `coverage` (verified 545/551 symbols, 98.9 %, → **11 sectors, none thin**).
- **Decisions & why:** equal-weight (not cap-weight) baskets because universe is small and tracked names are not index-weighted; session-based (not calendar) windows; no smoothing.
- **Caveats / known limits:** 11 sectors after the sector backfill — before the backfill it was far fewer; quadrant is not true RRG (no JdK RS-ratio/momentum normalisation); `sector_index_return` overlay is info-only; docstring says "primary = max(windows)" but code prefers 20 (`_primary_window`, `:198-201`); depends on `ohlcv_daily` freshness.
- **Tests:** `test_sector_rotation.py`.
- **To change it safely:** `METHODOLOGY` dict (`:110`) is echoed; `SectorRotationPanel.tsx` expects quadrant strings; changing `MIN_SECTOR_MEMBERS` changes which sectors appear.

---

## 8. Growth scenarios + sector ranking  (status: live)
- **Purpose:** (a) 5/10-year bear/base/bull growth projections per stock (D11); (b) rank each tracked stock vs sector peers on five metrics (A3).
- **Files:** `backend/app/services/growth_scenarios.py`, `backend/app/services/sector_ranking.py`; `backend/app/routers/scenarios.py`; `backend/tests/test_growth_scenarios.py` (8), `backend/tests/test_sector_ranking.py` (6); frontend `frontend/src/components/GrowthScenariosCard.tsx`, `frontend/src/api/scenariosApi.ts`.
- **Endpoints / tables / jobs:** `GET /api/scenarios/growth/{symbol}`, `GET /api/scenarios/sector-ranking`, `GET /api/scenarios/sector-ranking/{symbol}`. No tables/jobs.
- **How it works (scenarios, `growth_scenarios.py:58-73`):**
  - `REVENUE_INDEX_TODAY=100` (absolute revenue isn't stored; index = 100·(1+cagr)^years).
  - Base revenue CAGR = `sales_growth` clamped to (−20, +40) %; base EPS CAGR = `profit_growth` clamped (−30, +50) %; if profit_growth missing: sales_growth × 1.10 when ROE ≥ 15 else × 1.0 (gap `eps_cagr_inferred_from_sales_growth`).
  - Multipliers default bear 0.50 / base 1.00 / bull 1.50; Growth Visibility modulation: GV ≥ 70 ⇒ bear 0.55 / bull 1.60; GV ≤ 40 ⇒ bear 0.45 / bull 1.30 (`:63-67`, `_scenario_multipliers`).
  - Bull CAGRs capped at `BULL_CAGR_CAP=0.50` (bull only — D7).
  - Terminal PE: with positive current PE = PE × {bear 0.70, base 0.90, bull 1.10}; else defaults {18, 22, 28} (gap `missing_pe`). Price implied = eps0·(1+g)^y × terminal PE; upside % vs last price; eps0 ≤ 0 ⇒ no price (`non_positive_eps`). Horizons `(5, 10)`.
  - Inputs priority: unified snapshot → `stock_fundamentals` → `screener_cache` → `price_cache` (PE/ROE/price); growth fields normalised to percent.
- **How it works (sector ranking, `sector_ranking.py:50-58`):** metrics `momentum_score, fundamental_score, growth_visibility, mps, roe`; percentile = share of peers ≤ self × 100, rank = 1-based position; **composite = equal-weight mean of available metric percentiles** (`COMPOSITE_WEIGHT=1.0`); < 2 peers with a metric ⇒ null + data gap. Reads `stock_unified_snapshot` first, falls back to `stock_momentum`, `portfolio_score_snapshots`, `stock_fundamentals`/`screener_cache`/`price_cache`. Peers = watchlist ∪ holdings in the same sector.
- **Data sources & units:** percent for growth/ROE; PE is plain ratio; scenarios are illustrative, not forecasts.
- **Decisions & why:** fully rule-based with every assumption echoed in `assumptions`; GV modulation so visible compounders get wider bull/narrower bear bands.
- **Caveats / known limits:** growth rates are one-period YoY/TTM extrapolated for 5-10 years without fade (the clamp is the only brake); EPS (not revenue) drives price; peer universe is the tracked set so sector percentiles are noisy; tie handling (D8).
- **Tests:** both test modules cover clamps, GV modulation, missing PE, ties.
- **To change it safely:** `assumptions` payload is rendered by the card; constants are duplicated in the module docstring (`:1-44`); don't move the cap to base/bear without updating the docstring/UI text.

---

## 9. Basket fundamental aggregates  (status: live)
- **Purpose:** Equal-weight fundamental KPIs for each KPI basket's current members (momentum / trend / fundamental).
- **Files:** `backend/app/services/basket_fundamental_aggregates.py`; `backend/app/routers/basket_aggregates.py`; `backend/tests/test_basket_fundamental_aggregates.py` (8); frontend `frontend/src/components/BasketFundamentalsStrip.tsx`, `frontend/src/api/basketAggregatesApi.ts`. Related: `basket_service.py` (membership log), `KpiBasketPanel/Tiles/DetailModal`.
- **Endpoints / tables / jobs:** `GET /api/basket-aggregates` (`top_n` default 7, clamp 1-50; `accounts`; `baskets`), `GET /api/basket-aggregates/{basket_id}`. Reads `kpi_basket_membership_log` (latest row per series/top_n), `stock_unified_snapshot`, `stock_fundamentals`, `holdings`, `financial_statement_year` (via quality scores).
- **How it works:**
  - `BASKET_IDS = ("momentum","trend","fundamental")` (`:45`); members = latest membership-log entry for (basket, top_n), else live top-N (`current_top_n_by_kpi`) (`resolve_current_members`, `:164-191`).
  - PE = **harmonic mean**, excluding PE ≤ 0 and **PE > 150** (`PE_OUTLIER_THRESHOLD=150.0`; counts reported as `excluded_negative` / `excluded_outliers`); ROE/ROCE/margins/growth = arithmetic mean; **D/E = median** (plain ratio); **Piotroski = arithmetic mean** via `get_quality_scores(db, sym, allow_network=False)` — DB-only (`:412`); sector concentration = top-sector share + **HHI = Σ share²** (0-1 scale, `:206-233`); overlap with user holdings = count + symbols.
  - Metric source: unified snapshot first (already canonical percent / plain D/E) then `stock_fundamentals` through `normalize_pct`.
  - **60 s TTL cache** keyed by (accounts, top_n, baskets), with per-key locks (`_AGG_TTL_S=60.0`, `:533-537`); `clear_aggregates_cache()` for tests.
  - Every block carries `coverage {used,total,pct}` and `method`.
- **Data sources & units:** percent (except D/E); baskets use equal weight regardless of basket score.
- **Decisions & why:** harmonic PE so one high PE doesn't dominate; median D/E so a levered outlier (or financials) doesn't skew; DB-only Piotroski so an aggregates call never hits Yahoo; top-5 vs top-7 selectable via `top_n` (UI default 7).
- **Caveats / known limits:** Piotroski mean only covers the 109 ingested symbols (check `coverage`); membership log is what the baskets *were* at the last log date, not necessarily today's live rank; HHI on few members is coarse; `top_n` without a log row falls back to live scores (`resolution_method="live_scores"`).
- **Tests:** `test_basket_fundamental_aggregates.py`.
- **To change it safely:** cache key changes require updating `clear_aggregates_cache`; `BasketFundamentalsStrip.tsx` reads `coverage` and `method`; membership log writer is in `basket_service.py`/`basket_cache_job.py`.

---

## 10. Watchlist health  (status: live)
- **Purpose:** Single 0-100 (plus A-F) score for a watchlist / holdings / all: signal quality, data freshness, conviction spread, data completeness.
- **Files:** `backend/app/services/watchlist_health.py`; `backend/app/routers/watchlist_health.py`; `backend/tests/test_watchlist_health.py` (8); frontend `frontend/src/components/WatchlistHealthCard.tsx`, `frontend/src/api/watchlistHealthApi.ts`.
- **Endpoints / tables / jobs:** `GET /api/watchlist-health` (`scope=watchlist|holdings|all`, optional `list_id`). Reads `watchlist_items/lists`, `holdings`, `stock_momentum`, `price_cache`, `stock_fundamentals`, `rerating_kpis`, `stock_unified_snapshot`. No writes.
- **How it works:**
  - **Weights** (`watchlist_health.py:38-41`): signal quality 0.35, freshness 0.25, conviction spread 0.25, completeness 0.15. Overall = Σ weight × sub-score (`:729-…`). Letter bands: A ≥ 85, B ≥ 70, C ≥ 55, D ≥ 40, else F (`:77-83`).
  - Signal quality (`:203-262`): `classification_score = 50 + 50 × (bullish_share − bearish_share)`; bullish = {Elite Momentum, Strong Bullish, Bullish}, bearish = {Bearish, Weak}; score = 0.60 × classification_score + 0.40 × mean momentum score (neutral 50 if missing).
  - Freshness (`:44-57`, `:265-316`): thresholds in hours — fresh/aging: price 24/72, momentum 48/168, fundamentals 336 (14 d)/1080 (**45 d**), rerating 48/168. Bucket scores fresh 100 / aging 55 / stale 15 / missing 0, averaged over 4 sources per symbol.
  - Conviction spread (`:319-390`): proxy = `conviction_score` else mean of GV/MPS/fundamental_score; score = 0.35 × stdev_score (`stdev/CONVICTION_STDEV_TARGET(18) × 100`, clamp) + 0.40 × high-conviction share (proxy ≥ `HIGH_CONVICTION_THRESHOLD=65`) × 100 + 0.25 × (1 − Low-confidence rerating share) × 100 (70 if none).
  - Completeness (`:392-443`): share of present cells over 6 keys (`momentum_score, classification, price, fundamentals, conviction_proxy, nms`).
  - Returns per-symbol "drag" list (`_drag_score`) and `data_gaps`.
- **Data sources & units:** all scores 0-100; timestamps from `price_cache.fetched_at`, `stock_momentum.updated_at`, `stock_fundamentals.updated_at`, `rerating_kpis.computed_at`.
- **Decisions & why:** deliberately a blend of *data trust* and *signal quality*, not just performance, so stale data is visible in the headline.
- **Caveats / known limits (reviewer notes, all still true):**
  - **"Dispersion is not diversification"** — the conviction component *rewards* high stdev of conviction scores, which measures score dispersion, not portfolio diversification; don't read it as a diversification metric.
  - **Fundamentals "stale at 45 days" vs 90-day cadence** — Screener refresh is ~90 days, so fundamentals are mostly stale by design (D12); this depresses freshness permanently.
  - **Stale price artefact** — `price_cache` historically had dead `.BO` duplicates/orphans; now 579 rows (542 `.NS`, 37 `.BO`); the lookup is by plain symbol (D13), so price freshness can read missing/stale falsely. Fix the key resolution or clean the table before trusting the price part.
  - Bullish/bearish label sets are hard-coded and must match `momentum._classify` labels.
- **Tests:** `test_watchlist_health.py`, plus `test_watchlist_metrics_unified.py` for the metrics feeding it.
- **To change it safely:** `_methodology()` (`:545`) is echoed to the card; weights must sum to 1.0; freshness thresholds are mirrored in the response `thresholds_hours`.

---

## 11. Signal timeline + daily delta, and signal alerts  (status: live)
- **Purpose:** Timeline of momentum score / classification flips per stock, a "what changed since the previous day" delta list, and persisted alert notifications when signals flip.
- **Files:** `backend/app/services/signal_timeline.py`, `backend/app/routers/signal_timeline.py`; `backend/app/services/signal_alerts.py`, `backend/app/routers/signal_alerts.py`, `backend/app/models_alerts.py`; `backend/tests/test_signal_timeline.py` (6), `backend/tests/test_signal_alerts.py` (11); frontend `frontend/src/components/SignalTimelineChart.tsx`, `DailyDeltaPanel.tsx`, `AlertsBell.tsx`, `frontend/src/api/signalTimelineApi.ts`, `signalAlertsApi.ts`.
- **Endpoints / tables / jobs:** `GET /api/signal-timeline/{symbol}` (`days` default 180, clamp 1-730), `GET /api/signal-timeline/daily-delta` (`scope`, `min_abs` default 5.0, `limit` 50 max 500); `GET /api/signal-alerts`, `GET /api/signal-alerts/unread-count`, `POST /api/signal-alerts/scan` (`since_hours` 1-168 default 24, `dry_run`), `POST /api/signal-alerts/mark-read`. Tables: `momentum_score_history` (**≈ 362,691 rows**, read-only here), `signal_history` (optional/empty), **`signal_alerts`** (id, symbol, alert_type, severity, title, detail_json, created_at, read_at, `dedupe_key` UNIQUE; currently 0 rows). Job **`signal_alerts_scan`**: Mon-Fri 17:55 IST (12:25 UTC, `snapshot_job.py:~571-577`), after unified at 17:45; Telegram alerts go at 18:00.
- **How it works (timeline/delta):**
  - Timeline: one point per calendar day = the latest `MomentumScoreHistory` row by `created_at` (`_latest_per_day`), symbol variants `{plain, .NS, .BO}`; flips = classification changed vs prior point. `trend_score` is **not persisted** in history (always null, flagged in `meta`).
  - Daily delta: per symbol, **"yesterday" = the last two days that have data for that symbol** (not calendar-yesterday; weekends/holidays safe); delta = smoothed_score(now) − smoothed_score(prev); an item is emitted if `|delta| ≥ min_abs` (default 5.0) OR classification flipped; sorted by |delta| desc. Symbols with < 2 days listed in `symbols_without_history`.
- **How it works (alerts, `signal_alerts.py:46-61`):**
  - `MOMENTUM_CROSS_LEVELS = (35, 50, 65, 80, 90)`, `SCORE_JUMP_MOMENTUM = 8.0`, `SCORE_JUMP_UNIFIED = 5.0` (nms / mps / growth_visibility, aligned with What's Changed). Types: `momentum_cross`, `classification_flip`, `phase_flip`, `score_jump`, `state_transition`. Severities `info|warn|high`.
  - Cross detection: level `lvl` crossed if `lo < lvl ≤ hi` between previous and current score (`_crossed_levels`); severity high if any crossed level ≥ 80 or score ≥ 80 or < 35, warn if any level ≥ 50, else info.
  - Sources: `StockMomentum` (prev vs current), `MomentumScoreHistory` (two latest rows per symbol with a row within window), `StockMetricChange` (phase_flip, unified score jumps), `StateTransition` + `DecisionHistory` (state_transition).
  - **`state_transition` alerts only for events whose `transition_date`/`decision_date` falls within the `since_hours` window** (`:346-424`) — never by `created_at`, so backfilled historical rows do not flood the first scan.
  - **Dedupe key = `SYMBOL|alert_type|YYYY-MM-DD`** (`_dedupe_key`, `:85-86`); candidates collapse per key keeping the highest severity; DB insert skips an existing key (unique constraint backs this up). So at most one alert per type per symbol per day.
- **Data sources & units:** scores on 0-100 scale; momentum history uses `smoothed_score`.
- **Decisions & why:** cross levels match `momentum._classify` boundaries so a cross ≈ classification change; event-date (not created_at) for state transitions after a first-run flood.
- **Caveats / known limits:** dedupe by day means a second, more severe cross the same day is dropped if the first was already stored; 362k history rows scanned via per-symbol queries (N+1) in `_from_momentum_history`; `signal_alerts` is currently empty in the real DB (no scan yet since wiring).
- **Tests:** `test_signal_timeline.py`, `test_signal_alerts.py` (dry-run path, dedupe, windowing).
- **To change it safely:** `ALERT_TYPES` strings are used by `AlertsBell.tsx` and the Telegram notifier; changing `_dedupe_key` format re-fires alerts; scheduler id `signal_alerts_scan` and Telegram 18:00 job ordering are coupled.

---

## 12. Earnings thesis tracker  (status: live; tables created on first use)
- **Purpose:** Track company guidance items versus actuals with deterministic Red/Yellow/Green grading and a per-company thesis rollup (intact / watch / at risk). No LLM colouring.
- **Files:** `backend/app/services/earnings_thesis.py`; `backend/app/routers/earnings_thesis.py`; `backend/app/models_thesis_tracker.py`; `backend/tests/test_earnings_thesis.py` (11); frontend `frontend/src/components/EarningsThesisTracker.tsx`, `frontend/src/api/earningsThesisApi.ts`.
- **Endpoints / tables / jobs:** `GET /api/earnings-thesis/overview`, `GET /api/earnings-thesis/rules`, `GET /api/earnings-thesis/{symbol}`, `POST /api/earnings-thesis/{symbol}/guidance`, `PUT /api/earnings-thesis/guidance/{item_id}`, `PUT /api/earnings-thesis/guidance/{item_id}/actual`, `DELETE /api/earnings-thesis/guidance/{item_id}`, `PUT /api/earnings-thesis/{symbol}/note`. Tables: **`guidance_items`** (symbol, metric, period `FYyy|QnFYyy`, target_value, target_high, weight 1-5, miss_band, source_note/date, thesis_note, actual_value/asof/note, timestamps) and **`thesis_notes`** (symbol PK, note). No job. Tables absent from current DB file until first call/restart (D10).
- **How it works:**
  - Metrics (`earnings_thesis.py:44-62`) with `(tol_kind, green_tol, yellow_band)`: revenue_growth_pct (pp, 1.0, 5.0); ebitda_margin_pct (pp, 0.5, 2.5); pat_growth_pct (pp, 2.0, 8.0); pat_margin_pct (pp, 0.5, 2.0); debt_to_equity (abs, lower-better, 0.05, 0.25); manual-only: order_book_value, capex, debt_reduction (rel, 0.05, 0.20).
  - Grade (`grade_value`, `:286-330`): shortfall = wrong-side distance (higher-better: target − actual; lower-better: actual − target; ranges use the low end for higher-better, high end for lower-better; `rel` kinds divide by |target|). shortfall ≤ green_tol ⇒ **green**; ≤ green_tol + yellow_band (or per-item `miss_band`) ⇒ **yellow**; else **red**. Sign flip (positive target, actual ≤ 0, higher-better) ⇒ red "contradicted". No actual ⇒ unknown. Stale actual caps green at yellow.
  - Staleness (`:65-72`): `STALE_DAYS_MANUAL=200`, `STALE_DAYS_SNAPSHOT=45`, `PRICE_STALE_DAYS=10`.
  - **Actuals derivation** (`derive_actual`, `:423-466`): manual `actual_value` wins (confidence high). Else, for a finished FY (period end before today) and metrics revenue/PAT growth, PAT margin, EBITDA margin → from `financial_statement_year` (YoY growth needs prior year > 0; PAT margin = NI/revenue; **EBITDA margin uses EBIT/revenue as a proxy**, basis `ebit_margin_proxy`), confidence "high". Otherwise → **snapshot proxy** from unified snapshot / `stock_fundamentals` (`sales_growth`, `profit_growth`, `operating_margin`, `net_profit_margin`, `debt_to_equity`), basis `ttm_proxy` / `ttm_proxy_fy_in_progress` / `latest_quarter_snapshot`, confidence "low", stale if > 45 days. Quarterly periods only derive when `stock_results_calendar.latest_quarter == period`. Non-derivable metrics require manual entry.
  - **Rollup** (`rollup`, `:333-366`; constants `HEAVY_WEIGHT=3`, `AT_RISK_RED_SHARE=0.40`, `WATCH_YELLOW_SHARE=0.50`, `MIN_COVERAGE=0.50`, `MAX_WEIGHT=5`): **at_risk** if any red with weight ≥ 3 or weighted red share ≥ 0.40; **watch** if any red, or weighted yellow share ≥ 0.50, or coverage < 0.50; **intact** otherwise (≥ 1 green, no red); unknown when nothing gradable.
  - Price overlay (50/200 DMA, distance from 52w high from `ohlcv_daily`, adjusted close preferred) is context only and never changes a grade.
  - Validation: symbol regex, period regex (`^(?:Q([1-4]))?FY(\d{2})$`, FY ends 31 March), finite values ≤ 1e12, note length caps (500/1000/300/4000).
- **Data sources & units:** growth/margins in percent; D/E plain ratio; period end dates: FY = 31 Mar, Q1 = 30 Jun, Q2 = 30 Sep, Q3 = 31 Dec of the prior calendar year.
- **Decisions & why:** colours only by rules (AI_ARCHITECTURE §23.3); snapshot actuals allowed but flagged low-confidence and capped; weights 1-5 so heavy items can trip "at risk" alone.
- **Caveats / known limits:** snapshot proxies are TTM, not period-exact; EBITDA margin is an EBIT proxy (understates); statement coverage limited to 109 symbols; non-derivable metrics (order book, capex, debt reduction) are always manual; DB tables empty/absent today so nothing has been exercised on real data.
- **Tests:** `test_earnings_thesis.py` (grading, rollup, period parsing, derivation).
- **To change it safely:** `RULES`/`METRICS` are served by `/rules` and rendered by the tracker; new metric needs `_SNAPSHOT_FIELD` entry if derivable; changing tolerances changes existing saved items' colours instantly (nothing is stored).

---

## 13. Lifecycle scatter, relative-strength heatmap, momentum popover  (status: live, frontend-only)
- **Purpose:** Visual helpers on the watchlist page; no backend of their own (use `WatchlistMetric` fields already served).
- **Files:** `frontend/src/components/LifecycleScatter.tsx` + `frontend/src/lib/lifecycle.ts`; `frontend/src/components/RelativeStrengthHeatmap.tsx`; `frontend/src/components/MomentumScorePopover.tsx`. Backing fields come from `backend/app/services/rerating_service.py` (`_lifecycle_coords`) and `backend/app/services/momentum.py`.
- **How it works:**
  - **Lifecycle scatter axes** (`rerating_service.py:416-429`, `lifecycle.ts:3-6,26-43`): **X = "Expectations priced in" = (valuation_stretch × 0.6 + crowding × 0.4)/100** (0-1); **Y = "Business acceleration" = (earnings_acceleration × 0.6 + FRGS × 0.4)/100** (0-1; null if either input missing; X is null if valuation_stretch or crowding missing). Points need non-null `lifecycle_x/lifecycle_y`. Phase colours for Accumulation, Momentum, Recognition, Euphoric, Post-Mania, Dormant; zone shading labels Value trap / Gold zone / Momentum chase / Euphoria.
  - **Relative-strength heatmap:** colour grid of watchlist stocks over a selectable metric (`momentum_score`, `rank_1m`, `rank_3m`, `rank_6m`, `rank_1y`, `nms`), values 0-100 mapped to colour bands (≥ 80 strong emerald … < 20 red), optional group by sector.
  - **Momentum popover:** shows score + classification, factor-rank bars and a formation note; price-channel weights are hard-coded in the component to mirror `momentum.py` Channel 1: 1M 12 %, 3M 22 %, 6M 22 %, 1Y 16 %, rel-volume 5 %, 52w position 5 %, EMA align 5 %, vs benchmark 8 %, vs sector 5 % (sum 100 %, verified against `momentum.py:109-116`); rank colour cuts 72 / 50 / 30.
- **Caveats:** popover weights are duplicated in the frontend — a change in `momentum.py` weights silently desyncs the popover; heatmap has no data-staleness indicator; scatter excludes stocks with missing valuation/crowding.
- **Tests:** none (frontend-only).
- **To change it safely:** update `lifecycle.ts` axis text and `rerating_service._lifecycle_coords` together; update popover weights when `momentum.py` weights change (see `02_scoring_momentum_rerating.md`).
