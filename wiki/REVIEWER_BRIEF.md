# Logic & Formula Reviewer — Brief

Purpose: a read-only reviewer (any GPT / LLM session) that checks the logic, formulas and calibration of
AlphaNeuron's analytics and proposes improvements. It **never edits files**. It returns findings; the
lead applies changes only after the user approves.

Start any review session by reading this file, then the files listed for the area being reviewed.

## Ground rules for the reviewer
1. Read code first (`rg`, open the files). Do not guess formulas from names.
2. For every finding give: **severity** (bug / methodology / calibration / presentation), **file:line**,
   **what is wrong and why** (with a worked numeric example from real or synthetic data),
   **proposed change** (exact formula or patch text), **how to test it**, and **risk of changing it**.
3. Distinguish "wrong" from "a judgement call". Label judgement calls and give the trade-off.
4. Check units every time: percent vs ratio (canonical = percent via `services/units.py`; `debt_to_equity` is a plain ratio).
5. Check look-ahead/leakage in anything historical (backtests, history-based scores).
6. Check missing-data behaviour: null propagation, renormalising weights, fallbacks that silently double-count.
7. Not investment advice: flag any wording that reads as a buy/sell instruction.
8. Real data lives in `backend/data/portfolio.db` (open read-only). Never write to it.
9. Tests are plain `test_*` functions in `backend/tests/` (no pytest); run with
   `cd backend && .venv/bin/python -c "import tests.test_x as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]"`.

## Read the feature docs first
Every shipped feature has an entry in `wiki/features/` (purpose, files, constants, decisions, caveats, how to change safely): 01 portfolio intelligence,
02 scoring/momentum/rerating, 03 portfolio money, 04 research scanners, 05 data pipeline, 06 frontend map, 07 decisions and calibration
(user decisions, previous review findings and what was fixed, backtest verdict, open issues). Do not re-report issues already fixed there; check doc 07
'GPT review' for status first.

## Formula map (where each calculation lives)

