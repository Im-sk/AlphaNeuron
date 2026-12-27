# 06 — Frontend map (where every feature appears in the UI)

Snapshot taken **2026-10-01** from the working tree while wiring agents (W-*) and mobile batches were still in
flight. Anything not found in code at that time is marked **"wired by W-6, verify"** or **"mobile pending"**.
Re-grep before trusting a mount location (`rg -n "<ComponentName\b" frontend/src -g '*.tsx'`).

Stack: React + Vite + TS + Tailwind + `@tanstack/react-query` v5, in `frontend/`. Path alias `@/` = `frontend/src/`.
Routes (page files): `pages/Home.tsx` (Summary, `/`), `pages/WatchlistPage.tsx` (Portfolio, `/portfolio`),
`pages/AnalyzePage.tsx` (Analyze), plus `LoginPage.tsx`, `MaintenancePage.tsx`. All three main pages wrap in
`components/AppShell.tsx`.

---

## 1. Page map

### AppShell (every page) — `components/AppShell.tsx`
Sticky header (`sticky top-0 z-20`): logo, `AppMainNav`, `AccountSwitcher`-related controls, **`AlertsBell`** (mounted twice: one in the
`lg:hidden` mobile row, one in the `hidden lg:flex` desktop row), `ThemeToggle`. `banner` slot hosts `KiteSessionBanner`.
- `AlertsBell` → `GET /api/signal-alerts/unread-count`, `GET /api/signal-alerts?unread_only=false&limit=30`, `POST /api/signal-alerts/mark-read`, `POST /api/signal-alerts/scan?since_hours=24&dry_run=false`.

### Home (Summary) — `pages/Home.tsx`
Order as mounted (top to bottom):
1. `KiteSessionBanner` (banner slot), `AccountSwitcher`.
2. Hero section (dark "on dark" card): index strip of `IndexTile` ×N (horizontal snap-scroll on phones, grid ≥ sm) → `MmiGauge` (+ **`RegimeBadge className="mt-3"`**, rendered in **two** layout branches, lines ~453 and ~554) → lifetime/"today" KPI text. Endpoints for indices/MMI live in `client.ts` (market router).
   - `RegimeBadge` → `GET /api/regime/current` (`regimeApi.current`).
3. KPI `PortfolioKpiMetric` tiles (inside the hero / lifetime block).
4. `PerformanceChart` (`min-h-[360px]` wrapper, `lg:col-span-2`) next to the allocation/side card.
5. KPI help text block ("Hover a KPI for details…").
6. `WhatsChangedPanel` → `GET /api/stock/unified/changes/recent?days=30` (via `api.whatsChanged`).
7. `DailyDeltaPanel scope="all" minAbs={5}` → `GET /api/signal-timeline/daily-delta`.
8. `PortfolioAlertsPanel accounts="all"` → `GET /api/portfolio-alerts`.
9. `TelegramAlertsCard` → `GET /api/telegram-alerts/status`; buttons: `POST /api/telegram-alerts/notify?dry_run=true` (preview), `POST /api/telegram-alerts/test`.
10. `TradebookUpload accounts selection` → `GET /api/portfolio/tradebook/summary`, `POST /api/portfolio/tradebook/upload?account_id=`.
11. Unmatched-symbols warning card; `HoldingsTable` (inside the day-P&L modal flow) and modals: `AddAccountModal`, `KiteDialog`, `KiteSwitchUserModal`, `MmiDetailModal`, `IndexDetailModal`, `DayPnlByStockModal`.
- *Home tiles still being wired by W-6 — verify the final order above before editing.*

### Portfolio (Watchlist page) — `pages/WatchlistPage.tsx`
Top: `KiteSessionBanner`, `AccountSwitcher`, KPI row (`KpiCard` ×~10, each wrapped in `SpotlightCard`), then `WatchlistSectionNav` (state `section`, `subId`), then the body `portfolioMain` switch:

