# 02 — Scoring, Momentum, Rerating, Units

Written from the actual code on 2026-10-01 (line refs are to that state). Format per `README.md`.
Related: pipeline detail (screener, event refresh, sector backfill, scheduler, tables) lives in
[05_data_pipeline.md](05_data_pipeline.md); backtest verdict on the 40% institutional weight and open review
findings live in [07_decisions_and_calibration.md](07_decisions_and_calibration.md); UI placement in
[06_frontend_map.md](06_frontend_map.md).

Scheduler overview for everything in this doc (IST; all in `backend/app/services/snapshot_job.py`):

| Job id | When | Lines | What |
|---|---|---|---|
| `stock_momentum_auto_refresh` | every `momentum_auto_refresh_minutes` = 15 (`config.py:22`) | 378-386 | `refresh_cached_momentum_batch` |
| `nifty_history_refresh` | Mon-Fri 08:15 (02:45 UTC) | 527-536 | `refresh_nifty_history` |
| `event_refresh_dirty` | Mon-Fri :15/:45, 08:45-17:15 | 538-550 | dirty-symbol cascade |
| `rerating_kpis_eod` | Mon-Fri 17:30 (12:00 UTC) | 551-559 | `refresh_rerating_kpis` |
| `unified_snapshot_nightly` | Mon-Fri 17:45 (12:15 UTC) | 560-569 | `build_unified_snapshot` |

There is **no** scheduled job for the regime detector — it is computed on demand (`GET /api/regime/current`) and
inside `_score_symbols` when the regime flag is on.

---

### Momentum composite  (status: live)
- **Purpose:** One 0-100 momentum score per tracked symbol (+ classification, AI signal, penalties, confidence) that
  blends price strength, institutional flow, delivery participation and trend/volume quality.
- **Files:** `backend/app/services/momentum.py` (1486 lines; scoring in `_score_symbols`),
  `backend/app/services/institutional_momentum.py`, `backend/app/services/delivery.py`,
  `backend/app/models.py` (`StockMomentum` :321, `MomentumScoreHistory` :383),
  `backend/app/schemas/common.py` (`WatchlistMetric`), `backend/app/config.py`.
  Tests: `test_momentum_regime_weights.py`, `test_watchlist_metrics_unified.py`.
- **Endpoints / tables / jobs:** tables `stock_momentum` (PK `symbol`; score, raw, previous, ranks, penalties_json,
  classification, confidence), `momentum_score_history` (append-only: raw_score, smoothed_score, penalty_total,
  classification, created_at), `institutional_momentum`, `delivery_metrics`/`delivery_daily_metrics`.
  Job `stock_momentum_auto_refresh` every 15 min. Cache TTL `momentum_cache_ttl_seconds` = 30 min (`config.py:21`).
  Read path: `get_watchlist_metrics` (`momentum.py:1115`); the UI calls it serve-stale (no network unless
  `force_refresh` / `bg_refresh_stale`). Consumed by `signal_alerts.py` (history), PIE, unified snapshot.
- **How it works:**
  1. *Channel 1 price* (`momentum.py:988-1004`): weighted mean of nine **percentile ranks** (ascending rank across
     the `stock_momentum` universe, `_percentile_rank` :583; n==1 → 50). Weights `PRICE_FACTOR_WEIGHTS_BASE`
     (:108-118): 1M 0.12, 3M 0.22, 6M 0.22, 1Y 0.16, RVOL 0.05, 52W 0.05, EMA 0.05, benchmark 0.08 (3M return minus
     `^NSEI` 3M, :821), sector 0.05. Renormalised over factors that have a value (`used_price_weight`).
  2. *Channel 2 institutional*: `institutional_momentum.smoothed_score` (falls back to raw `institutional_score`),
     :1006-1012. Built in `institutional_momentum.py`: bucket weights FII 0.40 / DII 0.25 / Promoter 0.20 /
     Retail 0.15 (:478-483, `_composite` :486 renormalises over present buckets); per-bucket
     `0.45*latest + 0.45*cumulative_4q + 0.10*50` (:290) plus persistence bonus; long-term FII floor 78/68/62 when
     FII 4Q cumulative ≥10 / ≥5 with 2Q streak / ≥3 with 3Q streak (:519-539); pledge penalty 18/12/5 for
     pledge ≥75/50/25 (+6 if QoQ rise ≥5), capped 22 (:498-516), applied after the floor (:624-634); hard cap 55 when
     price context is weak (:654-664). Its own smoothing `prev*0.7+new*0.3` (:669-677).
  3. *Channel 3 delivery* (`_delivery_score` :891-913): `(avg_delivery_1m-30)/50*100` clamped 0-100, plus bump by
     `ai_delivery_signal`: Strong Accumulation +15, Accumulation +10, Heavy Delivery +8, Distribution -10,
     Weak Delivery -8; result clamped 0-100; None if no 1M average.
  4. *Channel 4 trend/volume* (`_trend_volume_score` :916-930): simple mean of `rank_rvol`, `rank_ema`,
     `breakout_strength*100`, `rank_52w` (whichever exist).
  5. *Composite* (`COMPOSITE_WEIGHTS_BASE` :119-124): price 0.35 / institutional 0.40 / delivery 0.15 /
     trend_volume 0.10, **renormalised over channels that are not None** (`used_weight`, :1026-1035). If no channel
     has data: score None, classification "Unknown", confidence 0.
  6. *Penalties* (`_penalties` :643-655, subtracted from the raw composite, total capped at 35):
     High Volatility (`volatility_3m` > 70) 10; Deep Drawdown (`drawdown_from_52w_high` > 35) 15; Low Liquidity
     (`avg_volume_1m` < 100,000) 15; Pump-and-dump Risk (`return_1m` > 0.5 [=50%] and `relative_volume` > 3) 10;
     Weak Delivery Participation (`delivery_participation` < 40) 10.
  7. *Smoothing* (:1036-1039): `final = previous*0.7 + (raw - penalty)*0.3` when a previous score exists, else the
     penalised score; clamped 0-100. One `momentum_score_history` row is written per symbol per scoring pass (:1048).
  8. *Classification* (`_classify` :444-457): ≥90 Elite Momentum, ≥80 Strong Bullish, ≥65 Bullish, ≥50 Neutral,
     ≥35 Weak, else Bearish (None → Unknown). `_ai_signal` (:460-473): Elite→Leadership; Strong Bullish and
     RSI<75 (or None)→Accumulation; Strong Bullish/Bullish→Bullish; Neutral→Watch; Weak→Caution; Bearish→Avoid.
  9. *Confidence* (`_confidence` :658-671): share of 7 fields present (1M/3M/6M/1Y returns, RVOL, 52W distance,
     EMA alignment), minus 0.15 if 1M avg volume < 50,000.
  10. *KPI fields on read* (`get_watchlist_metrics` :1085-1110, 1197-1214, 1334-1336): rerating KPIs are read from
     `stock_unified_snapshot` first (E2, shipped 2026-10-01) via `_prefer_unified` — per-field coalesce:
     unified value if non-NULL else `rerating_kpi`. Fields taken unified-first (`_UNIFIED_RERATING_FIELDS`):
     `nms, nms_band, egr_ratio, egr_label, frgs, phase_label, risk_label`. Fields only on `rerating_kpi`
     (`_RERATING_ONLY_FIELDS`): `egr_norm, frgs_confidence, phase_confidence, lifecycle_x, lifecycle_y`. Two bulk
     `IN()` queries (unified + rerating) replace a single rerating query. Price/return/rank/momentum paths unchanged.
