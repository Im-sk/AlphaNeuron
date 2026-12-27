# CrewAI — Multi-Agent Framework for AlphaNeuron

> This document covers everything you need to understand CrewAI, how it fits
> AlphaNeuron, and the detailed design of the AI Manager layer you want to build.
>
> Cross-links: [`vision.md`](vision.md) for phase roadmap,
> [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) for technical design,
> [`EXECUTION_PLAN.md`](EXECUTION_PLAN.md) for sequencing.

---

## Table of Contents

- [1. What CrewAI Is](#1-what-crewai-is)
- [2. Core Concepts — The Four Building Blocks](#2-core-concepts--the-four-building-blocks)
- [3. The Three Execution Patterns](#3-the-three-execution-patterns)
- [4. The AI Manager — What It Is and Why You Need It](#4-the-ai-manager--what-it-is-and-why-you-need-it)
- [5. AlphaNeuron Agent Map](#5-alphaneuron-agent-map)
- [6. How to Wire CrewAI Into Your App](#6-how-to-wire-crewai-into-your-app)
- [7. The Manager Crew — Full Implementation Design](#7-the-manager-crew--full-implementation-design)
- [8. Tools Layer — Connecting Agents to Your Data](#8-tools-layer--connecting-agents-to-your-data)
- [9. Frontend Integration — How the UI Talks to Crews](#9-frontend-integration--how-the-ui-talks-to-crews)
- [10. Cost and Model Assignment](#10-cost-and-model-assignment)
- [11. Phased Rollout Plan](#11-phased-rollout-plan)
- [12. What to Build First](#12-what-to-build-first)

---

## 1. What CrewAI Is

CrewAI is a Python framework for orchestrating multiple AI agents that collaborate
on a task. It handles:

- Routing a task to the right agent
- Passing output from one agent as input to the next
- Running agents in parallel when tasks are independent
- Letting a manager agent decide dynamically which agents to invoke

**What it is not:**
- It does not compute your signals — your Python engine does that
- It does not store data — your database does that
- It does not render UI — your React/Next.js does that
- It is the wiring layer between your tools and the LLMs

**Cost:** Free and open source. You only pay for the LLM tokens.

```bash
pip install crewai crewai-tools
```

---

## 2. Core Concepts — The Four Building Blocks

### 2.1 Agent

An agent is a specialist with a role, goal, and tools.

```python
from crewai import Agent

analysis_agent = Agent(
    role="Senior Stock Analyst",
    goal="Produce a conviction-weighted analysis using all signal layers",
    backstory="""You are an expert in Indian equity markets. You understand
    NMS (Net Momentum Score), FRGS (Forward Return Grade Score), institutional
    accumulation patterns, and regime detection. You explain signals clearly.""",
    llm="deepseek/deepseek-chat",   # model this agent uses
    tools=[get_kpi_data, get_signal_scores],
    verbose=True
)
```

The backstory is your system prompt — inject domain knowledge here.

---

### 2.2 Task

A task is a specific instruction given to an agent with an expected output.

```python
from crewai import Task

analysis_task = Task(
    description="""Analyze {stock} for the {timeframe} timeframe.
    Use NMS, FRGS, institutional score, and regime detection.
    State conviction level (High/Medium/Low) and explain why.""",
    expected_output="Structured analysis: conviction, key signals, risks, thesis",
    agent=analysis_agent
)
```

---

### 2.3 Crew

A crew is a group of agents with tasks and an execution strategy.

```python
from crewai import Crew, Process

crew = Crew(
    agents=[analysis_agent, risk_agent],
    tasks=[analysis_task, risk_task],
    process=Process.sequential,   # or hierarchical
    verbose=True
)

result = crew.kickoff(inputs={"stock": "RELIANCE", "timeframe": "3M"})
```

---

### 2.4 Tool

A tool is a Python function the agent can call to get real data.

```python
from crewai.tools import tool

@tool("Get Signal Scores")
def get_signal_scores(stock_symbol: str) -> dict:
    """Fetches NMS, FRGS, institutional score for a stock from the database."""
    # your existing DB query here
    return db.query("SELECT * FROM signal_scores WHERE symbol = ?", stock_symbol)
```

---

## 3. The Three Execution Patterns

### Pattern 1 — Sequential (most common)

Each agent runs one after another. Output of agent N feeds agent N+1.

```
Analysis Agent → Risk Agent → Formatter Agent → Response
```

Use for: deep stock analysis, morning briefing, thesis tracking.

---

### Pattern 2 — Parallel

Multiple agents run simultaneously. Results merged at the end.

```
[Dashboard Agent]   ←— run simultaneously
[Risk Alert Agent]  ←—
         ↓
    Merged result
```

Use for: dashboard loading (fast), screener with multiple passes.

---

### Pattern 3 — Hierarchical (AI Manager)

A manager agent decides dynamically which agents to call and in what order.
This is the most powerful pattern and the one you want long-term.

```
User question: "Is now a good time to add INFY to my portfolio?"
        ↓
Manager Agent reads the question
        ↓
Decides: needs analysis + risk check + portfolio context
        ↓
Calls Analysis Agent   → deep signal read
Calls Risk Agent       → portfolio concentration check
Calls Scenario Agent   → current market regime impact
        ↓
Manager synthesizes all three into one answer
        ↓
User gets a complete, multi-dimensional response
```

---

## 4. The AI Manager — What It Is and Why You Need It

### The problem without a manager

Without a manager, you hardcode the flow:

```python
# Without manager — rigid, brittle
if user_intent == "analysis":
    run_analysis_crew()
elif user_intent == "risk":
    run_risk_crew()
elif user_intent == "both":
    run_analysis_crew()
    run_risk_crew()
# What about "all three"? "just regime"? Edge cases pile up.
```

Every new combination requires new code.

---

### The solution — AI Manager Agent

The manager agent reads the user's question, decides which agents are needed,
calls them, and synthesizes the result. You do not hardcode the flow.

```python
manager_agent = Agent(
    role="AlphaNeuron AI Director",
    goal="""Understand what the user needs and coordinate the right specialist
    agents to deliver the best answer for Indian equity analysis.""",
    backstory="""You manage a team of specialist analysts. You read user requests,
    decide which analyses are needed, delegate to the right agents, and
    synthesize their outputs into a coherent response.""",
    llm="deepseek/deepseek-chat",  # manager needs good reasoning
    allow_delegation=True           # this is the key line
)
```

`allow_delegation=True` is what gives the manager the ability to call other agents.

---

### What the manager gives you

| Without Manager | With Manager |
|----------------|-------------|
| Rigid if/else routing | Dynamic, intent-based routing |
| New flow = new code | New flow = manager figures it out |
| One response style | Manager synthesizes multiple agents |
| User question must match a template | User can ask anything natural |
| Hard to extend | Add a new agent, manager uses it automatically |

---

## 5. AlphaNeuron Agent Map

### The full crew

```
                    ┌─────────────────────┐
                    │   Manager Agent      │
                    │  (AI Director)       │
                    │  DeepSeek V3         │
                    └──────────┬──────────┘
                               │ delegates to
          ┌────────────────────┼────────────────────┐
          │                    │                    │
   ┌──────▼──────┐    ┌────────▼──────┐   ┌────────▼──────┐
   │  Dashboard  │    │   Analysis    │   │     Risk      │
   │   Agent     │    │    Agent      │   │    Agent      │
   │  Groq 8B   │    │  DeepSeek V3  │   │   Groq 8B    │
   └─────────────┘    └───────────────┘   └───────────────┘
          │                    │                    │
   ┌──────▼──────┐    ┌────────▼──────┐   ┌────────▼──────┐
   │  Screener   │    │    Thesis     │   │   Scenario    │
   │   Agent     │    │   Tracker     │   │    Agent      │
   │  Groq 8B   │    │  DeepSeek V3  │   │  DeepSeek V3  │
   └─────────────┘    └───────────────┘   └───────────────┘
                                │
                       ┌────────▼──────┐
                       │  Backtesting  │
                       │    Agent      │
                       │   Groq 8B    │
                       └───────────────┘
```

---

### Agent definitions

| Agent | Role | Model | Tools | When called |
|-------|------|-------|-------|-------------|
| **Manager** | Routes and synthesizes | DeepSeek V3 | All agents | Every request |
| **Dashboard** | Morning briefing, panel summaries | Groq Llama 8B | watchlist, signals | Dashboard load |
| **Analysis** | Deep signal analysis | DeepSeek V3 | KPIs, history, signals | Stock detail page |
| **Risk** | Portfolio risk narrative | Groq Llama 8B | positions, thresholds | Portfolio page |
| **Screener** | NL watchlist filtering | Groq Llama 8B | screener DB | Screener page |
| **Thesis Tracker** | Earnings vs guidance grading | DeepSeek V3 | thesis DB | Thesis page |
| **Scenario** | Multi-scenario hypothesis | DeepSeek V3 | macro, regime | Analysis page |
| **Backtesting** | Explain backtest results | Groq Llama 8B | backtest DB | Backtest page |
| **Hypothesis** | Formula weight revision (Phase 3) | DeepSeek V3 | signal_snapshots | Adaptive loop |

---

## 6. How to Wire CrewAI Into Your App

### Architecture overview

```
Next.js Frontend
      ↓  HTTP POST /api/ai/query
FastAPI Backend (Python)
      ↓
CrewAI Crew Manager
      ↓  delegates
Specialist Agents
      ↓  call
Tools (your DB, signal engine, market data)
      ↓
Response flows back up to frontend
```

Your existing Next.js frontend does not change much. You add one API endpoint
that accepts a natural language query and returns the agent's response.

---

### Folder structure

```
backend/
├── agents/
│   ├── __init__.py
│   ├── manager_agent.py       ← AI Director
│   ├── dashboard_agent.py
│   ├── analysis_agent.py
│   ├── risk_agent.py
│   ├── screener_agent.py
│   ├── thesis_agent.py
│   ├── scenario_agent.py
│   └── backtesting_agent.py
├── crews/
│   ├── __init__.py
│   ├── analysis_crew.py       ← analysis + risk
│   ├── dashboard_crew.py      ← dashboard + alerts
│   └── manager_crew.py        ← full hierarchical crew
├── tools/
│   ├── __init__.py
│   ├── signal_tools.py        ← get_signal_scores, get_kpi_data
│   ├── portfolio_tools.py     ← get_positions, get_risk_metrics
│   └── market_tools.py        ← get_price_history, get_regime
└── api/
    └── ai_routes.py           ← FastAPI routes
```

---

## 7. The Manager Crew — Full Implementation Design

### manager_crew.py

```python
from crewai import Agent, Task, Crew, Process
from agents.analysis_agent import analysis_agent
from agents.risk_agent import risk_agent
from agents.scenario_agent import scenario_agent
from agents.dashboard_agent import dashboard_agent

# Manager Agent — the AI Director
manager = Agent(
    role="AlphaNeuron AI Director",
    goal="""Understand what the user needs and coordinate the right specialist
    agents to deliver the most useful answer for Indian equity analysis.
    Always be specific, cite signal values when available, and be honest
    about uncertainty.""",
    backstory="""You manage a team of specialist analysts covering Indian equities.
    Your team understands NMS, FRGS, institutional scoring, momentum regimes,
    and portfolio risk. You read the user's question, identify which combination
    of analyses is needed, delegate to the right agents, and synthesize their
    findings into one clear response.""",
    llm="deepseek/deepseek-chat",
    allow_delegation=True,
    verbose=True
)

# Manager Task — the entry point
manager_task = Task(
    description="""The user has asked: {user_query}

    Context:
    - Stock in focus (if any): {stock}
    - Current portfolio: {portfolio_context}
    - Market regime today: {regime}

    Determine what is needed, delegate to the right specialists,
    and produce a clear, actionable response.""",
    expected_output="""A complete response that:
    1. Directly answers the user's question
    2. Cites specific signal values (NMS, FRGS, institutional score)
    3. States conviction level and reasoning
    4. Highlights key risks
    5. Ends with a clear recommendation or next step""",
    agent=manager
)

# The full hierarchical crew
manager_crew = Crew(
    agents=[manager, analysis_agent, risk_agent, scenario_agent, dashboard_agent],
    tasks=[manager_task],
    process=Process.hierarchical,   # manager routes dynamically
    manager_agent=manager,
    verbose=True
)


def run_manager_crew(user_query: str, stock: str = "", portfolio_context: str = "", regime: str = "") -> str:
    result = manager_crew.kickoff(inputs={
        "user_query": user_query,
        "stock": stock,
        "portfolio_context": portfolio_context,
        "regime": regime
    })
    return str(result)
```

---

### analysis_agent.py

```python
from crewai import Agent
from tools.signal_tools import get_signal_scores, get_kpi_data, get_price_history

analysis_agent = Agent(
    role="Senior Stock Analyst",
    goal="""Produce a conviction-weighted analysis of an Indian equity
    using all available signal layers: momentum, institutional, regime, and fundamental.""",
    backstory="""You are an expert in Indian equity markets with deep knowledge of
    quantitative signals. You understand NMS (Net Momentum Score), FRGS (Forward
    Return Grade Score), institutional accumulation patterns, and market regime
    detection. You always ground your analysis in signal data, not opinions.""",
    llm="deepseek/deepseek-chat",
    tools=[get_signal_scores, get_kpi_data, get_price_history],
    verbose=True
)
```

---

### FastAPI route — ai_routes.py

```python
from fastapi import APIRouter
from pydantic import BaseModel
from crews.manager_crew import run_manager_crew

router = APIRouter(prefix="/api/ai")

class AIQueryRequest(BaseModel):
    query: str
    stock: str = ""
    portfolio_context: str = ""

@router.post("/query")
async def handle_ai_query(request: AIQueryRequest):
    result = run_manager_crew(
        user_query=request.query,
        stock=request.stock,
        portfolio_context=request.portfolio_context
    )
    return {"response": result}
```

---

### Frontend call — Next.js

```typescript
// hooks/useAIQuery.ts
const queryAI = async (query: string, stock?: string) => {
  const response = await fetch("/api/ai/query", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, stock })
  });
  const data = await response.json();
  return data.response;
};

// Usage anywhere in your app
const analysis = await queryAI("Analyse RELIANCE for a 3-month hold", "RELIANCE");
const briefing = await queryAI("Give me my morning briefing");
const risk = await queryAI("Am I over-concentrated in IT sector?");
```

---

## 8. Tools Layer — Connecting Agents to Your Data

Tools are the bridge between agents and your actual data.
Each tool is a plain Python function decorated with `@tool`.

```python
# tools/signal_tools.py
from crewai.tools import tool
from db import get_db_connection

@tool("Get Signal Scores")
def get_signal_scores(stock_symbol: str) -> dict:
    """
    Fetches the latest NMS, FRGS, institutional score, and momentum score
    for the given stock symbol from the database.
    Returns a dict with all signal values and their timestamps.
    """
    db = get_db_connection()
    row = db.execute(
        "SELECT * FROM signal_scores WHERE symbol = ? ORDER BY date DESC LIMIT 1",
        (stock_symbol,)
    ).fetchone()
    return dict(row) if row else {"error": f"No data for {stock_symbol}"}


@tool("Get KPI Data")
def get_kpi_data(stock_symbol: str, days: int = 90) -> list:
    """
    Returns the last N days of KPI calculations for a stock.
    Includes momentum layers, volume profile, and regime flags.
    """
    db = get_db_connection()
    rows = db.execute(
        "SELECT * FROM kpi_history WHERE symbol = ? ORDER BY date DESC LIMIT ?",
        (stock_symbol, days)
    ).fetchall()
    return [dict(row) for row in rows]


@tool("Get Portfolio Positions")
def get_portfolio_positions() -> list:
    """Returns current portfolio positions with size, entry price, and P&L."""
    db = get_db_connection()
    rows = db.execute("SELECT * FROM portfolio_positions WHERE active = 1").fetchall()
    return [dict(row) for row in rows]
```

---

## 9. Frontend Integration — How the UI Talks to Crews

### Where AI fits in your pages

| Page | AI trigger | Crew called | Response type |
|------|-----------|-------------|---------------|
| Dashboard | On load | Dashboard Crew | Morning briefing text |
| Stock Analysis | On stock select | Analysis Crew | Deep analysis |
| Portfolio | On load / on demand | Risk Crew | Risk narrative |
| Screener | On NL filter input | Screener Crew | Filtered list + explanation |
| Thesis Tracker | On earnings event | Thesis Crew | Grade + commentary |
| Chat/AI panel | Any user message | Manager Crew | Dynamic response |

### The AI Panel (most important)

A persistent chat panel in your app where the user types anything:

```
User: "Should I add more INFY or is IT sector overweight?"
AI Manager: [calls Analysis Agent + Risk Agent + Sector Agent]
         "Your IT allocation is currently 28% (threshold: 30%).
          INFY NMS is 72 (Strong). FRGS is B+. However, the regime
          detector shows sideways-to-bearish bias in IT sector this month.
          Verdict: Hold current position. Do not add until regime confirms."
```

This panel is the entry point for the full hierarchical crew.

---

## 10. Cost and Model Assignment

### Per-agent model strategy

| Agent | Model | Reason | Approx cost |
|-------|-------|--------|-------------|
| Manager | DeepSeek V3 | Needs strong reasoning for routing | ~₹0.02 per call |
| Analysis | DeepSeek V3 | Quality signal interpretation | ~₹0.03 per call |
| Thesis Tracker | DeepSeek V3 | Nuanced earnings analysis | ~₹0.03 per call |
| Scenario | DeepSeek V3 | Multi-variable reasoning | ~₹0.03 per call |
| Dashboard | Groq Llama 8B | Speed matters, simple summary | ₹0 (free tier) |
| Risk | Groq Llama 8B | Fast, structured output | ₹0 (free tier) |
| Screener | Groq Llama 8B | Fast NL → filter translation | ₹0 (free tier) |
| Backtesting | Groq Llama 8B | Explain numbers, not compute | ₹0 (free tier) |

**Estimated daily cost for personal use:** ₹2–15 depending on how many analyses you run.

### Switching models is one line

When you fine-tune your own model in Phase 4:

```python
# Before
analysis_agent = Agent(..., llm="deepseek/deepseek-chat")

# After Phase 4 fine-tuning
analysis_agent = Agent(..., llm="ollama/alphaneuron-analyst-7b")
```

No other code changes.

---

## 11. Phased Rollout Plan

### Phase 2A — First crew (single agent, no manager)

Start with one agent, no orchestration. Just prove the tool layer works.

```python
crew = Crew(
    agents=[analysis_agent],
    tasks=[analysis_task],
    process=Process.sequential
)
```

Goal: analysis agent reads your DB, produces a structured analysis. Nothing else.

---

### Phase 2B — Two-agent sequential crew

Add risk agent. Output of analysis feeds risk.

```
Analysis Agent → Risk Agent → Final response
```

Goal: one combined response that covers both signal quality and portfolio risk.

---

### Phase 2C — Full agent map, no manager

All agents defined. Frontend routes to the right crew per page.

```python
# Dashboard page → dashboard_crew
# Analysis page  → analysis_crew
# Portfolio page → risk_crew
```

Goal: every major page has AI context.

---

### Phase 3 — Manager Agent (hierarchical crew)

Add the AI Manager. User can ask anything from any page.

```python
crew = Crew(
    process=Process.hierarchical,
    manager_agent=manager,
    agents=[all_agents],
    ...
)
```

Goal: natural language AI panel that routes intelligently.

---

### Phase 4 — Adaptive loop agents

Add Hypothesis Agent and connect to signal_snapshots table.

```
signal_snapshots → Hypothesis Agent → Backtesting Agent → You confirm → Parameters update
```

Goal: quarterly self-improvement cycle. See [`vision.md`](vision.md) Phase 3.

---

## 12. What to Build First

### Week 1 — Prove the tool layer

1. Create `tools/signal_tools.py` with `get_signal_scores` reading from your DB
2. Write a standalone test (not in the app) — call the tool directly
3. Confirm it returns real data

### Week 2 — First agent

1. Create `analysis_agent.py` with the backstory and tool
2. Create one task: "Analyse RELIANCE"
3. Run it from a Python script, not the app yet
4. Read the output — refine the backstory/system prompt

### Week 3 — Wire to API

1. Create the FastAPI route `/api/ai/query`
2. Call it from Postman or curl
3. Confirm end-to-end: HTTP → crew → tool → DB → response

### Week 4 — Connect to frontend

1. Add the AI panel component to one page (Analysis page is best)
2. Call the API from the frontend
3. Display the response

**Do not build the Manager Agent until you have at least 2 specialist agents working.**
The manager is only useful when there are multiple agents to coordinate.

---

## Reference Links

- [CrewAI Docs](https://docs.crewai.com)
- [CrewAI GitHub](https://github.com/crewAIInc/crewAI)
- [CrewAI + Groq example](https://docs.crewai.com/concepts/llms)
- [CrewAI Tools guide](https://docs.crewai.com/concepts/tools)

---

*Last updated: 2026-05-24*
