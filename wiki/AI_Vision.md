# AlphaNeuron — Long-Term Vision

> This document captures the strategic thinking behind how AlphaNeuron will grow
> from a rules-based signal engine into a self-improving AI-native platform.
> Use it to track where you are, where you are going, and why decisions were made.
>
> **Maintenance rule:** update this file when a major strategic direction changes.
> Cross-links: [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) for technical design,
> [`EXECUTION_PLAN.md`](EXECUTION_PLAN.md) for sequencing,
> [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) for signal formulas.

---

## Table of Contents

- [1. Training on Cloud — What It Means](#1-training-on-cloud--what-it-means)
- [2. Hardware Strategy — Local vs Cloud LLM](#2-hardware-strategy--local-vs-cloud-llm)
- [3. Fine-tuned Model vs Cloud Model — Honest Comparison](#3-fine-tuned-model-vs-cloud-model--honest-comparison)
- [4. The Real Vision — Adaptive Self-Improving System](#4-the-real-vision--adaptive-self-improving-system)
- [5. Phased Architecture Progression](#5-phased-architecture-progression)
- [Summary — Where You Are, Where You Are Going](#summary--where-you-are-where-you-are-going)

---

## 1. Training on Cloud — What It Means

"Training on cloud" means the heavy computation (billions of weight updates) happens
on a rented GPU machine, not your laptop. Your laptop only writes code and monitors
progress.

```
Your laptop (write code + prepare dataset)
        ↓
Upload to cloud GPU (Google Colab free / Kaggle free / RunPod paid)
        ↓
Training runs on cloud GPU — model weights update
        ↓
Download finished model weights to your machine
        ↓
Run locally via Ollama  OR  deploy to HuggingFace / Together.ai
```

### What this means in practice

- You take an open source model (e.g. Meta's Llama 3.1 8B from HuggingFace)
- Fine-tune it on your own dataset on a free Colab T4 GPU (~80 minutes for a 7B model)
- The resulting model weights are yours — run them anywhere
- A basic 16GB laptop is enough to write the training code; the GPU does the math

### Free cloud GPU options for learning

| Platform | GPU | VRAM | Cost | Best for |
|----------|-----|------|------|---------|
| Google Colab free | T4 | 16GB | Free (session limits) | Learning, small models up to 7B |
| Kaggle notebooks | P100 | 16GB | Free, 30h/week | More reliable than Colab |
| RunPod spot | A100 40GB | 40GB | ~₹30–50/hr | Larger models, production runs |

### Tools (learn these for ML engineering)

- **Unsloth** — 2x faster training, 60% less memory, beginner friendly
- **LoRA / QLoRA** — fine-tunes only a small subset of parameters; 70–80% cheaper than full fine-tuning with minimal quality loss
- **HuggingFace** — where models live; where you push your fine-tuned adapters
- **Ollama** — runs fine-tuned models locally on your machine

---

## 2. Hardware Strategy — Local vs Cloud LLM

### The honest math for a single-user app

At personal usage (~1.5M tokens on heavy days, ~200–300K on normal days):

| Provider | Model | Monthly cost |
|----------|-------|-------------|
| **Groq free tier** | Llama 3.1 8B (840 tok/s) | **₹0** |
| **Groq free tier** | Llama 3.3 70B | **₹0** (1,000 req/day limit) |
| **DeepSeek API** | V3.2 (best quality/cost) | **₹300–800** |
| OpenAI | GPT-4o-mini | ~₹300–500 |
| Claude Pro subscription | Web chat only | **₹1,700 — does NOT cover your app's API** |

**Key insight:** Claude Pro / any subscription is for your personal chat use.
Your app's API calls are billed separately — always pay-per-use.

### Hardware recommendation

- **Buy a mid-range laptop** (M3/M4 MacBook Air 16GB, ~₹80,000–1,20,000)
- Do **not** spend extra specifically for 48GB RAM to run local LLMs
- Use Groq free tier + DeepSeek API for the app; Colab for training
- The ₹1–1.5L saved is better spent on cloud GPU credits when you need real training

### When local models make sense

- Development and testing (zero cost, private, no internet needed)
- Running Ollama with Qwen 3 8B or Llama 3.2 3B for fast iteration
- Offline demos

---

## 3. Fine-tuned Model vs Cloud Model — Honest Comparison

### What fine-tuning actually solves

| Fine-tuning solves | Fine-tuning does NOT solve |
|-------------------|--------------------------|
| Model learns your vocabulary — NMS, FRGS, Recognition Phase, etc. | Model cannot update weights after deployment |
| Model outputs in your exact format every time | Model doesn't learn from new market data in production |
| Model explains signals in your app's style | Model cannot autonomously change formulas |
| Model understands Indian market context | Model cannot backtest or validate its own suggestions |

**Fine-tuning is a snapshot in time.** Once trained the model's knowledge is frozen.
It reasons well about what it learned, but cannot learn more by itself at runtime.

### When fine-tuning becomes worth doing

**Not before you have:**
- 6+ months of signal performance data (signal_snapshots table)
- Examples of good analyses the model produced
- Your corrections and approvals stored as labeled training pairs

That accumulated history becomes your training dataset.
Fine-tuning on your own history creates a model that reasons exactly like you want.
Retrain every 3–6 months as more data accumulates.

### The real competitive advantage

Not the model size. Not whether it is fine-tuned. It is:

1. Quality of your signal data (Phase 1 — what you are building now)
2. The feedback loop — tracking what worked, learning from it over time
3. System prompt quality — clear domain knowledge injected every call
4. Human-in-the-loop — your judgment applied to model suggestions

A well-designed agentic workflow with Llama 8B (free) beats a fine-tuned model used poorly.

---

## 4. The Real Vision — Adaptive Self-Improving System

What you described: model understands the market, rebalances formulas, backtests,
confirms with you, makes the core engine more perfect over time.

This is an **adaptive self-improving system**. It is not one thing — it is several
layers working together.

### How it works

```
Signal performance tracked over time (signal_snapshots table)
        ↓
Analysis Agent reads 60–90 days of performance data
"Institutional weight 40% is causing false positives in sideways markets"
        ↓
Hypothesis Agent suggests formula revision
"Try 32% institutional + 38% price action in detected sideways regime"
        ↓
Backtesting Agent runs both versions on historical data (pure Python/pandas)
"New weights improve 3M forward return spread by 1.4%"
        ↓
Presents to you for confirmation (UI in your app)
"Backtest shows improvement. Adopt these weights?"
        ↓
You approve → Python updates formula parameters
        ↓
Cycle repeats in 3 months
```

### Roles in the system

| Layer | Responsibility | Technology |
|-------|---------------|------------|
| Signal tracking | Stores scores over time | signal_snapshots DB table |
| Performance analysis | Reads snapshots, measures accuracy | LLM + Python |
| Hypothesis generation | Suggests formula changes | LLM reasoning |
| Backtesting | Runs historical validation | Pure Python / pandas |
| Human confirmation | You review and approve | UI in your app |
| Parameter update | Applies new weights | Config file or DB row |
| Retraining (later) | Collects good examples → retrains model | Quarterly process |

**The model is the reasoner. Python does the math. You are the approver.**

The model never changes formulas autonomously. Every change requires your sign-off.
This is the right design — it keeps you in control while the system learns.

---

## 5. Phased Architecture Progression

### Phase 1 — Now (Signal Engine, Single User)

**Goal:** Build and validate the signal engine. Collect the data that everything else depends on.

- Use cloud LLM with carefully written system prompts
- Focus on building signal_snapshots table — this is future training data
- Build core engine correctly — AI quality is bounded by signal quality
- Ollama locally for development; Groq free tier for testing
- Fine-tuning: not needed yet

**Status:** In progress. See [`EXECUTION_PLAN.md`](EXECUTION_PLAN.md) Phase 1 gate.

---

### Phase 2 — AI Foundation (Intelligence Layer)

**Goal:** Wire the AI layer on top of the validated signal engine.

- Multi-agent routing: one model per task type, cheapest model that passes quality
- System prompts carry domain knowledge (signal definitions, Indian market context)
- Start collecting: good responses, your corrections, approved vs rejected suggestions
- Groq Llama 8B for fast/simple agents; DeepSeek V3.2 for analytical agents

**Recommended agent map:**

| Agent | Task | Model tier |
|-------|------|-----------|
| Dashboard Agent | Morning briefing, panel summaries | Groq Llama 8B (fast, cheap) |
| Analysis Agent | Deep stock analysis, signal explanation | DeepSeek V3.2 (quality) |
| Screener Agent | Natural language watchlist filter | Groq Llama 8B |
| Thesis Tracker Agent | Earnings vs guidance grading | DeepSeek V3.2 |
| Scenario Agent | Multi-scenario hypothesis | DeepSeek V3.2 |
| Backtesting Agent | Explain backtest results (not compute) | Groq Llama 8B |
| Risk Agent | Portfolio risk narrative, alerts | Groq Llama 8B |

**Status:** Not started. Blocked by Phase 1 gate.

---

### Phase 3 — First Adaptive Loop (6–12 months of data)

**Goal:** Build the feedback loop that makes the engine improve over time.

- Analysis agent reads signal_snapshots; identifies underperforming weights
- Hypothesis agent suggests formula revisions
- Backtesting agent validates in Python against historical data
- You approve or reject via UI
- Parameters update; cycle repeats quarterly

This is the beginning of the self-improving system.
No fine-tuning yet — accumulate labeled examples first.

**Status:** Not started. Requires Phase 2 complete + 6+ months of signal data.

---

### Phase 4 — Fine-tuning (Year 2+)

**Goal:** Train a model on your accumulated domain data.

- Dataset: 6–12 months of good analyses, your corrections, approvals
- Method: QLoRA fine-tuning on Qwen 3 7B or Llama 3.1 8B (free Colab or RunPod)
- Tools: Unsloth + LoRA, HuggingFace for model hosting
- Cost: ~₹0 on Colab free; ~₹400–800 for a full run on RunPod
- Retrain every 3–6 months as new data accumulates
- Result: model that reasons in your app's style, knows your domain deeply

**Status:** Future. Requires Phase 3 data accumulation.

---

### Phase 5 — Full ML Engineering Loop (Year 3+)

**Goal:** Continuous improvement cycle.

```
Production signals + user feedback
        ↓
Labeled dataset (good outputs, corrections, approvals)
        ↓
Quarterly fine-tuning run (cloud GPU, ~4–8 hours)
        ↓
New model version deployed
        ↓
Performance tracked → feeds next cycle
```

This is how production ML systems work at real companies.
You will have built the skill and the data pipeline to do this by this point.

---

## Summary — Where You Are, Where You Are Going

### Right now

| Question | Answer |
|----------|--------|
| Best setup for development | Ollama local (free) + Groq free tier (free) |
| Best setup for production | Groq Llama 8B (fast/cheap agents) + DeepSeek V3.2 (quality agents) |
| Monthly cost, single user | ₹0–800 depending on usage |
| Should you fine-tune now? | No — build signal data first |
| Should you buy 48GB laptop? | No — mid-range + cloud GPU is better value |
| Claude Pro subscription | Useful for your personal dev chat, not for your app's API |

### The core insight

> The competitive advantage is not the model.
> It is the quality of the signal data and the feedback loop you build.
> The model is a reasoning engine on top of your engine.
> Build the engine first. Let the AI serve it.

### Where you are moving

```
Today          →  Phase 2        →  Phase 3          →  Phase 4+
Rules engine      AI layer           Adaptive loop        Fine-tuned model
(build signals)   (wire agents)      (self-improving)     (your domain model)
```

Every phase depends on the previous one being solid.
The signal_snapshots table you start collecting now is the seed for everything in Phase 3 and 4.

---

*Last updated: 2026-05-23*
