# AlphaNeuron — Project Reference

> Single source of truth for the project. Read this first if you're new to the codebase, moving it to a new machine, or trying to understand *why* things are built a certain way.

The user-facing setup guide is in [`README.md`](../README.md). This file focuses on the **what** and **why**: requirements, architecture, design decisions, and roadmap.

> **Returning to this project after a break?** Read [`EXECUTION_PLAN.md`](EXECUTION_PLAN.md) first — it tells you exactly what phase you are in, what the current gate items are, and what to work on next.

> **Maintenance rule:** any time we add a feature, change schema, add/remove an endpoint, or make a non-obvious design call, update the relevant section here **in the same change**. Append a dated entry to [Section 16 — Changelog](#16-changelog). This doc stays useful only if it stays current.
> **When reverting a feature** (e.g. removing a panel or endpoint): delete it from the body of this file too — and remove or **rewrite** the changelog to match final behaviour. Do not leave a historical description of a UI/flow that no longer exists, unless the entry explicitly says "superseded" and points to what replaced it.

---

## 1. Vision

**AlphaNeuron** is a personal stock portfolio analytics tool that lets the owner:

- See combined holdings across **multiple Zerodha accounts**
- Get a **home dashboard** with total value, P&L, a performance chart, portfolio-level KPIs (weighted PE / PEG / Beta), sector allocation, **major index tiles (click a tile for multi-range price history)**, and the **Market Mood Index (click the tile for zone detail)**
- Compare holdings vs. the market / indices and eventually ask *"what allocation would have performed better?"* — **Phase 2**
- Run fully **locally** first; **password gate** + JWT in session storage (not multi-user; change `APP_AUTH_PASSWORD` and `AUTH_JWT_SECRET` before any real exposure)

Built for one person, but architected so a second/third user and multi-tenancy can be bolted on without rewrites.

### Subsystem & model names (future — use consistently)

The product is **AlphaNeuron**. Deeper or AI-era components should use this **quant-style** naming (not “module v2” codenames) so the stack feels coherent:

| Name | Intended use (when we build it) |
|------|---------------------------------|
| **AlphaNeuron Engine** | Core pipeline: schedulers, backtests, heavy transforms, or anything that *runs* jobs end-to-end. |
| **AlphaNeuron Signals** | Outputs that *suggest* or *flag* (rule-based, ML, or later LLM): “what to look at” without pretending to be SEBI advice. |
| **AlphaNeuron Risk Model** | Risk layer: drawdown, concentration, stress, factor-style risk — whatever we ship as *risk* analytics. |

**Rule for new work:** name user-facing and major internal services **AlphaNeuron &lt;Capability&gt;** (clear noun after the brand). If in doubt, add a row to this table when a subsystem ships and update the changelog.

---

## 2. Phase Roadmap

### Phase 1 (current — shipped) — "See my portfolio"

- Local-only app (`uvicorn` + `vite`, or `docker compose up`)
- Multiple Zerodha accounts (add / delete / filter / combined view)
- Ingestion: **Kite Connect** (OAuth + full holdings sync, today’s trades; no file upload in the app)
- **Summary** home dashboard (`/`) and **Portfolio** holdings-style page (`/portfolio`, Trendlyne-inspired tabs) plus **Analyze** shell (`/analyze`) for future work
- Daily portfolio snapshots via APScheduler (4:00 pm IST, Mon–Fri)

### Phase 2 (next) — "Analyse my portfolio + AI Intelligence"

Phase 2 has two sequential tracks. The signal engine track must complete its gate before the AI track starts.
Full sequencing and gate checklist: [`EXECUTION_PLAN.md`](EXECUTION_PLAN.md).

**Signal engine track** (completes first — gates the AI track):
- **§12.4 Institutional backtest**: validate the 40% institutional weight in the composite. Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.4
- **§12.5 Sector relative ranking**: make `rank_sector` produce meaningful non-trivial differentiation. Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.5
- **§12.6 Live regime detector**: breadth-driven dynamic weights replacing static defaults. Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.6
- **Signal snapshots** (start immediately, in Phase 1): timestamped score snapshots every session — required for AI signal outcome tracking history
- **KPI Baskets on Analyze (`/analyze`)**: top-7 factor-style baskets per KPI. Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.8
- **Canon library watchlist KPI**: single sortable score from classic book principles. Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.9
- **Position & exit planner on Analyze (`/analyze`)**: risk-based sizing, breakout context, portfolio-aware quantity, anti-panic framing. Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.10
- **Realized P&L & lifetime portfolio return (Portfolio → Report tab)**: track buy/sell history (Kite daily sync + Zerodha tradebook CSV import), FIFO realized gains on sells, Report sub-pages for trade ledger and realized vs unrealized performance; optional Summary-level lifetime return KPI fed from the same API. **UI home:** [`/portfolio`](frontend/src/pages/WatchlistPage.tsx) section **Report** only (`PortfolioReportPanels` + `WatchlistSectionNav` dropdown) — not Holdings / Watchlist / Shareholding. Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.11
- **Fundamental stock score (watchlist + Portfolio Fundamentals)**: fundamentals-heavy 0–100 composite (quality, valuation, growth, governance; ~10% price guardrail only) — distinct from Momentum §1. Sortable watchlist column with pillar breakdown; Portfolio **Fundamentals** report panel. Depends on §12.5 sector-relative ranks. Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.12
- **AI Rerating Intelligence (NMS, Phase, EGR, FRGS, Risk)**: recognition-vs-euphoria layer on the Portfolio watchlist KPI table + lifecycle map + historical similarity (specced only). Spec: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.13 ([`New_Prompt.md`](New_Prompt.md) is a cleared stub — link to §12.13).
- **Research backlog (feasibility & requirements)**: [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §13 — RAG over PDFs, position planner feasibility

**AI Intelligence track** (after signal engine gate):
- **Intelligence page (`/intelligence`)**: full-page AI workbench — AI Live Dashboard (proactive panels), Analysis Chat (structured responses with embedded live components), Scenario Mode (multi-scenario ranked dashboard for investment ideas). Full spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md)
- **Skills layer**: existing engine wrapped as AI tools. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §8
- **LLM Provider layer**: Ollama local by default (DeepSeek-R1), cloud via `.env` only. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §9
- **Signal outcome tracking**: every AI observation stored; weekly accuracy evaluation; track record panel. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §21.2
- **Natural language screener**: plain-English watchlist filter → live result. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §21.1
- **Event calendar awareness**: NSE/BSE results dates auto-injected into every stock analysis. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §21.3
- **"Better allocation" optimizer**: counterfactual returns using `PyPortfolioOpt` (mean-variance, max Sharpe, min variance)
- **Data architecture hardening**: Postgres + Alembic when moving off solo local; split broker credentials

### Phase 3 (future) — "Full Intelligence Experience + Scale"

- **Morning Briefing**: Zone 1 becomes a cohesive daily narrative note + panels. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §22.1
- **Save Scenario + track over time**: pin any Scenario Mode analysis; weekly performance tracking. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §22.2
- **Expert / Standard Mode toggle**: same data, different analytical depth. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §22.3
- **AI Feedback Loop**: thumbs up/down on insight cards; personalized pattern weighting. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §22.4
- **Proactive Insight Engine**: background AI job after market close; insight cards on home dashboard. Spec: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §14
- **Research & filings intelligence** (order book / filing parser with strict vs exploratory parsing indicators, valuation & scenario agent, earnings thesis tracker, Telegram server-side alerts): [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §23
- **Auth + multi-user**: per-user data isolation, proper session management
- **Alerts**: price, P&L, allocation drift — aligned with **AlphaNeuron Signals**
- **Cloud deploy**: Fly.io / Railway + Vercel, managed Postgres
- **Cloud LLM migration**: `LLM_PROVIDER=openai` in `.env` — zero code change by design
- **Mobile-friendly UI**: India is mobile-first
- **Tax-aware reports**: STCG / LTCG, dividends tracking
- **Multi-broker support**: CDSL CAS statement import — broker-agnostic, 5× TAM

---

## 3. Why These Choices

| Decision | Why |
|---|---|
| **Python backend** | Best ecosystem for finance (`yfinance`, `pandas`, `PyPortfolioOpt`) |
| **FastAPI** | Async-ready, auto-generated OpenAPI docs, fast to iterate |
| **SQLAlchemy + SQLite** | Zero setup, single portable file, same ORM code runs against Postgres later |
| **React + TypeScript + Vite** | Fast dev loop, strong typing end-to-end with the API |
| **Tailwind** | Rapid UI without custom CSS; dark theme comes almost free |
| **Recharts** | Simple, declarative charts that look good enough for a dashboard |
| **TanStack Query** | Handles caching, refetching, loading states; no Redux needed |
| **Kite for positions** | [Kite Connect](https://kite.trade/docs/connect/v3/) (Personal tier) pulls holdings/orders; paid **Connect** credits add market data APIs (quotes / historical) if you need them |
| **yfinance** | Free live quotes + fundamentals for Indian stocks (`.NS` suffix) |
| **Tickertape scrape for MMI** | No public API exists; cache 30 min so we're polite |

---

## 4. Architecture

```mermaid
flowchart LR
    User[User] -->|"Kite connect / dashboards / watchlist"| FE["React Frontend<br/>Vite :5173"]
    FE <-->|"REST /api/*"| BE["FastAPI Backend<br/>uvicorn :8000"]
    BE --> DB[("SQLite<br/>portfolio.db")]
    BE -->|"positions / trades"| Kite["Zerodha Kite Connect"]
    BE -->|"quotes, OHLCV, fundamentals fallback"| YF["Yahoo Finance / yfinance"]
    BE -->|"delivery MTO archives"| NSE["NSE archives"]
    BE -->|"MMI scrape"| TT["Tickertape"]
    Scheduler["APScheduler<br/>snapshots, Kite sync,<br/>momentum, delivery, fundamentals"] --> BE
```

### Core service boundaries

| Layer | Responsibility |
|---|---|
| Frontend | React/Vite shell, dark/light theme, TanStack Query cache, Summary / Portfolio / Analyze routes, watchlist interactions |
| API routers | FastAPI REST boundary: auth, accounts, Kite, portfolio, market, watchlist, fundamentals |
| Portfolio service | Aggregates holdings, P&L, sector allocation, weighted KPIs |
| Quote service | Price/name/sector/market data cache via yfinance/Yahoo |
| Fundamentals service | SQLite-backed fundamentals cache with source adapters, validation, confidence scoring |
| Momentum service | Watchlist analytics: trading-session returns, percentile ranks, smoothing, penalties, history |
| Delivery service | NSE MTO delivery cache + 1W/1M delivery analytics and delivery AI signal |
| Scheduler | APScheduler jobs for snapshots, Kite auto-sync, momentum refresh, delivery refresh, fundamentals refresh |

### Request flow (example: viewing Portfolio / Holdings)

```mermaid
sequenceDiagram
    participant U as User browser
    participant FE as Vite dev server
    participant BE as FastAPI
    participant DB as SQLite
    participant YF as yfinance
    participant FN as Fundamentals

    U->>FE: GET /portfolio
    FE-->>U: index.html + bundle
    U->>FE: GET /api/portfolio/summary?accounts=all
    FE->>BE: proxy /api/portfolio/summary
    BE->>DB: fetch holdings for account ids
    BE->>DB: check price_cache (TTL 15min)
    alt cache miss
        BE->>YF: fetch quotes for N symbols
        BE->>DB: upsert price_cache rows
    end
    BE->>FN: get_fundamentals(symbols)
    FN->>DB: read stock_fundamentals cache
    alt fundamentals stale/missing
        FN->>YF: fetch fallback fundamentals
        FN->>DB: validate + upsert confidence-scored fundamentals
    end
    BE->>BE: compute P&L, sector split, weighted validated KPIs
    BE-->>FE: JSON PortfolioSummary
    FE-->>U: render portfolio KPIs, tabs, Holdings/Fundamentals table
```

### Watchlist analytics flow

```mermaid
flowchart TD
    WatchlistUI["Watchlist Tab"] --> WatchlistAPI["/api/watchlist"]
    WatchlistUI --> MetricsAPI["/api/portfolio/watchlist/metrics"]
    WatchlistUI --> DeliveryAPI["/api/portfolio/watchlist/delivery-data"]
    WatchlistAPI --> WatchlistItems[("watchlist_items")]
    MetricsAPI --> MomentumService["Momentum Service"]
    DeliveryAPI --> DeliveryService["Delivery Service"]
    MomentumService --> StockMomentum[("stock_momentum<br/>momentum_score_history")]
    DeliveryService --> DeliveryCache[("delivery_daily_metrics<br/>delivery_metrics")]
    MomentumService --> YFData["Yahoo OHLCV"]
    DeliveryService --> NSEData["NSE MTO files"]
```

### Process model (local dev)

- **Backend process** (`uvicorn`): serves REST API on port 8000, runs APScheduler in a background thread
- **Frontend process** (`vite`): serves the React app on port 5173, proxies `/api/*` calls to port 8000
- **No database server** — SQLite is a file, not a service

---

## 5. Data Model

All tables live in `backend/data/portfolio.db`. Schema source of truth: [`backend/app/models.py`](backend/app/models.py).

| Table | Purpose | Lifecycle |
|---|---|---|
| `accounts` | User-created Zerodha account labels | Optional Kite `access_token` + `kite_user_id` when linked via [Kite Connect](https://kite.trade/docs/connect/v3/); created via UI |
| `holdings` | Current holdings per account | **Fully replaced** on each **Kite** full sync from `/api/kite/sync/{id}` |
| `trades` | Historical trade events | **Appended** on Kite sync (**today’s** fills per sync) |
| `portfolio_snapshots` | Daily value per account | Written by scheduler @ 4pm IST + manual Snapshot button |
| `price_cache` | Per-symbol quote/name/sector fallback data | TTL 15 min; refreshed on demand |
| `ohlcv_daily` | Daily OHLCV candle cache (`open/high/low/close/adjusted_close/volume`) | Central market-data cache used by analytics engines |
| `stock_fundamentals` | Validated fundamentals cache (PE, PEG, ROE, ROCE, EPS, margins, growth, source, confidence) | TTL 24h by default; refreshed by API read or scheduled fundamentals job |
| `fundamentals_source_values` | Raw per-source metric candidates before reconciliation | Appended during fundamentals refresh for audit/reconciliation |
| `index_cache` | NIFTY 50 / SENSEX / etc. tile data | TTL 5 min |
| `mmi_cache` | Tickertape Market Mood Index values | TTL 30 min |
| `index_history_cache` | JSON-serialised close series per `(symbol, range)` | TTL 6 h |
| `watchlist_items` | User-defined stocks to monitor | Persisted via `/api/watchlist`; position field preserves manual order |
| `stock_momentum` | Current watchlist momentum factors, percentile ranks, smoothed score, penalties, confidence | Refreshed on demand and by scheduler; score smoothing prevents noisy jumps |
| `momentum_score_history` | Audit trail of raw vs smoothed momentum scores | Appended whenever momentum is recalculated |
| `delivery_daily_metrics` | Per-symbol NSE delivery percentage by trading date | Cached from official NSE MTO archive files |
| `delivery_metrics` | 1W/1M delivery averages, trend, strength, delivery signal | Refreshed on demand and by scheduler |
| `corporate_actions` | Splits/dividends/corporate action metadata | Best-effort ingestion; used to flag/adjust analytics |
| `symbol_aliases` | Symbol change mapping | Resolves renamed symbols over time |
| `data_audit_log` | Data quality / source / parse / fallback events | Explains data failures and reconciliation decisions |
| `analytics_snapshots`, `signal_history`, `feature_store` | AI/backtesting-ready analytics persistence | Storage contracts for future AlphaNeuron Signals / Engine work |

### Key schema notes

- **Holdings uniqueness:** `(account_id, symbol)` — same symbol in two accounts = two rows
- **Trades uniqueness:** `(account_id, trade_id, symbol)` — deduplication when the same `trade_id` is seen again
- **Snapshots uniqueness:** `(account_id, snapshot_date)` — one per account per day, overwrites if exists
- **Symbol normalization:** Zerodha `RELIANCE-EQ` → stored as `RELIANCE` → queried from yfinance as `RELIANCE.NS`
- **Watchlist persistence:** symbols/notes/order are stored in SQLite (`watchlist_items`); frontend localStorage is only a backup/migration fallback
- **Fundamentals separation:** price fetching and fundamentals validation are separate; holdings tables use `stock_fundamentals`, not raw quote metadata
- **Momentum stability:** score is universe-percentile based and smoothed (`previous * 0.7 + raw * 0.3`) with quality penalties
- **Market data centralization:** `services/market_data.py` owns historical OHLCV retrieval/caching so analytics engines can share reproducible candles

### Migrating from SQLite to Postgres

Zero code change. Two steps:

1. `pip install psycopg[binary]`
2. In `backend/.env`:
   ```
   DATABASE_URL=postgresql+psycopg://user:pass@host/dbname
   ```
3. Restart; `init_db()` creates the schema on first connect.

For production, add **Alembic** for versioned migrations. Overkill for now.

---

## 6. API Surface

Base URL: `http://localhost:8000`. Interactive docs: `http://localhost:8000/docs`.

### Accounts

| Method | Path | Body / Query | Returns |
|---|---|---|---|
| GET    | `/api/accounts` | — | `Account[]` |
| POST   | `/api/accounts` | `{name, broker?, kite_api_key?, kite_api_secret?}` | `Account` (201) — optional per-account Kite app (else server `.env` `KITE_*`) |
| PUT    | `/api/accounts/{id}/kite-app` | `{kite_api_key, kite_api_secret}` | `Account` |
| DELETE | `/api/accounts/{id}` | — | 204 |

### Auth (app shell)

| Method | Path | Body / Query | Returns |
|--------|------|--------------|--------|
| POST | `/api/auth/login` | `{ username, password }` | `{ access_token, token_type }` |
| GET | `/api/auth/me` | `Authorization: Bearer` | `{ username }` |

All other `/api/*` routes (except public list below) require `Authorization: Bearer <JWT>`. Implemented in `auth_middleware.py` with HS256 token from `auth_util.py` (stdlib HMAC, no `PyJWT` package).

**Public (no JWT):** `/api/health`, `/api/auth/login`, `/api/kite/login`, `/api/kite/callback`, OpenAPI `/docs` / `/openapi.json` / `/redoc`.

### Kite Connect (optional)

| Method | Path | Returns / behaviour |
|--------|------|---------------------|
| GET | `/api/kite/status` | `KiteStatus` (configured flag, `callback_url` hint) |
| GET | `/api/kite/login?account_id=` | **302** to Zerodha; sets cookie, then Kite returns to `KITE_REDIRECT_URL` with `request_token` |
| GET | `/api/kite/callback` | Exchanges `request_token` for `access_token` (stored on account); **302** to `KITE_POST_LOGIN_URL?kite=ok` |
| POST | `/api/kite/disconnect/{account_id}` | Clears stored Kite session; optional remote logout |
| POST | `/api/kite/sync/{account_id}` | Replaces **holdings** from `GET /portfolio/holdings`; appends **today’s** `GET /trades` (deduped) |

### Portfolio

| Method | Path | Query | Returns |
|---|---|---|---|
| GET  | `/api/portfolio/summary` | `accounts=all\|id,id`, optional **`refresh_prices=true`** (bypass Yahoo quote cache for this request) | `PortfolioSummary` |
| GET  | `/api/portfolio/performance` | `accounts`, `range=1W\|1M\|3M\|6M\|1Y\|3Y\|ALL` | `PerformanceSeries` |
| POST | `/api/portfolio/snapshot` | — | `{snapshots_written}` |
| GET | `/api/portfolio/watchlist/metrics` | `symbols=INFY,TCS`, optional `refresh_prices=true` | `WatchlistMetric[]` with returns, RSI, smoothed momentum, ranks, penalties |
| GET | `/api/portfolio/watchlist/delivery-data` | `symbols=INFY,TCS`, optional `refresh=true` | `DeliveryMetric[]` with 1W/1M delivery analytics |

### Watchlist persistence

| Method | Path | Body / Query | Returns |
|---|---|---|---|
| GET | `/api/watchlist` | — | `WatchlistItem[]` |
| POST | `/api/watchlist/add` | `{symbol, company_name?, note?}` | `WatchlistItem` |
| DELETE | `/api/watchlist/remove/{symbol}` | — | 204 |
| PUT | `/api/watchlist/reorder` | `{symbols: string[]}` | `WatchlistItem[]` |
| PUT | `/api/watchlist/note` | `{symbol, note}` | `WatchlistItem` |

### Fundamentals

| Method | Path | Query / returns |
|---|---|---|
| GET | `/api/fundamentals?symbols=INFY,TCS` | `FundamentalsRead[]`; uses SQLite `stock_fundamentals` cache |
| GET | `/api/fundamentals/{symbol}` | `FundamentalsRead` |

### Market

| Method | Path | Query / returns |
|---|---|---|
| GET | `/api/indices` | optional **`refresh_prices=true`** · returns `IndexTile[]` |
| GET | `/api/indices/history?range=1M\|3M\|6M\|1Y\|3Y\|5Y` | `IndexHistory[]` (close series per index) |
| GET | `/api/mmi` | `{value, zone, fetched_at}` |
| GET | `/api/symbols/search?q=infy` | symbol autocomplete for Indian listings |
| GET | `/api/momentum/{symbol}` | single-symbol momentum analytics |
| GET | `/api/delivery-metrics/{symbol}` | single-symbol delivery analytics |
| GET | `/api/health` | `{status, app}` |

### Audit / maintenance

| Method | Path | Returns |
|---|---|---|
| GET | `/api/data-quality/summary` | Cache/data quality summary counts |
| GET | `/api/audit/events?symbol=INFY` | Recent audit events |
| POST | `/api/maintenance/sqlite?vacuum=false` | WAL checkpoint + ANALYZE; optional VACUUM |

Full request/response types are in:
- Backend: [`backend/app/schemas/common.py`](backend/app/schemas/common.py)
- Frontend: [`frontend/src/types/api.ts`](frontend/src/types/api.ts)

---

## 7. Code Map

```
project/
├─ PROJECT.md                   ← you are here
├─ README.md                    ← user-facing setup & usage
├─ docker-compose.yml
├─ .gitignore
│
├─ backend/
│  ├─ requirements.txt
│  ├─ pyproject.toml
│  ├─ .env.example
│  ├─ Dockerfile
│  ├─ data/portfolio.db        ← SQLite file (gitignored)
│  └─ app/
│     ├─ main.py               ← FastAPI entrypoint + CORS + auth middleware + lifespans
│     ├─ config.py             ← Settings (pydantic-settings, env-driven)
│     ├─ auth_middleware.py    ← JWT check for /api (public paths exempt)
│     ├─ auth_util.py          ← HS256 token create/verify (stdlib)
│     ├─ db.py                 ← SQLAlchemy engine + session factory + init_db()
│     ├─ models.py             ← All ORM models (source of truth for schema)
│     ├─ schemas/common.py     ← Pydantic request/response DTOs
│     ├─ routers/
│     │  ├─ auth.py            ← /api/auth/login, /api/auth/me
│     │  ├─ accounts.py        ← /api/accounts/* (CRUD)
│     │  ├─ kite.py            ← /api/kite/* (OAuth redirect, sync from broker)
│     │  ├─ portfolio.py       ← /api/portfolio/* (summary, performance, snapshot, watchlist metrics)
│     │  ├─ fundamentals.py    ← /api/fundamentals/* (validated fundamentals cache)
│     │  ├─ watchlist.py       ← /api/watchlist/* (persistent watchlist CRUD)
│     │  └─ market.py          ← /api/indices, /api/indices/history, /api/mmi, symbols, momentum/delivery singletons
│     └─ services/
│        ├─ kite_client.py     ← Kite v3 session + holdings (httpx; no extra wheel)
│        ├─ zerodha_csv.py     ← `normalize_trading_symbol` (Kite / Yahoo mapping)
│        ├─ yfinance_client.py ← Quotes / indices / symbol search + DB cache
│        ├─ fundamentals.py    ← Multi-source fundamentals adapters + validation + confidence
│        ├─ momentum.py        ← Percentile-ranked smoothed momentum engine + history
│        ├─ delivery.py        ← NSE MTO delivery analytics + cache
│        ├─ mmi_scraper.py     ← Tickertape MMI scrape (multi-strategy)
│        ├─ portfolio.py       ← Aggregation: weighted KPIs, P&L, sectors
│        ├─ performance.py     ← History = trades replay ∪ snapshots
│        └─ snapshot_job.py    ← APScheduler daily 4pm IST job
│
└─ frontend/
   ├─ package.json
   ├─ vite.config.ts           ← Dev server + /api proxy to :8000
   ├─ tailwind.config.js       ← Maps Tailwind colours to CSS variables
   ├─ tsconfig*.json
   ├─ index.html               ← FOUC-prevention inline theme script
   ├─ Dockerfile + nginx.conf
   └─ src/
      ├─ main.tsx              ← ThemeProvider + QueryClientProvider bootstrap
      ├─ App.tsx               ← Auth gate + lazy routes: Home, WatchlistPage, AnalyzePage
      ├─ lib/useAppNavigate.ts ← Pathname + pushState (no react-router)
      ├─ index.css             ← CSS vars for light/dark + component classes
      ├─ pages/Home.tsx        ← Summary dashboard (KPIs, chart, index tiles, MMI, holdings)
      ├─ pages/WatchlistPage.tsx ← Portfolio: Trendlyne-style tabs + holdings tables / placeholders
      ├─ pages/AnalyzePage.tsx
      ├─ api/client.ts         ← Fully-typed API wrapper
      ├─ lib/format.ts         ← ₹ / % / compact number formatters
      ├─ types/api.ts          ← Mirrors backend Pydantic DTOs
      ├─ stores/watchlistStore.ts ← Zustand watchlist UI state + local backup
      ├─ theme/
      │  └─ ThemeProvider.tsx  ← useTheme + useChartColors hooks
      ├─ hooks/
      │  └─ useMarketStatus.ts ← NSE Live/Pre-open/Closed, auto-ticks every min
      └─ components/
         ├─ AppShell.tsx          ← Header + 3-segment nav + optional toolbar
         ├─ AppMainNav.tsx        ← Summary / Portfolio / Analyze
         ├─ WatchlistSectionNav.tsx / WatchlistHoldingsTable.tsx / WatchlistPlaceholderPanel.tsx
         ├─ KpiCard.tsx
         ├─ IndexTile.tsx       ← includes per-tile Live/EOD pill
         ├─ MmiGauge.tsx        ← Custom SVG semicircle
         ├─ PerformanceChart.tsx (Recharts AreaChart + range selector)
         ├─ SectorDonut.tsx
         ├─ AccountSwitcher.tsx (multi-select + create + delete)
         ├─ MarketStatusBadge.tsx ← Shared header pill
         ├─ IndexDetailModal.tsx ← Per-index trend popup (opens on tile click)
         ├─ MmiDetailModal.tsx   ← MMI detail popup
         ├─ KiteDialog.tsx
         ├─ ThemeToggle.tsx     ← Light/Dark/System menu (top-right)
         └─ HoldingsTable.tsx
```

---

## 8. Key Implementation Decisions

### Symbol normalization
- Zerodha / Kite symbols like `RELIANCE-EQ` are normalised in `zerodha_csv.py` (suffixes `-EQ`, `-BE`, etc. stripped) before Yahoo mapping.
- yfinance needs `.NS` (NSE) or `.BO` (BSE). Conversion in [`yfinance_client.to_yf_symbol`](backend/app/services/yfinance_client.py).
- Unmatched symbols (e.g. newly-listed, delisted, different ticker on Yahoo) are flagged in the UI banner and excluded from totals / weighted KPIs.

### Weighted KPIs and fundamentals
- Weighted by **current market value** of each holding, not quantity.
- Holdings with a missing fundamental are excluded from **that specific** metric only — they still count toward invested / P&L.
- Fundamentals now come from [`services/fundamentals.py`](backend/app/services/fundamentals.py), not directly from quote metadata. Values are cached in `stock_fundamentals` with `source`, `confidence_score`, and `updated_at`.
- Enabled source today: **Yahoo fallback** behind validation/confidence scoring. Screener / Trendlyne / NSE-BSE adapters are intentionally pluggable but disabled until a stable approved source/API exists.
- PEG: prefer source-provided PEG; fallback `PE / earnings growth` only when both values are valid.
- Invalid values are suppressed rather than shown: non-positive PE/PEG, extreme ROE/ROCE/margins (`abs(value) > 200`), negative debt/dividend values.

### Watchlist analytics
- Watchlist symbols persist in SQLite (`watchlist_items`) via `/api/watchlist/*`; Zustand/localStorage is only UI state and offline/migration backup.
- Momentum scores are stored in `stock_momentum` and audit-trailed in `momentum_score_history`.
- Momentum is **relative / percentile-ranked**, not naïve min-max: 1M, 3M, 6M, 1Y returns, relative volume, distance to 52W high, and EMA alignment become 0–100 percentile ranks across the cached universe.
- Score smoothing: `final = previous * 0.7 + raw * 0.3` so rankings do not jump aggressively on one refresh. Quality penalties cover high volatility, deep drawdown, low liquidity, and pump-and-dump risk.
- Delivery analytics use official NSE MTO archives cached in `delivery_daily_metrics`, then roll up to `delivery_metrics` for 1W/1M delivery averages, trend, strength, and delivery signal.

### Performance chart without paid APIs
- Daily **snapshots** are authoritative once they exist.
- For gaps (including any history before you started snapshotting), we **replay the tradebook** day-by-day, compute the cumulative position per symbol, and multiply by historical close prices from yfinance.
- Merged with snapshots taking precedence on overlap. Details in [`services/performance.py`](backend/app/services/performance.py).

### Caching
- DB-backed caches with independent TTLs: `price_cache` (15 min), `index_cache` (5 min), `index_history_cache` (6 h per `symbol`+`range`), `mmi_cache` (30 min), `stock_fundamentals` (24 h default), `stock_momentum` (30 min default), `delivery_metrics` (6 h default).
- Backend is polite by design — no unnecessary network calls.
- **Refresh** in the UI can either invalidate queries (e.g. snapshot job on Summary) or, where wired, call **`refresh_prices=true`** on `GET /api/portfolio/summary` and `GET /api/indices` to **force** fresh Yahoo quotes for that load (LTP from Kite still requires **Sync from Kite**).

### App shell routes (Summary / Portfolio / Analyze)
- Still **no `react-router`** — navigation uses [`useAppPath`](frontend/src/lib/useAppNavigate.ts) (`pathname` + `pushState`). Deployments must **fallback all app paths to `index.html`** so `/portfolio` and `/analyze` load the SPA.
- **Portfolio** page ([`WatchlistPage.tsx`](frontend/src/pages/WatchlistPage.tsx)): KPI row, section nav, holdings table or placeholders; **Nifty** KPI opens [`IndexDetailModal`](frontend/src/components/IndexDetailModal.tsx) (reuse Summary behaviour).

### Portfolio page layout (flex and wide tables)
- Flex/grid children default to **`min-width: auto`**, so a wide `<table>` can force the **page** to grow and introduce document-level horizontal scroll; switching to a narrow tab then looks like the layout “shrinks”.
- **Fix:** give the scroll **column** a definite width budget: `w-full min-w-0` on `<main>`, the holdings **card** wrapper, and section nav; keep horizontal scroll **inside** [`WatchlistHoldingsTable`](frontend/src/components/WatchlistHoldingsTable.tsx)’s `overflow-x-auto` region only.

### MMI scraper resilience
- Tickertape is client-rendered. We try 2 extraction strategies in order:
  1. Parse embedded `__NEXT_DATA__` JSON from the HTML
  2. Regex match on rendered text (e.g. `62.3 Greed`)
- If both fail, we cache `null` and show "—" in the UI; next attempt is 30 min later.

### Market hours (Live / Pre-open / Closed)
- NSE regular trading hours: Mon–Fri, 09:15–15:30 IST. Pre-open session 09:00–09:15.
- All computations run in `Asia/Kolkata` via `Intl.DateTimeFormat` regardless of the user's local timezone — see [`lib/marketHours.ts`](frontend/src/lib/marketHours.ts).
- [`useMarketStatus()`](frontend/src/hooks/useMarketStatus.ts) recomputes on minute boundaries so the UI flips at 09:15 / 15:30 without a refresh.
- **[`MarketStatusBadge`](frontend/src/components/MarketStatusBadge.tsx)** in the header: coloured dot (green pulse live, amber pre-open, grey closed) + contextual label ("Closes at 15:30 IST" / "Opens tomorrow 09:15 IST" / …).
- Each **[`IndexTile`](frontend/src/components/IndexTile.tsx)** carries a compact "Live / Pre / EOD" pill. Tile colours (red / green left stripe) continue to reflect the *last completed session's* move even while the market is closed — matches how Zerodha, Google Finance, Tickertape all behave.
- **Public holidays are not yet modelled** — only weekends + hours. On a trading holiday the badge will incorrectly say "Live". Safe to fix later by adding an NSE holiday calendar to the utility.

### Theming (light / dark / system)
- Single source of truth: **CSS custom properties** defined on `:root` (light) and `.dark` (dark) in [`frontend/src/index.css`](frontend/src/index.css). Tailwind colour tokens resolve to `var(--…)`, so `text-fg`, `bg-card`, `border-line`, etc. flip automatically when the `.dark` class toggles on `<html>`.
- `fg` and `muted` are defined as `rgb(var(--fg-rgb) / <alpha-value>)` so Tailwind opacity utilities (`text-fg/80`) work in both themes.
- User preference (`light` / `dark` / `system`) persists in `localStorage` under the key `theme`; default is `system`. An inline script in [`index.html`](frontend/index.html) applies the class *before* React mounts to avoid a flash-of-wrong-theme.
- Recharts and custom SVGs (performance chart, sector donut, MMI gauge) consume colours via the [`useChartColors`](frontend/src/theme/ThemeProvider.tsx) hook, which returns a fresh palette whenever the theme changes.
- Toggle behaviour: **click** flips light↔dark; **right-click** (or shift-click) opens a menu with an explicit "System" option.

### Dashboard detail modals
- **Major index tiles** — [`IndexTile`](frontend/src/components/IndexTile.tsx) is clickable. Opening [`IndexDetailModal`](frontend/src/components/IndexDetailModal.tsx) fetches `GET /api/indices/history?range=…` (Recharts area chart, range `1M`…`5Y`, stats for the window). The main page stays a single row of summary tiles; no separate "trends" panel.
- **MMI** — [`MmiGauge`](frontend/src/components/MmiGauge.tsx) in the KPI row is compact. Opening [`MmiDetailModal`](frontend/src/components/MmiDetailModal.tsx) shows the full arc, zone legend, and source link.

---

## 9. Setup from Scratch (new machine)

### Prerequisites

| Tool | Version | Why |
|---|---|---|
| Python | 3.11+ | Backend runtime |
| Node.js | 20+ | Frontend dev server + build |
| npm | bundled with Node | Package manager |
| Git | any | Clone the repo |
| (optional) Docker + Docker Compose | — | One-shot run |

macOS install:
```bash
brew install python@3.11 node git
```

Ubuntu/Debian:
```bash
sudo apt install -y python3.11 python3.11-venv nodejs npm git
```

### First-time setup

```bash
git clone <your-repo-url> alphaneuron
cd alphaneuron

# Backend
cd backend
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # optional: tweak values
cd ..

# Frontend
cd frontend
npm install
cd ..
```

### Running (two terminals)

```bash
# Terminal 1
cd backend && source .venv/bin/activate && uvicorn app.main:app --reload --port 8000

# Terminal 2
cd frontend && npm run dev
```

Open **http://localhost:5173**.

### Or with Docker

```bash
docker compose up --build
```

- Frontend: http://localhost:8080
- Backend: http://localhost:8000
- DB persisted in `backend/data/portfolio.db` via volume mount

### First-use flow

**Account (top-right `Account:` menu)**

- **Kite enabled** (`KITE_API_KEY` / `KITE_API_SECRET` in `backend/.env` and [Kite app](https://developers.kite.trade) redirect URL = `KITE_REDIRECT_URL`): type a **new account name** → (default) checkbox “open Zerodha to link” is on → **Add** → app creates the account, then `window.location` to `GET /api/kite/login?account_id=…` → user signs in at Zerodha → `GET /api/kite/callback` stores `access_token` on that account → browser returns to `KITE_POST_LOGIN_URL?kite=ok` → user opens **Kite** in the header and runs **Sync from Kite** to import holdings and today’s trades.
- **Kite not configured** or user **unchecks** the box: only `POST /api/accounts` runs; no redirect. User uses **Kite** in the header to connect and sync when ready.

**Data**

1. Positions: **Sync from Kite** (after link) from the **Kite** panel.
2. **Snapshot** (or scheduler) to persist daily values for the performance chart; performance history also uses trades accumulated from Kite syncs over time.

---

## 10. Development Workflow

### Making changes

- Backend changes **auto-reload** thanks to `uvicorn --reload`
- Frontend changes **hot-reload** via Vite
- Schema changes require **dropping the DB** (`rm backend/data/portfolio.db`) and restarting — since we don't use Alembic yet, there are no migrations. This is fine for personal Phase 1; revisit when data matters.

### Common tasks

```bash
# Reset the DB (wipes all accounts, holdings, caches)
rm backend/data/portfolio.db

# Inspect the DB without extra tools
sqlite3 -header -column backend/data/portfolio.db "SELECT * FROM accounts;"
sqlite3 -header -column backend/data/portfolio.db ".schema holdings"

# Force refresh of price cache
sqlite3 backend/data/portfolio.db "DELETE FROM price_cache;"

# Frontend production build (sanity check)
cd frontend && npm run build
```

### Environment variables

Backend reads `.env` (see `backend/.env.example` for all keys). Notable:

- `DATABASE_URL` — swap SQLite for Postgres by setting this
- `CORS_ORIGINS` — comma-separated, add your tunnel/prod URL when deploying
- `SNAPSHOT_HOUR_IST` / `SNAPSHOT_MINUTE_IST` — change daily snapshot time
- Cache TTLs (in seconds)

---

## 11. Deployment Notes (future)

Recommended shape when Phase 1 is ready to leave localhost:

- **Backend**: Fly.io or Railway (Docker-native, free tier ok). Env var for `DATABASE_URL`.
- **Database**: Neon or Supabase Postgres (free tier generous).
- **Frontend**: Vercel (build the `frontend/` folder; set `VITE_API_BASE` env to the backend public URL, and drop the dev proxy).
- **Auth**: Clerk / Auth0 / custom JWT — pick when adding a second user.
- **Secrets**: never commit `.env`. `.gitignore` already excludes it.

---

## 12. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Browser shows `{"detail":"Not Found"}` at port 8000 | Backend root has no route — it's API-only | Open **http://localhost:5173** instead |
| `ERROR: Address already in use` on backend start | Previous uvicorn still bound to 8000 | `lsof -ti :8000 \| xargs kill -9` then restart |
| yfinance returns `None` for a symbol | Rate-limited or Yahoo lacks the ticker | Wait 15 min, or manually `DELETE FROM price_cache WHERE symbol = '...'` |
| MMI shows "—" | Tickertape DOM changed | Tweak `_extract_from_html` in `services/mmi_scraper.py` |
| Performance chart empty | No trades in DB and no snapshots yet | **Sync from Kite**, then use **Snapshot**; chart fills as history accumulates |
| Frontend build fails with `_auth must be renamed` | Global npm registry has auth config (corporate laptops) | `.npmrc` in `frontend/` already overrides the registry; use `npm_config_userconfig=./.npmrc npm run build` if still failing |

---

## 13. Things Intentionally Not Done (yet)

So future-me / future-you doesn't wonder:

- **No real multi-user auth** — one shared login (`APP_AUTH_*` + signed JWT) for a local wall; not SSO or per-user data isolation
- **No Alembic migrations** — schema changes happen by deleting the DB; fine for Phase 1
- **No tests** — added once the API stabilises (targets: portfolio calculator, performance reconstructor)
- **No React Router** — client routes use **`window.history`** + `pathname` ([`useAppPath`](frontend/src/lib/useAppNavigate.ts)); static hosts must SPA-fallback `/portfolio`, `/analyze`, etc. to `index.html`
- **No Redux** — TanStack Query covers server state; Zustand is used only for lightweight watchlist UI/local fallback state

---

## 14. AI Architecture Summary

> Full spec lives in [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md). Read that document before making any AI-related implementation decision. This section is a short summary only.

AlphaNeuron is designed as an **AI-native institutional-grade analytics platform** — not a chatbot or signal bot. The AI is the reasoning layer on top of a proprietary signal engine; it never replaces the engine.

### Product direction

> An AI-powered analytics workbench that reads your portfolio signals, explains them in structured analytical form, and surfaces insights a human analyst would otherwise miss.

### Key AI principles (non-negotiable)

1. **Signals first.** AI reads validated structured signals — never raw market data.
2. **Explainability mandatory.** Every AI output must be traceable to the underlying signal values.
3. **No investment advice.** Frame as observations, not recommendations.
4. **Privacy first.** Default to Ollama (local). Data never leaves your machine without explicit consent.
5. **Graceful degradation.** Dashboard works fully if AI is unavailable.

### Intelligence page (`/intelligence`)

Three zones on one dedicated page:
- **Zone 1 — AI Live Dashboard**: AI autonomously selects 3–6 live signal panels to show based on today's conditions. No user prompt needed.
- **Zone 2 — Analysis Chat**: structured Claude-style responses (sections + embedded live components, not ChatGPT prose).
- **Zone 3 — Scenario Mode**: triggered by investment idea prompts — renders a multi-scenario ranked dashboard of top candidates with live signal cards side by side.

### Layer stack

```
Market Data → Signal Engine (momentum, delivery, institutional, fundamentals)
           → Skills Layer (engine wrapped as AI tools)
           → AI Reasoning (LLM reads structured signals, emits text + component invocations)
           → Intelligence Page (live components rendered from existing REST APIs)
```

### Long-term moat

The moat is not the LLM. It is the proprietary structured signal engine — delivery analytics, institutional accumulation scoring, momentum composite, upside potential — and the historical dataset that accumulates over time. The LLM inherits the moat; it does not create it.

Full architecture, component palette, skills layer, phased implementation plan, dealbreaker features, and experience enhancements: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md).

## 15. Inspired Features Backlog

Features proven by Bloomberg, Refinitiv LSEG, FactSet, and Morgan Stanley AI that
are worth building into AlphaNeuron. None are committed to a phase yet — they are
a reference pool to draw from when prioritising Phase 3 and beyond.

When any feature is committed to a phase, move it into the Phase 2 or Phase 3
roadmap in §2 and remove it from this list.

| # | Feature | Inspired by | Phase | What it does | Value |
|---|---|---|---|---|---|
| 1 | **Watchlist health score** | Bloomberg Portfolio Health | 2 | Single 0–100 score for the entire watchlist — weighted blend of signal quality, data freshness, and conviction spread | One-glance portfolio state without reading every row |
| 2 | **"What changed since yesterday?" delta view** | Refinitiv daily diff | 1 | Shows only what changed since last close — which stocks flipped signal, which scores moved > threshold | Most-used daily feature on Refinitiv; replaces scanning every row |
| 3 | **Relative strength heatmap** | FactSet heatmap | 1 | Color-coded grid — each cell = one stock, color = signal strength, shade = change direction | See clusters and outliers in 2 seconds instead of 2 minutes |
| 4 | **30-second summary card** | Morgan Stanley AI | 2 | One paragraph per stock: current signal, why it matters, one risk, one opportunity | Used before adding a position; faster than reading full signal breakdown |
| 5 | **Conviction score** | Bloomberg Intelligence confidence bands | 2 | Shows how many independent signals agree: "Confidence: High — 4 signals corroborate" | Users trust signals significantly more when corroboration is surfaced |
| 6 | **Signal change alerts** | Refinitiv / FactSet alerts | 1 | Notify when a stock's signal score crosses a threshold or flips state — not just price | Rare, meaningful events vs. constant price noise |
| 7 | **Sector rotation dashboard** | Refinitiv institutional view | 3 | Which sectors are gaining or losing momentum over 5/10/20 session rolling windows | Spot where money is moving before individual stocks react |
| 8 | **"Stocks like this" peer comparison** | FactSet peer analysis | 2 | Given one stock, surface 3–5 watchlist stocks with similar signal profiles | Find alternatives, check if a signal is stock-specific or sector-wide |
| 9 | **Personal annotation layer** | Bloomberg annotations | 1 | Add your own notes to any stock: "watching for breakout above 1450", "FII confirmed Dec Q" | High retention impact; AI can surface your notes as context when analyzing that stock |
| 10 | **Signal history timeline** | Bloomberg Terminal signal time series | 1 | Chart how a stock's KPI scores moved over 3 months — not just current value | Trend direction is more insightful than the current snapshot alone |

The table above is **analytics / workflow** inspiration. **UI-only polish** (no KPI math) lives in the subsection below so it does not dilute the product-feature rows.

### UI / visual polish (reference sites)

Ideas to revisit when polishing dashboards or a future Intelligence bento layout. **Not** logged in [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) (that file stays signals, KPI definitions, and research feasibility).

- **Pointer-following tile border glow** — Reference: [DeerFlow 2.0](https://deerflow.tech) (“Whats New in DeerFlow 2.0” section): rounded bento tiles show a soft violet-style glow along the border that **tracks the cursor**. **Implementation sketch:** `mousemove` (throttled) → CSS variables such as `--mx` / `--my` on the card → layered radial or conic gradient, or a masked gradient “stroke,” with blend modes tuned to the existing dark theme tokens in [`frontend/src/index.css`](frontend/src/index.css). **Candidate surfaces:** [`IndexTile`](frontend/src/components/IndexTile.tsx), summary / portfolio cards, future `/intelligence` blocks. Commit to a phase in §2 when prioritised.

---

## 16. Changelog

Dated, newest-first. Entries capture *what changed* and *why* at a level future-you needs; details live in the other sections.

### Template for new entries

```
### YYYY-MM-DD — Short title
- **What:** bullet(s) describing the change
- **Why:** motivation
- **Touched:** key files / sections of this doc updated
```

### 2026-05-19 — §15 UI polish backlog (DeerFlow tile glow)

- **What:** under **§15**, added a short **`### UI / visual polish (reference sites)`** subsection documenting a **pointer-following border glow** on rounded tiles (reference [DeerFlow](https://deerflow.tech)), implementation sketch, candidate components, and explicit note to keep this out of `KPI_CALCULATIONS.md`. Clarified that the §15 **table** stays analytics-focused.
- **Why:** capture a concrete UI experiment for later without mixing it into KPI specs.
- **Touched:** `wiki/PROJECT.md` §15, §16.

### 2026-05-19 — §12 future work: balanced layout (revised)

- **What:** simplified **`KPI_CALCULATIONS.md` §12** after feedback: removed the heavy “How to read” / subsection **tables** and most **`####`** blocks; kept a **short intro**, one **in-section jump line**, **§12.1** as a **single status register** (with a one-line legend), **§12.2–§12.7** as compact **Goal / Today / Scope / Risks** prose, **§12.8** with the **basket definitions table** plus a short engineering sketch, **§12.9–§12.10** as tight narrative + phases.  Updated **§13** intro to match.  Supersedes the earlier same-day “Big 4 overload” edit.
- **Why:** user asked for a **middle ground** between dense paragraphs and over-structured tables.
- **Touched:** `wiki/KPI_CALCULATIONS.md` §12–§13 intro, `wiki/PROJECT.md` §15.

### 2026-05-18 — Future work §12: single main-TOC entry + in-section map and status

- **What:** **`KPI_CALCULATIONS.md`** — main **document Table of Contents** now has a **single** line for **§12** (no §12.1–§12.10 at top).  Inside §12: **subsection map** table, **§12.1 delivery and research status** table (Not delivered / Partial / Specced only + per-initiative rows), then **§12.2–§12.10** specs unchanged in substance.  Updated §13 intro and “How to update” rule 5.
- **Why:** user wanted the global TOC uncluttered and a **local** TOC plus **completed vs not delivered** visibility under §12 only.
- **Touched:** `wiki/KPI_CALCULATIONS.md`, `wiki/PROJECT.md` §15 (supersedes earlier 2026-05-18 §12 restructure changelog line).

### 2026-05-17 — Position & exit planner (buy/sell analyzer) documented

- **What:** added **§12** backlog item *Position & exit planner* (Analyze-tab calculator + report: reference-style risk sizing, phased breakout backtest, portfolio quantity band, cash-raise trim list, anti-panic sell framing, disclaimers) and **§13** subsection *Position & exit planner — feasibility notes* (regulatory, data, optimisation, breakout rules, UX).  Phase 2 roadmap bullet + §13 research bullet pointer updated.
- **Why:** user described blind sizing / panic selling problems and a portfolio-aware buy–sell analyzer with attached calculator reference.
- **Touched:** `wiki/KPI_CALCULATIONS.md` §12–§13, `wiki/PROJECT.md` §2 Phase 2, §15.

### 2026-05-16 — Research backlog §13: feasibility + RAG over PDFs

- **What:** added **`KPI_CALCULATIONS.md` §13 — Research backlog — feasibility & requirements** as the analysis sheet for large initiatives (vs compact §12 backlog).  Documented **RAG over user-supplied PDFs** (intent, feasibility table: legal, technical, security, product, quality, ops; draft requirements; optional stack note; link from Canon library §12 Phase 3).  Extended “How to update this file” with item 4 for when to populate §13.
- **Why:** user asked to separate **future work** from **feasibility/requirements** analysis and to capture the **RAG retrieval** approach for lawfully supplied book PDFs.
- **Touched:** `wiki/KPI_CALCULATIONS.md` (TOC, §12 cross-link, §13, How to update), `wiki/PROJECT.md` §2 Phase 2, §15.

### 2026-05-15 — Canon library score: future watchlist KPI (classic books composite)

- **What:** documented **Canon library score** — a future sortable watchlist column combining auditable sub-scores aligned to several canonical frameworks (value / quality, stage and trend, breakout and base structure, chart principles), optional later **explain-only** agent on top of fixed rules, shortlist presets by framework tilt, and validation via the same backtest discipline as other KPIs.  Spec in `KPI_CALCULATIONS.md` §12; Phase 2 bullet here links to that entry.
- **Why:** user wants a single “best of the books” indicator for screening and ranking without shipping implementation yet.
- **Touched:** `wiki/KPI_CALCULATIONS.md` §12, `wiki/PROJECT.md` §2 Phase 2, §15.

### 2026-05-12 — KPI Baskets: documented roadmap (Analyze tab, no code)

- **What:** captured the **KPI Baskets** product idea as future work: top-7 baskets per KPI from the watchlist, composite basket, rebalance policy (weekly + manual; empirical cadence selection via backtest script), performance tracking and Analyze-tab dashboard scope, phased delivery, and alignment with AlphaNeuron Signals / analytics layers.  Spec and tables live in `KPI_CALCULATIONS.md` §12; Phase 2 roadmap bullet added here with link to that section.
- **Why:** user requested **documentation only** (no implementation yet) in the same institutional spec style as the KPI reference and this project roadmap.
- **Touched:** `wiki/KPI_CALCULATIONS.md` §12, `wiki/PROJECT.md` §2 Phase 2, §15.

### 2026-05-06 — Future architecture vision and AI philosophy

- **What:** added a persistent **Future Architecture Vision & AI System Design** section defining AlphaNeuron as an explainable, AI-native, institutional-grade market intelligence platform. Captures philosophy for AI, signal generation, market data, historical data, feature engineering, portfolio intelligence, database strategy, observability, and long-term development principles.
- **Why:** preserve the product direction as durable architectural memory so future agents/developers optimize for correctness, explainability, auditability, and trustworthy structured analytics rather than short-term UI or signal-bot behavior.
- **Touched:** `PROJECT.md` §14–15.

### 2026-05-06 — Architecture refresh: watchlist analytics, delivery, momentum, fundamentals

- **What:** updated this architecture reference to reflect the current system: SQLite watchlist persistence (`watchlist_items`), delivery analytics (`delivery_daily_metrics`, `delivery_metrics`), stable percentile-smoothed momentum scoring (`stock_momentum`, `momentum_score_history`), and validated fundamentals cache (`stock_fundamentals`) with source/confidence metadata. API surface and code map now include `watchlist`, `fundamentals`, momentum, delivery, symbol search, and watchlist metrics endpoints.
- **Why:** the previous architecture section still described the early Phase 1 app where `price_cache` also carried fundamentals and the watchlist was not a first-class persisted analytics subsystem.
- **Touched:** `PROJECT.md` §4–8, §14.

### 2026-05-06 — Architecture hardening: MarketDataService, audits, corporate actions

- **What:** added central OHLCV caching (`ohlcv_daily`) via `MarketDataService`, fundamentals source-candidate storage, corporate action / symbol alias scaffolding, data audit log + quality endpoints, SQLite maintenance endpoint/job, and AI-ready storage contracts (`analytics_snapshots`, `signal_history`, `feature_store`). Momentum now consumes the central OHLCV cache and includes benchmark/sector-relative ranks plus delivery-aware penalties.
- **Why:** move AlphaNeuron from ad hoc analytics fetches toward a traceable institutional-style data pipeline with shared candles, source auditability, and graceful degradation.
- **Touched:** `backend/app/models.py`, `db.py`, `services/market_data.py`, `services/fundamentals.py`, `services/momentum.py`, `services/delivery.py`, `services/corporate_actions.py`, `services/audit.py`, `services/sqlite_maintenance.py`, `routers/audit.py`, `PROJECT.md`.

### 2026-04-24 — Portfolio page shell, forced price refresh, layout stability

- **What:**
  - **Multi-route app shell (still no React Router):** `useAppPath()` + `history.pushState` routes **`/`** (Summary), **`/portfolio`** (holdings-style **Portfolio** page, component `WatchlistPage`), **`/analyze`**. Legacy **`/watchlist`** redirects to **`/portfolio`**. Centred 3-segment header nav: **Summary | Portfolio | Analyze** via [`AppMainNav`](frontend/src/components/AppMainNav.tsx) + [`AppShell`](frontend/src/components/AppShell.tsx).
  - **Trendlyne-style Portfolio tabs:** [`WatchlistSectionNav`](frontend/src/components/WatchlistSectionNav.tsx) — **Holdings** plus section menus (Updates, Technicals, Fundamentals, …) with sub-items; placeholders use [`WatchlistPlaceholderPanel`](frontend/src/components/WatchlistPlaceholderPanel.tsx). Holdings / sector breakdown / tables use [`WatchlistHoldingsTable`](frontend/src/components/WatchlistHoldingsTable.tsx), [`SectorDonut`](frontend/src/components/SectorDonut.tsx).
  - **Forced Yahoo quote refresh:** `GET /api/portfolio/summary?refresh_prices=true` and `GET /api/indices?refresh_prices=true` bypass the usual price/index caches for that request (`compute_summary(..., force_price_refresh=True)`, `get_indices(..., force_refresh=True)`). **Refresh** on Summary and Portfolio calls these in parallel and updates TanStack Query cache.
  - **Runtime fixes:** Restored `useState` for **`selectedIndex`** on the Portfolio page (Nifty tile → `IndexDetailModal`) and **`dayPnlModalOpen`** on Home where referenced.
  - **Layout (horizontal width):** Wide holdings tables no longer inflate the whole page width or leave a horizontal scroll on the document — **`min-w-0` + `w-full`** on `main`, section nav, and table **card** shells so **only** the table’s `overflow-x-auto` region scrolls. Placeholder panels are full-width (no `max-w-2xl mx-auto` shrink). **“Table & sectors”** (Holdings / Sectors toggle) is shown **only** on the **Holdings** section, not on Updates/others.
- **Why:** Separate Summary vs deep holdings views; user-requested “Refresh” that actually fetches new prices; fix `ReferenceError` crashes; stop the main column from **appearing** to shrink when switching between a wide table and narrow placeholder (flex `min-width: auto` + intrinsic table width).
- **Touched:** `backend/app/services/portfolio.py`, `routers/portfolio.py`, `routers/market.py`; `frontend/src/api/client.ts`, `App.tsx`, `pages/Home.tsx`, `pages/WatchlistPage.tsx`, `components/WatchlistSectionNav.tsx`, `WatchlistPlaceholderPanel.tsx`, `WatchlistHoldingsTable.tsx`, `SectorDonut.tsx`; this doc §6–8, 13–14.

### 2026-04-24 — App login: Apple-style screen + JWT gate

- **What:** full-page **Login** (theme tokens, blurred card, pre-filled `admin` / `admin@123` for local use), **Sign out** in header; `POST /api/auth/login` issues HS256 **JWT** (stdlib HMAC, no extra PyPI); middleware protects all `/api/*` except health, Kite `login`/`callback`, and docs.
- **Why:** one shared password for localhost before any cloud multi-user work.
- **Touched:** `app/auth_util.py`, `app/auth_middleware.py`, `routers/auth.py`, `config.py` (`APP_AUTH_*`, `AUTH_JWT_SECRET`), `App.tsx`, `LoginPage.tsx`, `api/client.ts` + `lib/authToken.ts`, `Home` sign-out, README, this doc.

### 2026-04-24 — Subsystem naming: Engine, Signals, Risk Model

- **What:** reserved **AlphaNeuron** sub-brand names and a short convention table in §1 (Engine / Signals / Risk Model) for future quant-style features; Phase 3 bullet ties AI to **Signals** + **Engine**.
- **Touched:** this file §1, §2.

### 2026-04-24 — Product name: AlphaNeuron

- **What:** user-facing and technical branding updated from the working title to **AlphaNeuron** (backend `app_name` / `APP_NAME`, header + login + empty state, `package.json` / `pyproject.toml`, docs, Docker Compose container names). Frontend uses `src/lib/appName.ts` as the single `APP_DISPLAY_NAME` string.
- **Touched:** `config.py`, `.env.example`, `Home.tsx`, `LoginPage.tsx`, `index.html`, `package.json`, `pyproject.toml`, `README.md`, this file, `docker-compose.yml`.

### 2026-04-24 — Kite Connect: OAuth + sync holdings and today’s trades

- **What:** optional [Kite Connect 3](https://kite.trade/docs/connect/v3/) flow: `GET /api/kite/login` (302 to Zerodha) → `GET /api/kite/callback` exchanges `request_token` (SHA-256 `checksum` per docs) and stores `access_token` on the target **account**; `POST /api/kite/sync/{id}` replaces **holdings** from `GET /portfolio/holdings` and appends **today**’s `GET /trades` (deduped by `trade_id`). Uses **httpx** only (no `kiteconnect` PyPI). UI: `KiteDialog` in the header; account switcher can call the same login URL right after `POST /api/accounts` (default when Kite is configured + checkbox on); banner on `?kite=ok`.
- **Why:** broker is the source of truth for positions; yfinance and other free sources still fill historical quotes / fundamentals.
- **Env:** `KITE_API_KEY`, `KITE_API_SECRET`, `KITE_REDIRECT_URL` (must match Kite developer app), `KITE_POST_LOGIN_URL` (return to the SPA). Access token invalidates by regulation ~6AM next day — re-login or sync as needed.
- **Touched:** `backend/app/models.py` (account + `kite_*` + holding quote snapshot columns), `db.py` migrations, `routers/kite.py`, `services/kite_client.py`, `config.py`, `.env.example`, `frontend` Kite dialog + Home, this doc: §5–7, 14.

### 2026-04-24 — Index close history: API + per-tile detail modal

- **What:** `GET /api/indices/history?range=1M|3M|6M|1Y|3Y|5Y` returns yfinance close history for each tracked index. `get_indices_history()` uses **daily** bars for ranges ≤1Y and **weekly** for 3Y/5Y. `index_history_cache` (6h TTL, keyed by `symbol` + `range_key`) keeps repeat loads and range switches fast. On the Home page, a single row of major index **tiles** is shown; **clicking a tile** opens `IndexDetailModal` with a full area chart, the same range buttons, and range stats (start/end/high/low, total %). Caption: "Click any index for its trend history."
- **Why:** multi-range macro context without an extra always-expanded section on the dashboard; mirrors the "click for detail" pattern used for MMI.
- **Planning note (future screening / fundamentals):** yfinance is the chosen free source for index OHLC in this app; Screener.in and Finnhub remain the documented alternatives when that work starts.
- **Touched:** `backend/app/models.py` (`IndexHistoryCache`), `schemas/common.py` (`IndexHistory*`), `services/yfinance_client.py`, `routers/market.py`, `frontend/src/types/api.ts`, `api/client.ts`, `IndexDetailModal.tsx`, `IndexTile.tsx`, `Home.tsx`. This doc: data model, API, code map, dashboard UX (§8).

### 2026-04-24 — MMI: flip to contrarian colour convention

- **What:** reversed the zone colour scheme to match Tickertape's actual page and the contrarian interpretation of the indicator:
  - Extreme Fear (<30) → **Green** (BUY opportunity — "be greedy when others are fearful")
  - Fear (30–50) → Lime
  - Greed (50–70) → Orange (caution)
  - Extreme Greed (>70) → **Red** (warning — avoid fresh longs)
- Zone descriptions updated to be action-oriented (e.g., "consider trimming or booking profits" instead of just "bullish sentiment").
- **Why:** the whole purpose of the MMI is a contrarian tool. The previous mapping (red for fear, green for extreme greed) contradicted the investor signal — green should mean "go" (buy) and red should mean "stop" (caution on fresh buying). Also matches how Tickertape colours their own gauge.
- **Touched:** `frontend/src/components/MmiGauge.tsx`.

### 2026-04-24 — MMI: compact tile + clickable detail modal

- **What:** MMI tile in the KPI row is now compact (matches the height of Invested / Current Value / P&L tiles) and clickable. Clicking opens a detail modal showing:
  - Full-size gauge with value displayed inside the arc
  - Zone legend with all 4 zones, their ranges, and descriptions; current zone is highlighted
  - Fetched timestamp + link out to the Tickertape source page
- **Why:** the previous multi-line zone explanation text made the tile taller than its neighbours and cluttered the header row. Moving detail into a modal keeps the dashboard clean while still making the full context one click away.
- **Touched:** `frontend/src/components/MmiGauge.tsx` (refactored — now exports compact `MmiGauge`, reusable `MmiArc`, `ZONES` list, and `getZone` helper), new `frontend/src/components/MmiDetailModal.tsx`, `frontend/src/pages/Home.tsx`.

### 2026-04-24 — Keep index tile stripes at full colour (reversal)

- **What:** index tile stripes now show full red/green at all times (up to the last known data point), with no opacity-based dimming while market is closed. The Live/EOD pill on each tile + the header market-status pill continue to indicate whether the data is live or end-of-day.
- **Why:** opacity-based dimming rendered inconsistently across themes — 55% red on a dark card reads as a muted red, but on a white card it renders as pink and loses the "red" signal entirely. Matches the behaviour of Zerodha Kite, Google Finance, Tickertape, TradingView, which all keep colours at full saturation regardless of market state.
- **Previous experiment:** `/25`, `/40`, `/55` opacity variants were tried and rejected — see reversed spec below.
- **Touched:** `frontend/src/components/IndexTile.tsx`.

### 2026-04-24 — Market-hours indicators (Live / Pre-open / Closed)

- **What:** added a shared "Market Open / Closed" pill in the Home header and a compact Live/Pre/EOD pill on each index tile. Pulsing green dot when NSE is in regular trading (Mon–Fri 09:15–15:30 IST), amber for the 09:00–09:15 pre-open window, grey when closed. Re-evaluates at every minute boundary so it flips without a page refresh.
- **Why:** index tile colours reflect the *last completed session* even when the market is closed; a visible Live/Closed indicator removes ambiguity about whether you're looking at intraday movement or the last EOD print.
- **Notes:** NSE public holidays are not modeled yet — holiday weekdays will incorrectly read "Live" until we add a holiday calendar.
- **Touched:** new `frontend/src/lib/marketHours.ts`, new `frontend/src/hooks/useMarketStatus.ts`, new `frontend/src/components/MarketStatusBadge.tsx`, updated `IndexTile.tsx` and `pages/Home.tsx`. This doc: sections 7, 8.

### 2026-04-24 — Fix: index tile P&L stripes not rendering

- **What:** index tiles now correctly show a red left stripe on losers and green on gainers (regression from the theme refactor where `pos` / `neg` / `brand` were plain CSS variables, so Tailwind opacity modifiers like `border-l-neg/70`, `from-brand/20`, `border-pos/30` silently compiled to nothing).
- **Why:** Tailwind's `<alpha-value>` only substitutes when the colour is declared with RGB channels; plain `var(--neg)` breaks opacity.
- **Fix:** added `--pos-rgb`, `--neg-rgb`, `--brand-rgb` channel vars for both themes and updated `tailwind.config.js` to use `rgb(var(--x-rgb) / <alpha-value>)`.
- **Touched:** `frontend/src/index.css`, `frontend/tailwind.config.js`.

### 2026-04-24 — Light / Dark / System theme toggle

- **What:** app now supports light, dark, and system themes with a toggle in the header.
  - Semantic Tailwind colour tokens (`bg`, `card`, `subtle`, `fg`, `muted`, `line`, `brand`, `pos`, `neg`) backed by CSS variables in [`src/index.css`](frontend/src/index.css). `.dark` on `<html>` flips every token at once.
  - New [`ThemeProvider`](frontend/src/theme/ThemeProvider.tsx) context, `useTheme()` hook, and `useChartColors()` hook for Recharts/SVGs.
  - New [`ThemeToggle`](frontend/src/components/ThemeToggle.tsx) component: click to flip, right-click for Light/Dark/System menu.
  - Preference persisted in `localStorage`; inline script in [`index.html`](frontend/index.html) applies the theme pre-hydration to avoid FOUC.
  - Audited every component to remove hardcoded `text-white`, `bg-white/X`, `border-white/X`, and chart-stroke/fill colours; replaced with theme-aware tokens.
- **Why:** follow modern app conventions; light theme reads better in bright environments; respecting system preference is a baseline UX expectation.
- **Touched:** `frontend/src/index.css`, `tailwind.config.js`, `index.html`, `src/main.tsx`, `src/lib/format.ts`, `src/theme/ThemeProvider.tsx` (new), `src/components/ThemeToggle.tsx` (new), and every existing component. This doc: sections 7, 8, 13.

### 2026-04-24 — Phase 1 shipped

- **What:** initial release of the local app (branded **AlphaNeuron**).
  - FastAPI backend with SQLite persistence, Kite Connect for positions and today’s trades, yfinance-backed quotes/fundamentals/indices, Tickertape MMI scraper, portfolio summary (weighted PE/PEG/Beta + sector breakdown), performance reconstruction from trades and daily snapshots, APScheduler job at 4 pm IST Mon–Fri.
  - React + TypeScript + Vite + Tailwind frontend with single Home dashboard: KPI cards, **clickable** index tiles (per-tile history modal), **clickable** MMI tile (detail modal), performance chart, sector donut, holdings table, account switcher with multi-account combined view, Kite connect/sync dialog.
  - Docker Compose for one-command run.
- **Why:** deliver the Phase 1 MVP — "see my portfolio, combined across Zerodha accounts, with portfolio-level KPIs and benchmarks" — fully local, free, and foundation-ready for Phase 2.
- **Touched:** entire repo; all sections of this doc.