- **Data sources & units:** `stock_momentum` returns are **decimal ratios** (`return_1m` -0.19..0.33 in prod;
  `ret*100` used only for `return_1m_pct`, :816). `distance_from_52w_high` = last/52w-high **ratio** (0-1, 1.0 at
  the high, :824). `drawdown_from_52w_high`, `volatility_3m`, `delivery_participation` are **percent points**.
  Ranks are 0-100. Benchmark = `^NSEI` via Yahoo frames (:680-690). Sector label from
  `stock_momentum.sector`/unified/`price_cache` (see Sector rank).
- **Decisions & why:** Balanced 35/40/15/10 mix chosen to weight institutional flow most; institutional/delivery
  proxy quality and flow (docstring :56-58). Smoothing exists to stop score flicker between refreshes. Composite
  renormalises so missing channels neither inflate nor penalise (same idea as fundamental_score).
- **Caveats / known limits (open review findings — NOT fixed):**
  1. **Smoothing depends on refresh frequency.** The 0.7/0.3 blend runs on *every* `_score_symbols` pass (15-min
     scheduler + any force refresh), not per day, so the effective half-life is ~2 passes (~30 min), not "days".
     Force-refresh or cron-interval changes change score dynamics.
  2. **Penalties diluted.** Penalty is subtracted *before* the 0.3 weight, so a newly triggered penalty only enters at
     30% per pass (converges within a few passes; prod snapshot 2026-10-01: 56/109 symbols penalised, mean
     `penalty_total` 6.97, mean |score-raw| 6.98).
  3. **Institutional renormalisation can exceed 40%.** Missing delivery/trend channels redistribute weight: e.g.
     price+institutional only → institutional = 0.40/0.75 = 53%; institutional+delivery only → 73%.
  4. **Thin-sector benchmark double counting.** When `rank_sector` falls back to `rank_benchmark` (thin/unknown
     sector) the benchmark-relative factor effectively carries 0.08+0.05 = 0.13 of the price channel.
  5. **40% institutional weight is unvalidated** — see doc 07 for the backtest (`backend/scripts/backtest_balanced_weights.py`).
  6. Delivery-signal bump keys do not match the labels `delivery.py` actually emits (see Discrepancies below): only
     "Accumulation" and "Distribution" can ever fire.
  7. `momentum_score_history` has no pruning: 362,691 rows for 109 symbols since 2026-05-06 (prod, 2026-10-01);
     `signal_alerts.py` reads it.
  8. `get_watchlist_metrics` percentile ranks are computed over `stock_momentum` only (~109 tracked symbols), not the
     market — "rank" means rank within the tracked universe.
- **Tests:** `tests/test_momentum_regime_weights.py` (weights/flag/sector), `tests/test_watchlist_metrics_unified.py`
  (unified-first KPI read: prefers unified, falls back to rerating when NULL/missing, per-field coalesce).
- **To change it safely:** weights are module constants (`momentum.py:108-160`); the docstring :1-58 must be kept in
  sync. Score feeds `rerating_service` (via ranks), `basket_trend.trend_score_from_metric`, PIE market validation,
  `signal_alerts`, unified snapshot. Changing units of `stock_momentum` fields breaks penalties (`return_1m > 0.5`
  assumes ratio) and rerating (`distance_from_52w_high` ratio). Changing smoothing changes every stored score.

### Delivery channel inputs  (status: live)
- **Purpose:** NSE delivery % rollup feeding momentum channel 3 and institutional divergence signals.
- **Files:** `backend/app/services/delivery.py`; models `DeliveryMetric`, `DeliveryDailyMetric`.
- **Endpoints / tables / jobs:** tables `delivery_metrics` (avg_delivery_1m, ai_delivery_signal, …),
  `delivery_daily_metrics`; job `delivery_metrics_auto_refresh`. Source `NSE_MTO_URL` (delivery.py:19).
- **How it works:** `_strength` bands (≥70 Strong Accumulation, ≥55 Healthy Buying, ≥40 Neutral, ≥25 Weak
  Participation, else Speculative Activity; :158-168); `_trend` = last-5 vs prior-5 mean ±3pp (:172-182);
  `_ai_delivery_signal` (:185-204): price 1M > +3% & delivery up & avg ≥55 → "Strong Breakout"; up & delivery up →
  "Accumulation"; up & falling → "Weak Rally"; down & delivery up → "Distribution"; sideways (±3%) & delivery up →
  "Accumulation"; else "Neutral".
- **Data sources & units:** delivery % is percent points (0-100).
- **Decisions & why:** qualitative signal added to raw % so a modest average with a credible accumulation pattern still
  scores.
- **Caveats / known limits:** label mismatch with `_delivery_score` bumps (Strong Accumulation/Heavy Delivery/Weak
  Delivery never emitted by `_ai_delivery_signal`; "Strong Breakout", "Weak Rally" have no bump).
- **Tests:** none dedicated found.
- **To change it safely:** keep label vocabulary consistent between `delivery._ai_delivery_signal`,
  `momentum._delivery_score` and `institutional_momentum._generate_signals` (which consumes `ai_delivery_signal`).

---

### Sector relative rank — H2  (status: live)
- **Purpose:** `rank_sector` = where a symbol's 3M return sits among sector peers, using a wider peer pool than the
  ~109 tracked symbols so the rank is meaningful.
