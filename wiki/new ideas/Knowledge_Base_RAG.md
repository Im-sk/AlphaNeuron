# Knowledge Base + RAG — Idea & Design (AlphaNeuron)

> **Status:** Idea / exploration — **not canonical**.  
> When this ships, promote relevant parts into `wiki/` and `EXECUTION_PLAN.md`.  
> **System map:** Layer 6 in [`wiki/SYSTEM_ARCHITECTURE.md`](../wiki/SYSTEM_ARCHITECTURE.md).  
> **Agents:** [`wiki/CREWAI.md`](../wiki/CREWAI.md) — Principles Analyst agent.

---

## 1. The Idea in One Paragraph

Build a **separate knowledge layer** from the signal engine: curated investing wisdom stored as searchable chunks — **your playbook first** (how you twist and break classic rules), classical frameworks second (contrast and vocabulary only). At analysis time, use **RAG** to pull the right principles and let the AI explain *your quantitative signals* in **your voice**, with **facts from the engine** and **reasoning grounded in retrieved text**, not generic or orthodox book advice.

---

## 2. Why This Is Valid (and What It Is Not)

### Helps when you want

- “NMS is strong — how does this align with **margin of safety** thinking?”
- “Delivery spike + euphoric volume — **Psychology of Money** would flag recency bias here.”
- Narrative that connects **your KPIs** to **time-tested frameworks** the user trusts.

### Does not help when

- You expect the KB to **predict returns** better than the signal engine.
- You dump whole books in without chunking/metadata → vague, generic output.
- The model **hallucinates quotes** without retrieval.

### Competitive advantage

Not the model. Not pirated PDFs. It is:

1. Quality of **your signal data** (Phase 1 engine).
2. **Your playbook** — explicit rules for when you bend classic principles (see §10).
3. **Structured prompts** — signals first, *your* playbook second, books tertiary.
4. **Human approval** on anything that changes formulas (adaptive loop, separate track).