| `section` | Sub-tab (`subId`) | Mounted component | Endpoint(s) |
|---|---|---|---|
| `portfolio` | `mainTab=details` (SegmentedControl "Holdings") | `WatchlistHoldingsTable category="portfolio"` | portfolio summary (`api.summary`) |
| `portfolio` | `mainTab=breakdown` ("Sectors") | `SectorDonut` | `summary.sector_breakdown` |
| `watchlist` | — | `CustomWatchlistPanel holdings` (see below) | see below |
| `report` | `summary` | inline summary card in `PortfolioReportPanels` | `summary` |
| `report` | `realized-pnl` | `RealizedPnlReport accounts` | `GET /api/realized-pnl/summary`, `/series`, `/ledger` |
| `report` | `tax-report` | `TaxReportPanel accounts` | `GET /api/tax-report`, `/api/tax-report/trades` (json + csv download) |
| `report` | `diversification` | `SectorDonut title="Stock distribution"` (+ sector donut) | `summary` |
| `report` | `portfolio-checklist`, `performance`, `benchmarking`, `risk-analysis`, `events-calendar`, `deep-dive` | `WatchlistPlaceholderPanel` (placeholder copy) | none |
| `updates` | all | `WatchlistPlaceholderPanel` | none |
| `technicals` | `technicals` | `WatchlistHoldingsTable category="technicals"` | summary |
| `technicals` | `price-charts` | `WatchlistTradingViewLinks` | none |
| `technicals` | `price-volume`, `support-resistance` | placeholder | none |
| `fundamentals` | `portfolio-agg` ("Portfolio Fundamentals") | `PortfolioFundamentalsPanel accounts={selection}` | `GET /api/portfolio-fundamentals` |
| `fundamentals` | `valuation` | `WatchlistHoldingsTable category="fundamentals"` | summary |
| `fundamentals` | `scores`, `financials` | placeholder | none |
| `shareholding` | — | `ShareholdingPanel` | `api.shareholding`, `shareholdingRefresh`, `shareholdingFilings`, `symbolSearch` |
| `relative` | `overview` | placeholder | none |

Report sub-tab list is defined in `WatchlistSectionNav.tsx` (`SUBS.report`: Summary, Realized P&L, Tax Report, Portfolio Checklist, Performance, Diversification, Benchmarking, Risk Analysis, Events Calendar, Deep Dive). Fundamentals sub-tabs: Trendlyne Scores, Financials, Valuation and Ratios, Portfolio Fundamentals.

**`CustomWatchlistPanel`** (Watchlist section; `components/CustomWatchlistPanel.tsx`, ~2000+ lines) order:
1. Header "My watchlist".
2. **`WatchlistHealthCard listId scope="watchlist"`** → `GET /api/watchlist-health`.
3. List tabs / symbol search / add controls. Queries: `["watchlist-lists"]`, `["watchlist-items", listId]`, `["watchlist-metrics", …]` (`api.watchlistMetrics`, `refetchInterval 60s`, `keepPreviousData`), `["watchlist-delivery", …]` (5 min, `keepPreviousData`).
4. The wide table (`min-w-[2400px]`, sticky columns 320px + 220px). Cells include the momentum score wrapped in **`MomentumScorePopover`** (line ~1796; new compact one — so it *is* mounted here now; the old big one is in `KpiPopover.tsx`), the decision signal pill (B5 label), `DecisionSignalPopover`/`TrendScorePopover`/`UpsidePopover` (from `KpiPopover.tsx`), and a button that opens **`StockDeepDiveModal`** (`setDeepDiveSymbol`).
5. Below the table (only when metrics exist): **`LifecycleScatter metrics`** then **`RelativeStrengthHeatmap metrics sectorBySymbol groupBySector`** (no own endpoint — use `metricsQ` data).
6. Modals: `NoteEditorModal`, `StockDeepDiveModal`, lazy `DetailedStockChartModal` (in `Suspense`).