- **Files:** `backend/app/services/momentum.py` (`_resolve_sector_map` :521, `_ohlcv_return_3m_map` :490,
  `_expanded_sector_peer_returns` :544, `_percentile_maps` :594); `backend/app/services/sector_backfill.py`
  (tag backfill, detail in doc 05). Tests: `tests/test_momentum_regime_weights.py` (`test_thin_sector_falls_back_to_benchmark_rank`,
  `test_expanded_peers_enable_native_sector_rank`, `test_expanded_universe_from_price_cache_ohlcv`,
  `test_other_ranks_unaffected_by_sector_expansion`), `tests/test_sector_backfill.py`.
- **Endpoints / tables / jobs:** reads `stock_momentum`, `stock_unified_snapshot`, `price_cache` (sector),
  `ohlcv_daily` (closes); writes only `stock_momentum.rank_sector`. Sector backfill writes `price_cache.sector`.
- **How it works:** peer pool (read-only, not persisted): (1) `stock_momentum` sector+return_3m; (2) unified
  snapshot for symbols not in (1); (3) symbols with a known sector (momentum → unified → price_cache, first non-empty)
  but no cached return → 3M return from `ohlcv_daily` = `(close[-1]-close[-63])/close[-63]`, needs ≥63 closes
  within the last 400 days (:490-517). Group by sector; if a sector has `< SECTOR_PEER_MIN` (=5, :105) peers, or the
  symbol has no sector, `rank_sector` = `rank_benchmark` (:636-639). Otherwise ascending percentile within the sector
  group (`idx/(n-1)*100`). Only `rank_sector` uses the expanded pool; `rank_1m…rank_benchmark` stay scoped to
  `stock_momentum`.
- **Data sources & units:** `return_3m` decimal; sector vocabulary = Yahoo-style 11 sectors (`CANON_SECTORS`
  in `sector_backfill.py`:36-41: Technology, Healthcare, Industrials, Basic Materials, Consumer Cyclical,
  Consumer Defensive, Financial Services, Energy, Utilities, Real Estate, Communication Services).
- **Decisions & why:** before H2, lone/thin sectors collapsed to mid-rank 50 or coarse ladders; fallback to
  benchmark rank avoids that. Sector tag backfill raised OHLCV-symbol sector coverage to ~98.9% (verified read-only
  2026-10-01: 545 of 551 distinct `ohlcv_daily` symbols have a non-empty `price_cache.sector`; `price_cache` 579/579
  tagged; all 109 `stock_momentum` rows have sector and non-null `rank_sector`).
- **Caveats / known limits:** peers with no sector or <63 closes are excluded; the benchmark fallback double-counts
  benchmark (see Momentum caveat 4); per-sector sizes in prod: Industrials 131, Consumer Cyclical 85, Technology 79,
  Basic Materials 70, Healthcare 64, Financial Services 63, Consumer Defensive 34, Utilities 16, Real Estate 16,
  Communication Services 12, Energy 9 — Energy/Comm. are close to the 5-peer floor once filtered by return. The pool is
  recomputed on every scoring pass (4-5 full-table reads + OHLCV query) — a cost, not cached.
- **Tests:** as above. Run per README convention.
- **To change it safely:** `fundamental_score.py` has its own `SECTOR_PEER_MIN = 5` and uses only
  `stock_momentum.sector` (NOT this resolver). `sector_rotation`/`sector_ranking` have separate sector resolution
  (unified → price_cache). Changing sector vocabulary affects all of them.

---

### Regime-driven momentum weights — MOMENTUM_REGIME_WEIGHTS  (status: live-flagged-off)
- **Purpose:** Optionally tilt price-factor and composite channel weights by market regime.
- **Files:** `backend/app/services/momentum.py` (:125-186 tables + `_weights_for_regime`, :951-964 use);
  `tests/test_momentum_regime_weights.py`.
- **Endpoints / tables / jobs:** env var `MOMENTUM_REGIME_WEIGHTS` (truthy: 1/true/yes/on; default **false**,
  `_regime_weights_enabled` :163-166). No table.
- **How it works:** when on, `detect_regime(db)` label → absolute deltas added to base weights, then
  `_renorm_weights` (negatives floored at 0, sum to 1). Neutral = zero deltas. Risk-On price deltas: 1M +0.04, 3M
  +0.03, RVOL +0.02, 1Y -0.03, 6M -0.01, benchmark -0.03, EMA -0.02; composite price +0.05, inst -0.03, delivery
  -0.01, trend -0.01 (→ 0.40/0.37/0.14/0.09). Risk-Off price deltas: 1M -0.04, 3M -0.03, RVOL -0.02, 1Y +0.02,
  benchmark +0.04, EMA +0.02, sector +0.01; composite price -0.05, inst +0.02, delivery +0.02, trend +0.01 →
  **price 0.30 / institutional 0.42 / delivery 0.17 / trend 0.11** (matches brief). Detect failure → Neutral
  (warning logged, scoring never blocked, :955-960).
- **Data sources & units:** regime from `regime_detector` (below).
- **Decisions & why:** default OFF so live scores stay static until a backtest supports it; Risk-Off leans on
  institutional/delivery/benchmark-relative (quality/flow), de-emphasises short-horizon price.
- **Caveats / known limits:** regime is computed per `_score_symbols` call (DB-only, cheap but repeated); the regime
  itself is essentially one price series (see Regime detector); tilts are not backtested; flipping the flag changes
  every stored score at the next pass and interacts with smoothing (history mixes regimes).
- **Tests:** `test_regime_flag_defaults_off`, `test_regime_flag_accepts_truthy`, `test_risk_off_tilts_documented_directions`,
  `test_risk_on_tilts_documented_directions`, `test_neutral_matches_base_weights`,
  `test_score_symbols_flag_off_skips_regime_detect`.
- **To change it safely:** keep docstring (:22-58) and tilt tables in sync; tests assert directions.

---

### Regime detector  (status: live)
- **Purpose:** Advisory market regime (Risk-On / Neutral / Risk-Off; aliases Bull / Sideways / Correction) from
  NIFTY price, breadth and MMI; suggests a basket tilt but never changes basket math.
- **Files:** `backend/app/services/regime_detector.py` (666 lines), `backend/app/routers/regime.py`,
  `backend/app/services/index_history_refresh.py`, `frontend/src/api/regimeApi.ts`.
  Tests: `test_regime_detector.py`, `test_index_history_refresh.py`.
- **Endpoints / tables / jobs:** `GET /api/regime/current` (always 200; gaps/blockers in payload). Reads
  `index_history_cache` (`^NSEI`, range keys 1Y/6M/3M/1M merged by date), `index_cache` (live tip), `stock_momentum`
  (breadth), `mmi_cache`. Job `nifty_history_refresh` Mon-Fri 08:15.
