# 01 — Portfolio Intelligence Engine (PIE)

Written from the actual code on 2026-10-01 (line refs are to the files as they were that day).
Spec: `new ideas/Portfolio Intelligence Engine.md`. Format/conventions: [README](README.md).
UI behaviour of the optimizer page lives in [06_frontend_map.md](06_frontend_map.md) — not repeated here.
Decision log / GPT-review findings: [07_decisions_and_calibration.md](07_decisions_and_calibration.md).

## Table of contents
1. [Big picture & data flow](#big-picture--data-flow)
2. [Optimizer core](#1-optimizer-core)
3. [Growth pillars: GV, MPS, conviction, thesis health, capital allocation](#2-growth-pillars-gv-mps-conviction-thesis-health-capital-allocation)
4. [Recommendation matrix (gates, vetoes, coverage, promotion clamp)](#3-recommendation-matrix)
5. [`pie_config` central config + `SCORE_VERSION`](#4-pie_config--score_version)
6. [Position ranges](#5-position-ranges)
7. [Exit logic](#6-exit-logic)
8. [Decision history + thesis change log](#7-decision-history--thesis-change-log)
9. [Score explanations](#8-score-explanations)
10. [Recommendation log](#9-recommendation-log)
11. [Optimizer UI](#10-optimizer-ui)
12. [Calibration status](#calibration-status)
13. [Discrepancies, doubts and traps found while documenting](#discrepancies-doubts-and-traps)

---

## Big picture & data flow

```
GET /api/portfolio-optimizer/analysis?accounts=all
 └─ analyze_portfolio()                                   services/portfolio_optimizer.py:963
     ├─ compute_summary() → holdings + weights (services/portfolio.py)
     ├─ load maps: fundamentals, institutional, MultibaggerResearch (manual), prices, momentum, rerating_kpi
     ├─ PASS 1  _score_holding(flat target 100/n, no db)  → conviction ranking only     (:1010-1024)
     ├─ tier split by conviction rank → tiered target weights                          (:1039-1066)
     ├─ PASS 2  _score_holding(tiered target, allocation_tier, db=db → vetoes)         (:1068-1098)
     │     growth_pillars: pillars → GV, MPS → conviction → thesis health → allocation score + matrix
     │     apply_accumulate_vetoes (exit_logic lookup only if rec == ACCUMULATE)
     ├─ sort (tier asc, allocation score desc)                                          (:1100-1106)
     ├─ _apply_stepwise_clamps (promotion ≤ 1 step vs stored state)                     (:1110)
     ├─ next-₹1 queue (top 10), replacement queue, sector overlap
     └─ persist=True → _persist_all: snapshot + thesis state + transition + DecisionHistory + recommendation_log
```
Only `GET /analysis` persists (`persist=True` default). `position_ranges` calls it with `persist=False`
(`services/position_ranges.py:288`) — same scoring and clamp, nothing written.

---

## 1. Optimizer core

### Portfolio optimizer — scoring orchestration, tiered targets, persistence  (status: live)
- **Purpose:** Turn holdings + fundamentals/momentum into per-holding scores, a recommendation state, a tiered target weight, a "next ₹1" ranking, a replacement queue and sector overlap; persist history so transitions can be tracked.
- **Files:**
  - `backend/app/services/portfolio_optimizer.py` (1194 lines) — `analyze_portfolio` (:963), `_score_holding` (:191), `_apply_stepwise_clamps` (:505), `_detect_and_record_transition` (:535), `_persist_all` (:775), `compute_replacement_queue` (:713), `compute_portfolio_overlap` (:745), `get_settings/update_settings` (:67/:85).
  - `backend/app/routers/portfolio_optimizer.py`; models in `backend/app/models.py` (`PortfolioOptimizerSettings` :970, `PortfolioScoreSnapshot` :986, `HoldingThesisState` :1178, `StateTransition` :1256); schemas `backend/app/schemas/common.py` (`PortfolioOptimizerAnalysis`, `PortfolioOptimizerHoldingScore`, settings read/update).
  - Frontend: see doc 06.
- **Endpoints / tables / jobs** (router prefix `/api/portfolio-optimizer`, `routers/portfolio_optimizer.py:15`):
  - `GET /analysis?accounts=all` — full analysis **and persists** (writes on every call).
  - `GET /settings?accounts=` / `PUT /settings?accounts=` — `target_holdings` (clamped 5–50 in `update_settings`, :93).
  - `GET /transitions?accounts=&limit=20` (1–100) — recent state transitions, one per symbol per day (latest id wins, `get_recent_transitions` :655).
  - `GET /history/{symbol}?accounts=&limit=90` (1–365) — daily score snapshots.
  - Tables:
    - `portfolio_optimizer_settings(account_scope UNIQUE, target_holdings default 15, updated_at)`. Real DB today: 1 row (`all`, 15).
    - `portfolio_score_snapshots(account_scope, symbol, score_date, growth_visibility, mps, nms_mb_score, capital_allocation_score, sub_scores_json, confidence, as_of)` — one row per (scope, symbol, day), updated in place on re-run (`_persist_all` :792-819). `sub_scores_json` = `{sub_scores, growth_visibility_groups, mps_groups}` (:788-791). Coverage is **not** in it (comment at `_score_holding` :282-283: it feeds 0–10 pillar delta explanations). Real DB: 142 rows, dates 2026-08-19 … 2026-10-01 (6 distinct days).
    - `holding_thesis_states(account_scope, symbol UNIQUE together, thesis_health, thesis_label, conviction_score, capital_allocation_score, recommendation, slot_efficiency, score_date, as_of)` — **latest** state per holding; its `recommendation` is the "prior state" for the clamp and for transition detection. Real DB: 28 rows (includes symbols no longer held).
    - `state_transitions(account_scope, symbol, transition_date, from_state, to_state, reasons_json, gv_before/after, mps_before/after, alloc_before/after)`. Real DB: 68 rows.
  - No scheduler job runs the optimizer — it is computed when the endpoint is called (and by `position_ranges`/UI callers, read-only).
- **How it works:**
  - `DEFAULT_TARGET_HOLDINGS = 15` (:57); `_MAX_POSITION_PCT = 10.0` (:58, hardcoded; see discrepancy D2).
  - **Tiers** (`analyze_portfolio` :1039-1066): `n = settings.target_holdings`; `tier_size = max(1, n // 3)`; `remaining_count = max(1, n - 2*tier_size)`. Holdings sorted by conviction (PASS 1). 0-based rank `< tier_size` → tier 1; `< 2*tier_size` → tier 2; else tier 3.
  - **Target weight** by rank (`_tiered_target`): rank ≥ n → **0.0** (excess holdings; consolidation candidates); tier 1 → `round(40/tier_size, 2)`; tier 2 → `round(35/tier_size, 2)`; tier 3 → `round(25/remaining_count, 2)`; each `min(raw, 10.0)` — **capped, the pool is not renormalised**. n=15 → 5 / 5 / 5 names at 8.0 / 7.0 / 5.0 %. n=10 → tier_size 3, remaining 4: 13.33→10 (cap), 11.67→10, 6.25.
  - If fewer holdings than n, tiers are still sized from n (so unused slots leave the pools under-allocated).
  - **Final ordering**: `(tier asc, capital_allocation_score desc)` (:1103-1106). `next_rupee_queue` = first 10 of that order (:1113-1128) — it is tier-ordered, *not* a pure allocation-score ranking.
  - **Replacement queue** (`compute_replacement_queue` :713): only if holdings > target; bottom `min(excess+2, 5)` by allocation score; `gap_to_median = median_alloc − score`; note "potential consolidation candidate" if gap > 10 else "Monitor". **Sector overlap** (`compute_portfolio_overlap` :745): groups by sector; flag when ≥3 holdings in a named sector.
  - **Portfolio aggregates**: simple means (`_avg`) of GV, MPS, conviction, thesis health (:1146-1149).
  - **Warnings**: `target_holdings × 10 < 100` (cannot fully allocate; :1152-1157); holdings > target; count of Low-confidence holdings; "Screener API pending" when `SCREENER_API_ENABLED` is false.
  - **Persistence order** in `_persist_all`: snapshot upsert → `_detect_and_record_transition` → thesis-state upsert → `db.commit()` → `_write_recommendation_log` (best-effort, never raises; see §9).
  - **Per-holding `_score_holding`** (:191-334) order: market validation score → market engine score → pillars → GV → MPS → NMS-MB → legacy multibagger → conviction → thesis health → allocation score + matrix → `apply_accumulate_vetoes` → slot efficiency → notes. `rec_raw` for the log is captured *after* gates + coverage cap but *before* vetoes (:261).
  - **Holding confidence** (:286-292): `Low` if GV or MPS confidence is Low; `High` only if both High; else `Medium`.
  - **Notes** (`data_notes`, :275-283): `pillar_confidence_note` (manual channels unobserved: order book, capex, mgmt execution, moat, industry tailwind), veto reasons, the "automatic data only" note, and always two coverage lines `"Growth visibility coverage: X% of weighted inputs observed"` / `"MPS coverage: …"`. Coverage is deliberately in `data_notes`, not in `sub_scores`/groups/response schema.
  - `_exit_veto_inputs` (:160-187) calls `exit_logic.evaluate_symbol_exit` lazily (circular import: `exit_logic` imports this module) with a per-run shared replacement map (`log_ctx["__shared__"]`). Any exception → `(None, False)` so a veto lookup can never block scoring.
- **Data sources & units:** `stock_fundamentals` (canonical % via `units.normalize_pct`), `institutional_momentum`, `multibagger_research` (manual 0–10 scores), `stock_momentum` (`distance_from_52w_high` is a 0–1 ratio → drawdown % = (1−ratio)×100, :132-148), `rerating_kpi` (NMS/phase/EGR). Weights from `compute_summary` (current value / total).
- **Decisions & why:**
  - Tiered pools 40/35/25 from spec §15: give the highest-conviction third of the slots the biggest share; top-N-only targets so excess holdings show 0% and the UI reads them as consolidation.
  - Cap at 10% without renormalising: a cap must never inflate other names' targets silently (`test_pie_edge_cases`).
  - Two-pass scoring: ranking needs conviction, which does not depend on the target; allocation score *does* depend on the target → score again with the tiered target.
  - Same-day transition handling preserves the day's *original* `from_state` (see §3 "Transitions").
- **Caveats / known limits:**
  - `analyze_portfolio` mutates the DB on every GET (`persist=True`). Two tabs = two persists; see D4 about clamp stepping per run.
  - PASS 1 runs with `db=None`, so no vetoes/exit lookups — fine because only conviction is used from it.
  - `get_settings` inserts a row on first read.
  - `holding_thesis_states` keeps rows for symbols no longer held (28 rows vs ~22 holdings) — stale rows feed `exit_logic._replacement_set`'s universe (it unions thesis-state symbols).
- **Tests:** `backend/tests/test_pie_acceptance.py`, `test_pie_edge_cases.py`, `test_integration_wiring.py`, `test_accumulate_vetoes.py`; fixtures `tests/fixtures_pie.py`.
- **To change it safely:** changing tier sizing/pools also requires `position_ranges._tier_center_pct` (:57) — it recomputes the same centres from `cfg.tier*_pool_pct`. The clamp and transition code read `holding_thesis_states`; changing state strings touches `_STATE_ORDER`, `frontend/src/lib/stateLabels.ts`, DB rows and `recommendation_log`. Bump `SCORE_VERSION` and add an `exit_logic` recalibration boundary when scoring changes (see D1).

---

## 2. Growth pillars: GV, MPS, conviction, thesis health, capital allocation

### Growth pillars (GV / MPS / conviction / thesis health / capital allocation)  (status: live)
- **Purpose:** Price-free fundamental scores (0–100) that feed the recommendation matrix; also used by score_explain, multibagger_service and canon/other scanners (`multibagger_service.py:23` imports from it).
- **Files:** `backend/app/services/growth_pillars.py` (1019 lines); `backend/app/services/units.py` (`normalize_pct`); tests `backend/tests/test_growth_pillars.py` (unittest, 21 tests), `test_accumulate_vetoes.py`, `test_pie_acceptance.py`.
- **Endpoints / tables / jobs:** none of its own. Outputs stored in `portfolio_score_snapshots` / `holding_thesis_states` / `recommendation_log`; exposed via optimizer, explain and unified snapshot APIs.
- **How it works:**

  **Pillars (0–10 each; `compute_growth_pillars` :308).** 11 channels, each with an explicit *observed?* flag (`GrowthPillarScores.observed`, :231; `is_observed` falls back to "value ≠ 5.0" only for legacy construction). Neutral default `DEFAULT_MANUAL_SCORE = 5.0` (:16).
  | Pillar | Auto/manual | Formula (real constants) | Observed when |
  |---|---|---|---|
  | `revenue_scalability` | auto | `clamp(sales_growth/5, 0, 10)` (:88) | `sales_growth` present |
  | `earnings_visibility` | auto | `0.6*clamp(pg/5) + 0.4*clamp(roe/30*10)`; missing part → 5 (:92-98) | `profit_growth` or `roe` |
  | `margin_expansion` | auto | OPM pts (>20→4, >15→3, >10→2, else 1) + accel (profit_growth>sales_growth →3 else 1) + NPM pts (>12→3, >8→2, else 1), clamp 0–10 (:101-127) | `operating_margin` or `net_profit_margin` |
  | `institutional_conviction` | auto | NMS-MB mode: `5 + 0.5*fii_change + 0.3*dii_change` clamp 0–10 (:139-144) | fii or dii change present |
  | `valuation_comfort` | auto | PEG <0.8→9, ≤1.2→7, ≤2→5, else 2; if no PEG: PE <12→9, ≤20→7, ≤35→5, else 2 (:150-167) | PEG>0 or PE>0 |
  | `promoter_quality` | auto | base 5; holding ≥50 +2 / ≥35 +1 / <25 −1; change >0.5 +1.5 / <−0.5 −1.5; pledge >25 −2 / >10 −1 (:170-191) | any of holding/change/pledge |
  | `mgmt_execution`, `order_book`, `capex`, `moat`, `industry_tailwind` | **manual** (`multibagger_research.score_*`) | value straight from the row, else 5 | `_manual_observed` (:279-305): value ≠ 5, OR its notes column non-empty, OR any other manual channel on the row ≠ 5 (row was scored, so remaining 5s are deliberate). A row of all-5s with no notes = *not* observed. |

  **Composites with observed-channel renormalisation (2026-10-01).** `_composite` (:434): each group's weight is split equally over its member channels; **only observed channels contribute**, weights renormalised over them: `score = Σ(per·Σobserved)/Σ(per·n_obs)·10`. Nothing observed → neutral 50. `coverage = Σobserved weight / Σall weight` (0–1, rounded to 4 dp; exposed as `coverage_pct`). Group scores in `groups` are the mean of *observed* members ×10 (50 if none). Before this fix defaults (5.0) were averaged in as if real data.

  **Growth Visibility (GV)** `compute_growth_visibility_detailed` (:467) — `GROWTH_VISIBILITY_WEIGHTS` (:47): revenue_earnings 20 [revenue_scalability, earnings_visibility, margin_expansion], industry_tam 15 [industry_tailwind], capacity 15 [capex], order_book_visibility 15 [order_book], new_products 10 [**never observed**, :491], customer_export 10 [`5 + export_revenue_pct/10` clamp 0–10, observed iff manual `export_revenue_pct` set], mgmt_execution 10, competitive_advantage 5 [moat].
  → Max achievable coverage is **90%** (new_products). Automatic data alone can only observe `revenue_earnings` = **20%** of GV weight (and only if all three of its channels are present).

  **MPS** `compute_mps_detailed` (:533) — `MPS_WEIGHTS` (:59): growth_runway 25 [revenue_scalability, industry_tailwind], earnings_scalability 20 [earnings_visibility, margin_expansion], future_revenue_visibility 20 [order_book, capex], competitive_advantage 15 [moat], balance_sheet 10 [`_score_balance_sheet(D/E, ROCE)`, observed iff D/E or ROCE present], valuation_vs_growth 10 [valuation_comfort]. Also returns heuristic 3×/5×/10× potential bands (`_mps_potential_bands` :510; "not promises"). Auto-only MPS coverage = 52.5% (12.5 + 20 + 10 + 10).
  Balance sheet: base 5; D/E <0.3 +2.5, <0.8 +1, >1.5 −2, >1.0 −1; ROCE ≥20 +2.5, ≥15 +1.5, <8 −1.5 (:193-213).

  **Confidence** `_confidence_from_coverage` (:459): `Low` if no fundamentals row or coverage < 0.4; `High` if ≥ 0.75; else `Medium`. Holding-level confidence combines GV+MPS (see §1).

  **NMS-MB** `compute_nms_mb_score` = Σ pillar×`NMS_MB_WEIGHTS`/10 (:33: earnings_visibility 18, revenue_scalability 15, order_book 12, mgmt_execution 10, industry_tailwind 10, capex 10, margin_expansion 8, institutional_conviction 7, valuation_comfort 5, promoter_quality 5). Not renormalised (defaults count). `tier_from_score`: ≥90 A, ≥80 B, ≥70 C else Reject (:1003). Legacy multibagger score kept for display (`LEGACY_MULTIBAGGER_WEIGHTS` :19).

  **Market validation** `score_market_validation` (:627) → 0–10 + Confirming (≥7) / Neutral (≥4) / Diverging (<4). Base 5; 52w rank ≥90 +2.5, ≥70 +1.5, ≥50 +0.5, <40 −0.8, <25 −2; EMA alignment `(x−0.5)*2`; 3M return >30% +1.5, >15% +0.8, >5% +0.3, <−10% −1, <−20% −2; 6M >40% +0.5, <−20% −0.5. All inputs None → (5.0, Neutral). **Market engine** `score_market_engine` (:570): base 5 ± NMS bands (>70 +2, >55 +1, <40 −1, <30 −2), phase adj (Recognition +2, Accumulation +1, Momentum +0.5, Dormant −0.5, Euphoric −1, Post-Mania −2), EGR norm (>70 +1.5, >50 +0.5, <35 −0.5, <20 −1.5), stretched/dangerous −0.5 → Bullish ≥7 / Bearish ≤3.5 / Neutral.

  **Conviction** (`compute_conviction_score` :694, 0–100): `0.25·business_quality + 0.25·GV + 0.20·MPS + 0.10·valuation + 0.10·execution + 0.05·market_validation + 0.05·market_engine`, where business_quality = mean(earnings_visibility, margin_expansion, revenue_scalability, promoter_quality)×10, valuation = valuation_comfort×10, execution = mgmt_execution×10. (Unobserved pillars still count as 5 here — renormalisation applies only to GV/MPS.)

  **Thesis health** (`compute_thesis_health` :732): `0.30·conviction + 0.25·GV + 0.20·MPS + 0.10·balance_sheet×10 + 0.15·market_validation`; labels Strong ≥72, Stable ≥57, Weakening ≥42, else Broken (:768-775). Guards: (1) data sparse (no fundamentals growth field or <2 of revenue/earnings/margin/valuation observed) → Weakening/Broken become Stable; (2) market `Confirming` + Weakening → Stable; (3) market `Diverging` + Stable → Weakening (:777-799). Rule: a bad label needs both weak fundamentals *and* non-confirming market.

  **Capital allocation score** (`compute_capital_allocation_full` :803, 0–100) — weights sum to 1.00:
  ```
  score = 0.25·conviction + 0.20·GV + 0.20·MPS + 0.15·thesis_health
        + 0.15·gap_norm + 0.05·valuation_score  − overweight_penalty
  gap_norm        = clamp(max(0, target − weight) / target × 100, 0, 100)
  valuation_score = clamp(valuation_comfort × 10, 0, 100)        # 2026-10-01 fix, growth_pillars.py:840-848
  overweight_penalty = 20 if weight > 2.0×target, 10 if > 1.5×target (hardcoded :834-838)
  ```
  The 2026-10-01 fix (per brief; the pre-fix code is not in the repo so the old behaviour was not verified): the valuation channel is now `valuation_comfort × 10` at **5% weight** (the lines are `valuation_score` :840 and `0.05 * valuation_score` :848).

  **Slot efficiency** (:969): `GV × conviction × (1+opp) / max(weight, 0.5)`, `opp = clamp(1 − weight/target, 0, 1)`, then `/1000×100`, clamp 0–100. `compute_capital_allocation_lite` (:981) is a backward-compat leftover (not used by the optimizer now; still imported at `portfolio_optimizer.py:40`).
- **Data sources & units:** GV/MPS inputs in canonical PERCENT (except `debt_to_equity` plain ratio) via `units.normalize_pct(value, field, source)`; `fund.pe`/`fund.peg` are raw. Screener source has its own unit handling — the 2026-10-01 fix corrected Screener growth parsing (`services/fundamentals.py:219 _screener_growth_pct`, documented in doc 05) and D/E normalisation, which stepped GV up (+13 mean, 14/18 up ≥8 per `exit_logic.py:128`).
- **Decisions & why:**
  - Renormalise over observed channels (2026-10-01): a default 5.0 is "no information", and averaging it in pulled every score toward 50 and made scores look precise. Coverage is carried separately so a *low-information score is gated*, not hidden.
  - `new_products` kept at weight 10 but never observed — reserves spec weight until a data source exists; costs 10 coverage points forever (lowers coverage, not the score).
  - `_manual_observed` heuristic exists because `multibagger_research.score_*` are NOT NULL default 5.0, so the DB cannot distinguish explicit 5 from untouched.
- **Caveats / known limits:**
  - Conviction/thesis/allocation are **not** renormalised; unobserved channels count as 5.
  - NMS-MB display score is not renormalised either.
  - `revenue_scalability` is `sales_growth/5` (20% growth → 4/10; 50% → 10/10): slow growers score very low; growth is a single trailing figure from Screener/Yahoo.
  - Observed flag for `earnings_visibility` is true if *either* profit growth or ROE is present (the missing half defaults to 5 inside that channel).
- **Tests:** `cd backend && .venv/bin/python -m unittest tests.test_growth_pillars`; others per README convention.
- **To change it safely:** pillar weights live as module constants in `growth_pillars.py` **and** are copied into `pie_config.py` defaults and `score_explain.py` (`CONVICTION_WEIGHTS`, `CAPITAL_ALLOC_WEIGHTS`) — editing `pie_config.json` does **not** change GV/MPS/conviction/thesis/allocation weights (D3). If you change any score definition: bump `SCORE_VERSION`, append a date to `exit_logic.SCORE_RECALIBRATION_BOUNDARIES`, update `test_growth_pillars`, and expect a step change in `portfolio_score_snapshots` history.

---

## 3. Recommendation matrix

### Recommendation matrix — gates, vetoes, coverage, promotion clamp  (status: live)
- **Purpose:** Turn scores into one of `ACCUMULATE / CORE HOLD / HOLD / CONSOLIDATE / EXIT WATCH`, conservatively: hard data gates for buying more, vetoes from independent engines, and asymmetric state movement (stepwise up, immediate down).
- **Files:** `backend/app/services/growth_pillars.py` (`compute_capital_allocation_full` :803, `apply_accumulate_vetoes` :932); `backend/app/services/portfolio_optimizer.py` (`_score_holding` veto wiring :260-283, `_STATE_ORDER` :341, `_clamp_state_step` :344, `_apply_stepwise_clamps` :505, `_detect_and_record_transition` :535); `backend/app/services/pie_config.py` (all thresholds); tests `backend/tests/test_accumulate_vetoes.py`, `test_pie_acceptance.py`, `test_pie_edge_cases.py`.
- **Endpoints / tables / jobs:** surfaced through `GET /api/portfolio-optimizer/analysis`; stored states in `holding_thesis_states.recommendation`, `state_transitions`, `decision_history`, `recommendation_log` (`rec_raw`, `rec_after_vetoes`, `rec_final`).
- **How it works** (defaults from `pie_config.PieConfig`; provisional):

  **Step 1 — decision matrix, first match wins** (`growth_pillars.py:885-917`). `allocation_tier` = 1/2/3 from conviction rank. `gap = max(0, target − weight)` in **percentage points of portfolio** (not a score).
  | # | State | Condition |
  |---|---|---|
  | 1 | **ACCUMULATE** | `GV ≥ 60` (`accumulate_min_gv`) AND `MPS ≥ 60` (`accumulate_min_mps`) AND `thesis_health ≥ tier_accumulate_thesis` AND `gap > 0.5` (`accumulate_gap_score_pct`) |
  | 2 | **CORE HOLD** | `MPS > 72` (`core_hold_mps`, strict `>`) AND `thesis_health ≥ tier_accumulate_thesis` AND `weight ≥ target` |
  | 3 | **EXIT WATCH** | `thesis_health < tier_exit_threshold` AND market validation `Diverging` |
  | 4 | **CONSOLIDATE** | `thesis_health < tier_consolidate_thesis` AND market ≠ Confirming |
  | 5 | **CONSOLIDATE** | `weight > target × 1.5` (`overweight_mult_soft`) AND market ≠ Confirming |
  | 6 | **HOLD** | `score + market_boost ≥ 48` (`hold_score_floor`), else HOLD with a "neutral — add manual research" reason |

  Per-tier thresholds (`pie_config.py:175-190`): `tier_accumulate_thesis` {1: 60, 2: 70, 3: 75}; `tier_consolidate_thesis` {1: 38, 2: 48, 3: 55}; `tier_exit_threshold` {1: 38, 2: 45, 3: 50}; `tier_score_accumulate` {1: 55, 2: 62, 3: 65} (**advisory only**). `market_boost` = +5 if market Confirming, −5 if Diverging (`market_boost: 5.0`; affects only the advisory floor text and the HOLD floor). Market-engine shift `market_engine_threshold_shift = 5`: Bullish lowers the tier's accumulate-thesis threshold by 5; Bearish raises the consolidate-thesis threshold by 5 (:877-881).

  **Allocation-score floor is advisory, not a gate (user decision 2026-10-01).** ACCUMULATE no longer requires `score + boost ≥ tier_score_accumulate`; if below, `reasons` just gets "Allocation score X below advisory floor Y — ranking only, not a gate" (:896-900). Reason: the GPT reviewer found the floor redundant — the same 5 holdings passed with and without it — so it added a knob without changing decisions. The score still ranks eligible names (next-₹1 queue).

  **Step 2 — coverage gate** (`growth_pillars.py:920-927`): if the rec is ACCUMULATE **or CORE HOLD** and `min(GV coverage, MPS coverage) < min_coverage_for_accumulate = 0.20` → `HOLD`, reason "low coverage (X% of weighted inputs observed, need 20%) — capped at HOLD". Was 0.5 in K3; **lowered to 0.20 on 2026-10-01 by user decision** because automatic data alone yields exactly 20% GV coverage (see §2) — at 0.5 nothing could ever be ACCUMULATE without manual research. Raise toward 0.5 as manual inputs are filled. `gv_coverage`/`mps_coverage` are `None` → gate skipped.

  **Step 3 — ACCUMULATE vetoes** (`apply_accumulate_vetoes` :932-966): only acts when rec == ACCUMULATE, caps at **HOLD**, never upgrades. Each has a config switch (all default True):
  1. `veto_on_exit_state` — exit_logic state `Watch` or `Approaching Exit`;
  2. `veto_on_governance` — exit_logic triggered signal named `governance_concern` (pledge ≥25%, pledge change ≥5pp, promoter change ≤−1pp);
  3. `veto_on_divergence_drawdown` — market validation `Diverging` AND drawdown from 52w high `> veto_drawdown_pct = 20` (%).
  Missing inputs (`None`) never trigger a veto. Exit-logic is only queried when rec == ACCUMULATE (`portfolio_optimizer.py:265`), so `exit_state` in the recommendation log is NULL for non-ACCUMULATE names. Veto reasons are appended to `recommendation_reasons` and `data_notes`.

  **"Automatic data only" note** (`portfolio_optimizer.py:279-280`): if the final rec is ACCUMULATE and **GV coverage** `< COVERAGE_NOTE_BELOW = 0.5` (`pie_config.py:226`) the note `"Based on automatic data only (GV coverage X%)"` is added. Removed again if the clamp later demotes the rec below ACCUMULATE (:526-531). Note it tests GV coverage only, whereas the gate uses `min(GV, MPS)`. Real DB 2026-10-01: 21 of 22 holdings have GV coverage exactly 0.20; one has 0.80.

  **Step 4 — promotion-only one-step clamp** (`_STATE_ORDER` :341 = worst→best `EXIT WATCH, CONSOLIDATE, HOLD, CORE HOLD, ACCUMULATE`; `_clamp_state_step` :344-357). Compare the wanted rec to the stored `holding_thesis_states.recommendation` (prior): a move **up** by more than one rank is cut to prior+1 (reason "Clamped: promotion limited to one step — wanted X, moved to Y"); any move **down** (incl. to EXIT WATCH) and any move ≤1 step is returned unchanged. No prior (first run) or unknown state → no clamp.
  Why (user decision: stepwise up, immediate down; the rationale here is our reading of it): promotions commit new capital, so they should be earned over repeated confirmations rather than one noisy data refresh; deterioration protects capital and must show immediately. Applied in `analyze_portfolio` after sorting (:1110), so the displayed, persisted and logged `rec_final` are all the clamped value. Clamp reasons flow into the transition's `reasons_json`.

  **Transitions** (`_detect_and_record_transition` :535-651), run in `_persist_all`:
  - No change vs stored state → nothing.
  - **Real prior GV/MPS**: `_prior_score_gv_mps` (:360) = most recent `PortfolioScoreSnapshot` with `score_date < today`; stored as `gv_before/mps_before`. Reason lines when |Δ| > 5 pts: "Growth visibility improved (X)" / "fell N pts" and the same for MPS (:378-398). First run for a holding → reason "First recorded state" with null before-values.
  - **Same-day handling**: if a transition already exists today for the symbol: (a) new rec equals that row's `from_state` → *oscillation unwind*: delete today's `StateTransition` and its `DecisionHistory` row, restore `HoldingThesisState.recommendation`, record nothing; (b) otherwise update today's row in place, **keeping the day's original `from_state`/`gv_before`/`mps_before`** and updating `to_state`, `*_after`, reasons.
  - **DecisionHistory sync**: `_upsert_decision_history_for_transition` (:423) calls `decision_history.record_decision` and then force-patches `previous_state/new_state` and before/after scores (because `record_decision` doesn't always refresh them on same-day edits), with a fallback upsert. All best-effort (`except Exception: pass`).
- **Data sources & units:** GV/MPS/thesis/conviction (0–100), weights in % of portfolio, drawdown in %, coverage 0–1.
- **Decisions & why:** see bullets above (advisory floor; coverage 0.20; stepwise-up/immediate-down). Also: vetoes live *after* the gates and *before* the clamp so a vetoed name can't be promoted by the clamp path, and raw/veto/final are all logged separately for later calibration.
- **Caveats / known limits:**
  - Two different things are called "exit": matrix state `EXIT WATCH` (thesis health low + market diverging) vs exit_logic states `Healthy/Watch/Approaching Exit` (multi-signal). They are independent engines; only ACCUMULATE is vetoed by exit_logic. See §6.
  - Thresholds are provisional (see Calibration status).
  - Clamp "step" is per **persisted run**, not per calendar day (D4).
- **Tests:** `tests/test_accumulate_vetoes.py`, `test_pie_acceptance.py`, `test_pie_edge_cases.py`, `test_decision_history.py`; run per README.
- **To change it safely:** thresholds are in `pie_config.py` (overridable via JSON for the ones in the "used" list, see §4). If you add a state, update `_STATE_ORDER`, `position_ranges._derive_action`, `stateLabels.ts`, and `decision_history` labels; state strings are DB keys (`String(20)`).

---

## 4. pie_config + SCORE_VERSION

### `pie_config` central configuration + `SCORE_VERSION`  (status: live — but only partially consumed, see D3)
- **Purpose:** One typed place for thresholds/weights/constraints with an optional JSON override, so decisions can be tuned without code edits; `SCORE_VERSION` stamps log rows for later calibration.
- **Files:** `backend/app/services/pie_config.py` (448 lines), `backend/app/routers/pie_config.py`; tests `test_pie_edge_cases.py`, `test_position_ranges.py`, `test_accumulate_vetoes.py`.
- **Endpoints / tables / jobs:** `GET /api/pie/config` (router prefix `/api/pie`) → `{config, source{path,exists,source,mtime}, validation_ok, validation_problems}`. **No PUT** (docstring: "No PUT yet"). No tables.
- **How it works:**
  - `PieConfig` dataclass holds every default (`pie_config.py:33-217`). Override file: `backend/data/pie_config.json` (`_CONFIG_FILE` :23). **It does not exist today** → `source = "defaults"`.
  - `get_config()` (:406): stat the file; cached `deepcopy` unless mtime changed (**mtime reload**, no restart needed). Missing file → defaults. Invalid JSON / non-object / unreadable / **fails `validate_config`** → **all** defaults (`source="defaults_invalid_file"`) plus a log warning — a partly-bad file is rejected wholesale, not merged.
  - `_merge_from_dict` (:334): unknown keys ignored; tier maps coerced (keys int); weight dicts coerced to int; scalar types coerced; bad values skipped.
  - `validate_config` (:233): target_holdings 5–50; `0 < max_position_pct ≤ 100`; `0 ≤ min_position_pct < max`; tier pools sum to 100 ± 0.5; `range_half_width_pct ≥ 0`; legacy/NMS-MB/GV/MPS weights each sum to 100 ± 1; conviction/thesis/alloc weights sum to 1.0 ± 0.02; each tier map has tiers 1–3.
  - `SCORE_VERSION = "k3_v1"` (:224) is written to every `recommendation_log` row. `COVERAGE_NOTE_BELOW = 0.5` (:226) is a module constant, **not** a `PieConfig` field (not overridable by JSON).
  - **Fields actually read by code**: `growth_pillars.compute_capital_allocation_full` (accumulate_min_gv, accumulate_min_mps, accumulate_gap_score_pct, core_hold_mps, hold_score_floor, market_boost, market_engine_threshold_shift, min_coverage_for_accumulate, overweight_mult_soft, tier_accumulate_thesis, tier_consolidate_thesis, tier_exit_threshold, tier_score_accumulate) and `apply_accumulate_vetoes` (veto_on_exit_state, veto_on_governance, veto_on_divergence_drawdown, veto_drawdown_pct); `position_ranges` (target_holdings, min/max_position_pct, tier1/2/3_pool_pct, range_half_width_pct, high_conviction_*, reduce_overweight_mult, trim_gap_pct); `portfolio_alerts` (min/max_position_pct).
- **Data sources & units:** JSON file; percent fields in % points; weights as ints summing 100 or floats summing 1.
- **Decisions & why:** never raise from config load (scoring must keep running); reject invalid files entirely so a typo can't silently produce a weird mix; defaults mirror the old hardcoded literals so introducing it changed no behaviour.
- **Caveats / known limits:** see D3 — GV/MPS/NMS-MB/legacy/conviction/thesis/alloc **weights**, `thesis_label_*`, overweight penalties and `overweight_mult_hard`, `accumulate_mps`, `accumulate_growth_visibility`, `accumulate_gap_pct`, `lite_*`, `tier_*_min`, `valuation_boost_scale`, `default_manual_score`, and the optimizer's own tier pools / `_MAX_POSITION_PCT` / `DEFAULT_TARGET_HOLDINGS` are defined in `PieConfig` but **not read** by the optimizer/growth_pillars (they use module constants). Only the list above is live-tunable.
- **Tests:** `tests/test_pie_edge_cases.py`, `tests/test_position_ranges.py`.
- **To change it safely:** after editing defaults, bump `SCORE_VERSION`. If you make a constant live-tunable, change the consumer *and* `validate_config`; keep `score_explain`'s copies in sync.

---

## 5. Position ranges

### Position ranges  (status: live)
- **Purpose:** Recommend a target weight *range* per holding (not a forced point weight) and an action `ACCUMULATE / HOLD / TRIM / REDUCE`.
- **Files:** `backend/app/services/position_ranges.py` (343 lines); router in `backend/app/routers/pie_config.py`; test `backend/tests/test_position_ranges.py`. Frontend: doc 06.
- **Endpoints / tables / jobs:** `GET /api/pie/position-ranges?accounts=all` → `{account_scope, target_holdings, min_position_pct, max_position_pct, holdings_count, items[], warnings[], as_of}`. No tables; `recommendation_log.target_low/target_high/gap_pct` store the range each day.
- **How it works** (`recommend_position_range` :127):
  - Centre = optimizer's `target_weight_pct` if present else `_tier_center_pct` (`cfg.tierN_pool_pct / tier_size`, same formula as the optimizer, :57-66).
  - **Excess holdings** (optimizer target exactly 0): returns range **0–0**, action `REDUCE`, `gap_pct = current`, rationale "Outside target holdings — target weight 0%…" (:190-208). Not snapped up to the minimum.
  - Otherwise `center = clamp(center, min_position_pct=3.0, max_position_pct=10.0)`; `low = center − range_half_width_pct (1.0)`; `high = center + 1.0 + extra` where `extra = high_conviction_extra_pct = 0.5` if `MPS ≥ 75` or `conviction ≥ 70`; then `low ≥ 3.0`, `high ≤ 10.0`; degenerate low>high collapses to a point band.
  - **Action** (`_derive_action` :69): optimizer `EXIT WATCH` → `REDUCE`; `CONSOLIDATE` → `REDUCE` if `current > high×2.0` (`reduce_overweight_mult`) or `> 10`, else `TRIM`; `current < low` → `ACCUMULATE` (gap = low − current); `current > high` → `REDUCE` if `≥ high×2.0` or `>10`, `TRIM` if `over_gap ≥ 0.5` (`trim_gap_pct`); in range and optimizer `ACCUMULATE` and `current < mid` → `ACCUMULATE` to mid; else `HOLD`. `gap_pct` is signed `current − mid` (negative = underweight).
  - Output sorted ACCUMULATE → HOLD → TRIM → REDUCE (:312-322).
  - **Warning** when `target_holdings × max_position_pct < 100` ("cannot fully allocate; need at least ⌈100/max⌉ holdings"); the optimizer already emits the same warning, position_ranges adds its own only if missing (:326-331).
- **Data sources & units:** current weight and scores from `analyze_portfolio(persist=False)`; all in % points.
- **Decisions & why:** ranges rather than points because a forced 10% slot is spurious precision (module docstring: "never a forced 10% single weight"); excess holdings at 0–0 so the UI reads "reduce/replace" instead of "hold at 3%".
- **Caveats / known limits:** uses the *clamped* final recommendation, so a clamped HOLD can yield HOLD even if the raw matrix said ACCUMULATE. `position_ranges` reads `cfg.max_position_pct`/`tier pools` while the optimizer uses hardcoded `10.0`/40-35-25 → a JSON override would desynchronise them (D2). With large `target_holdings` tier-3 centres (<3%) are lifted to the 3% minimum. `recommendation_log` computes ranges without `target_holdings` (falls back to `cfg.target_holdings`) but the centre comes from `target_weight_pct`, so it doesn't matter in practice.
- **Tests:** `tests/test_position_ranges.py`.
- **To change it safely:** keep `_tier_center_pct` in sync with `analyze_portfolio` tier math; `portfolio_alerts.py:99` also reads `min/max_position_pct`.

---

## 6. Exit logic

### Exit logic — multi-signal thesis-break framework  (status: live, partially data-starved)
- **Purpose:** Never signal an exit from one bad quarter; require multiple independent deteriorations, ≥1 structural, and explain why ("Why this is approaching EXIT", never bare SELL).
- **Files:** `backend/app/services/exit_logic.py` (903 lines), `backend/app/routers/exit_logic.py`; test `backend/tests/test_exit_logic.py`.
- **Endpoints / tables / jobs:** `GET /api/exit-logic?accounts=all` (all holdings, sorted by state then worst severity then count; `evaluate_portfolio_exit` :845); `GET /api/exit-logic/{symbol}` (**always `accounts_param="all"`**, router :33). Reads `portfolio_score_snapshots`, `stock_unified_snapshot`, `stock_fundamentals`, `screener_cache`, `institutional_momentum`, `holding_thesis_states`, `holdings`. No writes.
- **How it works:**
  - **States** (`_classify` :602): `Approaching Exit` = ≥3 triggered signals AND ≥1 structural; `Watch` = exactly 2; `Healthy` = 0–1. Edge: ≥3 signals but 0 structural → forced to `Watch` (:797-807).
  - **Signals** (8 candidates, `_CANDIDATE_NAMES` :196): structural = `structural_growth_deterioration`, `repeated_earnings_misses`, `margin_collapse`, `balance_sheet_deterioration`, `persistent_negative_cash_conversion`; situational = `governance_concern`, `better_replacement`, `phase_late_cycle_risk`.
  - Thresholds (`RULES["thresholds"]` :155-171): `gv_drop_pts 8`, `gv_drop_high_pts 15`, `growth_negative 0.0`, `growth_soft_decel_pct 2.0`, `margin_drop_pp 3.0`, `debt_to_equity_elevated 1.5` / `severe 2.5`, `pledged_pct 25` / `high 50`, `pledged_change_pp 5`, `promoter_decline_pp −1.0` / `high −3.0`, `replacement_gap_to_median 10`, late-cycle phases Euphoric/Post-Mania with risk `High`.
  - `structural_growth_deterioration`: GV history (≥3 points: oldest→newest drop ≥8 or first-half mean − last-half mean ≥8) and/or current sales/profit growth ≤ 0; soft path (both <2% with GV drop ≥8) only fires with the GV-drop reason present. Severity high if GV drop ≥15 or growth ≤ −5.
  - **`SCORE_RECALIBRATION_BOUNDARIES = [2026-08-20, 2026-10-01]`** (:129): GV history is clipped to snapshots **on/after the latest boundary** (`_gv_history` :238), and needs `MIN_POST_BOUNDARY_GV_SNAPSHOTS = 2` or the GV signal is listed unavailable (`insufficient_post_recalibration_history`). Why: a scoring-definition step (Aug: GV −25…−30 on several names; Oct: Screener growth/units fix, GV +13 mean, 14/18 up ≥8) must never read as thesis deterioration. To add a boundary, append the first `score_date` produced by the new logic.
  - `account_scope` filter: GV history is per scope (`_gv_history(..., account_scope)`); the optimizer passes its scope to exit_logic; `GET /exit-logic/{symbol}` uses "all".
  - `repeated_earnings_misses`: needs an **independent** `profit_growth` history (≥3 strictly declining points, latest <0). The GV series is never reused (double-counting). **The hook `pg_history` exists (`_eval_earnings_misses` :416) but `evaluate_symbol_exit` never passes it (:716)** → with only the current `pg` point this signal is always "unavailable".
  - `margin_collapse` — always unavailable (needs prior margin row; `_eval_margin_collapse` :448 returns unavailable unconditionally). `persistent_negative_cash_conversion` — always unavailable (no CFO/PAT fields). `balance_sheet_deterioration` — fires on absolute D/E ≥1.5 (high ≥2.5); "rising" needs prior data, not available. `governance_concern` — `institutional_momentum.pledged_pct ≥25` OR `pledged_change ≥5` OR `promoter_change ≤ −1.0`; high if pledge ≥50 or promoter ≤ −3. `better_replacement` — holding in the read-only replacement queue with `gap_to_median > 10` (`_replacement_set` :537; weights are quantity-share proxies, allocation scores from stored thesis states). `phase_late_cycle_risk` — `stock_unified_snapshot.phase_label ∈ {Euphoric, Post-Mania}` AND `risk_label == High`.
  - Always-unavailable concepts (no data source): order_book_deterioration, major_customer_loss, management_guidance_cuts, long_term_tam_deterioration, competitive_advantage_erosion.
  - **Confidence** (`_confidence` :662): `evaluable/8`, −0.1 if a structural signal used a soft proxy (`used_proxy` is never set True), −0.05 if ≥5 unavailable, floored 0.15, cap 1.0. Whole evaluation never raises — on error returns Healthy with `data_gaps`.
  - **Wiring into the optimizer**: only as an ACCUMULATE veto (states Watch/Approaching Exit, or a `governance_concern` signal). It does **not** set the matrix `EXIT WATCH`.
- **Data sources & units:** `_pick_fundamentals` (:266) prefers `stock_unified_snapshot` (already canonical), then `stock_fundamentals`, then `screener_cache`, normalising via `normalize_pct`. Percent units; D/E plain ratio.
- **Decisions & why:** independence + structural requirement from spec §21 (one weak print ≠ exit); recalibration boundaries so model changes aren't mistaken for company deterioration; unavailable signals are listed rather than guessed.
- **Caveats / known limits:** realistically only 4–5 signals can fire today (growth, balance sheet, governance, replacement, phase); `Approaching Exit` needs a structural one, and only growth/balance-sheet are structural and evaluable. `better_replacement` uses a bottom-of-queue relative measure, so it can fire in any portfolio with excess holdings.
- **Tests:** `tests/test_exit_logic.py`.
- **To change it safely:** imports `portfolio_optimizer` at module load; the optimizer imports back lazily — don't add a top-level import in the optimizer. Add a boundary date when scoring changes; update `RULES` (echoed by API) and the docstring together.

---

## 7. Decision history + thesis change log

### Decision history / thesis change log  (status: live)
- **Purpose:** Durable, enriched record of every state change (what, when, why, score deltas, what drove it), plus a per-symbol human thesis log.
- **Files:** `backend/app/services/decision_history.py` (559 lines), `backend/app/models_decisions.py` (`DecisionHistory`), `backend/app/routers/decision_history.py`; hook in `portfolio_optimizer.py` (import :51, `_upsert_decision_history_for_transition` :423); test `backend/tests/test_decision_history.py`. Frontend: `DecisionHistoryTimeline.tsx`, `decisionHistoryApi.ts` (doc 06).
- **Endpoints / tables / jobs:** `GET /api/decision-history?accounts=&symbol=&limit=50` (1–500) → `{items, count}`; `GET /api/decision-history/{symbol}/thesis-log?accounts=&limit=50` (1–200) → `{symbol, account_scope, entries[]}`. Table `decision_history(state_transition_id, account_scope, symbol, previous_state, new_state, decision_date, trigger, reason, score_changes_json, thesis_changes_json, confidence, gv/mps/alloc_before/after, created_at)` with `UNIQUE(account_scope, symbol, decision_date, previous_state, new_state)`. Real DB: 68 rows (= state_transitions).
- **How it works:**
  - `record_decision(transition)` (:276): builds `score_changes` {gv, mps, capital_allocation: {before, after, net}}; `infer_trigger` (:98) → "`<quarter>` results" if `stock_results_calendar.results_date` is within **45 days** (`_RESULTS_RECENT_DAYS`) of the decision, else "score change" if |ΔGV| or |ΔMPS| ≥5, else "price move"; picks before/after snapshots around the date (`_snapshots_around` :190); `derive_thesis_lines` (:134) emits "+ Label"/"− Label" for GV/MPS **group** deltas ≥ **5.0** (`_GROUP_DELTA_THRESHOLD`) and pillar deltas ≥ **0.8** on the 0–10 scale (`_PILLAR_DELTA_THRESHOLD`); `reason` = transition reasons joined by "; " else thesis lines else "GV a→b…" else "State recommendation changed". Upserts by (scope, symbol, date, from, to) or by `state_transition_id`.
  - **Backfill from `state_transitions`**: `ensure_backfilled` (:440) runs on every read (`list_decision_history`, `get_thesis_log`): empty table + transitions → forced full backfill; fewer rows than transitions → incremental (skip existing ids/unique keys, link missing `state_transition_id`).
  - **Thesis change log** (`get_thesis_log` :508) is derived, not stored separately: entries reshape `DecisionHistory` rows (date, state, previous, `changes` = thesis lines, before/after/net for MPS/GV/allocation, trigger, reason, confidence).
  - `record_decision` never raises (returns None, logs exception).
- **Data sources & units:** `state_transitions`, `portfolio_score_snapshots.sub_scores_json`, `stock_results_calendar`. Scores 0–100.
- **Decisions & why:** keep the optimizer's own `state_transitions` minimal and build the richer record in a separate table so the optimizer persist path cannot break on decision-history failures (best-effort wrappers).
- **Caveats / known limits:** before/after GV around a recalibration date (2026-08-20, 2026-10-01) includes the scoring-definition step — unlike exit_logic, nothing here is boundary-aware (D5). Reads can write (backfill commits inside GET).
- **Tests:** `tests/test_decision_history.py`.
- **To change it safely:** the unique constraint and `_delete_decision_history_for_day` (oscillation unwind) must stay consistent with `_detect_and_record_transition`; label maps `_GROUP_LABELS/_PILLAR_LABELS` (:32-60) must include new group/pillar keys.

---

## 8. Score explanations

### Score explainability (pillars, what changed, confidence, freshness)  (status: live)
- **Purpose:** Every major score can answer: which pillars drove it, what changed since last snapshot, how confident we are and why, and how fresh the data is.
- **Files:** `backend/app/services/score_explain.py` (1037 lines), `backend/app/routers/explain.py`; test `backend/tests/test_score_explain.py`. Frontend: `explainApi.ts`, `MomentumScorePopover.tsx` etc. (doc 06).
- **Endpoints / tables / jobs:** `GET /api/explain/{symbol}/{score_type}` and `GET /api/explain/{symbol}` (all types). `score_type ∈ growth_visibility, mps, nms, conviction, capital_allocation, fundamental_score, momentum_score` (`SCORE_TYPES` :41). Unknown type → degraded payload with `data_gaps` (never 500). Reads only.
- **How it works:**
  - Payload: `{symbol, score_type, score, confidence{level, reason}, data_updated_at, freshness{status, days}, pillars[{name,key,score,max,note}], what_changed, data_gaps}`.
  - `pillars`: each 0–100 group/pillar value is converted to weighted points `value/100 × max` (`_pillar_row` :216). GV/MPS use live recompute from `growth_pillars`; fall back to the latest snapshot's stored groups (`using_snapshot_fallback`), then the unified snapshot.
  - `what_changed` (`_what_changed_for_score_type` :306): compares the **two most recent** `portfolio_score_snapshots` rows for the symbol (across scopes — `_load_history` doesn't filter `account_scope`, :246): per-group weighted-point deltas (|Δ| ≥ 0.5) for GV/MPS; for nms/conviction/capital_allocation raw pillar deltas ×10 (|Δ| ≥ 1.0) with top-level fallback. `fundamental_score`/`momentum_score` → none.
  - **Freshness**: age ≤ **3 days** fresh, ≤ **14** aging, else stale (`_FRESH_DAYS/_AGING_DAYS` :160-161). Confidence for GV/MPS/conviction = the composite confidence (coverage rule from §2); for fundamental/momentum: coverage ≥0.75 High, ≥0.45 Medium, else Low (`_conf_band_from_float` :206).
  - `capital_allocation` explanation is **reconstructed approximately** from stored thesis state + latest snapshot (weight_gap and valuation pillars are `None`, `data_gaps: weight_gap_not_reconstructed`, :781-806).
  - Never raises: every explainer is wrapped; errors become `internal_error:<Type>` gaps.
- **Data sources & units:** snapshots, `holding_thesis_states`, `stock_fundamentals`, `institutional_momentum`, `multibagger_research`, `rerating_kpi`, `stock_momentum`, `stock_unified_snapshot`.
- **Decisions & why:** recompute live where cheap so explanations match what the optimizer would compute now; fall back to stored snapshots so history still explains when fundamentals are missing.
- **Caveats / known limits:** `CONVICTION_WEIGHTS`, `CAPITAL_ALLOC_WEIGHTS` (:120-137) are **copies** of the hardcoded weights (they match today). GV/MPS explain's `confidence.reason` is the pillar-default note, not the coverage percentage. `what_changed` spans scoring-definition changes (same boundary issue as D5).
- **Tests:** `tests/test_score_explain.py`.
- **To change it safely:** keep the weight copies, `_LABELS`, and group keys in sync with `growth_pillars.py`.

---

## 9. Recommendation log

### Recommendation log (forward-return calibration data)  (status: live)
- **Purpose:** Capture, every time the optimizer persists, exactly what the model inputs and outputs were per holding so forward returns can later validate/tune the gates and vetoes. **No calibration runs yet.**
- **Files:** `backend/app/services/recommendation_log.py` (170 lines), `backend/app/models_reco_log.py` (`RecommendationLog`), `backend/app/routers/recommendation_log.py`; writer in `portfolio_optimizer._write_recommendation_log` (:868-928); test `backend/tests/test_recommendation_log.py`.
- **Endpoints / tables / jobs:** `GET /api/recommendation-log?accounts=all&symbol=&days=30` (1–3650) → `{account_scope, days, count, items}` (read-only). Table `recommendation_log`, `UNIQUE(log_date, account_scope, symbol)`. Columns: `growth_visibility, mps, gv_coverage, mps_coverage, observed_channels(JSON list), conviction, thesis_health, allocation_score, gap_pct, weight_pct, target_low, target_high, rec_raw, rec_after_vetoes, rec_final, veto_reasons(JSON list), momentum_classification, market_validation, exit_state, drawdown_52w_pct, close_price, benchmark_close, sector, score_version, created_at`. Real DB: 22 rows, one day (2026-10-01), `score_version='k3_v1'`. No scheduler job — written as a side effect of `GET /analysis`.
- **How it works:**
  - `log_recommendations` (:80) upserts one row per (today, scope, symbol) — the **last run of the day wins**; never raises (rolls back and returns 0 on error); table created on demand (`ensure_table`).
  - `rec_raw` = matrix output after gates+coverage cap, before vetoes; `rec_after_vetoes`; `rec_final` = after the promotion clamp. `gap_pct`/`target_low`/`target_high` come from `position_ranges.recommend_position_range`; `close_price`/`sector` from holdings; `benchmark_close` = NIFTY (`^NSEI`) close on/before the date within 7 days from `index_history_cache` (`_benchmark_close` :41), filled only if empty.
  - Real-DB check 2026-10-01: raw ACCUMULATE 5 → 3 stayed ACCUMULATE, 2 vetoed to HOLD; 3 CONSOLIDATE; 1 EXIT WATCH; 13 HOLD. GV coverage 0.2 on 21/22 rows.
- **Data sources & units:** as scoring; coverage 0–1; drawdown in %.
- **Decisions & why:** log raw/veto/final separately and log coverage + observed channels so the *gate* effect can be evaluated independently of the clamp (a clamp-held name still tells us what the model wanted).
- **Caveats / known limits:** only one day logged so far; `exit_state` is NULL unless raw rec was ACCUMULATE; `close_price` only exists for current holdings; a missed day leaves a gap (no backfill); `SCORE_VERSION` is still `k3_v1` despite the 2026-10-01 logic changes (D1) — rows from before/after can't be separated by version.
- **Tests:** `tests/test_recommendation_log.py`.
- **To change it safely:** adding a column requires updating `_FLOAT_COLS/_STR_COLS`, the model, `_write_recommendation_log` payload and (SQLite) a manual `ALTER TABLE` — `create_all` won't add columns to an existing table.

---

## 10. Optimizer UI

Optimizer page behaviours (state labels, tiles, popovers, modals, decision timeline, etc.) are documented in [06_frontend_map.md](06_frontend_map.md). Stored state strings are keys; display wording is `frontend/src/lib/stateLabels.ts` (path verified to exist).

---

## Calibration status

All thresholds in this document — `accumulate_min_gv/mps = 60`, `core_hold_mps = 72`, tier thesis thresholds, `min_coverage_for_accumulate = 0.20`, veto drawdown 20%, exit-logic thresholds, pillar scoring bands — are **provisional judgement values, not fitted to outcomes**. A forward-return study needs **≥ 6–18 months** of `recommendation_log` history (currently 1 day, 22 rows) before it can say whether ACCUMULATE names beat HOLD names or the benchmark (`benchmark_close` is logged for this). GV was **recalibrated on 2026-08-20** and **corrected on 2026-10-01** (Screener growth/unit fix, valuation-channel fix in the allocation score, observed-channel renormalisation, coverage 0.5 → 0.20, advisory allocation floor), so snapshot history is only fully comparable from 2026-10-01 onward (exit_logic already enforces this; other consumers do not). See doc 07 for the backtest verdict.

---

## Discrepancies, doubts and traps

Items found by reading code against the brief; none were changed.

- **D1 — `SCORE_VERSION` not bumped.** Still `"k3_v1"` (`pie_config.py:224`) although behaviour changed on 2026-10-01 (coverage default 0.5→0.2, advisory floor, valuation channel, renormalisation). The one day already logged is stamped `k3_v1`, so pre/post-change rows can't be separated later. Suggest bumping (e.g. `k4_v1`) before the next log day.
- **D2 — Duplicate constants.** Optimizer hardcodes `_MAX_POSITION_PCT = 10.0` (:58), pools 40/35/25 (:1061-1065) and `DEFAULT_TARGET_HOLDINGS = 15`; `position_ranges` reads `cfg.max_position_pct`, `cfg.tier*_pool_pct`, `cfg.target_holdings`. A JSON override would make targets and ranges disagree. Also two `target_holdings` sources: DB `portfolio_optimizer_settings` (used by optimizer) vs `cfg.target_holdings` (used as fallback by ranges).
- **D3 — `pie_config` is only partially live.** The brief/spec imply a central config; in code the GV/MPS/NMS-MB/legacy weights, conviction/thesis/allocation weights, thesis label cutoffs (72/57/42), overweight penalties (10/20) and `overweight_mult_hard`, `accumulate_mps`, `accumulate_growth_visibility`, `accumulate_gap_pct`, `lite_*`, `tier_*_min`, `valuation_boost_scale`, `default_manual_score` are not read by the scoring code (module constants are). They validate but do nothing. `COVERAGE_NOTE_BELOW` isn't a config field. `backend/data/pie_config.json` does not currently exist (defaults in force).
- **D4 — Clamp is per persisted run, not per day.** `_apply_stepwise_clamps` reads the stored `holding_thesis_states.recommendation`, which every `GET /analysis` overwrites. Clicking Analyze twice on one day can walk HOLD → CORE HOLD → ACCUMULATE in two runs (the same-day transition code then rewrites today's transition but keeps the original `from_state`). If "one step per day" is the intent, the prior state should be the last state of a *previous* date. Not verified by a test — flag to confirm intent.
- **D5 — Recalibration boundaries only respected in exit_logic.** `_prior_score_gv_mps` (transition reasons "Growth visibility improved/fell"), `decision_history` thesis lines, and `score_explain.what_changed` compare across the 2026-08-20 / 2026-10-01 scoring steps without boundary awareness; 2026-10-01 transitions will show large spurious GV deltas (GV +13 mean).
- **D6 — Brief vs code wording.** (a) "gap>0.5" is 0.5 **percentage points of portfolio weight** (`target − weight`), although the config name is `accumulate_gap_score_pct`. (b) The coverage cap applies to CORE HOLD as well as ACCUMULATE. (c) The "auto data only" note tests **GV coverage only** (`< 0.5`), while the gate tests `min(GV, MPS)` (`< 0.20`). (d) `core_hold_mps` comparison is strict `>` 72. (e) The coverage of 0.20 equals the automatic GV ceiling exactly (only `revenue_earnings` is observable automatically) — a holding missing any one of sales growth, profit growth/ROE, OPM/NPM falls to 13.3% and is capped at HOLD. 21/22 real holdings are sitting exactly on 0.20, so the gate is razor-thin. (f) GV coverage can never exceed 90% (`new_products` never observed).
- **D7 — Exit logic is thinner than the rules suggest.** `repeated_earnings_misses` hook `pg_history` is never fed (`exit_logic.py:716`); `margin_collapse` and `persistent_negative_cash_conversion` always unavailable; `used_proxy` never set. `GET /exit-logic/{symbol}` ignores the account scope (always "all"). The veto's replacement map is built with `symbols=[]` and quantity-proxy weights.
- **D8 — Naming clash.** Matrix `EXIT WATCH` (thesis_health low + Diverging market) ≠ exit_logic `Watch`/`Approaching Exit`. Only ACCUMULATE is vetoed by exit_logic; EXIT WATCH is never produced by exit_logic.
- **D9 — Stale thesis states.** `holding_thesis_states` has 28 rows vs ~22 current holdings; sold names linger and feed `exit_logic._replacement_set` universe and the clamp's prior map only by symbol match.
- **D10 — Minor.** `compute_capital_allocation_lite` and `DEFAULT_MANUAL_SCORE` are imported in `portfolio_optimizer.py` but unused; `next_rupee_queue` is tier-ordered not pure score-ordered; `explain` history lookup isn't scope-filtered.