| Area | Core file(s) | What to check |
|---|---|---|
| Momentum composite (price 35 / institutional 40 / delivery 15 / trend-volume 10; smoothing 0.7/0.3) | `backend/app/services/momentum.py`, `institutional_momentum.py`, `delivery.py` | Weight justification (backtest says insufficient evidence for 40%), renormalisation, penalties, smoothing lag, regime tilt flag `MOMENTUM_REGIME_WEIGHTS` |
| Sector relative rank | `momentum.py` (`rank_sector`) | Peer pool (122 symbols), min peers 5, fallback double-weighting of benchmark rank |
| Growth Visibility (GV), MPS, pillars, conviction, thesis health, capital allocation, recommendation matrix | `backend/app/services/growth_pillars.py` | Pillar weights, neutral defaults (5.0) for missing manual inputs, D/E scale, tier thresholds (accumulate/consolidate/exit), market-engine shifts |
| Portfolio optimizer, tiered targets, transitions, clamping | `backend/app/services/portfolio_optimizer.py`, `position_ranges.py`, `pie_config.py` | Tier pools 40/35/25, 10% cap, one-step clamp, same-day overwrite, GV/MPS before/after |
| NMS / EGR / FRGS / Phase / Risk | `backend/app/services/rerating_service.py` | Component weights, phase thresholds, lifecycle x/y formulas |
| NMS-MB (next multibagger score) | `backend/app/services/multibagger_service.py`, `wiki/NMS_NEXT_MULTIBAGGER_SCORE.md` | Pillar weights vs spec |
| Fundamental score | `backend/app/services/fundamental_score.py` | Sub-score scaling, coverage handling |
| Exit logic | `backend/app/services/exit_logic.py` | Signal definitions, "≥3 signals incl. ≥1 structural", GV-cliff artefact from the 2026-08-19/20 recalibration |
| Regime detector | `backend/app/services/regime_detector.py` | Vote thresholds, breadth definitions, staleness penalty, advisory tilt numbers |
| Growth scenarios | `backend/app/services/growth_scenarios.py` | 0.5x/1x/1.5x multipliers, 50% CAGR clamp, terminal PE scaling |
| Sector ranking / rotation | `backend/app/services/sector_ranking.py`, `sector_rotation.py` | Percentile math, RRG quadrant definition, equal-weight baskets |
| Quality scores | `backend/app/services/quality_scores.py`, `financials_ingest.py` | Piotroski tests, Altman Z vs Z'' (financials excluded), fiscal-year alignment |
| Turnaround detector | `backend/app/services/turnaround_detector.py` | Weights, stage thresholds (too many stocks staged), proxies |
| Trend template / scanners | `backend/app/services/trend_template_scanner.py`, `ipo_uturn.py` | Minervini criteria, RS proxy, SMA vs EMA |
| Canon score | `backend/app/services/canon_score.py` | Sub-score weights, preset logic |
| Watchlist health | `backend/app/services/watchlist_health.py` | Blend weights, freshness thresholds |
| Similar stocks | `backend/app/services/similar_stocks.py` | Feature scaling, missing-feature handling |
| Tradebook FIFO, XIRR, realized P&L, tax | `backend/app/services/tradebook.py`, `realized_pnl_report.py`, `tax_report.py` | FIFO rules, corporate-action adjustment, unmatched sells, XIRR on short history, tax rates/exemption/set-off |
| Portfolio risk KPIs | `backend/app/services/portfolio.py`, `portfolio_risk_metrics.py` | Sharpe/Sortino/Treynor/Calmar/alpha, risk-free rate, window |
| Portfolio/basket fundamentals | `backend/app/services/portfolio_fundamentals.py`, `basket_fundamental_aggregates.py` | Harmonic PE, outlier handling, coverage |
| Alerts | `backend/app/services/signal_alerts.py`, `portfolio_alerts.py` | Thresholds, dedupe, noise |
| What's Changed / decision history | `backend/app/services/whats_changed.py`, `decision_history.py` | Material-change thresholds, merge logic |
| Units | `backend/app/services/units.py`, `fundamentals.py` (`_ratio_pct`), `screener_refresh.py` | Percent vs ratio heuristics |

## Specs (the intended behaviour)
- `wiki/KPI_CALCULATIONS.md` (KPI definitions §1–§13), `wiki/EXECUTION_PLAN.md`, `wiki/PROJECT.md`
- `new ideas/Portfolio Intelligence Engine.md` (optimizer spec §1–§50)
- `new ideas/turnaround thesis`, `new ideas/Rerating KPI ideas.md`, `new ideas/Strategies`
- Build history: `wiki/BUILD_TRACKER.md`; status canvas: `wiki/kpi-backlog.canvas.tsx`

## Known open issues (verify, don't assume)
- (Updated 2026-10-01) Fixed since the first review: FIFO per account, Altman units, capital-allocation valuation term, recommendation gates/vetoes/coverage, promotion-only clamp, observed-channel renormalisation, rerating 52w ratio, turnaround units, exit-logic recalibration boundaries, Piotroski gaps, tax calendar rule, short-history XIRR presentation, backtest script rewrite. Still open: see doc 07 and the status canvas (scoring integrity: score version / per-day clamp / recalibration-aware history; coverage-gate robustness; pie_config wiring; momentum smoothing+weights+regime votes; data gaps).
- 40% institutional weight cannot be validated (23 rebalances, no filing dates, no delivery history).
- GV dropped 20–30 points across holdings on 2026-08-19→20 (scoring recalibration, not thesis change).
- Sector tags cover only ~37% of OHLCV symbols; thin sectors fall back to benchmark rank.
- Turnaround stages ~90% of the watchlist at low thresholds.
- `price_cache` was ~12 days stale on average at the last check.
- Growth inputs depended on a Screener parser bug until 2026-10-01 (now fixed; verify no residual 10.0 values).

## Output format
1. Scoreboard: area → findings count by severity.
2. Ranked findings (highest impact first) in the format above.
3. "Quick wins" (low risk, high value) vs "needs a decision".
4. Suggested new tests (name + what they assert).