- **How it works** (constants :97-132): up to 7 votes, each ±1/0 —
  `price_vs_50dma` (SMA 50; close > / < SMA), `price_vs_200dma` (SMA 200), `return_1m` (21 bars; > +2% / < -2%),
  `return_3m` (63 bars; > +5% / < -5%), `drawdown_from_52w_high` (peak of ≤252 closes; > -5% bull / < -12% bear),
  `breadth` (mean of share with `ema_alignment ≥ 0.7`, share with `return_1m > 0`, share with `rank_52w ≥ 70`;
  ≥0.55 bull / ≤0.40 bear), `mmi` (latest non-null `mmi_cache`; ≥70 +1 / ≤30 -1). Sum ≥ +2 → Risk-On; ≤ -2 →
  Risk-Off; else Neutral (:601-607). Advisory tilt `TILT_BY_REGIME` (:137-157): Risk-On aggressive +15% /
  defensive -10% / equity_multiplier 1.10; Neutral 0/0/1.00; Risk-Off -15% / +20% / 0.85.
  Confidence = filled slots / 7, -0.15 if no NIFTY history blocker; staleness from the **history** tip only
  (live `index_cache` overlay does not mask age): `age = today - last history bar`; stale if >3 days; confidence
  `-= 0.1*ceil((age-3)/3)` floored at 0.2; data gap `nifty_history_stale_<N>d` when age >5 (:609-636).
  Live `index_cache.last_price` replaces/append the series tip (:316-331).
  `index_history_refresh.refresh_nifty_history`: merges daily rows, no-op if tip ≤1 day old, else fetches from the
  tip (Yahoo `_yf_download_closes`, fallback `_fetch_history_points` 3mo/1mo) and writes to all 4 daily range keys;
  idempotent, never raises, returns `{status, rows_added, latest_bar}`.
- **Data sources & units:** closes from `index_history_cache.data_json` (`[{date, close}]`); breadth from
  `stock_momentum` (ratios for returns, 0-1 for ema_alignment, 0-100 rank). Prod check 2026-10-01: `^NSEI` 1M/3M/6M/1Y
  rows fetched 2026-09-30 18:24 UTC; other indices (`^BSESN`, `^NSEBANK`, `^CNXIT`, `^CNX100`) last topped up
  2026-08-03 / 06-25 — only NIFTY is refreshed.
- **Decisions & why:** DB-only (never calls external APIs from the detector) so it is fast and safe inside scoring;
  top-up job added separately to stop history going stale (staleness penalty exists for that reason).
- **Caveats / known limits (reviewer concerns, open):** five of the seven votes are the same NIFTY price series
  (50DMA, 200DMA, 1M, 3M, drawdown), so a price move swings the regime on correlated votes; `confidence` is **data
  completeness** (filled slots), not certainty about the regime; breadth is computed on the ~109 tracked symbols, not
  the market; ±2 thresholds and cut-offs are hand-set and unvalidated; MMI row can be stale (no age check).
- **Tests:** `test_regime_detector.py` (SMA/returns, drawdown vote, staleness steps, bull/bear votes, missing NIFTY
  blocker, synthetic history, stale confidence, tilt table), `test_index_history_refresh.py` (no-op, merge,
  Yahoo failure, exception path, idempotent).
- **To change it safely:** `RULES_DOC` (:166-221) is returned in the API — update with constants. `momentum.py`
  consumes only `regime` label. Basket tilt is advisory only; nothing reads it to rebalance.

---

### Rerating stack (NMS, EGR, FRGS, Phase, Risk, lifecycle)  (status: live)
- **Purpose:** "Narrative Momentum Score" family: how strong/crowded/expensive the price re-rating is vs business
  acceleration, with lifecycle phase and risk label. (NMS here = **Narrative Momentum Score**, distinct from NMS-MB.)
- **Files:** `backend/app/services/rerating_service.py` (566 lines), `backend/app/models.py` (`ReratingKpi` :1204),
  `backend/app/services/snapshot_job.py` (job), `backend/app/services/event_refresh.py` (per-symbol path),
  `backend/app/services/basket_trend.py` (`trend_score_from_metric`). Tests: `tests/test_rerating_service.py`.
- **Endpoints / tables / jobs:** table `rerating_kpi` (PK symbol: nms, nms_band, price_regime, earnings_acceleration,
  narrative_crowding, mcs, historical_similarity, frgs, frgs_confidence, egr_ratio, egr_norm, egr_label,
  expected_growth_index, price_rerating_index, phase_label, phase_confidence, risk_label, lifecycle_x, lifecycle_y,
  confidence, computed_at). Batch `refresh_rerating_kpis(db)` (:510); job `rerating_kpis_eod` Mon-Fri **17:30 IST**
  (registered 2026-10-01 — before that `_refresh_rerating_in_session` existed but was never scheduled, so
  `rerating_kpi` only changed on manual/event refresh; prod rows were all computed 2026-09-30 20:55 UTC). Runs before
  `unified_snapshot_nightly` (17:45).