### Analyze — `pages/AnalyzePage.tsx`
Heading ("Phase 2 preview"), **`KpiBasketTiles`** (always visible above the tab strip), then a 13-tab strip (`SECTIONS`, `overflow-x-auto scrollbar-none`), then exactly one section:

| Tab id | Label | Component | Endpoint(s) |
|---|---|---|---|
| `baskets` | KPI Baskets | `KpiBasketPanel alwaysOpen` → ends with **`BasketFundamentalsStrip topN`** | `GET/POST /api/baskets/performance`, `/api/baskets/health`, `/api/baskets/refresh(/status)`; strip: `GET /api/basket-aggregates` |
| `breakout` | Breakout | `StrategyScanner alwaysOpen` | `api.watchlist`, `api.watchlistMetrics` |
| `ipo` | IPO Trading | `IpoStrategyScanner alwaysOpen` | `GET /api/ipo/listings`, `POST /api/ipo/refresh`, `api.watchlistMetrics` |
| `ipo-uturn` | IPO U-Turn | `IpoUturnScanner alwaysOpen` | `GET /api/ipo-uturn/scan` |
| `recovery` | Recovery Rally | `NearLowScanner alwaysOpen` | `api.watchlist`, `api.watchlistMetrics` |
| `multibagger` | Multibagger | `MultibaggerDashboard alwaysOpen` (+ `MultibaggerResearchCard`, `MultibaggerHistoryChart`, `MultibaggerScoreModal`) | `/api/multibagger/screen`, `/universe/status`, `/universe/refresh`, `/research` (+`/history`, `/snapshot`, `/suggest-scores`) |
| `exit-planner` | Exit Planner | `PositionExitPlanner alwaysOpen` | `api.summary("all")`, `/api/trade-plans` CRUD |
| `intelligence` | Intelligence Engine | `PortfolioOptimizerPanel alwaysOpen` (imported as `PortfolioIntelligencePanel`) | see below |
| `trend-template` | Trend Template | `TrendTemplateScanner alwaysOpen` | `GET /api/trend-template/scan` |
| `turnaround` | Turnaround | `TurnaroundScanner alwaysOpen` | `GET /api/turnaround/scan` (+ `/api/turnaround/{sym}`) |
| `earnings-thesis` | Earnings Thesis | `EarningsThesisTracker selection="all"` | `GET /api/earnings-thesis/overview`, `/{sym}`; guidance CRUD `POST/PUT/DELETE /api/earnings-thesis/guidance…` |
| `sector-rotation` | Sector Rotation | `SectorRotationPanel` | `GET /api/sector-rotation?windows=` |
| `research` | Stock Research | `StockResearchTab` | `api.watchlist` (symbol picker) + per-card endpoints |

**Intelligence Engine** (`PortfolioOptimizerPanel.tsx`, 1097 lines), mount order: header + `EngineInfo` → refresh / screener controls → KPI summary tiles → **`ExitWatchCard`** (`GET /api/exit-logic`) → recent `TransitionsTimeline` preview → inner tab bar (`activeTab`):
- **Rankings** — table of `HoldingRow` (Conviction / Growth Vis. / MPS wrapped in `ScoreExplainPopover` types `conviction` / `growth_visibility` / `mps`; NMS-MB; Thesis; Rec chip via `displayState`; "auto data only" chip), row click → `HoldingDeepDive` (`GlassModal`), then **`PositionRangeCard accounts="all"`** (`POST /api/pie/position-ranges`).
- **Next ₹1** — `NextRupeeCard` list from `analysis.next_rupee`.
- **Transitions** — `TransitionsTimeline` + **`DecisionHistoryTimeline`** (`GET /api/decision-history`, `/{sym}/thesis-log`).
- **Sectors** — sector breakdown from analysis payload.
- **Replace** — "Review for Replacement" list from analysis payload.
Endpoints: `["portfolio-optimizer-analysis"]` → `api.portfolioOptimizerAnalysis("all")`; `["portfolio-optimizer-settings"]`; `["screener-status"]`; `POST /api/screener/refresh`.