**Your edge is the twist.** The system should memorize how *you* twist rules, not preach the original principle. See [§10 Personal Playbook](#10-personal-playbook-over-canonical-books-core-design).

---

## 3. Terminology

| Term | Meaning | Use for AlphaNeuron |
|------|---------|---------------------|
| **Knowledge base (KB)** | Stored documents + chunks + metadata | **Yes — primary name** |
| **RAG** | Retrieve chunks at query time → inject into LLM prompt | **Yes — integration pattern** |
| **Knowledge model** | Often ambiguous; sometimes a fine-tuned model | Avoid; say KB + RAG |
| **Fine-tuned model** | Weights trained on your data | Phase 4+ ([`wiki/AI_Vision.md`](../wiki/AI_Vision.md)); different from KB |

---

## 4. Separation from the Signal Engine

```
┌─────────────────────────────────────────────────────────────┐
│  SIGNAL ENGINE (Layer 4) — deterministic, source of truth   │
│  NMS · FRGS · institutional · delivery · regime · composite │
└──────────────────────────────┬──────────────────────────────┘
                               │ numbers only
                               ▼
┌─────────────────────────────────────────────────────────────┐
│  AI + RAG (Layers 6–8) — language & interpretation          │
│  "Signals show X. Your playbook: Y. (Optional book contrast: Z)"│
└─────────────────────────────────────────────────────────────┘
```

| Layer | Owns | Must never |
|-------|------|------------|
| Signal engine | All KPI numbers | Use LLM to compute scores |
| Knowledge base | Principles, frameworks, excerpts | Override or replace signals |
| RAG + agents | Explanation, tension, education | Invent KPI values |

---

## 5. Architecture (Planned)

```mermaid
flowchart TB
  subgraph Sources
    PC[Principle cards you write]
    PD[Public domain texts]
    LTR[Letters · filings · RBI/NSE docs]
    SUM[Your book summaries — not full copyrighted PDFs]
  end

  subgraph Ingest
    Chunk[Chunk 500–1000 tokens]
    Meta[Tag: theme · author · horizon · regime]
    Emb[Embed — bge-small or OpenAI small]
  end

  subgraph Store
    Raw[knowledge/ markdown in repo]
    Vec[(Chroma local or pgvector later)]
  end

  subgraph Runtime
    Q[User / agent query + stock context]
    Ret[Top-k retrieval + metadata filters]
    Prompt[Signals JSON + retrieved excerpts]
    LLM[DeepSeek / Groq / Ollama]
    Out[Structured answer]
  end

  Sources --> Chunk --> Emb --> Vec
  Raw --> Chunk
  Q --> Ret --> Vec
  Ret --> Prompt
  Engine[Signal engine API] --> Prompt
  Prompt --> LLM --> Out
```

---

## 6. What to Store (Content Strategy)

### Tier 1 — Start here (no RAG infra required)

Hand-written **personal playbook cards** in Markdown (~20–30 to start).  
Tag every chunk with `author: user` and `authority: primary` so RAG prefers them over book content.

```markdown
# When I ignore weak FRGS on a momentum name
## My rule
If NMS > 70 AND institutional rising 3Q AND regime ≠ bear, I accept weak FRGS.
## When I don't
over_extended flag → never add regardless of story.
## Twist vs classic value
Books stress valuation first; I trade institutional flow + regime first in India midcaps.
## Example
RELIANCE Mar 2024 — ...
```

**Write your twists first.** Only then add optional “classic view” cards for contrast (`author: canon`).

Suggested starter themes **for your playbook**:

| Theme | Your-playbook examples |
|-------|------------------------|
| Momentum vs value | When you ignore FRGS / margin of safety |
| Regime | When you add in sideways vs only in bull |
| Institutional | When FII/DII flow overrides weak fundamentals |
| Risk | Your position sizing and sector caps (not generic 5%) |
| Behavior | Your rules for FOMO, averaging down, cutting losers |
| Process | When you journal, when you skip earnings plays |

Optional **canon reference** cards (secondary, `author: canon`):

| Theme | Examples |
|-------|----------|
| Value | Margin of safety, circle of competence, Mr. Market |
| Behavior | Recency bias, loss aversion, narrative fallacy |

### Tier 2 — Safe external sources

| Source | License | Good for |
|--------|---------|----------|
| Buffett / Munger letters | Public | Capital allocation, quality |
| RBI / SEBI / NSE circulars | Public | Regulatory context |
| Company annual reports (excerpts you select) | Public filings | Sector-specific |
| Your own reading notes | You own | Book ideas without full text |

### Tier 3 — Avoid (legal + quality)

| Source | Why not |
|--------|---------|
| Full PDFs of *Intelligent Investor*, *Psychology of Money*, etc. from random sites | Copyright; product risk |
| Unchunked 400-page dumps | Poor retrieval; generic answers |
| Expecting RAG to replace reading the book | KB supplements judgment, not replaces it |

---

## 7. Storage & Retrieval Design

### Recommended stack (solo / Phase 2)

| Piece | Choice | Notes |
|-------|--------|-------|
| Raw files | `backend/knowledge/` or repo `knowledge/` | Git-versioned |
| Chunk size | 500–1000 tokens, ~10% overlap | Tune per card length |
| Embeddings | `BAAI/bge-small-en-v1.5` or `text-embedding-3-small` | Cheap, good enough |
| Vector DB | **Chroma** (local, simplest) → **pgvector** when on Postgres | Avoid second DB until needed |
| Metadata | `theme`, `author`, `authority`, `source`, `horizon`, `regime`, `market` | `author=user` + `authority=primary` boosted at retrieval |

### Schema (conceptual)

```
knowledge_documents: id, title, source, license, ingested_at
knowledge_chunks: id, document_id, text, embedding, themes[], page_ref
```

### Retrieval query

Embed: `user_question + stock + top signal summary (NMS, regime, decision_signal)`

Default filters: `author:user` (or `authority:primary`) — fall back to `author:canon` only if user enables Compare / Outside lens.

Filters example: `theme:value AND horizon:long AND author:user`

Top-k: 3–6 chunks (don't flood context); at least 2 from personal playbook when available

---

## 8. Agent Integration (CrewAI)

New specialist: **Principles Analyst**

```python
principles_agent = Agent(
    role="Investing Principles Analyst",
    goal="Interpret signals through the USER's playbook first; use classical frameworks only for contrast or when asked",
    backstory="""Primary authority: retrieved chunks tagged author=user.
    Secondary: quantitative signals from tools (never invent numbers).
    Tertiary: classical frameworks (author=canon) — contrast only unless user requests an outside lens.
    When book wisdom and user playbook conflict, state both; default to user playbook.
    Never recommend against the user's stated rules without flagging the conflict explicitly.""",
    tools=[search_knowledge_base, get_signal_scores],
    llm="deepseek/deepseek-chat",
)
```

| Agent | Uses KB? |
|-------|----------|
| Principles Analyst | Primary |
| Analysis Agent | Optional (“value lens” requests) |
| Manager Agent | Delegates when user asks “what would Graham say?” |

### Forced output structure (prompt)

1. **Signal facts** — from engine only (cite NMS, FRGS, institutional, regime).
2. **Your playbook** — retrieved `author=user` rules that apply to this setup.
3. **Agreement / tension** — signal vs your rule; optional signal vs classic canon if Compare mode.
4. **No buy/sell** — observations only (same rule as `AI_ARCHITECTURE.md`).

---

## 9. Example User Experience

**User:** “Is RELIANCE a good long-term hold given current scores?”

**System:**

1. Engine: NMS 68, FRGS B+, institutional 74, regime sideways.
2. RAG retrieves: margin of safety, concentration risk, energy cyclicality cards.
3. Principles Analyst + Analysis Agent synthesize:

> **Signals:** Institutional score 74 with stable delivery; NMS moderate, not extended.  
> **Value lens (retrieved):** Margin of safety favors visible cash flows and price vs replacement cost — verify vs your intrinsic band.  
> **Tension:** Strong institutional flow in a sideways regime — momentum quality without clear trend confirmation.  
> **Your playbook:** Rule #7 — don’t add until delivery confirms; current delivery OK but regime sideways → watch, don’t add.  
> **Optional canon contrast:** Textbook value would want stronger FRGS before sizing up.

---

## 10. Personal Playbook Over Canonical Books (Core Design)

Classic books state **old principles**. Real edge comes from **when and how you bend them**.  
AlphaNeuron must suggest in **your way**, not preach orthodox Graham/Kahneman by default.

### The wrong default vs what you want

| Wrong default | What you want |
|---------------|----------------|
| “Graham says margin of safety → hold” | “In *my* framework, strong NMS + weak FRGS in sideways regime → I still pass — here’s why” |
| Orthodox value lens | **Your** lens: when to bend rules, when to ignore them |
| Generic investing wisdom | **Your** decision history encoded |

Books = shared language. **Your twists** = the product.

### Four layers — retrieval priority

```
1. YOUR PLAYBOOK (primary)     ← how you actually trade — author=user
2. YOUR DECISION LOG           ← approve / reject / edit in the app
3. YOUR SIGNAL RULES           ← engine (NMS, FRGS, regime…) — Layer 4
4. CLASSICAL BOOKS (reference) ← contrast only — author=canon
```

RAG and agents retrieve **layers 1–2 first**. Layer 4 only when useful or user asks.

```mermaid
flowchart TB
  Q[User question + signals] --> R1[Retrieve author=user top-k]
  R1 --> Enough{Enough context?}
  Enough -->|yes| Prompt[Build prompt]
  Enough -->|no + Compare mode| R2[Retrieve author=canon]
  R2 --> Prompt
  Engine[Signal engine JSON] --> Prompt
  Prompt --> LLM[Answer in your voice]
```

### Encode your principles (not only theirs)

Each **playbook card** should include:

| Section | Purpose |
|---------|---------|
| **My rule** | What you actually do |
| **When it applies** | Signals, regime, sector, horizon |
| **When I break the classic rule** | Explicit twist |
| **Anti-pattern** | “Never do X even if book says Y” |
| **Example** | Real ticker + date (optional) |

Store under `knowledge/playbook/` with metadata `author=user`, `authority=primary`.

### Log disagreements with “the book”

When you or the AI notice tension, persist a **playbook tension** record (Phase 2+):

| Field | Example |
|-------|---------|
| `canonical_view` | “Value investing: don’t pay up without margin of safety” |
| `my_view` | “I pay up when delivery + FII accumulation align 2+ quarters” |
| `signal_context` | NMS 78, FRGS C, inst 81, regime sideways |
| `outcome` | took trade / skipped / open / closed P&L |

RAG then retrieves **your** tension notes — not Chapter 8 of a famous book.

Suggested table: `playbook_tensions(id, symbol, date, canonical_view, my_view, signal_snapshot_json, outcome, created_at)`.

### Learn from what you actually did

| Event | System learns |
|-------|----------------|
| Approve AI suggestion | “Matched my style” → positive example for retrieval / fine-tune |
| Reject or edit response | “Too bookish / too conservative” → negative example |
| `signal_snapshots` + your action (add / trim / watch) | “When I twisted the rule, did it work?” |

Phase 3 adaptive loop optimizes **your** formula weights and hit rate — not Graham’s.  
Phase 4 fine-tune on **your** analyses and corrections — not pirated book corpora.

### UI modes (simple, high impact)

| Mode | RAG filter | Voice |
|------|------------|-------|
| **My lens** (default) | `author=user` only | Your playbook + signals |
| **Compare** | `author=user` + `author=canon` | Side-by-side: your rule vs classic |
| **Outside lens** | `author=canon` (user picks theme) | “What would Graham say?” on demand |

Default = **your way**. Books on demand, not by default.

### Engine + playbook together

The KPI engine already encodes part of “your way” (weights, regime, when FRGS is ignored in code or config).

```
Engine:  "NMS 72, FRGS weak, decision = WATCH"
Your KB: "Matches playbook rule #7 — don't add until delivery confirms"
Books:   (optional) "Textbook value would want stronger FRGS"
```

**Correct suggestion** = aligned with **engine + your playbook**, not the book alone.

### Bottom line

| Question | Answer |
|----------|--------|
| Can the system suggest in *my* way? | **Yes** — if KB is mostly **your playbook + your logs**, not famous books. |
| Are old book principles useless? | No — good for **vocabulary and contrast**, bad as **default decision logic**. |
| Best method? | Playbook cards you write → RAG boosts `author=user` → log approve/reject → fine-tune on your text later. |
| What to avoid? | RAG over full copyrighted books that push generic orthodox answers. |

---

## 11. Phased Rollout

| Phase | Work | Depends on |
|-------|------|------------|
| **Now (Phase 1)** | Write 20 **playbook** cards (`author=user`); optional 5 canon contrast cards | Nothing |
| **Phase 2A** | Chroma + ingest script + `search_knowledge_base` tool | AI skills layer |
| **Phase 2B** | Principles Analyst in CrewAI | CREWAI manager optional |
| **Phase 3** | Log which principles were cited when signals worked/failed | `signal_snapshots` + claims |
| **Phase 4+** | Fine-tune on *your* approved analyses, not raw books | Labeled history |

**Not blocking Phase 2 gate** — can run parallel to first `/api/ai/chat` ship.

---

## 12. Minimal Build Checklist (when you start)

- [ ] Create `knowledge/playbook/` with 5 **your-rule** cards (e.g. ignore weak FRGS when…, regime gate, sector cap, when you cut losers, delivery confirm rule)
- [ ] Optional `knowledge/canon/` with 2–3 contrast-only cards (`author=canon`)
- [ ] `scripts/ingest_knowledge.py` — chunk, embed, load Chroma
- [ ] `@tool search_knowledge_base(query, themes?)` for CrewAI / skills
- [ ] Test: fixed query + RELIANCE signal JSON → verify citations match retrieved chunks
- [ ] UI: optional “Principles” section on Analysis page or Intelligence chat

---

## 13. Open Questions (decide later)

1. **Chroma vs pgvector first?** — Chroma for speed; migrate with Postgres in Phase 4.
2. **Hindi/regional content?** — Separate embedding model or multilingual bge.
3. **User-uploaded notes?** — Personal KB per user vs global KB.
4. **Canon library (KPI §12.9)** — Overlap with rule packs; merge or keep separate?
5. **Promote to wiki?** — When first ingest script merges, add `KNOWLEDGE_BASE.md` under `wiki/` and link from `EXECUTION_PLAN.md`.
6. **Playbook tensions table** — ship with Phase 2B or Phase 3?

---

## 14. Related Docs

| Doc | Role |
|-----|------|
| [`wiki/SYSTEM_ARCHITECTURE.md`](../wiki/SYSTEM_ARCHITECTURE.md) | Layer 6 in full stack |
| [`wiki/CREWAI.md`](../wiki/CREWAI.md) | Multi-agent wiring |
| [`wiki/AI_ARCHITECTURE.md`](../wiki/AI_ARCHITECTURE.md) | AI rules, skills, streaming UI |
| [`wiki/AI_Vision.md`](../wiki/AI_Vision.md) | Fine-tuning vs RAG long-term |
| [`new ideas/New feature and kpi ideas.md`](New%20feature%20and%20kpi%20ideas.md) | Other experimental ideas (embeddings mentioned there too) |

---

*Created: 2026-05-28 · Updated: 2026-05-28 (§10 personal playbook) — living idea doc*