- **How it works:**
  - `price_regime` (:64-78): weighted mean of ranks — 52W 0.25, 3M 0.20, 6M 0.20, 1Y 0.15, EMA 0.10, benchmark 0.10.
  - `earnings_acceleration` (:84-107): profit_growth/60 (0.40), sales_growth/50 (0.30), ROE/30 (0.20), OPM/30 (0.10)
    each ×100 clamped; +10 if profit_growth > sales_growth; clamp 0-100.
  - `narrative_crowding` (:126-137): `rank_rvol` 0.40, `high_vol_days_30d/15*100` 0.35, **closeness to 52W high ×100**
    0.25. K5 fix (2026-10-01): `_closeness_to_52w_high_pct` (:113-123) treats the stored ratio as closeness
    (`v*100`; values >1.5 assumed already percent), replacing the earlier `100 - ratio` which inverted the signal.
  - FRGS (:143-191): weights guidance 0.25, order book 0.20, EPS revision 0.20, margin expansion 0.10, capex 0.10,
    mgmt commentary 0.10, sector tailwind 0.05. Guidance / EPS revision / mgmt are **stubs at 50**; order book, capex,
    sector come from `MultibaggerResearch` manual scores ×10; margin expansion = `50 + (profit_g - sales_g)*2`.
    Weighted over present parts; default 50. Confidence "Medium" if ≥3 real (non-stub) channels else "Low".
  - EGR (:200-261): `expected_growth_index` = mean of clamp(profit_g/5), clamp(sales_g/5), clamp(ROE/30*10) (0-10);
    `price_rerating_index` = mean of `rank_3m/10`, `rank_6m/10` and **PE stretch** `clamp(pe/60*10)` when PE > 0
    (K5 fix 2026-10-01: PE now included; the stored `price_rerating_index` is exactly the denominator of the ratio).
    `egr_ratio = eg/pr` (3dp). `egr_norm`: >1.8 → 85+(r-1.8)*15; 1.2-1.8 → 65-85; 0.9-1.2 → 45-65; 0.7-0.9 → 25-45;
    <0.7 → r/0.7*25. Labels (`_egr_label`): >1.8 strong, >1.2 healthy, >0.9 fair, >0.7 expensive, else dangerous.
  - NMS (:291-312): `0.25*price_regime + 0.20*earnings_acc + 0.15*MCS + 0.15*FRGS + 0.10*EGR_norm +
    0.10*crowding + 0.05*similarity`, renormalised over present parts; **MCS and similarity are stubs = 50**
    (:446-447). Bands (`_nms_band`): <40 weak, <60 emerging, <75 recognition, <85 late_momentum, else euphoric_risk.
  - Phase (`_phase` :316-361, first match wins): Post-Mania (nms>80, crowd>80, egr<35); Euphoric (nms>75, crowd>70,
    valuation_stretch>75); Momentum (nms>60, trend>60, egr>45); Recognition (50≤nms≤75, frgs>50, egr>55);
    Accumulation (nms<55, frgs>50); else Dormant. `valuation_stretch = clamp(pe/60*100)`; `trend_score` from
    `basket_trend.trend_score_from_metric` ×100. Missing inputs default to 50 in the rules.
  - Risk (`_risk_label` :366-411): additive points — nms>80 +2 / >70 +1; egr<35 +2 / <45 +1; crowd>80 +2 / >65 +1;
    val>80 +2 / >65 +1; vol3m>35 +1; score ≥7 Severe, ≥5 High, ≥3 Medium, else Low.
  - Lifecycle coords (`_lifecycle_coords` :415-430): `x = (valuation_stretch*0.6 + narrative_crowding*0.4)/100`;
    `y = (earnings_acceleration*0.6 + FRGS*0.4)/100` (y None if either missing; x None if valuation or crowding missing).
  - Overall `confidence`: "Medium" iff fundamentals have growth data and `rank_52w` exists; else "Low" (never High
    because MCS is stubbed).
- **Data sources & units:** `StockMomentum` ranks (0-100), `distance_from_52w_high` ratio, `volatility_3m` percent;
  `StockFundamentals` growth/ROE/OPM as **percent points**, `pe` raw; `InstitutionalMomentum` (only passed in, unused
  in current formulas); `MultibaggerResearch` manual 0-10 scores. Note rerating reads `StockFundamentals` **without**
  `normalize_pct` — it relies on the stored percent scale of `stock_fundamentals` (see Units).
- **Decisions & why:** deterministic rule engine with priority order for phase (spec tie-break); stubs explicit so
  confidence degrades instead of inventing data; EGR explicitly excludes PEG (spec §12.13 D1).
- **Caveats / known limits:** `refresh_rerating_kpis` iterates **watchlist symbols only** (`WatchlistItem`,
  :513) — holdings not on a watchlist get no rerating row (prod: 105 rerating rows vs 111 unified); MCS/similarity/
  guidance/EPS-revision/mgmt are constants, so ~35-55% of FRGS and 20% of NMS carry no information; PE is used in
  both EGR's denominator and valuation_stretch (double use); thresholds are hand-set. Prod phase mix 2026-09-30:
  Dormant 69, Accumulation 18, Recognition 11, Momentum 6, Euphoric 1.
- **Tests:** `test_rerating_service.py` (closeness ratio/percent/clamp, crowding example,
  `price_rerating_index` equals EGR input / None without momentum).
- **To change it safely:** readers: `momentum.get_watchlist_metrics` (via unified), `unified_snapshot`,
  `whats_changed` (tracks nms/frgs/phase/nms_band/egr_label/risk_label), PIE, `LifecycleScatter` UI (x/y).
  If the ratio/percent scale of momentum or fundamentals changes, re-check closeness and growth normalisers.
  Per-symbol path in `event_refresh._refresh_rerating_one` duplicates the column list — update both.

---

### NMS-MB — Next Multibagger Score  (status: live)
- **Purpose:** Fundamental "find it before it is a multibagger" score on the Analyze/Multibagger page; evolved
  headline vs the legacy Multibagger Score.
- **Files:** `backend/app/services/growth_pillars.py` (`NMS_MB_WEIGHTS` :33-44, `compute_nms_mb_score` :385,
  `compute_growth_pillars` :308), `backend/app/services/multibagger_service.py` (`screen_stocks` :342, `_gem_dict`
  :286, `take_snapshot` :561), `backend/app/routers/multibagger.py`, `wiki/NMS_NEXT_MULTIBAGGER_SCORE.md` (spec).
  Frontend: `MultibaggerDashboard.tsx` etc. (doc 06).
- **Endpoints / tables / jobs:** `GET /api/multibagger/screen`, `/research`, `POST /research`, `PUT/DELETE
  /research/{id}`, `POST /research/{id}/snapshot`, `GET /research/{id}/history`, `GET /research/{id}/suggest-scores`,
  `GET /universe/status`, `POST /universe/refresh`. Tables `multibagger_research`, `multibagger_quarterly_scores`.
  Screen response adds `nms_mb_score`, `nms_mb_tier`, `promoter_quality` next to legacy `multibagger_score`/`tier`.