### Stock deep dive modal — `components/StockDeepDiveModal.tsx` (+ `StockDeepDiveSections.tsx`)
Opened from `CustomWatchlistPanel` (row button) and `StockResearchTab` ("Full deep dive"). `GlassModal` `max-w-4xl`. Order: `DeepDiveHeader` (contains `ScoreExplainPopover`s) → 2-column grid (`lg:grid-cols-2 items-start`): `GrowthScenariosCard`, `SectorRankingCard`, `SignalTimelineSection`, `QualityScoresSection`, `CanonScoreCard` (min-h 200), `SimilarStocksPanel` (min-h 220), `EarningsThesisTracker symbol` (min-h 200). The file also exports `WhatsChangedSection`, `ScoreHistorySection`, `LifecycleSection` (renders `LifecycleScatter` with one metric) — these sections and their queries (`unified`, `changes`, `score-history`, `momentum`) are fetched in the modal (see §2) but check the modal body for which are actually mounted: *W-6 is adding sections — wired by W-6, verify*.

### Stock Research tab — `components/StockResearchTab.tsx`
Symbol picker (`["scanner-watchlist-items"]`, 5 min) + free-text symbol → grid `lg:grid-cols-2 min-h-[480px] items-start`: `GrowthScenariosCard`, `SectorRankingCard`, `QualityScoresCard`, `CanonScoreCard`, `SimilarStocksPanel` (click peer → re-target symbol) + `StockDeepDiveModal`.

---

## 2. Component catalogue (added since 2026-09-30)

"Keys" = react-query `queryKey`. **kPD** = uses `placeholderData: keepPreviousData`. All under `frontend/src/components/`.

