# AlphaNeuron — Feature Build Docs

Purpose: remember **how each shipped feature was built and why**, so that when we change something later we
start from what exists (files, formulas, constants, decisions, caveats) instead of rediscovering it.

Shipped features are removed from `wiki/kpi-backlog.canvas.tsx`; their record lives here. Open / partial /
blocked / AI items stay on the canvas. Specs and KPI definitions remain in `wiki/KPI_CALCULATIONS.md`,
`new ideas/Portfolio Intelligence Engine.md`, `wiki/EXECUTION_PLAN.md`.

## Index
| Doc | Covers |
|---|---|
| [01_portfolio_intelligence.md](01_portfolio_intelligence.md) | Optimizer, GV/MPS/conviction/capital allocation, recommendation matrix (gates, vetoes, coverage), position ranges, exit logic, decision history, score explanations, recommendation log, `pie_config` |
| [02_scoring_momentum_rerating.md](02_scoring_momentum_rerating.md) | Momentum composite, sector rank, regime detector, NMS/EGR/FRGS/Phase, NMS-MB, fundamental score, units and normalisation |
| [03_portfolio_money.md](03_portfolio_money.md) | Tradebook FIFO (per account), XIRR / period return, realized P&L, tax report, corporate actions, portfolio fundamentals, portfolio alerts |
| [04_research_scanners.md](04_research_scanners.md) | Trend template, turnaround, IPO U-turn, Canon score, quality scores, similar stocks, sector rotation, growth scenarios, basket aggregates, watchlist health, signal timeline/alerts, earnings thesis |
| [05_data_pipeline.md](05_data_pipeline.md) | Screener/fundamentals, OHLCV + sector backfills, IPO source, price refresh, event refresh, shareholding adapters, NIFTY refresh, Telegram, DB tables, scheduler |
| [06_frontend_map.md](06_frontend_map.md) | Where every feature appears in the UI, components, API helpers, display labels, UI patterns |
| [07_decisions_and_calibration.md](07_decisions_and_calibration.md) | User decisions and rationale, GPT review findings and fixes, backtest verdict, open issues, how to validate changes |

## Entry format (every feature uses this)
```
### <Feature name>  (status: live | live-flagged-off | built-not-wired)
- **Purpose:** one or two lines.
- **Files:** backend (services/routers/models/tests), frontend (components/api/types). Paths relative to repo root.
- **Endpoints / tables / jobs:** method+path, table names (+key columns), scheduler job ids and times (IST).
- **How it works:** the algorithm/formulas with the real constants and thresholds (and where they are configured).
- **Data sources & units:** which tables/fields feed it; percent vs ratio; freshness.
- **Decisions & why:** choices made (incl. user decisions with date) and rejected alternatives.
- **Caveats / known limits:** data gaps, approximations, things verified vs assumed.
- **Tests:** test modules; how to run.
- **To change it safely:** what else depends on it, which tests/docs to update, traps.
```

## Conventions worth remembering
- Tests are plain `test_*` functions (no pytest). Run:
  `cd backend && .venv/bin/python -c "import tests.test_x as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]"`;
  `growth_pillars`/`basket_health` tests are unittest (`python -m unittest tests.test_growth_pillars`).
- Run test modules **one per process** (an all-in-one run aborted silently at a network-touching module); see doc 07 'Test-runner note'.
- Real DB: `backend/data/portfolio.db` (`backend/portfolio.db` is an unused empty file). Take a `sqlite3 ... .backup` copy in `/tmp` before persisting experiments; delete it afterwards.
- Units are canonical PERCENT (except `debt_to_equity` = plain ratio) via `backend/app/services/units.py`.
- New frontend API helpers copy the `request` pattern (with 401 handling) from `frontend/src/api/regimeApi.ts`; new tables live in their own `models_*.py` files imported in `db.init_db()`.
- Stored state strings (ACCUMULATE, CORE HOLD, HOLD, CONSOLIDATE, EXIT WATCH) are DB/logic keys; UI wording is display-only via `frontend/src/lib/stateLabels.ts`.