- **How it works:** ten 0-10 pillars × integer weights summing to 100, display = `sum/10` (0-100):
  earnings_visibility 18, revenue_scalability 15, order_book 12, mgmt_execution 10, industry_tailwind 10, capex 10,
  margin_expansion 8, institutional_conviction 7, valuation_comfort 5, promoter_quality 5 (matches the wiki spec
  §2). Legacy weights (`LEGACY_MULTIBAGGER_WEIGHTS` :19-30 / `SCORE_WEIGHTS` in `multibagger_service.py`:34-45): 12,12,10,
  8,10,12,8,8,12(moat),8. Auto pillars: revenue = clamp(sales_g/5); earnings = 0.6*clamp(profit_g/5) +
  0.4*clamp(ROE/30*10); margin = OPM pts (4/3/2/1 at >20/>15/>10) + 3 if profit_g>sales_g else 1 + NPM pts (3/2/1 at
  >12/>8); institutional (NMS-MB) = `clamp(5 + 0.5*fii_change + 0.3*dii_change)` (legacy = `5 + 2*fii_change`);
  valuation: PEG <0.8→9, ≤1.2→7, ≤2→5 else 2 (PE fallback <12→9, ≤20→7, ≤35→5, else 2); promoter quality: base 5, +2/+1
  for holding ≥50/≥35, -1 <25, ±1.5 for promoter_change >0.5/<-0.5, -2/-1 for pledge >25/>10. Manual pillars
  (mgmt, order book, capex, moat, industry tailwind) default 5 until a `MultibaggerResearch` row sets them. Tiers
  (`tier_from_score`): A ≥90, B ≥80, C ≥70, else Reject. An `observed` flag per pillar tracks real vs default-5
  values (coverage used by PIE). `screen_stocks` default filters: mcap 1500-2500 Cr, sales_growth ≥15, ROCE ≥15,
  sorted by legacy `multibagger_score`.
- **Data sources & units:** `compute_growth_pillars` normalises fundamentals with `units.normalize_pct` (source from
  `fund.source`); market cap normalised to crore (`_market_cap_crore`: >1,000,000 → /1e7).
- **Decisions & why:** NMS-MB naming avoids collision with Narrative NMS (§12.13); moat folded out (replaced by
  promoter quality) — spec notes moat as v2 decision; both scores run side by side ("Migration" in spec §6).
- **Caveats / known limits:** see Discrepancies: wiki header still says "Spec only — not implemented"; wiki §5.3
  promoter formula differs from code; `multibagger_service.compute_sub_scores` (used for the displayed `sub_scores`
  and the quarterly snapshot columns) reads **un-normalised** `fund.*` fields while `growth_pillars` normalises; quarterly
  snapshots persist only the legacy `multibagger_score`/`tier` and the legacy sub-scores, not `nms_mb_score`; filters in
  `screen_stocks` compare raw `fund.sales_growth`/`roce` without normalising. Five pillars are manual defaults for
  most symbols.
- **Tests:** `tests/test_growth_pillars.py` (unittest), no dedicated multibagger_service test found.
- **To change it safely:** `growth_pillars` also powers GV (D2) and MPS (D3) — pillar helpers are shared; update
  `wiki/NMS_NEXT_MULTIBAGGER_SCORE.md` and the canvas backlog if weights change; `unified_snapshot` copies
  `nms_mb_score` from `portfolio_score_snapshots`.

---

### Fundamental score (0-100)  (status: live)
- **Purpose:** Price-free business-health composite used by watchlist, unified snapshot, PIE.
- **Files:** `backend/app/services/fundamental_score.py` (340 lines); call sites `momentum.py:1283-1290`,
  `unified_snapshot.py:283-293`.
- **Endpoints / tables / jobs:** no table of its own; result stored as `stock_unified_snapshot.fundamental_score`;
  read live in `get_watchlist_metrics`.
- **How it works:** five pillars, each a sector-relative percentile rank 0-100 (`_pct_rank_in_group`: `(below +
  0.5*equal)/n*100`), weights (:31-35) Quality 0.35 (mean of ROE↑, ROCE↑, OPM↑, D/E↓), Governance 0.22
  (`_governance_score` :180-209: promoter 4Q cumulative clamped ±10 → 0-100 weight 0.50; pledge level `100 - p/75*100`
  weight 0.30; pledge change `100 - 4*chg` if rising else 100, weight 0.20), Growth 0.18 (sales↑, profit↑),
  Valuation 0.15 (PE↓, PEG↓, P/B↓, positives only), Delivery 0.10 (1Y return rank — value-trap filter). Sector peers
  `< SECTOR_PEER_MIN` (5, :44) → rank against the full pool. Composite = weights renormalised over non-null pillars;
  **suppressed (None) when Delivery is the only pillar with data** (:322-328). `data_coverage` = sum of weights of
  present pillars (0-1, rounded 4dp) is returned for partial-score flagging.
- **Data sources & units:** pool = every `stock_fundamentals` row left-joined to `stock_momentum.sector`
  (`_load_pool_frame` :98-180; sector "_UNKNOWN_" if null); P/B from `price_cache` price / `book_value`. Growth/ROE/OPM
  are read as stored in `stock_fundamentals` (percent) **without** `normalize_pct`; D/E plain ratio.
- **Decisions & why:** missing pillars excluded so they neither inflate nor penalise; delivery suppression stops a
  price-only number posing as fundamentals.
- **Caveats / known limits:** `_load_pool_frame` triggers a **live multi-source fetch** for any required symbol with no
  `stock_fundamentals` row (:108-115) — a network side effect inside a scoring call; sector comes only from
  `stock_momentum.sector`, so non-tracked symbols fall in `_UNKNOWN_` (ranked against the full pool); in
  `unified_snapshot` governance inputs are passed as `promoter_cumulative_4q = None` because `InstitutionalMomentum`
  has no `promoter_cumulative_4q` attribute (the `hasattr` guard at :275-280 skips it), whereas `momentum.py` derives it
  from `signals_json` (:1222-1234) — the two call sites can produce different governance scores for the same symbol.
- **Tests:** none dedicated found.
- **To change it safely:** exposed on `WatchlistMetric` (+ sub-scores, coverage); PIE and UI read
  `fundamental_score`; keep weights in sync with wiki §12.12.

---

### Units and normalisation  (status: live)
- **Purpose:** One canonical unit for fundamentals across sources: PERCENT for `roe, roce, sales_growth,
  profit_growth, operating_margin, net_profit_margin, dividend_yield`; PLAIN RATIO for `debt_to_equity`.
- **Files:** `backend/app/services/units.py`, `backend/app/services/fundamentals.py` (`_ratio_pct` :102,
  `_yahoo_debt_to_equity_ratio` :141, `ScreenerSource` :230, `_screener_growth_pct` :219),
  `backend/app/services/screener_refresh.py`, `backend/app/services/unified_snapshot.py`,
  `backend/app/services/growth_pillars.py` (`_fund_norm`). Tests: `tests/test_units.py`, `tests/test_screener_parse.py`.
- **Endpoints / tables / jobs:** `screener_cache` (raw, stores **ratios**), `stock_fundamentals` (stores percent),
  `stock_unified_snapshot` (canonical).
