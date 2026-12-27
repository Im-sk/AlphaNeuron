# AlphaNeuron — Execution Plan

> **This is the master sequencing document. It is a living guide, not a fixed timeline.**
>
> The phases and gates describe the intended order — not a deadline or a contract.
> Real projects get interrupted by hardware issues, budget constraints, priority
> changes, and life. When that happens, come back to this document, read the current
> state, and ask: "Given where I am now, what is the best next step?" The answer
> may differ from the original plan — that is fine. Update this document to reflect
> the new reality and keep moving.
>
> **How to use this document:**
> - Return after any break → read this first, then the relevant spec file
> - Starting fresh on a new machine → read this + [`PROJECT.md`](PROJECT.md) + README
> - Something went differently than planned → read the [If Things Go Differently](#if-things-go-differently) section
> - A gate item is completed → mark it `[x]` and append a dated note
> - A priority decision changes → update the relevant phase + append to the [Decision Log](#decision-log)
>
> **The wiki is the memory.** Every design decision, architectural choice, and
> sequencing rationale is documented here. Any AI agent or developer who reads
> these four files knows exactly what was built, why it was designed this way,
> and what comes next — regardless of which conversation, session, or machine
> they are working from.

---

## North Star

> AlphaNeuron is an AI-native institutional-grade stock analytics and investment
> intelligence platform for serious Indian retail investors — built on proprietary
> signal engines, with an AI layer that reads those signals and surfaces insights
> a human analyst would otherwise miss.

The AI is only as good as the signals. The signals are only useful if the data
behind them is reliable. **Build in that order — data → signals → AI.**

---

## Phase Overview

| Phase | Name | Status | Gate to next phase |
|---|---|---|---|
| **1** | Signal Engine — Validate the Foundation | In progress (all 3 gate items still open — see status notes below) | All 3 gate items checked |
| **2** | AI Foundation — Intelligence Layer | Not started | All 4 gate items checked |
| **3** | Intelligence Experience — Full Workbench | Not started | Phase 2 gate cleared |
| **4** | Production & Scale | Not started | Phase 3 gate cleared |

**Never start a phase until the previous phase's gate is fully cleared.**

> **Status note 2026-12-25:** the build moved ahead of this plan — much of Phase 2/3 *scaffolding* exists (LLM provider layer, Telegram alerts with an optional AI summary, earnings thesis tracker) while the Phase 1 gate is still open. The AI *Intelligence page / chat / skills layer* (Phase 2 gate items below) is **not** built. `SIMPLIFICATION_AUDIT.md` recommends pausing big new features; current open work lives in [`kpi-backlog.canvas.tsx`](kpi-backlog.canvas.tsx).
This is the rule that prevents scope creep and half-built features.

---

## Phase 1 — Signal Engine: Validate the Foundation

**What this phase is:** Complete and validate the analytics engine that the AI
will read from. The AI's entire credibility depends on this layer being correct.

**Detailed specs:** [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12

**Do NOT begin Phase 2 until all three gate items below are checked.**

### Phase 1 Gate — must all be `[x]` before Phase 2 starts

```
[ ] §12.4 — Historical institutional backtest complete
    Validates that the 40% institutional weight in the composite score is correct.
    If this weight is wrong, every AI accumulation signal will be unreliable.
    File: backend/scripts/backtest_balanced_weights.py
    Done when: backtest confirms or adjusts the institutional weight with evidence.
    STATUS 2026-12-25: script built and run — verdict INCONCLUSIVE (paired delta -0.0133, NW t -1.58; 31 dates /
    11 independent). 40% kept. Needs filing dates, delisted names, a longer panel before it can close.

[ ] §12.5 — Sector relative ranking working reliably
    The rank_sector function must produce meaningful, non-trivial sector-relative
    scores. Currently often a no-op. Done when: sector scores visibly differentiate
    within-sector stocks and a manual spot-check confirms the ranking is sensible.
    STATUS 2026-12-25: sector_ranking.py / sector_rotation.py built; sector tags cover only ~37% of OHLCV symbols,
    so the spot-check is not closed.

[ ] §12.6 — Live regime detector live
    Static composite weights must be replaced with breadth-driven dynamic weights.
    Done when: the regime signal (bull/bear/sideways) updates automatically based
    on market breadth, and the momentum engine uses it to adjust scoring weights.
    STATUS 2026-12-25: regime_detector.py built (advisory); the weights toggle exists in momentum.py but is OFF by
    default (MOMENTUM_REGIME_WEIGHTS=false) pending a walk-forward backtest.
```

### Phase 1 remaining tasks (not gates — can be completed in any order)

These improve signal quality but do not block Phase 2.

| Task | Spec | Status | Notes |
|---|---|---|---|
| NSE XBRL parser Stage 2 — numeric shareholding | KPI §12.2 | Partial | NSE XBRL is the primary source, Screener the fallback; Tickertape/JSON adapters removed 2026-12-18 |
| BSE PDF parser — shareholding | KPI §12.3 | Removed | Removed 2026-12-18 (BSE API blocks it); do not revive |
| KPI Baskets on Analyze tab | KPI §12.8 | Shipped | `basket_service.py`, `KpiBasketPanel.tsx` |
| Canon library score | KPI §12.9 | Shipped (deterministic) | `canon_score.py`; LLM/RAG layer not built |
| Position and exit planner | KPI §12.10 | Shipped | `position_ranges.py`, `exit_logic.py`, `PositionExitPlanner.tsx` |
| News / sentiment integration | KPI §12.7 | Specced only | Still no sentiment column or news feed |
| Realized P&L & lifetime return | KPI §12.11 | Shipped | Tradebook import, FIFO (intraday-first), realized P&L + tax report; see track below |
| Fundamental stock score | KPI §12.12 | Shipped | `fundamental_score.py` (v1 + v2) |
| AI Rerating Intelligence (NMS, Phase, EGR, FRGS, Risk) | KPI §12.13 | Shipped (v1, deterministic) | `rerating_service.py`; MCS is a stub (50); similarity is peer-based only |

### Portfolio Report track — realized P&L (no AI dependency)

**What this is:** Advanced buy/sell and ROI tracking for users who sell and reinvest.
**Where it ships:** **`/portfolio` → Report** dropdown only ([`WatchlistSectionNav`](../frontend/src/components/WatchlistSectionNav.tsx), [`PortfolioReportPanels`](../frontend/src/components/PortfolioReportPanels.tsx)). Holdings KPI strip may show Realized / Total return once backend exists; full UX stays under Report.

**Status 2026-12-25:** steps 1–3 are built (`tradebook.py`, `routers/realized_pnl.py`, `RealizedPnlReport.tsx`, `tax_report.py`); steps 4–6 were not individually re-checked.

**Prerequisites:** `trades` table (exists); Zerodha tradebook CSV import (built).

**Recommended order**

| Step | Task | Spec | Done when |
|------|------|------|-----------|
| 1 | Tradebook CSV import + dedupe | KPI §12.11 | User can upload Console export; rows in `trades` |
| 2 | FIFO realized P&L service + APIs | KPI §12.11 | `pnl-breakdown` returns realized + unrealized + total |
| 3 | Report sub-page **Realized P&L** (`realized-pnl`) | KPI §12.11 | Ledger + closed trades visible on Portfolio → Report |
| 4 | Report **Performance** + **Summary** cards | KPI §12.11 | Placeholders replaced; charts for cumulative realized |
| 5 | Portfolio KPI strip (optional) | KPI §12.11 | Realized P&L card next to Unrealized |
| 6 | Home lifetime return (optional) | KPI §12.11 | Single KPI on Summary, same API |

**Note:** Kite Connect exposes **today’s** trades only; historical sells require CSV backfill or daily sync accumulation going forward.

### Phase 1 Inspired Features — build alongside signal work, no AI needed

These five features from the Inspired Features Backlog (`PROJECT.md §15`) have zero
AI dependency and can be built any time during Phase 1 alongside the signal gate work.
They make the dashboard meaningfully better before the AI layer ships.

| Feature | What to build | Notes |
|---|---|---|
| **Signal history timeline** ✅ built (`signal_timeline.py`) | Chart of KPI scores over time per stock | `momentum_score_history` table already populated — frontend chart only |
| **"What changed since yesterday?" delta view** ✅ built (`whats_changed.py`, `DailyDeltaPanel.tsx`, `WhatsChangedPanel.tsx`) | Daily diff of score changes vs. previous session snapshot | Backend: compare today vs. yesterday scores; frontend: delta column or dedicated view |
| **Relative strength heatmap** ✅ built (`RelativeStrengthHeatmap.tsx`) | Color-coded grid of watchlist stocks by signal strength | Pure frontend — renders existing watchlist KPI data |
| **Personal annotation layer** ✅ built differently (a `note` column on watchlist items, `NoteEditorModal.tsx`; no `stock_annotations` table) | Add/edit notes per stock; stored in `stock_annotations` table | Simple new table + text input on watchlist row |
| **Signal change alerts** ✅ built (`signal_alerts.py`, `AlertsBell.tsx`) | Notify when a score crosses a threshold or signal flips state | Backend: post-refresh comparison job; no LLM needed |

### Do right now — even before Phase 1 is complete

> **Start storing signal snapshots today.**
>
> Every time the momentum engine runs, save a timestamped snapshot of each stock's
> scores to the database. This becomes retroactive training data for the AI's
> Signal Outcome Tracking feature (§21.2 in `wiki/AI_ARCHITECTURE.md`).
>
> If you wait until Phase 2 to start recording, the Signal Track Record panel
> will have zero history on launch day. Starting now gives you 60–90 days of
> signal history by the time the AI ships. That is the single most trust-building
> feature in the entire AI design — start accumulating data for it now.
>
> **Status 2026-12-25:** no `signal_snapshots` table was created; `momentum_score_history` (every score refresh) and `recommendation_log` serve this purpose, and `signal_timeline.py` reads them. A dedicated outcome-tracking layer (§21.2) is still open.
>
> Original proposal — table to create: `signal_snapshots(symbol, date, momentum_score, trend_score,
> institutional_score, delivery_score, upside_potential, decision_signal,
> composite_rank, confidence, over_extended)`

---

## Phase 2 — AI Foundation: Intelligence Layer

**What this phase is:** Build the AI core on top of the validated signal engine.
The Intelligence page (`/intelligence`) ships at the end of this phase — with
Zone 1 (AI Live Dashboard), Zone 2 (structured analysis chat), and Zone 3
(Scenario Mode).

**Detailed specs:** [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §4–§16

**Prerequisites: Phase 1 gate fully cleared.**

### Phase 2 Gate — must all be `[x]` before Phase 3 starts

```
[ ] LLM provider layer working with Ollama
    OllamaProvider streaming correctly. Health check endpoint live.
    Model: deepseek-r1:8b (or best available).
    Done when: /api/ai/chat returns a streaming response for a test prompt.

[ ] Skills layer connected to existing engine
    All 10 skills (get_portfolio_summary, get_watchlist_metrics, get_stock_signals,
    get_delivery_analytics, get_institutional_score, get_top_stocks,
    get_portfolio_alerts, explain_score, screen_watchlist, get_upcoming_events)
    returning correct structured data.
    Done when: each skill can be called in isolation and returns verified data.

[ ] Intelligence page live with all three zones
    Zone 1 (AI Live Dashboard) showing panels.
    Zone 2 (structured analysis chat) streaming responses with embedded components.
    Zone 3 (Scenario Mode) triggered by investment idea prompts.
    Done when: end-to-end flow works — ask a question, get a structured response
    with at least one live component rendered inline.

[ ] Signal Outcome Tracking live (§21.2)
    ai_signal_claims table exists and is being populated.
    Weekly evaluation job scheduled.
    SignalTrackRecord component exists (even if it shows "No data yet").
    Done when: claims are being stored and the panel is visible on the page.
```

### Phase 2 tasks (in recommended order)

| # | Task | Spec | Notes |
|---|---|---|---|
| 1 | DB tables: ai_conversations, ai_messages, ai_insights, ai_signal_claims | AI §15 | Add to models.py |
| 2 | LLM provider adapter + OllamaProvider | AI §9 | Protocol + factory + streaming |
| 3 | Skills layer (10 skills) | AI §8 | Read-only, maps to existing services |
| 4 | Context Builder | AI §11 | Intent detection + system prompt + event injection |
| 5 | Reasoning Service | AI §12 | Streaming, token budget, structured sections |
| 6 | AI Router (`/api/ai/chat`, `/api/ai/live-dashboard`, `/api/ai/insights`) | AI §13 | SSE mixed stream |
| 7 | Register router + Ollama health check in main.py | — | Startup check |
| 8 | Intelligence page layout (`IntelligencePage.tsx`) | AI §4 | Three zones, conversation list drawer |
| 9 | Rich Message Renderer (`AIMessageRenderer.tsx`) | AI §5 | Parses mixed SSE stream |
| 10 | Component palette registry + first 3 components | AI §6 | MomentumCard, WatchlistLeaderboard, SignalComparisonTable |
| 11 | Remaining 7 palette components | AI §6 | DeliveryChart, InstitutionalTrendChart, PortfolioSnapshot, PortfolioAllocationPie, MarketMoodCard, UpsidePotentialCard, DeliveryHeatmap |
| 12 | AI Live Dashboard backend (`GET /api/ai/live-dashboard`) | AI §7 | Caching, fallback, selection prompt |
| 13 | Signal Outcome Tracking (claim creation + weekly eval job) | AI §21.2 | Must be live before any user demo |
| 14 | Event Calendar feed (NSE/BSE CSV → corporate_events table) | AI §21.3 | Required for credible signal context |
| 15 | Nav link to `/intelligence` | Frontend | Add to main nav bar |
| 16 | .env.example updated with all LLM_* and AI_* keys | — | Documented with defaults |

### Phase 2 Inspired Features — build alongside AI tasks, needs skills layer

These three features from the Inspired Features Backlog (`PROJECT.md §15`) require
the AI skills layer to be working. Build them after task #3 (skills layer) is done.

| Feature | What to build | Notes |
|---|---|---|
| **30-second summary card** | AI generates one paragraph per stock: signal, risk, opportunity | New skill + `SummaryCard` palette component; triggered from watchlist "Ask AI" button |
| **Conviction score** | Surface how many independent signals agree for a stock | Computed in Reasoning Service from skill outputs; shown as badge on MomentumCard |
| **"Stocks like this" peer comparison** | Given one stock, find 3–5 watchlist stocks with similar signal profiles | New `find_peers` skill + `PeerComparisonTable` palette component |

---

## Phase 3 — Intelligence Experience: Full Workbench

**What this phase is:** The six experience enhancements that differentiate
AlphaNeuron from a basic AI chatbot. Phase 2 is functional. Phase 3 makes it
something worth recommending.

**Detailed specs:** [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §22

**Prerequisites: Phase 2 gate fully cleared.**

### Phase 3 tasks

| Task | Spec | Priority | Notes |
|---|---|---|---|
| Morning Briefing format for Zone 1 | AI §22.1 | High | Replaces plain panel grid with narrative + panels |
| Save Scenario + track over time | AI §22.2 | High | "Track this" button on Scenario Mode; ai_tracked_scenarios table; weekly perf job |
| Expert Mode / Standard Mode toggle | AI §22.3 | Medium | prompt-level behaviour; preference in localStorage |
| AI Feedback Loop on insight cards | AI §22.4 | Medium | thumbs up/down; ai_feedback table; pattern weight adjustment |
| Selection Transparency ("Why this?") | AI §22.5 | Medium | trace field in SSE stream; expandable on frontend |
| Confidence-Tiered Response System | AI §22.6 | Medium | 4 tiers; changes response depth and visual treatment |
| Proactive Insight Engine (background AI job) | AI §14 | High | Pattern detector + insight writer + APScheduler job |
| Insight Cards on home dashboard | AI §14 | High | Feeds from ai_insights; polling; click → /intelligence |
| Ask AI button on watchlist rows | AI §4 | Lower | Hover brain icon → /intelligence with pre-filled prompt |

### Phase 3 Inspired Features — build alongside experience enhancements

This feature from the Inspired Features Backlog requires the regime detector
(Phase 1 §12.6) and a stable AI layer (Phase 2) to be meaningful.

| Feature | What to build | Notes |
|---|---|---|
| **Sector rotation dashboard** | Rolling 5/10/20 session momentum by sector; which sectors gaining vs. losing | Needs §12.6 regime detector live + AI narrative layer to explain rotation in context |

### Research intelligence track (recommended build order)

**Spec:** [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §23 — Research & Filings Intelligence.

Build and test in this order (smallest new surface first, then PDF/schema complexity, then multi-source valuation):

1. **Earnings thesis tracker & guidance engine** (§23.3) — structured actuals vs guidance, deterministic R/Y/G, DMAs from existing `ohlcv_daily`; best harness for end-to-end tests.
2. **Intelligent order book & filing parser** (§23.1) — PDF pipeline, schema-validated JSON, mandatory `parsing_profile` (`order_book_strict` vs `filings_exploratory`) and UI badges.
3. **Valuation & scenario agent** (§23.2) — facts vs assumptions, transcripts and external data; most moving parts.

**Telegram alerts** (§23.4): ship after a minimal thesis-alert MVP from §23.3 — server-side only; env vars documented in §23.4; tokens never reach the browser.

---

## Phase 4 — Production & Scale

**What this phase is:** Multi-user, cloud deploy, cloud LLM, hardening.
Do not start until Phase 3 is stable and you are ready for users beyond yourself.

**Detailed specs:** [`PROJECT.md`](PROJECT.md) §2 Phase 3 and [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §16

### Phase 4 tasks

| Task | Notes |
|---|---|
| Multi-user auth (Phase 3 in PROJECT.md) | Per-user data isolation, proper session management |
| Cloud LLM migration | Change LLM_PROVIDER in .env — zero code change required (by design) |
| Data consent notice for cloud provider | Banner on first cloud use — portfolio data leaves device |
| Rate limiting on /api/ai/chat | slowapi, max 20 req/min |
| Conversation persistence across sessions | Full multi-turn history resumable |
| User feedback accuracy report | Admin endpoint: thumbs-up rate per pattern type |
| Postgres + Alembic migration | Replace SQLite for multi-user scale |
| Cloud deploy: Fly.io / Railway + Vercel | Backend + frontend |
| Alert system | Price, P&L, allocation drift alerts |
| Mobile-friendly UI | India is mobile-first |
| Tax reports (STCG / LTCG) | Phase 3 in PROJECT.md; builds on KPI §12.11 trade ledger |
| Multi-broker support (CDSL CAS import) | Broker-agnostic — 5× TAM increase |

---

## Cross-Cutting Rules

These apply at all times, in all phases. Any agent or developer working on this
project must read and follow these before making any change.

### 1. Signal engine first, AI never
Never build an AI feature that requires a signal not yet validated by the existing
engine. The AI inherits signal quality — it cannot compensate for bad data.

### 2. AI is additive, never load-bearing
Every dashboard page must work fully if the AI layer is unavailable (Ollama offline,
cloud API down, LLM returning errors). The AI is an enhancement. It is never
the only path to a feature.

### 3. No investment advice
Every AI output is framed as observation, not recommendation. The line:
"This stock shows characteristics consistent with accumulation" — not "Buy this."
Violating this is a legal risk, not just a design preference.

### 4. Confidence and freshness always surfaced
If data is stale, low-confidence, or missing, the AI must say so. Never present
unreliable data as fact. This rule applies to both the rules engine and the AI layer.

### 5. Document in the same commit
Every time a feature ships: update `wiki/KPI_CALCULATIONS.md` if signal-related,
update `wiki/AI_ARCHITECTURE.md` if AI-related, update the status column in this
document, and append to the Decision Log below.

### 6. Update this document first when priorities shift
If something changes the sequencing — a new insight about the signal engine,
a new AI capability, a shift in what matters — update this document before
writing any code. The Execution Plan is the source of truth for sequencing.

---

## If Things Go Differently

This section covers the most likely disruptions and the best path forward for each.
When something goes off-plan, read the relevant scenario here before deciding what to do.

---

### Scenario: Moving to a new machine

**What to do:**

1. Copy the entire project folder to the new machine (or clone from git if it is tracked).
2. On the new machine, follow the setup in `README.md` (at project root).
3. Key things that do NOT transfer automatically and need manual setup:
   - `backend/.env` — contains `APP_AUTH_PASSWORD`, `AUTH_JWT_SECRET`, `KITE_API_KEY`, `KITE_API_SECRET`. Recreate this file on the new machine. Never commit it.
   - `backend/data/portfolio.db` — your SQLite database with all holdings, snapshots, momentum history. Copy this file manually to `backend/data/` on the new machine. If it is lost, you lose history but not functionality (the app will rebuild data on next Kite sync and momentum refresh).
   - Zerodha Kite OAuth tokens — these expire. After moving, you will need to re-authenticate via the Kite button in the app header.
4. For the AI layer (Phase 2 onwards): install Ollama on the new machine and pull the model (`ollama pull deepseek-r1:8b`). No other AI setup needed.
5. Frontend `node_modules` — do not copy. Run `npm install` (or use `npm_config_userconfig=./.npmrc npm install` if on a corporate machine with npm auth issues).

**Read first on the new machine:** This file → [`PROJECT.md`](PROJECT.md) → the spec file most relevant to what you were working on.

---

### Scenario: Phase 1 gate takes longer than expected

**Situation:** §12.4 / §12.5 / §12.6 are harder to implement or validate than anticipated.

**Best path:**
- Do not start the AI layer. The gate exists for a reason — bad signals fed to the AI create confident-sounding wrong outputs that destroy trust faster than no AI at all.
- While Phase 1 gate is blocked, useful parallel work exists:
  - Start storing signal snapshots immediately (the "Do right now" item in Phase 1) — this accumulates AI track record data regardless of AI build status.
  - Build the component palette (frontend-only work, no AI dependency): `MomentumCard`, `WatchlistLeaderboard`, `SignalComparisonTable` — these will be used both standalone and by the AI layer.
  - Design and build the `IntelligencePage.tsx` shell (routing, layout, empty states) without connecting it to any AI backend yet.
- When gate items are eventually cleared, AI backend connects to work that is already done on the frontend.

---

### Scenario: Ollama / local AI is too slow or unavailable

**Situation:** Local machine does not have enough RAM for DeepSeek-R1:8b, or Ollama is unreliable.

**Best path:**
- Try a smaller model first: `llama3.2:3b` needs only ~2.5 GB RAM and is significantly faster. Change `LLM_MODEL=llama3.2:3b` in `.env` — zero code change.
- If local is genuinely unusable, skip directly to a cloud provider. The architecture was designed for this:
  ```
  LLM_PROVIDER=openai
  LLM_MODEL=gpt-4o-mini
  OPENAI_API_KEY=sk-...
  ```
  `gpt-4o-mini` costs roughly ₹0.05–0.15 per chat turn — affordable for personal use.
- Groq offers free-tier fast inference: `LLM_PROVIDER=groq`, `LLM_MODEL=llama-3.3-70b-versatile`, `GROQ_API_KEY=...` — good option for testing without cost.
- **Privacy note:** when using cloud providers, your watchlist signals and portfolio context are sent to the provider. Acceptable for personal use; flag this if the product ever opens to other users.

---

### Scenario: Budget is tight — cannot afford cloud APIs

**Situation:** Cloud LLM costs are not feasible right now.

**Best path:**
- Stay on Ollama with the smallest viable model (`llama3.2:3b` or `qwen2.5:3b`).
- The AI features that work well even with a smaller local model: structured analysis chat, scenario mode, NL screener, morning briefing. These are prompt-heavy, not reasoning-heavy.
- The AI features that need a stronger model: complex multi-stock correlations, nuanced signal explanations with sub-component reasoning. Defer these.
- The dashboard, watchlist, portfolio, and all non-AI features have zero dependency on any LLM and cost nothing to run.

---

### Scenario: A different feature becomes more urgent than the current plan

**Situation:** Something external (market event, user request, new idea) makes a different feature more important than what the plan says to build next.

**Best path:**
- First, check whether it violates the Phase 1 gate. If it requires the AI layer and the gate is not cleared, the gate rule stands.
- If it is a signal engine feature (new KPI, delivery improvement, sector analytics) — it fits inside Phase 1. Build it and update the §12.1 status table in [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md).
- If it is an AI feature but the gate is cleared — build it and update the Phase 2 task list here.
- If it is genuinely more important than the current plan — update this document's Decision Log with the rationale, adjust the phase ordering, and proceed. The plan serves you, not the other way around.

---

### Scenario: Picking up after a long break (weeks or months)

**What to do, in order:**

1. Read this file top to bottom — check which gate items are `[x]` and which are `[ ]`.
2. Read the Decision Log at the bottom — understand any sequencing changes made since the original plan.
3. Read the spec file most relevant to your current phase (`KPI_CALCULATIONS.md` for Phase 1, `AI_ARCHITECTURE.md` for Phase 2+).
4. Start the backend and frontend and verify everything still runs. If the DB schema changed since last session, you may need to delete `backend/data/portfolio.db` and let it rebuild (you will lose history snapshots but not the app logic).
5. Look at the most recent `git log` entries to understand what was last built.
6. Then ask: "Given the current gate status, what is the highest-value next task?" — proceed from there.

---

## Cross-Cutting Rules

*Append a dated entry whenever a sequencing decision is made or changed.
This is how future-you (or a future agent) understands why things are ordered
the way they are.*

### Decision Log

| Date | Decision | Rationale |
|---|---|---|
| 2026-05-16 | Phase 1 must complete §12.4, §12.5, §12.6 before Phase 2 begins | AI's signal-reading accuracy depends on the institutional weight being validated (§12.4), sector ranking being non-trivial (§12.5), and regime context being live (§12.6). All other §12 items are enrichments, not blockers. |
| 2026-05-16 | Signal snapshots to be stored starting Phase 1, not Phase 2 | Signal Outcome Tracking (§21.2) needs historical data to show accuracy. Starting snapshot storage during Phase 1 gives 60–90 days of history by the time the AI launches — the most trust-building feature in the product. |
| 2026-05-16 | Event Calendar (§21.3) and NL Screener (§21.1) required before any user beyond the owner | Both are dealbreakers for credibility. AI signals without event context are potentially misleading. NL screener is required for the AI to feel integrated rather than bolted on. Both moved into Phase 2 required tasks. |
| 2026-05-16 | Intelligence page is a full page (/intelligence), not a sidebar | A sidebar chat cannot render the three-zone layout (Live Dashboard + Analysis Chat + Scenario Mode). Full-page design is required for the product vision. |
| 2026-05-16 | LLM starts with Ollama (local), switches to cloud via .env only | Privacy-first by default. All provider implementations built to one Protocol so switching is zero-code. Cloud switch happens at Phase 4 or when user demand justifies the cost. |