| Component | Props | Data hook / keys | kPD | Mounted in |
|---|---|---|---|---|
| `WhatsChangedPanel` | `symbols?: string[]`, `days=30` | `["whats-changed", days, symbols\|"all"]`, staleTime 5 min | no | Home |
| `TradebookUpload` | `accounts: Account[]`, `selection: string` | `["tradebook-summary", selection]`; mutation upload → invalidates `tradebook-summary`, `performance` | no | Home |
| `DailyDeltaPanel` | `scope`, `minAbs`, `limit` | `["daily-delta", scope, minAbs, limit]` 5 min; `minHeight:160` | yes | Home |
| `PortfolioAlertsPanel` | `accounts`, `minSeverity` | `["portfolio-alerts", accounts, minSeverity]` 1 min; `minHeight:200` | yes | Home |
| `TelegramAlertsCard` | none | `["telegram-alerts","status"]` 1 min; mutations preview/test | no | Home |
| `RegimeBadge` | `className?` | `["market-regime"]` 5 min | no | Home (×2 branches) |
| `AlertsBell` | `className?` | `["signal-alerts","unread-count"]`, `["signal-alerts","list"]`; mutations mark-read, scan → invalidate `["signal-alerts"]` | no | AppShell (×2) |
| `LifecycleScatter` | `metrics`, `onSelectSymbol?`, `height?`, `showZones?` | none (pure from `WatchlistMetric[]`) | n/a | CustomWatchlistPanel, `LifecycleSection` |
| `RelativeStrengthHeatmap` | `metrics`, `sectorBySymbol?`, `groupBySector?`, `defaultMetric?`, `onSelectSymbol?`, `className?` | none | n/a | CustomWatchlistPanel |
| `WatchlistHealthCard` | `listId?`, `scope?`, `className?` | `["watchlist-health", scope, listId\|null]` 5 min; `min-h-[280px]` | yes | CustomWatchlistPanel |
| `BasketFundamentalsStrip` | `basketId?`, `topN?`, `accounts?` | `["basket-aggregates", basketId\|"all", topN, accounts]` 1 min; `min-h-[72px]`, rows `min-h-[52px]`, skeleton rows | yes | KpiBasketPanel (end of basket card) |
| `StockResearchTab` | none | `["scanner-watchlist-items"]` | no | Analyze `research` |
| `StockDeepDiveModal` | `symbol`, `open`, `onClose` | `["stock-deep-dive","unified",sym]`, `["stock-deep-dive","changes",sym,180]`, `["stock-deep-dive","score-history",sym]`, `["stock-deep-dive","momentum",sym]` | all four | CustomWatchlistPanel, StockResearchTab |
| `StockDeepDiveSections` (exports `SectionSkeleton`, `SectionError`, `DeepDiveHeader`, `WhatsChangedSection`, `ScoreHistorySection`, `LifecycleSection`, `SignalTimelineSection`, `QualityScoresSection`) | per-section (`isPlaceholder`, `isLoading`, `isError`, `errorMessage`) | fed by modal; `SignalTimelineSection` → `SignalTimelineChart` | uses `isPlaceholderData` to dim | StockDeepDiveModal |
| `GrowthScenariosCard` | `symbol` | `["growth-scenarios", symbol]` 5 min | yes | Deep dive, Research |
| `SectorRankingCard` | `symbol` | `["sector-ranking", symbol]` 5 min | yes | Deep dive, Research |
| `QualityScoresCard` | `symbol` | `["quality-scores", symbol]` 5 min | yes | Research, `QualityScoresSection` |
| `CanonScoreCard` | `symbol` | `["canon-score", symbol]` 5 min; `min-h-[220px]` shell | yes | Deep dive, Research |
| `SimilarStocksPanel` | `symbol`, `scope?`, `n?`, `onSelectSymbol?` | `["similar-stocks", symbol, scope, n]`; `PANEL_MIN_H = min-h-[220px]` | yes | Deep dive, Research |
| `ExitWatchCard` | `symbol?` | `["exit-logic","symbol",sym]` / `["exit-logic","portfolio","all"]` | no | Intelligence Engine |
| `DecisionHistoryTimeline` | `symbol?` | `["decision-history", symbol\|"all"]`, `["thesis-log", symbol]` | no | Intelligence Engine → Transitions |
| `PositionRangeCard` | `accounts="all"` | `["pie-position-ranges", accounts]` | no | Intelligence Engine → Rankings |
| `ScoreExplainPopover` | `symbol`, `scoreType`, `children` | `["score-explain", sym, st]`, `enabled: open`, staleTime 60 s (lazy on first open) | no | Rankings `HoldingRow` (conviction / growth_visibility / mps), DeepDiveHeader |
| `TrendTemplateScanner` | `alwaysOpen` | `["trend-template-scan", mode, scope, minCriteria]` | no | Analyze |
| `TurnaroundScanner` | `alwaysOpen` | `["turnaround-scan", minScore]` | no | Analyze |
| `IpoUturnScanner` | `alwaysOpen` | `["ipo-uturn-scan", minCorr, maxCorr]` | no | Analyze |
| `SectorRotationPanel` | `windows?`, `height?=360 (CHART_HEIGHT)`, `className?` | `["sector-rotation", windows]` 5 min | yes | Analyze |
| `RealizedPnlReport` | `accounts="all"` | `["realized-pnl","summary"\|"series"\|ledger…, accounts]`; `min-h-[640px]` shell, charts `h-[320px]` | ledger only | Portfolio → Report |
| `TaxReportPanel` | `accounts="all"` | `["tax-report", accounts, fy]`, `["tax-report-trades", accounts, fy]` | no | Portfolio → Report |
| `EarningsThesisTracker` | `symbol?`, `selection="all"`, `onSelectSymbol?` | `["earnings-thesis-overview", selection]`, `["earnings-thesis-company", active]`; mutations invalidate both | no | Analyze, Deep dive |
| `PortfolioFundamentalsPanel` | `accounts="all"` | `["portfolio-fundamentals", accounts]` | yes | Portfolio → Fundamentals |
| `MomentumScorePopover` (new compact, `components/MomentumScorePopover.tsx`) | `m: WatchlistMetric\|null`, `children` | none; built on `GlassPopover`, width 300 | n/a | **Currently mounted** in `CustomWatchlistPanel` (~line 1796). The brief said "not mounted" — it was wired during this session; verify. |
| `GlowTile` | `children`, `className?`, `as?` | none | n/a | **Not mounted anywhere** (only defined). |