- **How it works:** `normalize_pct(value, field, source)` (`units.py:80-130`): NaN/None → None; `debt_to_equity` →
  `_normalize_debt_to_equity`; non-percent fields returned as-is; percent fields: source in
  `_RATIO_SOURCES` ({screener, screener_cache}) → ×100 always; source in `_PERCENT_SOURCES` ({fundamentals,
  stock_fundamentals, yahoo, tickertape, screener+yahoo, screener+tickertape, unified, price_cache}) → unchanged;
  unknown/empty ("auto") → heuristic `abs(v) <= 1.5` ⇒ ×100 (logged). D/E: ratio sources unchanged; `abs(v) > 10` ⇒ /100
  (Yahoo percent-style, logged) for percent or unknown sources. `fundamentals._ratio_pct(value, scale=…)`: `"ratio"`
  always ×100 (Yahoo ROE/margins/growth); `"percent"` unchanged (Screener/Fincrux numbers); `"auto"` legacy heuristic
  only for `abs(v) < 1.0` ⇒ ×100 (values 1-2 are left alone to avoid STLTECH-style 1.24% → 124). Yahoo D/E is always
  /100 on fresh fetches (`_yahoo_debt_to_equity_ratio`); Yahoo dividend yield: `abs(v) <= 1` ⇒ ×100.
  Screener parser fix (`screener_refresh.py:53-56, 82-118`): `_parse_compounded_growth` slices the ~400 chars after
  "Compounded Sales/Profit Growth", cuts at the next block heading, then tries periods in `_GROWTH_PERIOD_PREFERENCE`
  = ("3 Years", "TTM", "3 Year", "3 Yrs"); previously the naive "label + next number" read "10" from "10 Years" →
  every symbol got 0.10 (10%). `ScreenerSource` in `fundamentals.py` now reuses `parse_screener_page_text`
  (via `_screener_growth_pct`, ratio×100 → percent) instead of its own naive match (2026-10-01).
- **Data sources & units:** **stored-scale policy** — `screener_cache` stores RATIOS on purpose (changing it means
  updating every consumer; documented in `screener_refresh.py` header), `stock_fundamentals` stores PERCENT,
  unified snapshot **normalises per field** with the row's source (`unified_snapshot._s` :89-111, screener source
  "screener", fundamentals with `fund.source`). D/E stored plain ratio everywhere.
- **Decisions & why:** source-declared scale preferred over value heuristics so tiny legitimate percents (0.5% yield)
  are not inflated; heuristics only when the scale is unknown.
- **Caveats / known limits:** `rerating_service`, `fundamental_score` and `multibagger_service.compute_sub_scores`
  read `stock_fundamentals` directly and assume percent (only `growth_pillars` applies `normalize_pct`); a row from an
  unknown `source` string falls to the heuristic (logged at INFO); `ScreenerSource` is disabled by default
  (`settings.screener_api_enabled = False`, `config.py:35`); `_ratio_pct` "auto" is still heuristic for Tickertape
  fields (:420-430).
- **Tests:** `test_units.py` (screener ratio→percent, fundamentals passthrough, unified passthrough, heuristics,
  D/E Yahoo style, `_ratio_pct` scale variants, Yahoo D/E & dividend, `ScreenerSource` uses period-aware parser);
  `test_screener_parse.py` (3Y not 10, TTM fallback, top-card metrics, decade label).
- **To change it safely:** any new fundamentals source must declare its scale; add its name to the
  `_RATIO_SOURCES`/`_PERCENT_SOURCES` set; add a `test_units.py` case.

---

### Unified snapshot  (status: live)
- **Purpose:** One materialised row per symbol merging price, fundamentals, momentum, rerating, institutional and PIE
  scores so features read one table.
- **Files:** `backend/app/services/unified_snapshot.py`, `backend/app/routers/unified.py`,
  `backend/app/models.py` (`StockUnifiedSnapshot` :1074); `backend/app/services/whats_changed.py`.
  Tests: `tests/test_watchlist_metrics_unified.py`, `tests/test_whats_changed.py`, `tests/test_integration_wiring.py`.
- **Endpoints / tables / jobs:** table `stock_unified_snapshot` (PK symbol); job `unified_snapshot_nightly` Mon-Fri
  17:45 IST; also rebuilt per symbol by event refresh. `build_unified_snapshot(db, symbols=None)` (:175).
- **How it works:** target = watchlist ∪ holdings (`_all_symbols` :76-79). Price: Kite holding price > `price_cache`.
  Fundamentals per field: `screener_cache` if `fetch_status == "ok"` else `stock_fundamentals`, each normalised with
  `normalize_pct` (`_UNIT_FIELDS` :57-67). Momentum/rerating/institutional/PIE fields copied. `sector` = `price_cache.sector`
  only (:126). **price_cache key bug fixed:** `price_cache` keys are `SYMBOL.NS`/`SYMBOL.BO` while watchlist/holdings are
  bare symbols; the old lookup missed them and left `sector` (and price) empty. Now the query expands to
  plain/.NS/.BO variants and indexes under the bare symbol preferring `.NS > .BO > bare` (:186-210). Prod 2026-10-01:
  111/111 unified rows have a sector. `trend_score` = `basket_trend.trend_score_from_metric` ×100;
  `fundamental_score` from `compute_fundamental_scores`. On update of an existing row, `whats_changed.record_change`
  is called with before/after tracked values (:318-323) before columns are overwritten.
- **Data sources & units:** canonical percent / plain D/E; `nms_mb_score`, `growth_visibility`, `mps` from the latest
  `portfolio_score_snapshots`; `conviction_score` always None (recomputed on demand).
- **Decisions & why:** single downstream table avoids 6+ joins per request; reading KPIs unified-first (E2) lets
  watchlist and PIE agree.
- **Caveats / known limits:** governance inputs to `fundamental_score` here are missing the promoter 4Q term (see
  Fundamental score); duplicated/dead `ret_1y` lines (:272-273); `nms_mb_score` only as fresh as the last PIE run.
- **Tests:** as above.
- **To change it safely:** `momentum._UNIFIED_RERATING_FIELDS` depends on column names; adding a tracked metric needs
  `whats_changed.TRACKED_FIELDS`.

### What's Changed (D12)  (status: live)
- **Purpose:** Record material before/after moves of key scores when the unified snapshot rebuilds.
- **Files:** `backend/app/services/whats_changed.py`, `backend/app/models.py` (`StockMetricChange` :1279),
  `backend/app/routers/*` (recent changes endpoint), `tests/test_whats_changed.py`.
- **Endpoints / tables / jobs:** table `stock_metric_changes` (symbol, change_date, quarter_label, changes_json,
  headline ≤200 chars, created_at).
