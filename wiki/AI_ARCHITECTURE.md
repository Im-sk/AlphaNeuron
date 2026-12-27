# AlphaNeuron — AI Architecture Reference

> This document is the single source of truth for the AI layer of AlphaNeuron.
> It covers the design philosophy, system architecture, component specifications,
> implementation phases, and operational guidelines for every AI-related capability
> in the platform — current and planned.
>
> **Maintenance rule:** when any AI component ships, update this document in the
> same change. Append a dated entry to the [Changelog](#changelog) at the bottom.
>
> **Status snapshot (2026-12-25) — what exists vs what is still design only.**
> **Built:** provider-agnostic LLM layer (`backend/app/services/llm/`, NaraRouter default, `/api/ai/providers` + `/api/ai/test`);
> optional one-paragraph AI summary in the Telegram scanner digest (`TELEGRAM_LLM_SUMMARIES_ENABLED`, NaraRouter only, never blocks a send);
> deterministic AI-Rerating KPIs (§2.1 / KPI §12.13); earnings thesis tracker (§23.3); Telegram alerts (§23.4).
> **Not built (design only):** the Intelligence page / AI Workbench, chat router (`/api/ai/chat`), the skills layer / context builder /
> reasoning service, the `ai_*` tables, NL screener, signal-outcome tracking (`ai_signal_claims`), event calendar table, order-book parser,
> valuation agent, RAG / knowledge base, CrewAI. Sections below describe these as designed; treat anything not listed as *Built* as a plan.
> Open work is tracked in [`kpi-backlog.canvas.tsx`](kpi-backlog.canvas.tsx).
>
> **Before building anything from this document:** check `[EXECUTION_PLAN.md](EXECUTION_PLAN.md)`
> to confirm the current phase gate is cleared. The AI layer (Phase 2) must not
> start until Phase 1 signal engine gate items are checked.

---

## Table of Contents

Sections are numbered **1–23** in document order; subsection decimals match their parent (e.g. **21.1** under **§21**).

- [1. Vision — Why AI is the Core Engine](#1-vision--why-ai-is-the-core-engine)
- [2. AI Philosophy & Hard Rules](#2-ai-philosophy--hard-rules)
  - [2.1 AI Rerating Intelligence (v1 shipped — KPI §12.13)](#21-ai-rerating-intelligence-v1-shipped--kpi-1213)
- [3. System Architecture Overview](#3-system-architecture-overview)
- [4. AI Workbench Page — The Intelligence Surface](#4-ai-workbench-page--the-intelligence-surface)
- [5. Rich Response Format — Structured Analysis, Not Chatbot Prose](#5-rich-response-format--structured-analysis-not-chatbot-prose)
- [6. Component Palette — AI-Invokable Live Dashboards](#6-component-palette--ai-invokable-live-dashboards)
- [7. AI Live Dashboard — Backend Spec](#7-ai-live-dashboard--backend-spec)
- [8. Skills Layer — The Engine as AI Tools](#8-skills-layer--the-engine-as-ai-tools)
- [9. LLM Provider Layer](#9-llm-provider-layer)
- [10. Tool Registry (Legacy — superseded by Skills Layer §8)](#10-tool-registry-legacy--superseded-by-skills-layer-8)
- [11. Context Builder](#11-context-builder)
- [12. Reasoning Service](#12-reasoning-service)
- [13. Streaming Chat API](#13-streaming-chat-api)
- [14. Proactive Insight Engine](#14-proactive-insight-engine)
- [15. Database Schema — AI Tables](#15-database-schema--ai-tables)
- [16. Frontend Components](#16-frontend-components)
- [17. Configuration Reference](#17-configuration-reference)
- [18. Implementation Phases](#18-implementation-phases)
- [19. Provider Migration Guide (Ollama → Cloud)](#19-provider-migration-guide-ollama--cloud)
- [20. What AI Must Never Do](#20-what-ai-must-never-do)
- [21. Critical Requirements — Features That Cannot Ship Without](#21-critical-requirements--features-that-cannot-ship-without)
  - [21.1 Natural Language Screener](#211-natural-language-screener)
  - [21.2 Signal Outcome Tracking](#212-signal-outcome-tracking)
  - [21.3 Event Calendar Awareness](#213-event-calendar-awareness)
- [22. Intelligence Experience Enhancements](#22-intelligence-experience-enhancements)
  - [22.1 Morning Briefing Format](#221-morning-briefing-format)
  - [22.2 Save Scenario — Track Investment Ideas Over Time](#222-save-scenario--track-investment-ideas-over-time)
  - [22.3 Expert Mode vs. Standard Mode](#223-expert-mode-vs-standard-mode)
  - [22.4 AI Feedback Loop — Personalized Pattern Weighting](#224-ai-feedback-loop--personalized-pattern-weighting)
  - [22.5 Selection Transparency — "Why Did AI Show This?"](#225-selection-transparency--why-did-ai-show-this)
  - [22.6 Confidence-Tiered Response System](#226-confidence-tiered-response-system)
- [23. Research & Filings Intelligence](#23-research--filings-intelligence)
  - [23.1 Intelligent order book & filing parser](#231-intelligent-order-book--filing-parser)
  - [23.2 Valuation & scenario agent](#232-valuation--scenario-agent)
  - [23.3 Earnings thesis tracker & guidance engine](#233-earnings-thesis-tracker--guidance-engine)
  - [23.4 Telegram & external notifications](#234-telegram--external-notifications)
- [Changelog](#changelog)

---

## 1. Vision — Why AI is the Core Engine

AlphaNeuron's current architecture is rules-based:

```
Market Data → Signal Engine → Dashboard → User interprets data manually
```

The AI-native target architecture is:

```
Market Data → Signal Engine → Skills Layer (AI tools)
           → AI Workbench Page → Rich responses: text + live data components
           → Traditional pages always available alongside
```

The critical distinction: **the AI does not replace live data — it orchestrates it.**

A text-only AI response saying "HDFC Bank shows accumulation" is not useful on its
own. People need to *see* live performing data — charts, scores, rankings — not just
read about them. The AlphaNeuron AI Workbench solves this by producing **rich
responses**: the AI streams a mix of explanatory text AND live React components that
pull real data from the existing engine in real time.

When a user asks "Which stocks are showing smart money accumulation?", the response is:

```
[streaming text] "Three stocks in your watchlist show a rare combination
of delivery spike and institutional accumulation divergence..."

[live component → WatchlistLeaderboard rendered with real data]

[streaming text] "HDFC Bank leads this group. Its delivery analytics
over the past week confirm smart money participation..."

[live component → DeliveryChart for HDFCBANK rendered with real data]
```

The AI decides *what* to show and *why*. The existing analytics engine provides
the live data. Neither replaces the other — they work together.

### The existing engine as "skills"

Every analytics capability already built in AlphaNeuron is wrapped as an AI skill
(tool) that the LLM can invoke. This means the AI inherits the full power of the
existing momentum engine, delivery analytics, institutional scoring, and portfolio
intelligence — without any of it needing to be rebuilt.

The skills layer is the bridge between the LLM and the engine.

### The two surfaces


| Surface                                               | Purpose                                                          | Always available?  |
| ----------------------------------------------------- | ---------------------------------------------------------------- | ------------------ |
| **Traditional pages** (Portfolio, Watchlist, Analyze) | Structured, fixed analytics — the reliable tool                  | Yes — unchanged    |
| **AI Workbench page** (`/intelligence`)               | Dynamic, conversational analytics — AI orchestrates what you see | When AI is running |


The traditional pages are the "always on" instrument panel. The AI Workbench is
the intelligence co-pilot that synthesizes, explains, and surfaces insights by
combining live data with reasoning. If Ollama is not running, the traditional pages
still work fully.

### Design intent


| What the AI does                                     | What the AI does NOT do                  |
| ---------------------------------------------------- | ---------------------------------------- |
| Renders live data components inline in conversation  | Generate random stock tips               |
| Explains signal combinations in plain English        | Predict specific price targets           |
| Orchestrates which dashboards to show based on query | Issue direct buy or sell instructions    |
| Correlates delivery + institutional + price signals  | Hallucinate chart data                   |
| Surfaces patterns you would otherwise miss           | Access the internet or external opinions |
| Understands "which of my holdings is weakest?"       | Replace your own investment judgement    |


---

## 2. AI Philosophy & Hard Rules

These rules are non-negotiable. Every AI component must comply.

1. **Signals first, language second.** The AI receives structured, validated signals
   from the existing engine. It never reasons over raw market data or unverified numbers.
2. **Explainability is mandatory.** Every AI output must be traceable to the underlying
   signal data. "HDFC Bank shows accumulation because institutional score is 78/100,
   driven by 4 consecutive quarters of FII buying" — not "HDFC Bank looks strong."
3. **Confidence is always surfaced.** If the underlying data is stale, low-confidence,
   or missing, the AI says so. It never presents uncertain data as fact.
4. **No investment advice.** All outputs are framed as observations, not
   recommendations. The legal boundary is: "This stock shows characteristics that
   historically resemble accumulation" vs. "Buy this stock."
5. **Local-first privacy.** In the default (Ollama) configuration, no portfolio data,
   signal data, or personal financial information ever leaves the user's machine.
   When switching to a cloud provider, the user must explicitly acknowledge this.
6. **Graceful degradation.** If the LLM is unavailable or Ollama is not running,
   the dashboard continues to function normally. The AI layer is additive, not load-bearing.

### 2.1 AI Rerating Intelligence (v1 shipped — KPI §12.13)

> **Status 2026-12-25:** the deterministic KPIs are built (`services/rerating_service.py`; see KPI_CALCULATIONS §12.1). The MCS / transcript NLP part is **not** built — MCS is a fixed stub (50) in NMS.

[`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) **§12.13** adds **NMS, Phase, EGR, FRGS, Risk** and optional **MCS** NLP features. Architecture rule: **all table KPI numbers remain deterministic** in the backend (`momentum.py` or a dedicated rerating service); the LLM is used only for **bounded** tasks (e.g. transcript tone, guidance phrasing) with **short prompts**, **structured JSON outputs**, and **persistent cache** (see §12.13 persistence sketch). Insight cards and chat tools must consume the same **`get_watchlist_metrics`**-style payload so the model **never fabricates** rerating scores.

---

## 3. System Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│  Frontend (React)                                               │
│  ┌──────────────┐  ┌──────────────────┐  ┌──────────────────┐  │
│  │ AI Chat Panel│  │ Insight Cards    │  │ Ask AI button    │  │
│  │ (sidebar)    │  │ (home dashboard) │  │ (watchlist rows) │  │
│  └──────┬───────┘  └────────┬─────────┘  └────────┬─────────┘  │
└─────────┼───────────────────┼─────────────────────┼────────────┘
          │ SSE stream        │ polling              │ pre-filled ctx
          ▼                   ▼                      ▼
┌─────────────────────────────────────────────────────────────────┐
│  Backend (FastAPI)                                              │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  AI Routers  POST /api/ai/chat   GET /api/ai/insights   │   │
│  └────────────────────────┬────────────────────────────────┘   │
│                           ▼                                     │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │  AI Core                                                │   │
│  │  ┌─────────────┐  ┌──────────────┐  ┌───────────────┐  │   │
│  │  │Context      │  │Tool Registry │  │Reasoning      │  │   │
│  │  │Builder      │→ │(8 read-only  │  │Service        │  │   │
│  │  │             │  │ tools)       │  │               │  │   │
│  │  └─────────────┘  └──────┬───────┘  └───────┬───────┘  │   │
│  └──────────────────────────┼───────────────────┼──────────┘   │
│                             │                   │              │
│  ┌──────────────────────────▼───────┐   ┌───────▼───────────┐  │
│  │  Existing Services (unchanged)   │   │  LLM Provider     │  │
│  │  Momentum · Delivery · Portfolio │   │  Adapter          │  │
│  │  Fundamentals · OHLCV            │   │                   │  │
│  └──────────────────────────────────┘   └───────┬───────────┘  │
│                                                 │              │
│  ┌──────────────────────────────────────────────┼───────────┐  │
│  │  Proactive Insight Engine                    │           │  │
│  │  APScheduler job → Pattern Detector →        │           │  │
│  │  Reasoning Service → ai_insights table       │           │  │
│  └──────────────────────────────────────────────┘           │  │
└─────────────────────────────────────────────────────────────────┘
                                  │
          ┌───────────────────────┼─────────────────────┐
          ▼                       ▼                      ▼
   ┌─────────────┐      ┌──────────────────┐   ┌────────────────┐
   │ Ollama      │      │ OpenAI / Anthropic│   │ Groq           │
   │ (default)   │      │ (cloud, Phase C) │   │ (fast, Phase C)│
   │ DeepSeek-R1 │      │                  │   │                │
   └─────────────┘      └──────────────────┘   └────────────────┘
```

**Key principle:** The existing rules-based engine is not replaced or modified.
The AI layer sits above it, reading outputs via the Skills Layer (Tool Registry).

---

## 4. AI Workbench Page — The Intelligence Surface

### Route

`/intelligence` — a dedicated top-level page, accessible from the main navigation.

### What it is

The Intelligence page has three distinct zones that work together. It is not a
chatbot. It is an **AI-powered analytics workbench** — part live dashboard,
part structured analysis engine, part conversational interface.

It is not a replacement for the existing pages. It is the synthesis layer on top:

```
/home          → Portfolio summary dashboard (always on)
/portfolio     → Holdings and P&L (always on)
/watchlist     → KPI scores and rankings (always on)
/analyze       → Basket analytics, position planner (Phase 2)
/intelligence  → AI Workbench — live dashboard + structured analysis + chat
```

---

### Zone 1 — AI Live Dashboard (top, always visible)

This zone is **not driven by chat**. The AI autonomously decides what is most
important to show right now based on your live portfolio signals, and renders it
as a curated set of live data panels.

Think of it as your portfolio's **daily intelligence briefing** — rendered visually,
not described in text.

The AI evaluates signal combinations at page load (and refreshes after market close)
and selects which panels to surface. Over time, this selection logic becomes more
sophisticated — what it shows on a day when 3 of your stocks are showing delivery
spikes is different from what it shows on a quiet day.

**What the AI Live Dashboard can show (examples):**

- "3 stocks showing accumulation signals right now" → live leaderboard panel
- "Your portfolio has heavy sector concentration in Financials" → allocation donut
- "2 holdings showing momentum fatigue" → signal comparison cards
- "Market mood is in Fear zone" → MMI tile with portfolio impact context
- "HDFC Bank delivery spike — largest in 30 sessions" → delivery chart
- "Your top upside potential stock is RELIANCE" → upside potential card

**Design rules for Zone 1:**

- AI selects 3–6 panels per session. Never clutters the page.
- Every panel is a live component — real data, not AI-generated numbers.
- Each panel has a one-line AI caption explaining *why* this is shown today.
- User can dismiss any panel. Dismissed panels are noted for future selection.
- Panels refresh when the user revisits the page or clicks the refresh icon.

---

### Zone 2 — AI Analysis Chat (bottom two-thirds)

The chat interface. User types a question or investment idea. The AI responds.

**Critical: responses are NOT ChatGPT-style prose paragraphs.**

Responses are **Claude-style structured analysis** — organized into labeled
sections, each section potentially containing a live data component. The structure
makes it scannable and analytical, not conversational. It feels like reading an
analyst report, not a chatbot reply.

**Response structure (standard analytical response):**

```
┌──────────────────────────────────────────────────────────────────┐
│  [Section heading — e.g. "Signal Overview"]                      │
│  Brief framing sentence.                                         │
│  [LIVE component — e.g. SignalComparisonTable]                   │
├──────────────────────────────────────────────────────────────────┤
│  [Section heading — e.g. "Delivery Context"]                     │
│  1–2 sentences of observation grounded in what the data shows.  │
│  [LIVE component — e.g. DeliveryChart]                          │
├──────────────────────────────────────────────────────────────────┤
│  [Section heading — e.g. "Key Observation"]                      │
│  The synthesized conclusion — what the signals suggest together. │
│  Confidence level noted.                                         │
└──────────────────────────────────────────────────────────────────┘
```

**What makes this different from a chatbot:**

- Structured sections, not a wall of prose
- Live components embedded inside sections — the data is always there alongside the reasoning
- Confidence and data freshness surfaced per section
- Analysis is multi-angle — not one conclusion, but multiple lenses shown together

---

### Zone 3 — Scenario Response Mode (triggered by investment idea prompts)

When the user describes an investment idea or decision context — *"I want to
invest ₹50,000 in a stock"* or *"Should I add to HDFC Bank?"* or *"Which stock
has the best risk-reward right now?"* — the AI enters **Scenario Mode**.

In Scenario Mode, the AI does not give one answer. It renders a **multi-scenario
dashboard** — the top N ideas analyzed simultaneously, each as a live analytical
card so the user can compare and decide.

**Example — User says: "I want to invest ₹50K in a stock. What makes sense?"**

```
┌──────────────────────────────────────────────────────────────────────┐
│  AI SCENARIO ANALYSIS — ₹50,000 deployment ideas                    │
│  Based on your watchlist signals, delivery data, and portfolio context│
├────────────────┬────────────────┬────────────────┬───────────────────┤
│  #1 HDFCBANK   │  #2 RELIANCE   │  #3 ICICIBANK  │  #4 INFY          │
│  [MomentumCard]│  [MomentumCard]│  [MomentumCard]│  [MomentumCard]   │
│  Strong accum  │  Delivery spike│  Base forming  │  Low conviction   │
│  Inst: 81      │  Inst: 76      │  Inst: 68      │  Inst: 55         │
│  Risk: Medium  │  Risk: Medium  │  Risk: Low     │  Risk: Low        │
│  ★★★★☆         │  ★★★★☆         │  ★★★☆☆         │  ★★☆☆☆            │
├────────────────┴────────────────┴────────────────┴───────────────────┤
│  [LIVE] SignalComparisonTable — all 4 stocks side by side            │
├──────────────────────────────────────────────────────────────────────┤
│  CONTEXT                                                             │
│  HDFC Bank and Reliance rank highest because both show              │
│  institutional accumulation + delivery strength simultaneously.     │
│  ICICI Bank is forming a base — lower risk, lower near-term        │
│  momentum. Infosys has the weakest signal set of the four.         │
│                                                                      │
│  PORTFOLIO IMPACT: Adding HDFC Bank increases Financials exposure   │
│  from 34% to 41%. Consider this if you are comfortable with         │
│  higher sector concentration.                                        │
└──────────────────────────────────────────────────────────────────────┘
```

**What Scenario Mode always includes:**

- Top N ranked options (default 4–5, based on watchlist signals)
- A `MomentumCard` per option — live data
- A `SignalComparisonTable` across all options
- A context block: why these ranked highest, what the signals suggest
- A portfolio impact note: how each option changes current allocation or risk
- Confidence level of the analysis

**Scenario Mode is triggered by intent detection in the Context Builder.** Phrases
like "invest X amount", "which stock should I", "best option for", "compare for
buying" trigger Scenario Mode automatically.

---

### Full page layout (all three zones)

```
┌──────────────────────────────────────────────────────────────────────┐
│  Nav bar: Home | Portfolio | Watchlist | Analyze | Intelligence      │
├──────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  ZONE 1 — AI LIVE DASHBOARD (AI-curated, always visible)            │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────────┐  │
│  │ [LIVE] 3 stocks │  │ [LIVE] Delivery │  │ [LIVE] MMI tile     │  │
│  │ accumulating    │  │ spike: HDFCBANK │  │ Fear zone today     │  │
│  │ right now  ×   │  │ 30-session high×│  │ portfolio context × │  │
│  └─────────────────┘  └─────────────────┘  └─────────────────────┘  │
│  AI picked these based on today's signals.  [Refresh] [+ Add panel] │
│                                                                      │
├──────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  ZONE 2/3 — ANALYSIS CHAT (user-driven)                             │
│                                                                      │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │ USER: I want to invest ₹50K. What makes sense right now?    │   │
│  └──────────────────────────────────────────────────────────────┘   │
│                                                                      │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  AI SCENARIO ANALYSIS — ₹50,000 deployment ideas            │   │
│  │  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐    │   │
│  │  │#1 HDFC   │  │#2 RELI   │  │#3 ICICI  │  │#4 INFY   │    │   │
│  │  │[live]    │  │[live]    │  │[live]    │  │[live]    │    │   │
│  │  └──────────┘  └──────────┘  └──────────┘  └──────────┘    │   │
│  │  [LIVE SignalComparisonTable across all 4]                   │   │
│  │  ─────────────────────────────────────────────────────────  │   │
│  │  Context · Portfolio impact · Confidence                     │   │
│  └──────────────────────────────────────────────────────────────┘   │
│                                                                      │
├──────────────────────────────────────────────────────────────────────┤
│  [I want to invest ₹50K]  [Weakest holding?]  [Sector rotation?]    │
│  ┌──────────────────────────────────────────────┐  [Analyze ↵]      │
│  │  Ask a question or describe an investment idea...            │   │
│  └──────────────────────────────────────────────┘                   │
└──────────────────────────────────────────────────────────────────────┘
```

---

### Suggested prompts (shown when conversation is empty)

Prompts in two categories — displayed as chips above the input:

**Quick analysis**

- "Which stocks show accumulation right now?"
- "What is my weakest holding?"
- "Any momentum fatigue signals today?"
- "Show sector rotation signals"

**Investment ideas (triggers Scenario Mode)**

- "I want to invest ₹50,000 — what makes sense?"
- "Best risk-reward stock in my watchlist right now?"
- "Compare HDFC Bank and ICICI Bank for adding to"
- "Which holding should I trim if I need cash?"

---

## 5. Rich Response Format — Structured Analysis, Not Chatbot Prose

### The response style principle

AlphaNeuron AI responses must never look like ChatGPT replies — long paragraphs
of text with numbers embedded. That is a chatbot, not an analytics tool.

The target response style is **Claude-style structured analysis** — organized into
clearly labeled sections, each section containing a brief observation and a live
data component. The result looks and feels like reading an analyst note, not a
conversation.

**Wrong (ChatGPT-style):**

> "HDFC Bank has a momentum score of 72 and an institutional score of 81 which is
> quite strong. The delivery analytics show that delivery percentage over the past
> week has been trending upward which is a positive sign. The institutional
> accumulation over the last four quarters has been consistent with FII buying
> dominating the flow. Overall the stock looks like a good candidate for accumulation."

**Right (AlphaNeuron-style):**

```
SIGNAL OVERVIEW
HDFC Bank scores in the top quartile on two independent accumulation signals.

[LIVE: SignalComparisonTable for HDFCBANK]

DELIVERY CONTEXT
Delivery participation has trended upward for 5 consecutive sessions — the
largest streak in 30 days. This aligns with the institutional score, suggesting
the buying is not speculative.

[LIVE: DeliveryChart for HDFCBANK — past 30 sessions]

KEY OBSERVATION
Both delivery and institutional signals corroborate each other — a rare
combination that historically precedes sustained upward moves.
Confidence: Medium-High  |  Data as of: 16 May 2026
```

The structure makes the response scannable. The live components mean the user
does not have to go to the watchlist to verify the numbers — they are right there.

---

### Three response modes

The AI uses different response structures depending on query type:

**Mode 1 — Single stock analysis**
Sections: Signal Overview → [MomentumCard] → Delivery Context → [DeliveryChart]
→ Institutional Context → [InstitutionalTrendChart] → Key Observation

**Mode 2 — Comparative / watchlist analysis**
Sections: Overview sentence → [WatchlistLeaderboard or SignalComparisonTable]
→ Breakdown of top 2–3 entries → [MomentumCard per entry] → Synthesis

**Mode 3 — Scenario Mode (investment idea)**
Full multi-scenario dashboard — documented in §4 Zone 3.
Triggered when the user describes an investment amount, decision, or comparison
with intent to act.

---

### Technical: how the mixed stream works

The backend streaming API (`POST /api/ai/chat`) emits a mixed SSE stream with
three chunk types:

**Type 1 — Section heading**

```json
{"type": "heading", "content": "DELIVERY CONTEXT"}
```

**Type 2 — Text chunk** (streaming token-by-token)

```json
{"type": "text", "content": "Delivery participation has trended upward..."}
```

**Type 3 — Component invocation**

```json
{
  "type": "component",
  "component": "DeliveryChart",
  "props": {"symbol": "HDFCBANK", "period": "30d"},
  "caption": "Delivery % trend — HDFC Bank — past 30 sessions"
}
```

**Type 4 — Scenario block** (Scenario Mode only)

```json
{
  "type": "scenario_block",
  "title": "₹50,000 deployment ideas",
  "subtitle": "Ranked by signal strength + portfolio fit",
  "scenarios": [
    {"rank": 1, "symbol": "HDFCBANK", "rationale": "Strongest accumulation combo"},
    {"rank": 2, "symbol": "RELIANCE",  "rationale": "Delivery spike + base"},
    {"rank": 3, "symbol": "ICICIBANK", "rationale": "Low-risk base formation"},
    {"rank": 4, "symbol": "INFY",      "rationale": "Weakest of the four"}
  ],
  "comparison_component": "SignalComparisonTable"
}
```

The `scenario_block` chunk causes the frontend to render the full multi-card
scenario layout (see §4 Zone 3) rather than a simple component invocation.

### Why the AI cannot hallucinate data

- Component invocations contain only `component name` + `props` (like a symbol).
The component itself fetches live data from the existing REST APIs.
- The AI never generates the numbers shown in charts or tables.
- If the underlying API returns stale or missing data, the component shows the
existing graceful degradation state — the same one the watchlist already uses.
- The AI cannot invoke a component not registered in the palette. Unknown names
are silently dropped by the frontend renderer.

---

## 6. Component Palette — AI-Invokable Live Dashboards

### Palette components vs. AI Live Dashboard panels

The same components serve two purposes:

- **In chat responses** — invoked by the AI as part of a structured analysis reply
- **In Zone 1 (AI Live Dashboard)** — selected and arranged by the AI proactively

This is intentional. There is one component palette. The difference is only
whether a human query or the AI's own proactive logic chose to show it.

### Available components

These are pre-built React components. Each fetches its own live data from the
existing REST APIs. New components can be added to the palette over time without
changing the AI logic.


| Component name            | Props                 | What it renders                                                                                   | Data source                              |
| ------------------------- | --------------------- | ------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| `MomentumCard`            | `symbol`              | Score breakdown card: composite, trend, institutional, delivery sub-scores, decision signal badge | `/api/portfolio/watchlist/metrics`       |
| `DeliveryChart`           | `symbol`, `period`    | Line chart of delivery % over N sessions with threshold bands                                     | `/api/portfolio/watchlist/delivery-data` |
| `InstitutionalTrendChart` | `symbol`              | Bar chart of institutional shareholding % across last 4 quarters                                  | `/api/portfolio/watchlist/metrics`       |
| `WatchlistLeaderboard`    | `kpi`, `n`, `filter?` | Sorted table of top N stocks by KPI with all score columns                                        | `/api/portfolio/watchlist/metrics`       |
| `SignalComparisonTable`   | `symbols[]`           | Side-by-side all-signal comparison for 2–5 stocks                                                 | `/api/portfolio/watchlist/metrics`       |
| `PortfolioSnapshot`       | —                     | Current holdings, total value, P&L, sector allocation                                             | `/api/portfolio/summary`                 |
| `PortfolioAllocationPie`  | —                     | Sector allocation donut chart with % labels                                                       | `/api/portfolio/summary`                 |
| `MarketMoodCard`          | —                     | MMI tile with zone indicator                                                                      | `/api/market/mmi`                        |
| `UpsidePotentialCard`     | `symbol`              | 52W proximity, upside score, momentum age                                                         | `/api/portfolio/watchlist/metrics`       |
| `DeliveryHeatmap`         | `n?`                  | Heatmap of delivery scores across top N watchlist stocks                                          | `/api/portfolio/watchlist/delivery-data` |


### Adding new components

To add a new AI-invokable component:

1. Build the React component in `frontend/src/components/ai/palette/`.
2. Register it in the palette registry (`frontend/src/lib/ai/componentPalette.ts`).
3. Document it in this table with its props and data source.
4. Update the system prompt in the Context Builder to mention the new component
  so the LLM knows it can invoke it.

No backend change required for new components as long as they use existing APIs.

---

## 7. AI Live Dashboard — Backend Spec

### What it is

The AI Live Dashboard (Zone 1 on the Intelligence page) is populated by a backend
endpoint that the frontend calls on page load. The endpoint asks the AI to select
and arrange 3–6 panels from the component palette based on current signal conditions.

### Endpoint

`GET /api/ai/live-dashboard`

Returns a prioritized list of panel invocations — same format as component chunks
in the chat stream, but returned as a JSON array instead of a stream.

**Response:**

```json
{
  "generated_at": "2026-05-16T16:15:00+05:30",
  "panels": [
    {
      "component": "WatchlistLeaderboard",
      "props": {"kpi": "institutional_score", "n": 5, "filter": "min_inst_70"},
      "caption": "3 stocks showing institutional accumulation divergence today",
      "priority": 1
    },
    {
      "component": "DeliveryChart",
      "props": {"symbol": "HDFCBANK", "period": "30d"},
      "caption": "HDFC Bank delivery spike — largest in 30 sessions",
      "priority": 2
    },
    {
      "component": "MarketMoodCard",
      "props": {},
      "caption": "Market is in Fear zone — historically a watchlist review moment",
      "priority": 3
    }
  ]
}
```

### How the AI selects panels

The backend calls the AI with a selection prompt:

```
You are curating the daily intelligence dashboard for a portfolio analyst.
Based on the current signal data (provided below), select the 3–5 most
important things to surface today. For each, specify:
- Which component to show (from the palette)
- The props to pass (symbol, KPI, period, etc.)
- A one-line caption explaining why this is important today

Current signal summary:
{snapshot of watchlist metrics + portfolio summary + delivery analytics}

Available components: [palette list]
```

The AI returns a structured JSON list. The endpoint validates it against the
palette (unknown components are dropped) and returns it to the frontend.

### Caching

The live dashboard response is cached with a TTL of 1 hour in the backend.
The AI is not called on every page load — only when the cache is stale.
After the market-close scheduler job runs, the cache is invalidated so the next
page load gets a fresh selection based on the day's final signals.

### Graceful degradation

If the AI is unavailable, the endpoint returns a **fallback panel set** composed
of the highest-scoring watchlist stocks and portfolio allocation — populated from
the existing services without any LLM call. The user always sees something useful
on Zone 1.

---

## 8. Skills Layer — The Engine as AI Tools

### What "skills" means

Every analytics capability in AlphaNeuron is wrapped as an AI skill — a Python
function the LLM can call as a tool. This is the bridge between the LLM and the
existing engine.

The skills layer is read-only. It never writes to the database or modifies state.
It is a structured read interface over the existing service layer.

### Location

`backend/app/services/ai/skills.py`

### Skill definitions


| Skill name                | Parameters              | Returns                                                | Maps to             |
| ------------------------- | ----------------------- | ------------------------------------------------------ | ------------------- |
| `get_portfolio_summary`   | —                       | Holdings, P&L, sector allocation, weighted KPIs        | `PortfolioService`  |
| `get_watchlist_metrics`   | `symbols?: list[str]`   | All KPI scores for watchlist stocks                    | `MomentumService`   |
| `get_stock_signals`       | `symbol: str`           | Full signal breakdown with sub-component scores        | Momentum + Delivery |
| `get_delivery_analytics`  | `symbol: str`           | 1W/1M delivery %, trend, score, staleness flag         | `DeliveryService`   |
| `get_institutional_score` | `symbol: str`           | 4-quarter institutional trend + FII/DII breakdown      | `MomentumService`   |
| `get_top_stocks`          | `kpi: str, n: int = 5`  | Top N stocks by any KPI                                | `MomentumService`   |
| `get_portfolio_alerts`    | —                       | Stale data, low-confidence flags, over-extended guards | `PortfolioService`  |
| `explain_score`           | `symbol: str, kpi: str` | Sub-component weights + values that produced the score | `MomentumService`   |
| `get_sector_breakdown`    | —                       | Holdings grouped by sector with allocation % and P&L   | `PortfolioService`  |
| `compare_stocks`          | `symbols: list[str]`    | All signals for each symbol in a comparable structure  | Momentum + Delivery |


### How skills connect to components

When the AI calls a skill and decides to render a live component alongside its text,
the skill result informs the reasoning (text) while the component invocation ensures
the user sees live data (chart/table). The two are complementary:

```
Skill call → AI reads data → AI reasons → AI writes text response
                          → AI emits component invocation → Frontend renders live data
```

The AI is instructed in its system prompt that for data-heavy answers it should
always prefer emitting a component over quoting numbers in text.

---

## 9. LLM Provider Layer

### Location

`backend/app/services/llm/`

### Files

```
backend/app/services/llm/
├── __init__.py
├── provider.py        # Protocol / abstract interface
├── ollama.py          # OllamaProvider (default)
├── openai.py          # OpenAIProvider
├── anthropic.py       # AnthropicProvider
└── groq.py            # GroqProvider
```

### Interface (provider.py)

All providers implement one common protocol:

```python
class LLMMessage(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str

class LLMProvider(Protocol):
    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[dict] | None = None,
        stream: bool = True,
    ) -> AsyncIterator[str]: ...

    async def health_check(self) -> bool: ...
```

### Provider selection

Selected at startup via `.env`. No conditional import chains — use a factory:

```python
def get_llm_provider() -> LLMProvider:
    match settings.LLM_PROVIDER:
        case "ollama":    return OllamaProvider(...)
        case "openai":    return OpenAIProvider(...)
        case "anthropic": return AnthropicProvider(...)
        case "groq":      return GroqProvider(...)
        case _:           raise ValueError(f"Unknown provider: {settings.LLM_PROVIDER}")
```

### Recommended Ollama models (local, in order of preference)


| Model            | Size | Strengths                                   | RAM needed |
| ---------------- | ---- | ------------------------------------------- | ---------- |
| `deepseek-r1:8b` | 8B   | Strong reasoning, follows instructions well | ~6 GB      |
| `qwen2.5:7b`     | 7B   | Fast, good financial text understanding     | ~5 GB      |
| `mistral:7b`     | 7B   | Reliable general-purpose baseline           | ~5 GB      |
| `llama3.2:3b`    | 3B   | Very fast on limited hardware               | ~2.5 GB    |


Start with `deepseek-r1:8b`. Change `LLM_MODEL` to try others — zero code change.

---

## 10. Tool Registry (Legacy — superseded by Skills Layer §8)

> The Tool Registry was the original design name. It is now called the **Skills Layer**
> and documented in §8. The tool definitions and mapping table in §8 are the source
> of truth. This section retained for historical reference only.

### Location

`backend/app/services/ai/skills.py`  *(was tools.py)*

### Design principle

The AI does not query the database directly. It calls structured Python functions
(tools) that return validated, typed JSON. This ensures:

- The AI only sees data that the existing engine has already validated and confidence-scored.
- Tool outputs can be logged for debugging.
- No SQL injection or accidental data exposure via LLM prompt.

### Tool definitions


| Tool name                 | Parameters              | Returns                                                                            | Maps to             |
| ------------------------- | ----------------------- | ---------------------------------------------------------------------------------- | ------------------- |
| `get_portfolio_summary`   | —                       | Holdings, P&L, sector allocation, weighted KPIs                                    | `PortfolioService`  |
| `get_watchlist_metrics`   | `symbols?: list[str]`   | All KPI scores (momentum, trend, upside, delivery, institutional, decision signal) | `MomentumService`   |
| `get_stock_signals`       | `symbol: str`           | Full signal breakdown for one stock with sub-component scores                      | Momentum + Delivery |
| `get_delivery_analytics`  | `symbol: str`           | 1W/1M delivery %, delivery trend, delivery score with staleness flag               | `DeliveryService`   |
| `get_institutional_score` | `symbol: str`           | 4-quarter institutional trend, FII/DII/promoter breakdown, confidence level        | `MomentumService`   |
| `get_top_stocks`          | `kpi: str, n: int = 5`  | Top N stocks sorted by any KPI key                                                 | `MomentumService`   |
| `get_portfolio_alerts`    | —                       | Stale data flags, low-confidence KPIs, over-extended guards                        | `PortfolioService`  |
| `explain_score`           | `symbol: str, kpi: str` | Sub-component weights and values that produced the score                           | `MomentumService`   |


### Tool output format (example — get_stock_signals)

```json
{
  "symbol": "HDFCBANK",
  "name": "HDFC Bank Ltd",
  "momentum_score": 72.4,
  "trend_score": 68.1,
  "institutional_score": 81.2,
  "delivery_score": 74.0,
  "upside_potential": 34.2,
  "decision_signal": "ACCUMULATE",
  "over_extended": false,
  "confidence": "high",
  "data_as_of": "2026-05-16",
  "stale_flags": []
}
```

The AI receives this and reasons over it — not over raw OHLCV data.

---

## 11. Context Builder

### Location

`backend/app/services/ai/context.py`

### Purpose

Before calling the LLM, the Context Builder inspects the user's query and
pre-fetches only the relevant data. This keeps token usage low and responses
fast even on a local model with limited context window.

### Intent detection rules


| Query pattern                                    | Tools pre-fetched                                                                        |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| Mentions a specific stock ticker or company name | `get_stock_signals`, `get_delivery_analytics`, `get_institutional_score` for that symbol |
| "portfolio", "my holdings", "allocation"         | `get_portfolio_summary`                                                                  |
| "watchlist", "top stocks", "rankings"            | `get_watchlist_metrics`                                                                  |
| "accumulation", "distribution", "smart money"    | `get_watchlist_metrics` filtered by institutional score                                  |
| "delivery", "MTO", "delivery spike"              | `get_delivery_analytics` for top-scoring delivery stocks                                 |
| "alerts", "warnings", "stale"                    | `get_portfolio_alerts`                                                                   |
| General / unknown                                | `get_portfolio_summary` + `get_watchlist_metrics` (top 10 by composite)                  |


### System prompt template

The Context Builder also assembles the system prompt. Core system prompt:

```
You are AlphaNeuron's AI reasoning engine. You have access to structured,
validated portfolio analytics data for the user's personal Indian equity portfolio.

Your role:
- Explain signals and scores in plain English
- Surface correlations between delivery, institutional, and price signals
- Frame observations using investment principles, not speculation
- Always cite which signals you are basing your observation on
- Always mention confidence level and data freshness when relevant

You MUST NOT:
- Issue direct buy or sell instructions
- Predict specific price targets
- Reference external news, opinions, or websites you have not been given
- Present stale or low-confidence data as reliable fact

Current portfolio context:
{pre_fetched_tool_outputs}
```

---

## 12. Reasoning Service

### Location

`backend/app/services/ai/reasoning.py`

### Responsibilities

1. Assembles the full message list: system prompt (from Context Builder) + conversation history + user message.
2. Decides whether to use tool-calling (multi-turn) or single-shot prompting based on query complexity.
3. Calls the LLM Provider Adapter.
4. Streams token chunks back to the caller.
5. Logs the conversation turn to the `ai_messages` table.

### Token budget management

To prevent runaway queries on a local model:

- Max context tokens: `4096` (configurable via `AI_MAX_CONTEXT_TOKENS` in `.env`)
- Conversation history trimmed to last N turns if context exceeds budget
- Pre-fetched tool outputs truncated to most relevant fields if oversized

---

## 13. Streaming Chat API

### Location

`backend/app/routers/ai.py`

### Endpoints

#### `POST /api/ai/chat`

Accepts a user message and streams the AI response token-by-token using
Server-Sent Events (SSE). This gives the "typing" effect identical to Cursor or ChatGPT.

**Request body:**

```json
{
  "message": "Why is HDFC Bank flagged as accumulation?",
  "context_hint": "stock:HDFCBANK",
  "conversation_id": "uuid-optional"
}
```

**Response:** `text/event-stream`

```
data: {"token": "HDFC", "done": false}
data: {"token": " Bank", "done": false}
...
data: {"token": ".", "done": true, "conversation_id": "uuid"}
```

`context_hint` is optional — used by the "Ask AI" button on watchlist rows to
pre-load relevant tool data before the model responds.

#### `GET /api/ai/insights`

Returns unread proactive insight cards.

**Query params:** `?unread=true&limit=10`

**Response:**

```json
{
  "insights": [
    {
      "id": "uuid",
      "symbol": "RELIANCE",
      "pattern_type": "smart_money_divergence",
      "headline": "Delivery spike + institutional accumulation divergence detected",
      "explanation": "RELIANCE shows a 3.2σ delivery spike over the past week...",
      "confidence": "medium",
      "created_at": "2026-05-16T16:05:00+05:30",
      "dismissed": false
    }
  ]
}
```

#### `POST /api/ai/insights/{id}/dismiss`

Marks an insight card as dismissed. Dismissed insights are not returned by default.

---

## 14. Proactive Insight Engine

### Location

`backend/app/services/ai/proactive.py`

### Trigger

APScheduler job runs **after** the existing momentum refresh job completes each
session. This ensures the AI always reasons over fresh signal data, not stale snapshots.

Trigger timing: weekdays, after 4:10 PM IST (10 minutes after market close + momentum refresh).

### Pattern Detector

The Pattern Detector is **fully deterministic** — it does not use the LLM.
It evaluates combinations of signal thresholds and produces a pattern event
when conditions are met. The LLM is only used to generate the human-readable
explanation for a detected pattern, not to detect the pattern itself.

This design ensures:

- Patterns are auditable and reproducible
- The LLM cannot hallucinate a pattern that does not exist in the data
- Pattern detection is fast even if the LLM is slow

#### Defined patterns


| Pattern ID                  | Detection rule                                                                          | Headline                                                  |
| --------------------------- | --------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| `smart_money_divergence`    | Delivery score > 70 AND institutional score > 70 AND price momentum neutral or negative | "Delivery + institutional accumulation while price lags"  |
| `momentum_fatigue`          | Momentum score > 80 AND 3-session deceleration AND over-extended flag = true            | "Momentum fatigue — high score but decelerating"          |
| `sector_rotation`           | 3+ stocks in same sector with trend score dropping > 10 points in 5 sessions            | "Sector rotation signal in [sector]"                      |
| `low_conviction_holding`    | Portfolio stock with upside potential < 10 AND delivery score < 40                      | "Low-conviction holding — weak delivery + low upside"     |
| `base_formation_candidate`  | Trend score 50–65 AND momentum score 45–60 AND delivery score rising 3 sessions         | "Possible base formation — watch for breakout setup"      |
| `institutional_exit_signal` | Institutional score dropped > 15 points in one quarter                                  | "Institutional score deterioration — verify shareholding" |


### Insight Writer

When a pattern fires, the Insight Writer calls the LLM with:

- The pattern type and detected signal values
- The stock context from `get_stock_signals`
- Instruction to produce: headline (max 12 words) + explanation (2–4 sentences) + confidence level

The Insight Writer stores the result in the `ai_insights` table.
If the LLM is unavailable, the pattern event is logged but no card is generated —
the engine degrades gracefully.

### Deduplication

An insight for the same `(symbol, pattern_type)` combination is not created
if an undismissed insight for that pair already exists. This prevents
flooding the dashboard with repeated cards for persistent signals.

---

## 15. Database Schema — AI Tables

Three new tables added to `backend/app/models.py`.

### `ai_conversations`

Stores chat sessions. A session is a sequence of turns in the chat panel.

```
id              TEXT PRIMARY KEY (UUID)
created_at      DATETIME
last_active_at  DATETIME
title           TEXT    -- auto-generated from first user message
```

### `ai_messages`

Stores individual turns within a conversation.

```
id               TEXT PRIMARY KEY (UUID)
conversation_id  TEXT FK → ai_conversations.id
role             TEXT  -- "user" | "assistant"
content          TEXT
tool_calls       TEXT  -- JSON, nullable
token_count      INT
created_at       DATETIME
```

### `ai_insights`

Stores proactive insight cards generated by the Proactive Engine.

```
id              TEXT PRIMARY KEY (UUID)
symbol          TEXT  -- nullable for portfolio-level insights
pattern_type    TEXT
headline        TEXT
explanation     TEXT
confidence      TEXT  -- "high" | "medium" | "low"
signal_snapshot TEXT  -- JSON snapshot of signal values at detection time
created_at      DATETIME
dismissed_at    DATETIME  -- nullable; NULL = unread
```

---

## 16. Frontend Components

### AI Workbench Page (`IntelligencePage.tsx`)

Location: `frontend/src/pages/IntelligencePage.tsx`  
Route: `/intelligence`

This is the primary AI surface — a full page, not a sidebar. It replaces the
"AI Chat Panel sidebar" concept from the earlier design. The sidebar design added
complexity without gaining much, since the AI Workbench is a destination in itself.

**Layout:**

- Full-height page with a scrollable conversation area and a sticky bottom input bar
- Conversation area renders a sequence of message blocks (user and assistant)
- Assistant blocks contain mixed content: streaming text paragraphs + inline live components
- Suggested prompt chips shown when conversation history is empty
- "New conversation" button in the top right
- Conversation history accessible via a left drawer (conversation list with auto-titles)

**Offline state:**

- If Ollama health check fails on page load, show a full-page notice:
"AI engine is offline. Start Ollama to use the Intelligence page.
 Your dashboard and analytics are still fully available."

### Rich Message Renderer (`AIMessageRenderer.tsx`)

Location: `frontend/src/components/ai/AIMessageRenderer.tsx`

Parses the mixed SSE stream and renders:

- `text` chunks → streamed into a `<p>` element word-by-word
- `component` chunks → looked up in the component palette registry and rendered
as the live React component at that position in the response

Component palette registry: `frontend/src/lib/ai/componentPalette.ts`

```typescript
const palette: Record<string, ComponentType<any>> = {
  MomentumCard:           lazy(() => import('../palette/MomentumCard')),
  DeliveryChart:          lazy(() => import('../palette/DeliveryChart')),
  InstitutionalTrendChart:lazy(() => import('../palette/InstitutionalTrendChart')),
  WatchlistLeaderboard:   lazy(() => import('../palette/WatchlistLeaderboard')),
  SignalComparisonTable:  lazy(() => import('../palette/SignalComparisonTable')),
  PortfolioSnapshot:      lazy(() => import('../palette/PortfolioSnapshot')),
  PortfolioAllocationPie: lazy(() => import('../palette/PortfolioAllocationPie')),
  MarketMoodCard:         lazy(() => import('../palette/MarketMoodCard')),
  UpsidePotentialCard:    lazy(() => import('../palette/UpsidePotentialCard')),
  DeliveryHeatmap:        lazy(() => import('../palette/DeliveryHeatmap')),
};
```

Unknown component names in the stream are silently skipped.

### Palette Components (`frontend/src/components/ai/palette/`)

Each file in this directory is a standalone live-data component that can be
invoked by the AI. Each component:

- Accepts typed props from the AI invocation
- Fetches its own data using TanStack Query from the existing REST APIs
- Shows the existing loading / error / stale states
- Is styled consistently with the rest of the dashboard (Tailwind, dark mode)

These components **reuse existing API calls** — they are thin wrappers around
data that the dashboard pages already fetch. No new API endpoints are required
for most of them.

### Insight Cards (`AIInsightCards.tsx`)

Location: `frontend/src/components/AIInsightCards.tsx`
Shown on: home summary page (`/home`), below index tiles

**Behaviour:**

- Card grid; each card: stock badge, pattern headline, 2-line explanation, confidence
indicator, timestamp, dismiss button
- Clicking a card navigates to `/intelligence` with that insight pre-loaded into
a new conversation so the user can ask follow-up questions
- If no unread insights exist, the section is hidden entirely
- Polls `GET /api/ai/insights?unread=true` every 5 minutes

### Ask AI entry point on watchlist rows

Location: `frontend/src/components/CustomWatchlistPanel.tsx`

A small brain icon appears on hover for each watchlist row.
Clicking navigates to `/intelligence` with a pre-filled prompt:
`"Explain {SYMBOL} signals"` and `context_hint: "stock:{SYMBOL}"`.
This gives the user a one-click path from any watchlist stock into a rich AI analysis.

---

## 17. Configuration Reference

All AI configuration lives in `.env`. Defaults are set so the app works out of
the box with Ollama running locally.

```bash
# ─── LLM Provider ────────────────────────────────────────────────────────────
# Which provider to use. Options: ollama | openai | anthropic | groq
LLM_PROVIDER=ollama

# Model name — must match the provider's naming convention
# Ollama:    deepseek-r1:8b  |  qwen2.5:7b  |  mistral:7b  |  llama3.2:3b
# OpenAI:    gpt-4o  |  gpt-4o-mini
# Anthropic: claude-3-5-sonnet-20241022  |  claude-3-haiku-20240307
# Groq:      llama-3.3-70b-versatile  |  mixtral-8x7b-32768
LLM_MODEL=deepseek-r1:8b

# ─── Ollama ──────────────────────────────────────────────────────────────────
OLLAMA_BASE_URL=http://localhost:11434

# ─── Cloud providers (only needed if LLM_PROVIDER is not ollama) ─────────────
# OPENAI_API_KEY=sk-...
# ANTHROPIC_API_KEY=sk-ant-...
# GROQ_API_KEY=gsk_...

# ─── AI behaviour ────────────────────────────────────────────────────────────
# Max tokens to use for combined system prompt + history + user message
AI_MAX_CONTEXT_TOKENS=4096

# Number of past conversation turns to retain in context window
AI_MAX_HISTORY_TURNS=10

# Enable/disable the proactive insight engine (true | false)
AI_PROACTIVE_INSIGHTS=true

# Max insight cards to generate per daily run
AI_MAX_INSIGHTS_PER_RUN=5
```

---

## 18. Implementation Phases

### Phase A — AI Workbench Foundation

**Goal:** `/intelligence` page live with Ollama. User asks portfolio questions and
receives streaming text + live component responses.


| Task                               | File                                               | Notes                                                         |
| ---------------------------------- | -------------------------------------------------- | ------------------------------------------------------------- |
| LLM provider adapter + Ollama impl | `backend/app/services/llm/`                        | Protocol + factory + OllamaProvider with streaming            |
| Skills layer (10 skills)           | `backend/app/services/ai/skills.py`                | Read-only, maps to existing services                          |
| Context Builder                    | `backend/app/services/ai/context.py`               | Intent detection + system prompt + component instruction      |
| Reasoning Service                  | `backend/app/services/ai/reasoning.py`             | Streaming, token budget, rich response emission               |
| New DB tables                      | `backend/app/models.py`                            | ai_conversations, ai_messages, ai_insights                    |
| AI Router                          | `backend/app/routers/ai.py`                        | POST /api/ai/chat (SSE mixed stream), GET /api/ai/insights    |
| Register router                    | `backend/app/main.py`                              | Register router, Ollama health check on startup               |
| Intelligence Page                  | `frontend/src/pages/IntelligencePage.tsx`          | Full-page layout, conversation list drawer, suggested prompts |
| Rich Message Renderer              | `frontend/src/components/ai/AIMessageRenderer.tsx` | Parses mixed SSE stream, renders text + palette components    |
| Component palette registry         | `frontend/src/lib/ai/componentPalette.ts`          | Lazy-loaded component map                                     |
| Initial palette components (3)     | `frontend/src/components/ai/palette/`              | MomentumCard, WatchlistLeaderboard, SignalComparisonTable     |
| Nav link                           | Nav bar                                            | "Intelligence" link to `/intelligence`                        |
| .env.example update                | `.env.example`                                     | Document all LLM_* and AI_* keys                              |


**Definition of done:** User navigates to `/intelligence`, asks "Which stocks show
accumulation?", receives a streaming response with a live leaderboard component
rendered inline showing real watchlist data.

---

### Phase B — Full Component Palette + Proactive Insights

**Goal:** All 10 palette components available. Insight cards surface automatically
on the home dashboard after market close.


| Task                           | File                                               | Notes                                                                                                                                   |
| ------------------------------ | -------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Remaining 7 palette components | `frontend/src/components/ai/palette/`              | DeliveryChart, InstitutionalTrendChart, PortfolioSnapshot, PortfolioAllocationPie, MarketMoodCard, UpsidePotentialCard, DeliveryHeatmap |
| Pattern Detector               | `backend/app/services/ai/proactive.py`             | 6 deterministic signal combination patterns                                                                                             |
| APScheduler job hook           | `backend/app/main.py`                              | Triggers after momentum refresh, weekdays 4:10 PM IST                                                                                   |
| Insight Writer                 | `backend/app/services/ai/proactive.py`             | LLM generates headline + explanation per detected pattern                                                                               |
| Insights dismiss endpoint      | `backend/app/routers/ai.py`                        | POST /api/ai/insights/{id}/dismiss                                                                                                      |
| Insight Cards component        | `frontend/src/components/AIInsightCards.tsx`       | Home page card grid, polling, dismiss, click → /intelligence                                                                            |
| Ask AI on watchlist rows       | `frontend/src/components/CustomWatchlistPanel.tsx` | Hover brain icon → navigates to /intelligence with pre-filled prompt                                                                    |


**Definition of done:** After market close, insight cards appear on the home
dashboard without any user action. Clicking a card navigates to `/intelligence`
with the relevant context pre-loaded.

---

### Phase C — Production Hardening (before cloud switch)

**Goal:** Stable, rate-limited, feedback-tracked. One `.env` change to go cloud.


| Task                           | Notes                                                                              |
| ------------------------------ | ---------------------------------------------------------------------------------- |
| Conversation persistence       | Full multi-turn history stored and resumable across browser sessions               |
| User feedback on insights      | Thumbs up/down per card stored in DB for accuracy tracking over time               |
| Rate limiting                  | `slowapi` on `/api/ai/chat` — max 20 req/min                                       |
| Token budget hard cap          | Graceful rejection if context would exceed `AI_MAX_CONTEXT_TOKENS`                 |
| Cloud provider implementations | `openai.py`, `anthropic.py`, `groq.py` — all using same Protocol                   |
| Data consent notice            | Banner on first cloud provider use: "Your portfolio context is sent to [provider]" |
| Insight accuracy report        | Admin endpoint: thumbs-up rate per pattern type                                    |


**Definition of done:** `LLM_PROVIDER=openai` + `OPENAI_API_KEY=...` in `.env` is
the complete migration to cloud. Zero code changes required.

---

## 19. Provider Migration Guide (Ollama → Cloud)

When you are ready to move from local Ollama to a cloud provider:

**Step 1 — Choose a provider and obtain an API key**


| Provider  | Best model                | Estimated cost per chat turn | Sign up               |
| --------- | ------------------------- | ---------------------------- | --------------------- |
| OpenAI    | `gpt-4o-mini`             | ~₹0.05–0.15                  | platform.openai.com   |
| Anthropic | `claude-3-haiku-20240307` | ~₹0.05–0.10                  | console.anthropic.com |
| Groq      | `llama-3.3-70b-versatile` | ~₹0.01–0.05                  | console.groq.com      |


**Step 2 — Update `.env` only**

```bash
# Before (local)
LLM_PROVIDER=ollama
LLM_MODEL=deepseek-r1:8b

# After (cloud — example OpenAI)
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
OPENAI_API_KEY=sk-...
```

**Step 3 — Restart backend**

```bash
venv/bin/python -m uvicorn app.main:app --reload
```

No code changes. No schema changes. The provider adapter handles the rest.

**Important:** When using a cloud provider, your watchlist signals, portfolio
summary, and chat messages are sent to the LLM provider's API. Review their
data processing and privacy policies before switching.

---

## 20. What AI Must Never Do

A firm list. If any AI component violates these, it is a bug, not a feature.

1. **Never issue a direct buy or sell instruction.**
   Wrong: "Buy RELIANCE now." Right: "RELIANCE shows signal characteristics consistent with accumulation phases."
2. **Never hallucinate signal values.**
   If `get_stock_signals` returns `confidence: "low"`, the AI must say so, not paper over it.
3. **Never reference data it was not given.**
   The AI must not speculate about news events, analyst reports, or price targets
   it has not received through the Tool Registry.
4. **Never silently degrade.**
   If Ollama is offline or a cloud API fails, the error must be surfaced to the
   user in the chat panel. No silent empty responses.
5. **Never store sensitive data in plain text logs.**
   Chat messages are stored in `ai_messages`, but full portfolio data must not
   be written to application logs.
6. **Never block the main dashboard.**
   The AI layer is additive. If it is slow or unavailable, all existing dashboard
   functionality must continue to work without impact.

---

## 21. Critical Requirements — Features That Cannot Ship Without

These three features are dealbreakers. The AI layer is not credible as an analytics
tool without them. They must be built before any public release or user demo.
Each is benchmarked against what Bloomberg Terminal, Refinitiv LSEG Workspace,
and Morgan Stanley AI ship as baseline capabilities.

---

### 21.1 Natural Language Screener

#### Why it is a dealbreaker

Without this, the AI is a chatbot layered on top of a dashboard — it can only talk
about data it happened to pre-fetch. Users need to be able to query their own data
in plain English and get a live, filtered result set. This is the most-requested
capability in every financial AI tool that has launched since 2023.

Bloomberg's equivalent: NLAD (Natural Language Analytics Dashboard) — type a
condition, get a live screen.

#### What it does

The user types a natural language filter condition in the Intelligence page chat.
The AI interprets the condition, constructs filter parameters, and the response
renders a live `WatchlistLeaderboard` component with those filters applied.

**Examples:**

- "Show me stocks with delivery score above 70 and institutional score above 65"
- "Which of my watchlist stocks are not over-extended and have momentum above 60?"
- "Find stocks showing accumulation but where momentum has not moved yet"
- "Which holdings have upside potential above 30 and low delivery score?"

#### New skill

`screen_watchlist(conditions: str) → FilteredWatchlistResult`

The skill accepts the raw natural language condition string. The Context Builder
passes it to the LLM with an instruction to extract structured filter parameters:

```json
{
  "filters": [
    {"field": "delivery_score",    "operator": "gte", "value": 70},
    {"field": "institutional_score","operator": "gte", "value": 65},
    {"field": "over_extended",      "operator": "eq",  "value": false}
  ],
  "sort_by": "composite_rank",
  "limit": 10
}
```

The skill executes the filter over the watchlist metrics in memory (no new SQL
query required — metrics are already loaded) and returns the matching stocks.
The AI response renders a `WatchlistLeaderboard` with the filter description shown
above the table.

#### New DB table: none required

Filtering runs in-memory over the existing `get_watchlist_metrics` result.

---

### 21.2 Signal Outcome Tracking

#### Why it is a dealbreaker

When the AI says "HDFC Bank shows accumulation characteristics," there is no record
of that claim and no follow-up. If the stock drops 20% over the next month, the
user has no way to evaluate whether the AI's signals are reliable. Without a track
record, trust cannot be built. Bloomberg's edge is not its model — it is decades of
tracked signal accuracy. Your AI needs its own track record from day one.

#### What it does

Every AI-generated signal observation about a specific stock is stored as a claim.
A background job periodically compares historical claims against subsequent price
action and scores them. A "Signal Track Record" panel on the Intelligence page
shows aggregated accuracy over time.

#### New DB table: `ai_signal_claims`

```
id               TEXT PRIMARY KEY (UUID)
symbol           TEXT
pattern_type     TEXT   -- e.g. "accumulation", "momentum_fatigue", "smart_money"
claim_summary    TEXT   -- one-line description of what the AI claimed
signal_snapshot  TEXT   -- JSON of signal values at time of claim
price_at_claim   REAL   -- closing price on the day of the claim
claim_date       DATE
evaluation_date  DATE   -- nullable; set when the outcome job runs
price_at_eval    REAL   -- nullable; price at evaluation date
outcome          TEXT   -- nullable; "confirmed" | "contradicted" | "inconclusive"
outcome_pct      REAL   -- nullable; % price change from claim to evaluation
source           TEXT   -- "proactive_engine" | "chat_response" | "scenario_mode"
```

#### Claim creation

Claims are automatically created when:

- The Proactive Engine fires a pattern (source: `proactive_engine`)
- The AI emits an accumulation/distribution/fatigue observation in a chat response (source: `chat_response`)
- Scenario Mode ranks a stock as a top idea (source: `scenario_mode`)

The Reasoning Service is responsible for detecting when a claimable observation
has been made and writing it to `ai_signal_claims`.

#### Outcome evaluation job

APScheduler job runs weekly (Saturdays). For each unchecked claim older than
30 days, fetches the current price and computes outcome:

- `confirmed` — stock moved > +5% in the expected direction
- `contradicted` — stock moved > -5% in the opposite direction
- `inconclusive` — move < 5% in either direction

#### Signal Track Record panel

Component: `SignalTrackRecord` (added to palette)

Shows per-pattern-type accuracy:

```
PATTERN TYPE          CLAIMS    CONFIRMED    ACCURACY    AVG MOVE
Smart money divergence   12         9           75%        +8.2%
Momentum fatigue         7          5           71%        -6.4%
Sector rotation          4          2           50%        +3.1%
```

This panel is shown permanently on the Intelligence page below Zone 1.
It is the most trust-building element in the entire product.

---

### 21.3 Event Calendar Awareness

#### Why it is a dealbreaker

A signal is never independent of the event calendar. "HDFC Bank shows strong
accumulation" means something very different if results are in 2 days versus
results are 3 months away. An AI that ignores the corporate event calendar gives
incomplete, potentially misleading analysis.

Bloomberg flags every signal with: "Note: Q4 results scheduled in 3 days.
Historical post-results pattern: stock dropped in 4 of last 6 results sessions."

#### What it does

Every AI analysis that references a specific stock automatically checks whether
that stock has any upcoming events in the next 14 days. If yes, the AI includes
an event context block in its response.

**Event block example (rendered in chat response):**

```
EVENT CONTEXT
HDFC Bank results scheduled: 19 May 2026 (3 days)
Historical post-results pattern (last 6 quarters):
  ▲ Up next session:  2 times (33%)
  ▼ Down next session: 4 times (67%)
  Average post-results 5-day move: -2.3%

Signals are valid today — but results introduce binary risk.
Factor this into position sizing.
```

#### Data source

NSE publishes a corporate results calendar as a downloadable CSV. BSE publishes
board meeting and dividend dates similarly. Both are publicly available.

#### New DB table: `corporate_events`

```
id           TEXT PRIMARY KEY (UUID)
symbol       TEXT
event_type   TEXT   -- "results" | "board_meeting" | "dividend_record" | "agm"
event_date   DATE
description  TEXT   -- e.g. "Q4 FY26 results"
source       TEXT   -- "nse" | "bse"
fetched_at   DATETIME
```

#### New scheduler job: `refresh_corporate_events`

Weekly job (Sundays) fetches NSE/BSE event calendar CSVs and upserts into
`corporate_events`. Only stores events for stocks in the user's watchlist or
portfolio holdings.

#### New skill: `get_upcoming_events(symbol: str, days: int = 14)`

Returns events for a given symbol in the next N days. The Context Builder calls
this automatically for every stock-specific query and injects the result into the
system prompt. The AI is instructed to always surface upcoming events when present.

---

## 22. Intelligence Experience Enhancements

These six features are not dealbreakers — the product works without them. But they
are what separates a good analytics tool from one that people talk about and
recommend. Each is grounded in what the best financial AI tools have shipped.

---

### 22.1 Morning Briefing Format

#### What it is

Replace the Zone 1 panel grid with a single cohesive **Morning Briefing** — one
AI-generated analytical note (3–5 sentences, structured like a desk research note)
followed by the supporting live panels.

The narrative explains *why* the panels were chosen today, not just what they show.
On a day when 3 stocks show delivery spikes, the briefing sounds different from a
day when market mood is in greed zone and your portfolio is fully invested.

#### Briefing structure

```
┌────────────────────────────────────────────────────────────────┐
│  TODAY'S INTELLIGENCE BRIEF   16 May 2026   Pre-market         │
│                                                                │
│  Your watchlist has two notable developments since yesterday.  │
│  HDFC Bank's delivery participation hit a 30-session high while│
│  institutional score held at 81 — a rare double-confirmation  │
│  accumulation setup. Separately, market mood has moved into    │
│  Fear zone for a second consecutive session, which historically│
│  coincides with better entry conditions for high-conviction    │
│  holdings. No over-extended flags in your current portfolio.   │
│                                                                │
│  [Panel 1 — Delivery spike]  [Panel 2 — MMI]  [Panel 3 — Top] │
└────────────────────────────────────────────────────────────────┘
```

#### Backend change

The `GET /api/ai/live-dashboard` endpoint is extended to also return a `briefing`
field containing the AI-generated narrative. Same caching and fallback rules apply.
If the AI is unavailable, the briefing field is null and only panels are shown.

---

### 22.2 Save Scenario — Track Investment Ideas Over Time

#### What it is

Every Scenario Mode response has a **"Track this"** button. Clicking saves the
scenario to `ai_tracked_scenarios`. A persistent panel on the Intelligence page
("Your saved analyses") shows all tracked scenarios and how each stock has
performed since the AI ranked it.

This creates your own personal signal track record — not generic pattern accuracy,
but "3 months ago the AI recommended HDFC Bank for ₹50K, here's the return."

#### New DB table: `ai_tracked_scenarios`

```
id               TEXT PRIMARY KEY (UUID)
title            TEXT    -- e.g. "₹50K deployment — 16 May 2026"
prompt           TEXT    -- the original user prompt
scenarios        TEXT    -- JSON array: rank, symbol, rationale, signal_snapshot, price_at_save
saved_at         DATE
last_updated_at  DATE
```

#### Weekly tracking job

Same outcome evaluation approach as `ai_signal_claims` — weekly job computes
return for each stock in each tracked scenario since the save date and updates
a `performance_snapshot` JSON field.

#### Tracked Scenarios panel

Component: `TrackedScenariosPanel` (added to palette and shown statically on
the Intelligence page, below the Signal Track Record panel)

Shows each saved scenario as a collapsed row. Expanding shows:

- Original ranking with rationale
- Current return for each stock vs. price at save date
- Whether the top-ranked pick was actually the best performer

---

### 22.3 Expert Mode vs. Standard Mode

#### What it is

A toggle in the Intelligence page header. Affects the depth of every AI response.
Same data, same components — different level of analytical detail in the text.


| Standard Mode                                       | Expert Mode                                                                                                                     |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| "HDFC Bank shows strong institutional buying"       | "Institutional score: 81/100 (4Q persistence: +3Q, FII dominance: 62%, pledged promoter penalty: 0)"                            |
| "Delivery participation is unusually high"          | "1W delivery: 68.4% vs. 20D avg: 54.2% (+2.1σ). Delivery score: 74/100."                                                        |
| "Both signals corroborate — medium-high confidence" | "Corroboration factor: delivery × institutional both > 70. Historical accuracy of this combination: 71% (n=12, last 18 months)" |


#### Implementation

A `response_mode: "standard" | "expert"` parameter added to `POST /api/ai/chat`.
The Context Builder inserts different system prompt instructions based on mode.
No model change required — it is prompt-level behaviour.

User preference is stored in `localStorage` so it persists across sessions.

---

### 22.4 AI Feedback Loop — Personalized Pattern Weighting

#### What it is

Insight cards and chat responses have thumbs up / thumbs down feedback. The AI
tracks which pattern types you consistently engage with and which you dismiss.
Over time, the Proactive Engine applies a personalized weight to pattern selection:
patterns you consistently find useful surface more often; ones you dismiss are
deprioritized.

This is Morgan Stanley AI @ Morgan Stanley's core personalization mechanism —
no model retraining required, just preference weighting applied to the deterministic
pattern detector.

#### New DB table: `ai_feedback`

```
id              TEXT PRIMARY KEY (UUID)
source_type     TEXT   -- "insight_card" | "chat_response"
source_id       TEXT   -- FK to ai_insights.id or ai_messages.id
pattern_type    TEXT
feedback        TEXT   -- "useful" | "not_useful"
created_at      DATETIME
```

#### Weighting logic

The Pattern Detector maintains a `pattern_weights` dict, initialized to 1.0 for
all patterns. After each feedback event:

```python
if feedback == "useful":
    weights[pattern_type] = min(weights[pattern_type] * 1.2, 2.0)
else:
    weights[pattern_type] = max(weights[pattern_type] * 0.85, 0.3)
```

Patterns with weight < 0.5 are suppressed (still detected but not surfaced).
Patterns with weight > 1.5 are given priority selection in the daily briefing.

---

### 22.5 Selection Transparency — "Why Did AI Show This?"

#### What it is

Every AI-generated surface (Zone 1 panels, insight cards, scenario rankings, chat
component invocations) has an expandable **"Why this?"** section. One click reveals:

- Which signal thresholds were met
- What the values were at the time of selection
- What the AI was instructed to look for
- What pattern triggered this (for proactive items)

This is the auditability principle from §2 applied to the AI surface itself.
It is what makes the AI trustworthy rather than magical.

#### Implementation

Every component invocation chunk in the SSE stream gains an optional `trace` field:

```json
{
  "type": "component",
  "component": "WatchlistLeaderboard",
  "props": {"kpi": "institutional_score", "n": 5},
  "caption": "3 stocks with rare delivery + institutional double-confirmation",
  "trace": {
    "trigger": "smart_money_divergence pattern",
    "conditions_met": [
      "HDFCBANK: delivery_score=74 (>70), institutional_score=81 (>70), momentum neutral",
      "RELIANCE: delivery_score=68 (>65), institutional_score=76 (>70)"
    ],
    "selected_by": "proactive_engine",
    "data_freshness": "16 May 2026 16:05 IST"
  }
}
```

The frontend renders a small "Why?" link below each component in the AI response.
Clicking expands the trace. No additional API calls required — the trace is
streamed inline.

---

### 22.6 Confidence-Tiered Response System

#### What it is

Confidence is a visual and behavioural system — not just a label in the text.
The AI response structure changes based on the reliability of the underlying data.


| Confidence tier | Trigger condition                                                  | Response behaviour                                                                                           |
| --------------- | ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------ |
| **High**        | All data fresh (<4h), multiple signals corroborate, no stale flags | Full analysis with components, no warnings                                                                   |
| **Medium**      | Data 4–24h old, or signals mixed (not all pointing same direction) | Analysis with amber badge: "Some data is from yesterday's session"                                           |
| **Low**         | Data > 24h old, or significant gaps in signal coverage             | Short response: "Insufficient fresh data for reliable analysis. Last known signals below." + stale component |
| **Blocked**     | Core data (price, momentum) is missing entirely                    | "Cannot analyze [SYMBOL] — no signal data available. Trigger a watchlist refresh first."                     |


#### Implementation

The Reasoning Service computes the confidence tier before generating the response,
based on the `data_freshness` and `stale_flags` fields returned by skill calls.
The tier is injected into the system prompt so the AI knows how to frame the
response depth. The tier is also included in every SSE chunk's metadata so the
frontend can apply the appropriate visual treatment.

---

## 23. Research & Filings Intelligence

This section extends the AI layer beyond watchlist and portfolio **signals**
into **filings, forward-looking documents, thesis tracking, and scenario
valuation** — still under the same rules: **observation not advice**,
explainability, auditability, and structured outputs the Intelligence page can
render as live components.

**Relationship to other docs** — Legal, licensing, and broad PDF/RAG feasibility
for private uploads remain in `[KPI_CALCULATIONS.md](KPI_CALCULATIONS.md)` §13.
This section is the **product and architecture spec** for production-facing
pipelines that turn PDFs and text into **skills + storage + UI**.

**Recommended build order for development and testing** (see also
`[EXECUTION_PLAN.md](EXECUTION_PLAN.md)`):

1. **§23.3 Thesis tracker** first — mostly structured numbers, DMAs from
  `ohlcv_daily`, minimal LLM surface; best end-to-end test harness.
2. **§23.1 Order book / filing parser** second — PDF ingestion, schema
  validation, India filing types.
3. **§23.2 Valuation agent** third — transcript and external data dependencies;
  largest moving parts.

### 23.1 Intelligent order book & filing parser

#### What it is

A pipeline that ingests **BSE/NSE PDFs** (e.g. order notifications) and **investor
presentations** (e.g. unexecuted order book slides), extracts structured fields
(order value, client, duration, order book snapshot), persists them, and exposes
them to the **Skills Layer** and **Component Palette** (e.g. timeline vs revenue).

#### Pipeline (conceptual)

```mermaid
flowchart LR
  pdfIn[PDF upload or fetched filing] --> extract[Text extraction PyPDF or similar]
  extract --> schema[JSON schema validation]
  schema --> store[(SQLite or Postgres rows with provenance)]
  store --> skills[Skills get_order_book_timeline etc]
  skills --> intel[Intelligence and Analyze UI]
```



Optional LLM step: when layout is ambiguous, pass bounded text to the LLM with a
**strict JSON schema**; reject or flag rows that fail validation — LLM is
**parser-of-last-resort**, not the sole source of truth.

#### Parsing profile (mandatory scope indicator)

Every stored parse **must** include `parsing_profile` (or an equivalent field):


| Value                 | Meaning                                                                                                                                               |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `order_book_strict`   | Extracted fields map to a **defined** order-book / order-notification schema; intended for decisions tied to this data.                               |
| `filings_exploratory` | Broader or best-effort extraction from general filings or decks; **must not** be shown without a visible **badge** (“Exploratory — verify manually”). |


UI and Intelligence components **must** display this indicator so exploratory
parses are never confused with strict order-book facts.

#### AlphaNeuron differentiation

- **India-first:** INR / crore normalization, BSE/NSE identifiers, linkage to the
app’s **symbol master** and watchlist rows.
- **Cross-check with existing signals:** After extraction, surface tension vs
**delivery**, **institutional**, and **revenue / fundamentals** trends already
in the engine — not an isolated PDF tool.
- **Audit trail:** Persist filing URL (or path), page or slide reference, source
snippet hash, parser version, and optional **model id** for any LLM-assisted
step.

#### Skills & components (planned)


| Skill / component                 | Role                                              |
| --------------------------------- | ------------------------------------------------- |
| `get_order_book_timeline(symbol)` | Returns series for charts                         |
| `OrderBookTimelineCard`           | Palette: order book vs time vs revenue            |
| Upload or fetch API               | FastAPI; auth required; virus/size limits per §13 |


Deep legal and ops questions for arbitrary user PDFs: `[KPI_CALCULATIONS.md](KPI_CALCULATIONS.md)` §13.

---

### 23.2 Valuation & scenario agent

#### What it is

A **fundamental-forward** layer: **base / bull / bear** scenarios (growth,
margins, implied multiples, forward PE, CAGR) driven by **facts** from the
existing fundamentals pipeline and **optional** earnings call transcripts, with
the LLM filling **assumption gaps** only where structured extraction stops.

#### Architecture (conceptual)

- **Facts:** `yfinance`, `stock_fundamentals`, filings — never invented by the LLM.
- **Assumptions:** LLM proposes labeled fields (e.g. “management implied revenue
growth band”) **with citation anchors** when transcripts are used.
- **Output:** Validated **JSON scenario object** consumed by the Reasoning Service
and rendered on **Analyze** and/or **Intelligence** via palette components
(scenario table, sensitivity chart) — **React + FastAPI**, not a separate
Streamlit stack.

#### AlphaNeuron differentiation

- **Facts vs assumptions split** in the API contract and UI — every chart row
shows whether the number is **sourced** or **model-assumed**.
- **Optional Canon library tie-in (future):** scenario narratives constrained by
book-tilt or rule packs from §12.9 once shipped.
- **Reconciliation view:** Highlight where scenarios **diverge from consensus**
or from your own watchlist **signal** profile.

#### Data rights and safety

Transcripts and web-derived text imply **licensing, retention, and refresh**
policies. All outputs remain **non-advisory**; disclaimers match §2 and §20.

---

### 23.3 Earnings thesis tracker & guidance engine

> **Status: shipped (deterministic).** `services/earnings_thesis.py`, `routers/earnings_thesis.py`, `models_thesis_tracker.py`, `EarningsThesisTracker.tsx`. The LLM is not allowed to assign grades/colours. The text below is the original design.

#### What it is

A **Master tracker** per symbol (or per user thesis record): stores **guidance /
thesis** (text + key numeric targets), compares **actual quarterly results** to
those targets, assigns a **traffic-light grade**, and optionally combines with
**20 / 50 / 200 DMA** and existing **momentum / delivery / institutional** scores.

#### Grading rule (non-negotiable)

- **Green / Yellow / Red** is computed by **deterministic rules** on reported vs
guided metrics (and configurable tolerances). The LLM produces at most a
**two-sentence justification** — it does **not** assign the color by vibes.

#### Integration

- **Proactive Insight Engine** (§14): thesis grade changes can emit insight cards
and feed the Intelligence page.
- **DMAs:** Computed in Python from `ohlcv_daily` — same data layer as momentum.

#### AlphaNeuron differentiation

- **Fused card:** Show thesis grade **alongside** current watchlist KPIs so
“thesis red but accumulation strong” is visible in one place.
- **Alert quality:** Alerts (including Telegram, §23.4) require optional filters
— e.g. **delivery confirmation**, **not over-extended**, **confidence tier** —
not only “green + price above 200 DMA”.

---

### 23.4 Telegram & external notifications

> **Status: shipped.** `services/telegram_notifier.py`, `scanner_digest.py`, `routers/telegram_alerts.py`, `TelegramAlertsCard.tsx`. Scope today is the **scanner-setup digest** (evening + morning "Today's watch") and signal alerts — not portfolio P&L. An optional AI summary line is added under the digest headline when `TELEGRAM_LLM_SUMMARIES_ENABLED=true` (NaraRouter only; falls back silently). The text below is the original design.

#### What it is

**Server-side** notifications for thesis events, optional valuation milestones, and
combined rules (e.g. thesis grade change, or filtered DMA + thesis conditions).
The browser **never** receives Telegram secrets.

#### Configuration (environment only)


| Variable                  | Purpose                        |
| ------------------------- | ------------------------------ |
| `TELEGRAM_ALERTS_ENABLED` | `true` / `false` master switch |
| `TELEGRAM_BOT_TOKEN`      | Bot token from BotFather       |
| `TELEGRAM_CHAT_ID`        | Destination chat or channel id |


**Rules:** Tokens must not appear in logs or client bundles; rate-limit sends;
retry with backoff; redact message bodies in debug logs if they contain portfolio
identifiers.

#### Suggested v1 events

- Thesis grade **change** (Green / Yellow / Red).
- Optional: filtered “thesis green + price above 200 DMA + delivery / confidence
gates” once §23.3 and filters exist.

Telegram complements in-app alerts from `[PROJECT.md](PROJECT.md)` Phase 3; it
does not replace the requirement that core dashboards work without any external
bot.

---

## Changelog


| Date       | Change                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Author      |
| ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| 2026-05-16 | Initial AI architecture document created — covers full Phase A/B/C design, LLM provider layer, tool registry, proactive insight engine, and frontend components                                                                                                                                                                                                                                                                                                                                                                                                                                                | AlphaNeuron |
| 2026-05-16 | Major revision — redesigned AI surface from sidebar chat panel to full AI Workbench page (`/intelligence`). Introduced Rich Response Format (mixed text + live component stream), Component Palette (10 AI-invokable live dashboards), and Skills Layer framing of the existing engine as AI tools. Updated all phases to reflect Workbench as primary deliverable.                                                                                                                                                                                                                                            | AlphaNeuron |
| 2026-05-16 | Second major revision — defined three distinct page zones (AI Live Dashboard / Analysis Chat / Scenario Mode). Specified Claude-style structured response format (sections + embedded live components, not ChatGPT prose). Added Scenario Response Mode for investment idea prompts (multi-scenario ranked dashboard). Added AI Live Dashboard backend spec (`GET /api/ai/live-dashboard`) with caching, fallback, and selection prompt design.                                                                                                                                                                | AlphaNeuron |
| 2026-05-16 | Added §18 Critical Requirements (3 dealbreaker features benchmarked against Bloomberg/Morgan Stanley AI: NL Screener, Signal Outcome Tracking, Event Calendar Awareness) and §19 Intelligence Experience Enhancements (6 features: Morning Briefing, Save Scenario, Expert/Standard Mode, AI Feedback Loop, Selection Transparency, Confidence-Tiered Responses). Added new DB tables: `ai_signal_claims`, `ai_tracked_scenarios`, `ai_feedback`, `corporate_events`. Added new skills: `screen_watchlist`, `get_upcoming_events`. Added new palette components: `SignalTrackRecord`, `TrackedScenariosPanel`. | AlphaNeuron |
| 2026-05-17 | Added §20 Research & Filings Intelligence: order book / filing parser with mandatory `parsing_profile` (`order_book_strict` vs `filings_exploratory`), valuation & scenario agent, earnings thesis tracker (rule-based R/Y/G + LLM justification), Telegram server-side alerts. Documented AlphaNeuron differentiation blocks and recommended dev order. Cross-links: `[EXECUTION_PLAN.md](EXECUTION_PLAN.md)`, `[PROJECT.md](PROJECT.md)`, `[KPI_CALCULATIONS.md](KPI_CALCULATIONS.md)` §13.                                                                                                                  | AlphaNeuron |
| 2026-05-22 | Renumbered main sections **1–23** in document order (palette, runtime stack, implementation, then Critical **§21** / Intelligence **§22** / Research **§23**). Refreshed [Table of Contents](#table-of-contents) anchors; updated in-doc refs and cross-links in `[EXECUTION_PLAN.md](EXECUTION_PLAN.md)`, `[PROJECT.md](PROJECT.md)`, `[KPI_CALCULATIONS.md](KPI_CALCULATIONS.md)`. Earlier changelog rows that cite “§18–§20” refer to the same content under the new numbers **§21–§23**. | AlphaNeuron |
| 2026-12-21 | Added provider-agnostic LLM layer (`backend/app/services/llm/`, `/api/ai/providers`, `/api/ai/test`, `.env` section). Model names in this doc are outdated; see [next-steps/06-ai-providers.md](next-steps/06-ai-providers.md). Not yet wired into any feature. | AlphaNeuron |
| 2026-12-25 | Status pass: added a *Built vs design-only* snapshot at the top; §2.1, §23.3, §23.4 marked shipped (v1); Telegram AI summary documented. No design text changed. |