Existing-but-related: `SpotlightCard` (tile wrapper, used by `IndexTile`, `KpiCard`, `KpiBasketTiles`, `MmiGauge`, `SectorDonut`), `InfoButton` (ⓘ, `GlassPopover`-based; used across scanners and engine headers), `ChartGlassTooltip` (Recharts tooltip for `PerformanceChart`).

---

## 3. API helpers

- Pattern: one `frontend/src/api/<feature>Api.ts` per backend feature, each **with its own `request<T>()`** copied from `regimeApi.ts`:
  `BASE=""`, 25 s timeout via `AbortController`, `authHeaders()` from `@/lib/authToken`, JSON `Content-Type` unless `FormData`, **401 → `clearToken()` + `window.dispatchEvent(new CustomEvent("pa:auth:logout"))`**, non-OK → `Error(formatApiErrorBody(text,status))` (from `@/lib/apiError`), 204 → `undefined`, timeout message names the path. New helpers must copy this (don't import from `client.ts`).
- Helpers: `basketAggregatesApi, canonScoreApi, decisionHistoryApi, earningsThesisApi, exitLogicApi, explainApi, ipoUturnApi, pieConfigApi, portfolioAlertsApi, portfolioFundamentalsApi, qualityScoresApi, realizedPnlApi, regimeApi, scenariosApi, sectorRotationApi, signalAlertsApi, signalTimelineApi, similarStocksApi, stockDeepDiveApi, taxReportApi, telegramAlertsApi, trendTemplateApi, turnaroundApi, watchlistHealthApi`.
- `frontend/src/api/client.ts` (the `api` object, ~72 methods) holds older + a few newer calls: `whatsChanged(days, symbols)`, `tradebookSummary`, `tradebookUpload` (FormData), portfolio optimizer (`portfolioOptimizerAnalysis/Settings/Transitions/ScoreHistory`), multibagger, baskets, screener, IPO, `watchlistMetrics` (batched; partial-failure warning), trade plans.
- Types: `frontend/src/types/<feature>.ts` mirrors each helper (`api.ts` is the legacy catch-all incl. `WatchlistMetric`). Units are canonical percent (see README).
- `stockDeepDiveApi` also exposes `isStockUnifiedError` style guards; unified endpoint can return an error payload with 200 — modal checks `isStockUnifiedError(unifiedRaw)`.

---

## 4. Display labels

`frontend/src/lib/stateLabels.ts` — **display-only**; stored/logic strings stay raw (compared in backend and in `REC_ORDER` in the panel). Lookup is upper-cased/trimmed; unknown values fall through unchanged; null/empty → "—".

| Raw | Shown |
|---|---|
| ACCUMULATE | Add candidate |
| CORE HOLD | Core hold |
| HOLD | Hold / review |
| CONSOLIDATE | Consolidate review |
| EXIT WATCH | Reduce review |
| TRIM | Trim review |
| REDUCE | Reduce review |
| HEALTHY | Healthy |
| WATCH | Watch |
| APPROACHING EXIT | Exit review |

Exports: `displayState(raw)`, `stateTone(raw)` (chip colour classes), `ADVISORY_NOTE = "Research signals for review, not investment advice."`. Raw value is kept in `title=` tooltips.

Where rendered: `PortfolioOptimizerPanel` (Rankings rec chip, `HoldingDeepDive`, `NextRupeeCard`, `TransitionsTimeline` from/to; the ADVISORY_NOTE footer under the rankings table), `DecisionHistoryTimeline` (previous → new; footer note), `PositionRangeCard` (action chip; footer note), `ExitWatchCard` (state chip; footer note). Colour for panel chips still comes from the panel's local `recBadge()`.

**"auto data only" chip**: `PortfolioOptimizerPanel.tsx` `AUTO_DATA_PREFIX = "Based on automatic data only"`; `autoDataNote(h)` returns the first `h.data_notes` entry starting with that prefix, **only when recommendation is ACCUMULATE**; rendered as an amber `auto data only` chip next to the rec chip (in `HoldingRow`, and in `HoldingDeepDive`) with the note as tooltip. The backend owns the coverage logic (doc 01); the UI only matches the string prefix — changing the backend note text breaks the chip.

**B5 decision signal "Phase · Action"** — `enrichSignalWithRerating(base, m)` in `CustomWatchlistPanel.tsx` (~line 252, used at ~line 1632 as `enrichSignalWithRerating(decisionSignal(m, d), m)`):
- If `m.phase_label` is empty → returns the base signal untouched.
- Action from base label: High Conviction / Accumulation Watch / any 52-week/Breakout/Continuation → `Accumulate`; Momentum Watch → `Hold`; Over-Extended → `Trim`; Distribution Risk / Avoid / Weak → `Avoid`; else `Watch`.
- Late-cycle cap: phase `Euphoric` or `Post-Mania` with `Accumulate` → `Hold`.
- Label = `"{phase} · {action}"`; tone = base tone; reason = base reason + `(Phase: … · NMS: {nms_band}; base signal: {base label})`.
- Note this watchlist signal vocabulary (Accumulate/Hold/Trim/Avoid/Watch) is **separate** from the engine states in `stateLabels.ts`.

---

## 5. UI patterns & gotchas

- **Scroll-jump fix**: cards that refetch use `placeholderData: keepPreviousData` (v5 replacement for `keepPreviousData: true`) so content never collapses to a skeleton mid-scroll, **plus a min-height shell** so the first load and error states occupy the same box (`WatchlistHealthCard min-h-[280px]`, `CanonScoreCard min-h-[220px]`, `SimilarStocksPanel min-h-[220px]`, `DailyDeltaPanel 160`, `PortfolioAlertsPanel 200`, `BasketFundamentalsStrip 72/52`, `RealizedPnlReport 640`, deep-dive wrappers 200/220/200, `StockResearchTab` grid `min-h-[480px] items-start`). Cards fade (`transition-opacity`) when `isPlaceholderData`. When adding a card, do both.
- **Stable heights while loading**: skeleton rows match real row height (`BasketFundamentalsStrip SkeletonRow`); grids use `items-start` so a short card doesn't stretch.
- **Glass infra**: `GlassModal` (portal to `body`, `z-[200]`, scrim + blur, Esc closes, locks body scroll, backdrop mousedown closes). `GlassPopover` (portal; above/below placement by free space; caret; `touchToggle` prop = tap-to-pin on touch; width default from `lib/glassPopoverTheme`). `glassPopoverTheme.ts` supplies light/dark styles via `isDarkTheme()` read at open time (hence the `setThemeTick` hack on enter in the compact momentum popover).
- **Popover families**: (a) `KpiPopover.tsx` — hover-only popovers with their own portal/placement code: `TrendScorePopover`, `DecisionSignalPopover`, `UpsidePopover`, and the existing **large tabbed `MomentumScorePopover`** (line ~552 there). (b) New **compact** `components/MomentumScorePopover.tsx` (300px, `GlassPopover`, price-channel factor bars with momentum.py weights 12/22/22/16 …, confidence, formation note). Both export the same name — check which import a file uses (`CustomWatchlistPanel` currently imports the compact one). (c) `ScoreExplainPopover` (own placement, lazy fetch), `InfoButton` (`GlassPopover`), `FundScorePopover`, `PortfolioKpiMetric` (`GlassPopover`), `IndexTile` (`touchToggle={false}` because the tile has a click action).
- **SpotlightCard** wraps tiles (`IndexTile`, `KpiCard`, `KpiBasketTiles`, `MmiGauge`, `SectorDonut`) for the pointer glow; `GlowTile` is an unmounted alternative (ref-based CSS vars, no re-render).
- **Theme**: `@/theme/ThemeProvider` (`useTheme()` → `theme`, `preference`, `setPreference`, `toggle`). `ThemeToggle` click toggles; **right-click (`onContextMenu`) opens light/dark/system options**. Charts read `theme === "dark"` (e.g. WatchlistPage) and use light/dark colour pairs (see `SectorRotationPanel QUAD_COLORS`). Dark-only hero on Home uses `onDark` props.
- **Build/type baseline**: `cd frontend && npx tsc -p tsconfig.app.json --noEmit` = **20 pre-existing errors** (verified 2026-10-01): `DetailedStockChartModal.tsx` ×2 (lightweight-charts `LineWidth`), `KpiBasketPanel.tsx` ×1 (line 622 overload), `KpiPopover.tsx` ×1 (line 209 `number|null|undefined`), `WatchlistSectionNav.tsx` ×1 (line 180 index by `WatchlistSection`), `lib/momentumModes.ts` ×2 (`rank_benchmark`, `rank_sector` not on `WatchlistMetric`), `pages/Home.tsx` ×9 (line 158 overload; 415–427 and 517–529 `{}` typing of tiles), `pages/WatchlistPage.tsx` ×4 (line 115 overload; 169 `{}` typing). Any change that raises this count is a regression. `npm run build` runs `tsc -b` first and will fail on these; use **`npx vite build --mode development`** to verify bundling regardless.
- `main` content containers use `min-w-0 overflow-x-clip` (see AnalyzePage `<main>`); keep `min-w-0` on grid children or Recharts/tables overflow.

---

## 6. Mobile status (J7 audit) — **pending until mobile batches run**

Mobile batches start after the wiring agents finish; nothing below has been fixed yet unless noted. (No separate J7 report file was found in `wiki/`; findings come from the audit brief.)

**Findings**
- Watchlist table: `CustomWatchlistPanel` `table min-w-[2400px]` with sticky columns 320px + 220px (= **540px**) is wider than a 390px viewport — unusable on phones.
- Hover-only popovers (`KpiPopover` family, `MomentumScorePopover` with `touchToggle={false}`, `IndexTile`) have no touch path; `GlassPopover` has `touchToggle` but several callers disable it.
- Alerts dropdown (`AlertsBell`) clips at the viewport edge.
- Tap targets below ~44px (tab strips, chips, ⓘ buttons, `text-[10px]` chips).
- `vh`-based sizing: `CustomWatchlistPanel` scroller `max-h-[min(72vh,760px)]` and JS `window.innerHeight` placement; only `RootErrorBoundary` / `MaintenancePage` use `100dvh`; `App.tsx` uses `min-h-screen`.
- Sticky header is ~200px tall on phones (logo row + nav + account row) — eats the screen.
- Analyze 13-tab strip is horizontally scrolled (`overflow-x-auto`) and hard to discover; Home index strip already uses snap-scroll.

**User decisions**
- Watchlist on phones → **card view** (not the 2400px table).
- Large popovers → **bottom sheet** on phones.
- System theme on touch → **long-press** on `ThemeToggle` (replaces right-click).
- **Collapse the sticky header** on phones.
- Treat as a normal web app: **skip safe-area insets**.

Status: all **mobile pending** — re-audit the files above after the mobile batches land and update this section.

---

## Could not verify / caveats
- Exact final mount order on Home and inside `StockDeepDiveModal` (W-6 still editing).
- Which `StockDeepDiveSections` exports (`WhatsChangedSection`, `ScoreHistorySection`, `LifecycleSection`) are mounted in the modal body (only Growth/Sector/SignalTimeline/Quality/Canon/Similar/EarningsThesis were seen mounted) — wired by W-6, verify.
- Inner-tab data sources for Sectors / Replace / Next ₹1 are taken from the single `portfolio-optimizer-analysis` payload, not separately traced.
- `api.watchlist` / `api.summary` exact URL strings were not opened.
- No J7 audit file exists in the repo; section 6 restates the brief.