- **How it works:** thresholds (:22-30) — numeric `growth_visibility`, `mps`, `nms`, `frgs`: |delta| ≥ 5.0; categorical
  `phase_label`, `nms_band`, `egr_label`, `risk_label`: any flip where both before and after are non-empty. No "before"
  → nothing. **One row per symbol per day**: a second change on the same day merges (keeps the earliest "before", newest
  "after", recomputes delta, rebuilds headline). Rows tagged with latest quarter from `stock_results_calendar`.
- **Data sources & units:** values from `stock_unified_snapshot`.
- **Decisions & why:** merge-same-day avoids spam from repeated rebuilds.
- **Caveats / known limits:** a data-correction rebuild (e.g. after a units/parser fix) looks like a genuine change —
  clear that day's rows (see Screener refresh procedure). Prod 2026-10-01: 15 rows, all dated 2026-09-30.
- **Tests:** `test_whats_changed.py`.
- **To change it safely:** thresholds are module constants; UI reads headlines.

Event-driven refresh (`backend/app/services/event_refresh.py`: dirty symbols from `stock_results_calendar.needs_refresh`
cascade fundamentals → screener (skipped when disabled/blocked) → rerating → unified, then clear `needs_refresh`;
job `event_refresh_dirty` Mon-Fri :15/:45 08:45-17:15 IST) — **detailed pipeline in
[05_data_pipeline.md](05_data_pipeline.md)**. Summary of its scoring touchpoints: `_refresh_rerating_one` calls
`compute_rerating` directly (:195-245); `_build_unified_one` calls `build_unified_snapshot(symbols=[plain])` (:247).

---

### Screener refresh procedure (2026-10-01 correction run)  (status: live — manual procedure, not a coded job)
- **Purpose:** Re-fetch Screener for all tracked symbols after the growth-parser fix so stored growth values stop being
  the constant 10%, and propagate to derived tables.
- **Files:** `backend/app/services/screener_refresh.py` (`refresh_screener_data`, `refresh_screener_symbol`),
  `fundamentals.get_fundamentals`, `unified_snapshot.build_unified_snapshot`, PIE optimizer (doc 01),
  `whats_changed`/`stock_metric_changes`.
- **Endpoints / tables / jobs:** `POST /api/screener/refresh`; weekly job `screener_weekly_refresh` (Sun 08:30 IST);
  tables `screener_cache`, `stock_fundamentals`, `stock_unified_snapshot`, `stock_metric_changes`.
- **How it works (steps used 2026-10-01, as briefed):** (1) fetch Screener per symbol **rate-limited at 1.2 s/symbol**
  into `screener_cache` with the fixed parser; (2) force-refresh `stock_fundamentals` (`get_fundamentals(...,
  force_refresh=True)`) so reconciled rows pick up the corrected screener values; (3) rebuild the unified snapshot;
  (4) run the optimizer once so `portfolio_score_snapshots` (GV/MPS/NMS-MB) reflect the corrected inputs; (5) delete
  **today's** `stock_metric_changes` rows that the correction itself created, so the What's-Changed feed shows only real
  events. Prerequisite: `SCREENER_API_ENABLED=true` (default False) and network access to screener.in.
- **Data sources & units:** `screener_cache` ratios (×100 by `normalize_pct`); `stock_fundamentals` percent.
- **Decisions & why:** manual/sequenced because the in-code loop has no pacing; clearing the changes avoids ~all
  growth-related GV/MPS/NMS deltas being reported as "moves".
- **Caveats / known limits:** the 1.2 s pacing and steps 4-5 are **not in the code** — `refresh_screener_data` loops
  without sleep (:251-254) and its only built-in follow-up is `get_fundamentals(force_refresh=True)` for ok symbols
  (:257-263); reproduce via a one-off script. Step 5 is a manual DB delete — take a `sqlite3 .backup` first (README convention).
  Symbols 404/blocked → `screener_cache.fetch_status` ≠ ok and unified falls back to `stock_fundamentals`.
- **Tests:** `test_screener_parse.py` covers the parser only.
- **To change it safely:** if parsing rules change again, repeat this procedure; consider moving pacing + change-clearing
  into code (`refresh_screener_data(pace_seconds=…)`).

---

## Discrepancies between the brief and the code
1. **Delivery-signal bumps:** brief/code in `momentum._delivery_score` uses Strong Accumulation / Accumulation /
   Heavy Delivery / Distribution / Weak Delivery, but `delivery._ai_delivery_signal` emits Strong Breakout /
   Accumulation / Weak Rally / Distribution / Neutral — three bump keys are dead, two emitted labels get no bump.
2. **Screener "rate-limited 1.2 s/symbol":** not present anywhere in `screener_refresh.py`/`fundamentals.py`; it was an
   operator-side pacing. Steps 4 (optimizer run) and 5 (clear what's-changed rows) are also manual. Screener is disabled by default.
3. **Rerating job scope:** brief says nightly job 17:30 IST for rerating — confirmed — but `refresh_rerating_kpis` only
   covers `WatchlistItem` symbols, not holdings.
4. **`unified_snapshot` vs brief "unified normalises":** true for fundamentals, but `sector` is `price_cache` only and
   `fundamental_score` governance there lacks the promoter 4Q term (`promoter_cumulative_4q` not a model attribute).
5. **NMS-MB:** `wiki/NMS_NEXT_MULTIBAGGER_SCORE.md` header says "Spec only — not implemented"; code is live (weights
   match the spec table). Promoter-quality formula in code (holding ≥50/≥35/<25, change ±0.5, pledge >25/>10) differs from
   spec §5.3. Quarterly snapshots store only the legacy score; displayed `sub_scores` use un-normalised fundamentals.
6. **Regime "five of seven votes one price series":** confirmed (50DMA, 200DMA, 1M, 3M, drawdown); additionally the
   detector is not scheduled, only `nifty_history_refresh` is, and other indices in `index_history_cache` are stale.
7. **Penalties diluted:** mechanism confirmed, but in steady state the smoothed score converges to `raw - penalty`
   (prod mean gap ≈ mean penalty), so dilution is mainly a transient/lag effect.
8. **Institutional renormalisation:** confirmed (53% with price+institutional only; 73% with institutional+delivery).
   Sector coverage ~98.9% confirmed against the prod DB (545/551 OHLCV symbols).
9. Other facts found (not in brief): `momentum_score_history` grows unbounded (362,691 rows); `fundamental_score` can fire a
   live fetch inside scoring; `rerating_service` and `fundamental_score` bypass `normalize_pct`.
