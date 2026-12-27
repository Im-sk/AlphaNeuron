# AlphaNeuron — Complete System Architecture

> **Purpose:** One picture of the whole platform — what exists today, what is specced,
> and how every layer (signals, AI, RAG, CrewAI, adaptive loop) fits together.
>
> **Use this when:** You are about to change something and need to know which layer
> it touches, or you want to see the full roadmap in one place.
>
> **Detailed specs live elsewhere** — this doc is the map, not the manual.

---

## Table of Contents

- [1. Architecture at a Glance](#1-architecture-at-a-glance)
- [2. Layer Model — What Each Layer Does](#2-layer-model--what-each-layer-does)
- [3. Today vs Future — Status Legend](#3-today-vs-future--status-legend)
- [4. Layer 0 — Client & Presentation](#4-layer-0--client--presentation)
- [5. Layer 1 — API Gateway (FastAPI)](#5-layer-1--api-gateway-fastapi)
- [6. Layer 2 — Data Ingestion & Market Feeds](#6-layer-2--data-ingestion--market-feeds)
- [7. Layer 3 — Storage (SQLite)](#7-layer-3--storage-sqlite)
- [8. Layer 4 — Signal Engine (Deterministic Core)](#8-layer-4--signal-engine-deterministic-core)
- [9. Layer 5 — Analytics Services (Read Path)](#9-layer-5--analytics-services-read-path)
- [10. Layer 6 — Knowledge Base & RAG (Planned)](#10-layer-6--knowledge-base--rag-planned)
- [11. Layer 7 — AI Orchestration (Planned)](#11-layer-7--ai-orchestration-planned)
- [12. Layer 8 — Multi-Agent / CrewAI (Planned)](#12-layer-8--multi-agent--crewai-planned)
- [13. Layer 9 — Adaptive Loop (Future)](#13-layer-9--adaptive-loop-future)
- [14. End-to-End Request Flows](#14-end-to-end-request-flows)
- [15. Phase Map — What Ships When](#15-phase-map--what-ships-when)
- [16. Document Index](#16-document-index)
- [17. Where to Make Changes — Quick Guide](#17-where-to-make-changes--quick-guide)

---

## 1. Architecture at a Glance

```mermaid
flowchart TB
  subgraph L0["Layer 0 — Client SHIPPED"]
    UI[React SPA\nHome · Portfolio · Watchlist · Analyze]
  end

  subgraph L1["Layer 1 — API SHIPPED"]
    API[FastAPI\nauth · portfolio · market · watchlist · chart · fundamentals · shareholding]
  end

  subgraph L2["Layer 2 — Ingestion SHIPPED / PARTIAL"]
    Kite[Zerodha Kite]
    YF[yfinance / scrapers]
    NSE[NSE / BSE filings]
    Jobs[APScheduler jobs]
  end

  subgraph L3["Layer 3 — Storage SHIPPED"]
    DB[(SQLite)]
  end

  subgraph L4["Layer 4 — Signal Engine SHIPPED / PARTIAL"]
    Mom[momentum.py]
    Inst[institutional_momentum.py]
    Del[delivery.py]
    Reg[regime — specced §12.6]
    KPI[KPI formulas — KPI_CALCULATIONS.md]
  end

  subgraph L5["Layer 5 — Services SHIPPED"]
    Svc[portfolio · market_data · fundamentals · shareholding · performance]
  end

  subgraph L6["Layer 6 — Knowledge + RAG PLANNED"]
    KB[(Principle cards\npublic domain · your notes)]
    Vec[(Vector store\npgvector or Chroma)]
    RAG[RAG retriever]
  end

  subgraph L7["Layer 7 — AI Core PLANNED"]
    Skills[Skills / tools layer]
    Ctx[Context builder]
    Reason[Reasoning service]
    LLM[LLM providers\nOllama · Groq · DeepSeek]
  end

  subgraph L8["Layer 8 — CrewAI PLANNED"]
    Mgr[Manager agent]
    Agents[Specialist agents\nAnalysis · Risk · Dashboard · …]
  end

  subgraph L9["Layer 9 — Adaptive Loop FUTURE"]
    Snap[signal_snapshots]
    Hyp[Hypothesis agent]
    BT[Backtest service]
    Approve[Human approval UI]
  end

  UI --> API
  API --> Svc
  Svc --> L4
  L4 --> DB
  L2 --> DB
  Svc --> DB

  UI -.->|Phase 2+| AIAPI[/api/ai/*]
  AIAPI -.-> L8
  L8 -.-> L7
  L7 -.-> Skills
  Skills -.-> Svc
  L7 -.-> RAG
  RAG -.-> Vec
  KB -.-> Vec

  L9 -.-> Snap
  Snap -.-> DB
  Hyp -.-> L8
  BT -.-> L4
```

**North star (build order):** Data → Signals → AI → Knowledge → Adaptive loop.

---

## 2. Layer Model — What Each Layer Does

| Layer | Name | Owns | Must never |
|-------|------|------|------------|
| **0** | Client | UX, charts, navigation | Compute signals or call LLMs directly |
| **1** | API | HTTP, auth, routing | Embed business formulas in routers |
| **2** | Ingestion | Fetch & normalize external data | Interpret signals |
| **3** | Storage | Persist holdings, OHLCV, scores | Reason about investments |
| **4** | Signal engine | **All KPI numbers** — deterministic | Use LLM for scores |
| **5** | Services | Orchestrate reads for API/AI tools | Replace signal engine |
| **6** | Knowledge + RAG | Investing principles, retrieval | Override signal truth |
| **7** | AI core | Language, streaming, tool calls | Invent KPI values |
| **8** | CrewAI | Multi-agent routing & synthesis | Run backtest math (delegates to Python) |
| **9** | Adaptive loop | Propose formula changes, learn | Auto-apply without human approval |

**Golden rule:** Layer 4 is the source of truth for numbers. Layers 6–8 explain and contextualize.

---

## 3. Today vs Future — Status Legend

| Badge | Meaning |
|-------|---------|
| **SHIPPED** | In repo and used in production path |
| **PARTIAL** | Exists but incomplete vs spec |
| **SPECCED** | Documented; not built |
| **PLANNED** | Design agreed; waiting on prior phase gate |
| **FUTURE** | Vision (Phase 3–5); dependencies not met |

---

## 4. Layer 0 — Client & Presentation

**Status: SHIPPED** (no AI surfaces yet)

```
frontend/src/
├── pages/
│   ├── Home.tsx              SHIPPED — portfolio summary
│   ├── WatchlistPage.tsx     SHIPPED — KPI table, delivery, notes
│   └── AnalyzePage.tsx       SHIPPED — per-stock analysis
├── components/               SHIPPED — charts, KPI cards, shareholding, MMI
└── api/client.ts             SHIPPED — REST to FastAPI
```

### Routes today

| Route | Page | Status |
|-------|------|--------|
| `/` (home) | Portfolio dashboard | SHIPPED |
| `/portfolio` | Holdings, report panels | SHIPPED |
| `/watchlist` | Signal table, custom lists | SHIPPED |
| `/analyze` | Stock deep-dive | SHIPPED |
| `/intelligence` | AI Workbench | **SPECCED** — [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §4 |
| AI chat panel (global) | Ask anything | **PLANNED** — [`CREWAI.md`](CREWAI.md) §9 |

### Routes planned (Phase 2+)

| Route | Purpose |
|-------|---------|
| `/intelligence` | Zone 1 Live Dashboard + Zone 2 Chat + Zone 3 Scenario |
| Embedded “Ask AI” | Watchlist row → pre-filled intelligence query |

**Tech:** React, Vite, TanStack Query, Tailwind, Zustand (watchlist).

---

## 5. Layer 1 — API Gateway (FastAPI)

**Status: SHIPPED** (no `/api/ai/*` yet)

```
backend/app/main.py
└── routers/
    ├── auth.py           SHIPPED
    ├── accounts.py       SHIPPED
    ├── kite.py           SHIPPED
    ├── portfolio.py      SHIPPED — summary, watchlist metrics, momentum
    ├── market.py         SHIPPED — indices, MMI, momentum, delivery
    ├── watchlist.py      SHIPPED
    ├── chart.py          SHIPPED
    ├── fundamentals.py   SHIPPED
    ├── shareholding.py   SHIPPED
    └── audit.py          SHIPPED
```

### Planned API additions

| Prefix | Phase | Purpose |
|--------|-------|---------|
| `/api/ai/chat` | 2 | SSE streaming chat |
| `/api/ai/live-dashboard` | 2 | Zone 1 panel selection |
| `/api/ai/insights` | 2–3 | Proactive insight cards |
| `/api/ai/query` | 2+ | CrewAI manager entry (see [`CREWAI.md`](CREWAI.md)) |
| `/api/knowledge/search` | 2+ | RAG retrieval (optional explicit endpoint) |

**Auth:** `AppAuthMiddleware` — JWT on all routes except health/login.

---

## 6. Layer 2 — Data Ingestion & Market Feeds

**Status: SHIPPED / PARTIAL**

```mermaid
flowchart LR
  Kite[Zerodha Kite API] --> Sync[kite_sync / kite_job]
  YF[yfinance_client] --> OHLCV[ohlcv_daily]
  MMI[mmi_scraper] --> MMIrow[mmi table]
  NSE[NSE / BSE adapters] --> SH[shareholding pipeline]
  CSV[Zerodha CSV import] --> Trades[trades table]
  Jobs[snapshot_job / nav_daily] --> SnapEOD[EOD snapshots]
```

| Source | Service | Status | Feeds |
|--------|---------|--------|-------|
| Zerodha Kite | `kite_sync`, `kite_job` | SHIPPED | Holdings, positions, live quotes |
| yfinance | `yfinance_client`, `market_data` | SHIPPED | OHLCV, indices |
| MMI scraper | `mmi_scraper` | SHIPPED | Market mood index |
| Shareholding | `shareholding/*` | PARTIAL | NSE XBRL, BSE PDF, Screener, Tickertape |
| Fundamentals | `fundamentals.py` | SHIPPED | P/E, growth, etc. |
| Corporate actions | `corporate_actions.py` | PARTIAL | Events (calendar specced §21.3) |
| Signal snapshots | — | **SPECCED** | `signal_snapshots` — start ASAP per EXECUTION_PLAN |

**Scheduler:** `snapshot_job`, `nav_daily` — APScheduler on app startup.

---

## 6a. Fundamentals Data Ingestion Architecture

**Status: SHIPPED** — fully automated, zero manual intervention required.

### Design goals
- Every stock on a watchlist always has its fundamental data populated, even newly added ones.
- Data for existing stocks is never overwritten unless it is stale or a better source is available.
- All fetching is background / non-blocking; the API response is never delayed.

### Multi-source pipeline (source priority order)

```
Tier 1 → Screener.in   (scraping — most detailed, Ind-GAAP aligned)
Tier 2 → Fincrux       (free JSON API)
Tier 3 → Tickertape    (unofficial public API)
Tier 4 → Yahoo Finance (yfinance — .NS first, fallback .BO for BSE-only stocks)
```

**Field reconciliation rule:** once a field is covered by a higher-tier source it is not
overwritten by a lower-tier source. Lower-tier sources are skipped entirely if all critical
fields are already filled by higher tiers.

**Critical fields:** `roe`, `roce`, `sales_growth`, `profit_growth`, `operating_margin`

### Trigger lifecycle

```mermaid
flowchart TD
    A[Stock added to watchlist via POST /api/watchlist/add] -->|background thread| B{Row exists with\nall-null critical fields?}
    B -- yes --> C[force_refresh=True → fetch all sources → save to DB]
    B -- no data row at all --> C
    B -- data exists and fresh --> D[skip fundamentals fetch]
    C --> E[Pre-warm momentum scores]
    D --> E

    F[App startup warm-up\n90 s after boot] -->|refill_data_gaps| G[Fetch any symbol on any\nwatchlist with missing critical fields]

    H[APScheduler — every 6 h] -->|refresh_stale_fundamentals| I[Re-fetch rows older than TTL\nupdates only if source returns a value]
    H -->|gap-fill chained immediately after| J[Fill remaining null critical fields]

    K[Admin API  POST /api/fundamentals/admin/refresh] -->|force_refresh all symbols| L[Manual full refresh]
    M[Admin API  POST /api/fundamentals/admin/gap-fill]  -->|gap-fill all symbols| N[Manual gap fill]
```

### Hook: new stock added

**File:** `backend/app/routers/watchlist.py` — `_warm_symbol_background(symbol)`

When `POST /api/watchlist/add` is called for a previously-unseen symbol (or one with no
usable fundamentals yet), the background thread:

1. Queries `StockFundamentals` for the symbol.
2. If the row is absent **or** every critical field is `NULL` → calls
   `get_fundamentals(db, [symbol], force_refresh=True)`.
3. Proceeds to `get_watchlist_metrics` to pre-compute momentum scores.

This guarantees a newly added stock has its data within seconds, without touching any
other symbol's data.

### Scheduled jobs (APScheduler — `snapshot_job.py`)

| Job | Trigger | What it does | Safety |
|-----|---------|--------------|--------|
| `fundamentals_refresh` | Every 6 h | Re-fetches rows whose `updated_at` is older than TTL | Only writes non-null values; existing good data not overwritten |
| `fundamentals_gap_fill` | Chained after refresh (same run) | Targets symbols where any critical field is still NULL | Same write guard |
| `fundamentals_startup_warmup` | Once, 90 s after app boot | Runs gap-fill for all watchlist symbols | Ensures fresh-deploy / first-boot coverage |

### Manual triggers (admin — `routers/fundamentals.py`)

| Endpoint | Action |
|----------|--------|
| `POST /api/fundamentals/admin/refresh` | Full force-refresh of all watchlist symbols |
| `POST /api/fundamentals/admin/gap-fill` | Gap-fill only (skips symbols with complete data) |

### Data safety invariant

> **A write is only committed if the incoming value is non-null AND (the existing field
> is null OR `force_refresh=True`).**
>
> This means a high-quality existing row can never be degraded by a lower-tier source
> or a partial API response.

---

## 7. Layer 3 — Storage (SQLite)

**Status: SHIPPED**

Central store via `backend/app/db.py`, `models.py`.

### Core tables (today)

| Domain | Tables (conceptual) | Status |
|--------|---------------------|--------|
| Auth / users | users, sessions | SHIPPED |
| Accounts | accounts, kite tokens | SHIPPED |
| Portfolio | holdings, trades, nav snapshots | SHIPPED |
| Market | ohlcv_daily, indices, mmi | SHIPPED |
| Watchlist | watchlist items, notes | SHIPPED |
| Signals | computed on read + history | SHIPPED / PARTIAL |
| Shareholding | filing metadata, parsed rows | PARTIAL |

### Planned tables (AI + knowledge + learning)

| Table | Phase | Purpose |
|-------|-------|---------|
| `signal_snapshots` | 1 (now) | Retroactive signal performance data |
| `ai_conversations`, `ai_messages` | 2 | Chat history |
| `ai_insights` | 2–3 | Proactive cards |
| `ai_signal_claims` | 2 | Outcome tracking §21.2 |
| `corporate_events` | 2 | Event calendar §21.3 |
| `ai_tracked_scenarios` | 3 | Saved scenarios §22.2 |
| `ai_feedback` | 3 | Thumbs up/down §22.4 |
| `knowledge_documents`, `knowledge_chunks` | 2+ | RAG source of truth |
| `chunk_embeddings` (+ pgvector) | 2+ | Vector search |
| `formula_hypotheses`, `formula_approvals` | 3+ | Adaptive loop audit trail |

---

## 8. Layer 4 — Signal Engine (Deterministic Core)

**Status: SHIPPED / PARTIAL** — this is AlphaNeuron's moat.

**Canonical formulas:** [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md)

```mermaid
flowchart TB
  OHLCV[Price / volume history] --> Mom[momentum.py]
  SH[Shareholding / institutional] --> Inst[institutional_momentum.py]
  DelData[Delivery data] --> Del[delivery.py]
  Fund[fundamentals] --> Comp[Composite scores]
  Mom --> Comp
  Inst --> Comp
  Del --> Comp
  Reg[Regime detector §12.6] -.->|dynamic weights| Comp
  Comp --> Out[WatchlistMetric\nmomentum · inst · delivery · upside · decision]
```

### Implementation map

| Capability | Code | Spec | Status |
|------------|------|------|--------|
| Momentum composite | `momentum.py` | KPI core | SHIPPED |
| Institutional score | `institutional_momentum.py` | KPI §12 | SHIPPED |
| Delivery analytics | `delivery.py` | KPI | SHIPPED |
| Sector rank | `rank_sector` | §12.5 | PARTIAL |
| Regime detector | — | §12.6 | SPECCED — **Phase 1 gate** |
| KPI Baskets | — | §12.8 | SPECCED |
| Canon library | — | §12.9 | SPECCED |
| News / sentiment | — | §12.7 | SPECCED |
| AI Rerating (NMS, FRGS, …) | — | §12.13 | SPECCED — numbers stay deterministic |
| Fundamental stock score | — | §12.12 | SPECCED |

**Rule:** LLM may assist bounded NLP (e.g. transcript tone) per §12.13 — never fabricate rerating scores.

---

## 9. Layer 5 — Analytics Services (Read Path)

**Status: SHIPPED** — thin orchestration over Layer 4 + DB.

| Service | Used by | Role |
|---------|---------|------|
| `portfolio.py` | `/api/portfolio/*` | Summary, watchlist metrics |
| `market_data.py` | `/api/market/*` | Indices, search, momentum |
| `performance.py` | Performance charts | NAV, returns |
| `fundamentals.py` | Fundamentals API | Stock fundamentals |
| `shareholding/service.py` | Shareholding API | Institutional holdings |
| `holdings_snapshot.py` | EOD jobs | Point-in-time portfolio |
| `audit.py` | Data quality | Trust indicators |

### Future: Skills layer wraps these

Phase 2 wraps each capability as an **AI skill** (read-only tool):

```
get_watchlist_metrics → portfolio service
get_stock_signals     → momentum service
get_delivery_analytics → delivery service
… (10 skills — AI_ARCHITECTURE.md §8)
```

The signal engine does not change — only the access pattern (HTTP vs tool call).

---

## 10. Layer 6 — Knowledge Base & RAG (Planned)

**Status: PLANNED** (Phase 2+, parallel to first AI agents)

**Full idea & design (non-canonical):** [`new ideas/Knowledge_Base_RAG.md`](../new%20ideas/Knowledge_Base_RAG.md)

Separate from the signal engine. Answers: *“How would value investing / behavioral finance frameworks interpret these signals?”*

```mermaid
flowchart LR
  Sources[Sources\nprinciple cards · public domain · your summaries · filings letters] --> Ingest[Chunk + embed pipeline]
  Ingest --> VecDB[(Vector DB)]
  Query[User / agent question\n+ stock context] --> Embed[Query embedding]
  Embed --> Retrieve[Top-k retrieval]
  VecDB --> Retrieve
  Retrieve --> Prompt[Inject excerpts into LLM prompt]
  Prompt --> Answer[Grounded narrative\nsignals + principles]
```

### Storage design (recommended)

| Piece | Choice | Notes |
|-------|--------|-------|
| Raw content | Markdown files in repo or `knowledge/` dir | Version controlled |
| Chunks | 500–1000 tokens, overlap | Better than full PDFs |
| Embeddings | `bge-small` or OpenAI small | Cheap at personal scale |
| Vector store | **pgvector** (if Postgres later) or **Chroma** locally | Start simple |
| Metadata | `theme`, `author`, `horizon`, `regime` | Filter retrieval |

### Legal boundary

- **Do not** ingest full copyrighted books from pirated PDFs
- **Do** use: public domain texts, your own principle cards, Buffett letters, regulatory docs, licensed content

### Agent integration

| Agent | Uses RAG? |
|-------|-----------|
| **Principles Analyst** (new) | Yes — primary consumer |
| Analysis Agent | Optional — when user asks “Graham lens” |
| Manager Agent | Delegates to Principles Analyst when needed |

**Does not replace Layer 4** — cites principles alongside signal facts.

---

## 11. Layer 7 — AI Orchestration (Planned)

**Status: SPECCED** — [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md)

This is the **first** AI implementation path (single-agent + skills, streaming UI).

```mermaid
flowchart TB
  UI[Intelligence page / chat panel] -->|SSE| Chat[/api/ai/chat]
  Chat --> Ctx[Context Builder\nintent · portfolio · events]
  Ctx --> Reason[Reasoning Service\nstructured sections]
  Reason --> Skills[Skills Layer\n10 read-only tools]
  Skills --> L5[Layer 5 services]
  Reason --> LLM[LLM Provider Adapter]
  LLM --> Ollama[Ollama local]
  LLM --> Cloud[Groq · DeepSeek · OpenAI]
  Reason --> RAG[RAG optional]
  RAG --> L6[Knowledge base]
```

### Three UI zones (Intelligence page)

| Zone | Behavior | Status |
|------|----------|--------|
| **Zone 1** | AI Live Dashboard — selects 3–6 live panels | SPECCED |
| **Zone 2** | Structured analysis chat + embedded React components | SPECCED |
| **Zone 3** | Scenario mode — multi-stock comparison cards | SPECCED |

### LLM strategy

| Use case | Model tier | Doc |
|----------|------------|-----|
| Fast summaries, alerts | Groq Llama 8B (free tier) | [`AI_Vision.md`](AI_Vision.md) |
| Deep analysis, manager | DeepSeek V3 | [`AI_Vision.md`](AI_Vision.md) |
| Local dev / privacy | Ollama | [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §19 |
| Fine-tuned domain model | Year 2+ | [`AI_Vision.md`](AI_Vision.md) Phase 4 |

---

## 12. Layer 8 — Multi-Agent / CrewAI (Planned)

**Status: PLANNED** — [`CREWAI.md`](CREWAI.md)

Sits **on top of** Layer 7 — replaces manual if/else routing with agent crews.

```mermaid
flowchart TB
  User[Natural language query] --> Mgr[Manager Agent\nAI Director]
  Mgr --> A1[Analysis Agent]
  Mgr --> A2[Risk Agent]
  Mgr --> A3[Dashboard Agent]
  Mgr --> A4[Principles Agent + RAG]
  Mgr --> A5[Screener · Thesis · Scenario · Backtest explain]
  A1 & A2 & A3 & A4 --> Tools[crewai @tool wrappers]
  Tools --> Skills[Same as Layer 7 skills]
```

### Execution patterns

| Pattern | When | Example |
|---------|------|---------|
| Sequential | Deep dive | Analysis → Risk → Format |
| Parallel | Dashboard load | Dashboard + Alerts simultaneously |
| Hierarchical | Open-ended chat | Manager delegates dynamically |

### Rollout order (from CREWAI.md)

1. **2A** — One agent + one tool (prove DB bridge)
2. **2B** — Two-agent sequential crew
3. **2C** — Per-page crews (no manager yet)
4. **3** — Manager hierarchical crew (AI panel)
5. **4** — Hypothesis agent for adaptive loop

**Cost:** CrewAI framework is free; pay only for LLM tokens.

---

## 13. Layer 9 — Adaptive Loop (Future)

**Status: FUTURE** — [`AI_Vision.md`](AI_Vision.md) §4, Phase 3+

Self-improving system — model **proposes**, Python **validates**, human **approves**.

```mermaid
flowchart LR
  Snap[signal_snapshots\n90 days] --> Perf[Performance analysis\nPython + LLM read]
  Perf --> Hyp[Hypothesis Agent\nsuggest weight changes]
  Hyp --> BT[Backtest service\npandas — deterministic]
  BT --> UI[Approval UI]
  UI -->|approved| Params[Update config / DB weights]
  Params --> L4[Signal engine uses new weights]
  UI -->|rejected| Log[Audit log]
```

| Step | Technology | Autonomous? |
|------|------------|-------------|
| Track signals | DB job | Yes |
| Analyze drift | LLM + SQL | Yes |
| Suggest formula change | LLM | Yes |
| Backtest | Python | Yes |
| Apply change | Config write | **No — human only** |
| Retrain model | Colab / RunPod | Quarterly, Phase 4+ |

---

## 14. End-to-End Request Flows

### Flow A — Today: User opens Watchlist (no AI)

```
Browser → GET /api/portfolio/watchlist/metrics
       → portfolio service
       → momentum.py + institutional + delivery
       → SQLite reads
       → JSON → React table
```

**Layers touched:** 0 → 1 → 5 → 4 → 3

---

### Flow B — Phase 2: User asks “Explain RELIANCE signals”

```
Browser → POST /api/ai/chat (SSE)
       → Context builder (stock=RELIANCE, intent=analysis)
       → Reasoning service
       → Skills: get_stock_signals, get_delivery_analytics
       → Layer 4/5 (deterministic numbers)
       → LLM streams structured sections
       → Frontend AIMessageRenderer embeds live components
```

**Layers touched:** 0 → 1 → 7 → 5 → 4 → 3 → LLM

---

### Flow C — Phase 2+: Same question with investing principles

```
… Flow B …
       → RAG: retrieve top-k principle chunks
       → Prompt = signals JSON + retrieved excerpts
       → LLM: "NMS 72 (Strong). Margin-of-safety lens: …"
```

**Layers touched:** + 6 (Knowledge/RAG)

---

### Flow D — Phase 3: User asks anything in AI panel (Manager)

```
Browser → POST /api/ai/query
       → CrewAI Manager (hierarchical)
       → Delegates Analysis + Risk + Principles agents
       → Each agent calls @tool → skills → services
       → Manager synthesizes one response
```

**Layers touched:** 0 → 1 → 8 → 7 → 5 → 4 → (6 optional) → LLM

---

### Flow E — Future: Quarterly formula review

```
Cron → read signal_snapshots
    → Hypothesis crew suggests new institutional weight
    → backtest_weights.py runs both versions
    → UI shows diff + backtest chart
    → User approves
    → momentum.py config updated
```

**Layers touched:** 9 → 4 → 3 → 0

---

## 15. Phase Map — What Ships When

Aligned with [`EXECUTION_PLAN.md`](EXECUTION_PLAN.md).

| Phase | Name | Layers primarily affected | Gate |
|-------|------|---------------------------|------|
| **1** | Signal engine validation | 2, 3, 4, 5, 0 | §12.4 backtest, §12.5 sector rank, §12.6 regime |
| **2** | AI foundation | 7, 0 (`/intelligence`), 3 (AI tables) | Ollama chat, 10 skills, 3 zones, signal claims |
| **2+** | Knowledge + CrewAI (parallel tracks) | 6, 8 | Optional — not blocking Phase 3 gate |
| **3** | Intelligence experience | 7 (proactive, briefing, feedback) | Phase 2 gate |
| **3+** | Adaptive loop begins | 9, 8 (hypothesis agent) | 6+ months `signal_snapshots` |
| **4** | Production & scale | 1, 3 (Postgres?), ops | Phase 3 gate |
| **5** | Fine-tuned domain model | LLM weights | Labeled history from 3+ |

### What you are building **right now**

```
[████████░░] Layer 4 — Signal engine (Phase 1 in progress)
[████████░░] Layer 0/1/5 — App shell working
[░░░░░░░░░░] Layer 6 — Knowledge / RAG
[░░░░░░░░░░] Layer 7 — AI core
[░░░░░░░░░░] Layer 8 — CrewAI
[░░░░░░░░░░] Layer 9 — Adaptive loop
```

---

## 16. Document Index

| Document | What it covers |
|----------|----------------|
| **This file** | Whole-system map, layers, flows, status |
| [`EXECUTION_PLAN.md`](EXECUTION_PLAN.md) | Phases, gates, task order |
| [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) | All signal formulas (Layer 4 truth) |
| [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) | Layer 7 detail — skills, streaming, UI zones |
| [`CREWAI.md`](CREWAI.md) | Layer 8 — agents, manager, wiring |
| [`AI_Vision.md`](AI_Vision.md) | Strategy — cloud vs local, adaptive loop, fine-tuning |
| [`PROJECT.md`](PROJECT.md) | Product scope, inspired features backlog |
| `new ideas/` | Experimental ideas (not canonical) — includes [`Knowledge_Base_RAG.md`](../new%20ideas/Knowledge_Base_RAG.md) |

---

## 17. Where to Make Changes — Quick Guide

| If you are changing… | Touch these layers | Primary doc |
|---------------------|-------------------|---------------|
| A KPI formula or weight | 4 only | `KPI_CALCULATIONS.md` |
| How scores are fetched in UI | 5, 1, 0 | — |
| New data source (e.g. news) | 2, 3, maybe 4 | KPI §12.7 |
| Chat / intelligence UI | 0, 7 | `AI_ARCHITECTURE.md` |
| Agent roles / manager routing | 8 | `CREWAI.md` |
| Book principles / RAG | 6 | [`new ideas/Knowledge_Base_RAG.md`](../new%20ideas/Knowledge_Base_RAG.md) |
| Formula auto-tuning | 9, 4 | `AI_Vision.md` |
| Sequencing / priorities | — | `EXECUTION_PLAN.md` |

**Before starting Phase 2 AI work:** confirm Phase 1 gate items in `EXECUTION_PLAN.md` are checked.

**Start now (Phase 1):** create `signal_snapshots` and write on every momentum run — feeds Layer 9 and AI outcome tracking later.

---

*Last updated: 2026-05-28*
