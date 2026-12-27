# Analyze page (`/analyze`)

**Route:** Portfolio analysis — Phase 2.  
**Code:** [`frontend/src/pages/AnalyzePage.tsx`](../frontend/src/pages/AnalyzePage.tsx)

All expandable cards are **collapsed by default** — click the header to open each one.

---

## Cards in order (top → bottom)

### 1. KPI Basket Tiles (always visible)

**Component:** `KpiBasketTiles.tsx`

Four tiles: Momentum basket · Trend basket · Fundamental basket · Your Portfolio.

| Field | What it shows |
|-------|--------------|
| **Large %** | Last daily basket index move vs previous trading day. Label = "Today" only if latest point is today's date; otherwise shows "Last session (date)". |
| **This week** | WTD return from Monday open to latest. Portfolio tile uses day P&L % when available. |
| **Health chip** | Green/amber/red — basket cache completeness across 24 combos (4 ranges × 2 top_n × 3 cadences). Hover for details. |
| **Click** | Opens detail modal: range chart vs NIFTY 50, stats, reshuffle dates. |

**Why it shows 0.00%:** The tile is the equal-weight basket index — individual movers cancel each other out. Normal.

---

### 2. KPI Baskets vs Benchmarks (expandable)

**Component:** `KpiBasketPanel.tsx`

Full line chart comparing Momentum / Trend / Fundamental baskets against NIFTY 50, Midcap, Smallcap benchmarks + your portfolio line.

**Controls:**
- Range: 1M / 3M / 6M / 1Y
- Top 5 or Top 7
- Cadence: Weekly / Bi-weekly / Monthly (how often the basket reshuffles)

**Footer:** Current holdings per basket + last reshuffle changes (who entered / left).  
**Data:** Precomputed in `kpi_basket_cache_snapshots`. Refreshed hourly during market hours + forced rebuild at 17:15 IST.

---

### 3. Breakout Scanner (expandable)

**Component:** `StrategyScanner.tsx`

Stocks from your watchlists near 52-week high with high-volume confirmation.

**Columns:** Price · 3M sparkline · Distance below 52W high · EMA220 stop · Stop-risk bar · High-vol days · TradingView link

---

### 4. IPO Scanner (expandable)

**Component:** `IpoStrategyScanner.tsx`

Recent IPO listings cross-referenced against your watchlists. Shows metrics + refresh.

---

### 5. Recovery Rally Scanner (expandable)

**Component:** `NearLowScanner.tsx`

Stocks recovering from 52W/26W low, above EMA50, with min 3M return + high-vol days.

**Columns:** Recovery bar · EMA50 vs price · 3M return · Distance below 52W high

---

### 6. 100X Multibagger Research (expandable)

**Component:** `MultibaggerDashboard.tsx`

Two tabs:

| Tab | Purpose |
|-----|--------|
| **Scanner** | Filter NSE stocks by mcap, sales CAGR, ROCE, ROE, FII buying, min score. Add to research list. Shows legacy **Multibagger Score** (0–100) + new **NMS-MB score** side-by-side. |
| **Research list** | Tier A/B/C cards (A = 90+, B = 80–89, C = 70–79). Update quarterly scores, add moat/mgmt/order book/risk notes, view score history chart. |

**Scoring — two scores shown:**
- **Multibagger Score (legacy):** old weights, no promoter pillar. Still the primary displayed score.
- **NMS-MB (New):** reweighted — earnings visibility 18%, order book 12%, promoter quality 5%, etc.

**How to improve scores:** Edit the research card → score_mgmt_execution, score_order_book, score_capex, score_moat, score_industry_tailwind (all 0–10). Auto-calculated pillars (revenue, earnings, margins, institutional, valuation) update from fundamentals.

---

### 7. Position & Exit Planner (expandable)

**Component:** `PositionExitPlanner.tsx`

Two tabs:

| Tab | Purpose |
|-----|--------|
| **New Trade** | Enter capital, risk %, entry, stop → get qty, position cost, amount at risk, 1R/2R/3R targets. Save plan. |
| **Holding Exits** | Pick an existing holding → set stop/target → get risk:reward, amount at risk, distances. Save plan. |

**Saved plans** (below tabs): live status per plan — On plan / Near stop / **STOP HIT** / **TARGET HIT**. Mark closed or delete.

---

### 8. Portfolio Optimizer (expandable) ⭐ New

**Component:** `PortfolioOptimizerPanel.tsx`

The capital allocation intelligence engine. Answers: **"Given the companies I own, where should my next ₹1 go?"**

**Setup:** Set your target holdings (default 15) → Save → Refresh Analysis.

**Overview KPIs (top):**
- Holdings / Target
- Portfolio Conviction (avg across all holdings)
- Avg Growth Visibility
- Avg Thesis Health

**5 tabs:**

#### Rankings tab
All holdings ranked by Capital Allocation Score (highest = best opportunity). Click any row for a deep-dive modal showing all scores + why this recommendation.

| Column | Meaning |
|--------|---------|
| **Conviction** | Business quality + GV + MPS + valuation + execution (0–100) |
| **Growth Vis.** | Revenue/earnings trajectory, TAM, order book, capacity (0–100) |
| **MPS** | Multibagger Potential Score — 5–10Y scalability (0–100) |
| **Thesis** | Strong / Stable / Weakening / Broken |
| **Rec** | ACCUMULATE / CORE HOLD / HOLD / CONSOLIDATE / EXIT WATCH |
| **Conf** | High / Medium / Low — degrades when fundamentals missing |

**Note:** Scores are Medium confidence for most stocks until you enter manual pillar scores in the Multibagger Research CRM (order book, capex, mgmt, moat, industry = default 5/10 until overridden).

#### Next ₹1 tab
Top 7 holdings by Capital Allocation Score with:
- Current weight % → Target weight %
- Why this recommendation (one-line reason)
- Thesis health label

#### Transitions tab
Every time a holding's recommendation changes (e.g. HOLD → ACCUMULATE), it's recorded here with the date and reason. Builds up over time as fundamentals refresh.

#### Sectors tab
Holdings grouped by sector. Shows:
- Count and % of portfolio per sector
- Average capital allocation score
- Flag: "Multiple holdings competing for same capital" when 3+ in a sector

#### Replace tab
When portfolio count > target, shows the weakest holders by conviction score — potential consolidation candidates. No automatic action — user decides.

---

## Score confidence guide

| Confidence | Meaning | How to improve |
|------------|---------|---------------|
| **High** | Fundamentals available (profit/sales growth, ROE) + momentum ranks | Usually auto-populates when Yahoo has data |
| **Medium** | Partial fundamentals — some pillars missing | Wait for fundamentals refresh or add Screener when available |
| **Low** | Minimal data — mostly default neutral scores | Add manual scores in Multibagger Research CRM |

**Market Engine KPIs (NMS/Phase/EGR — from B-track) pending D6:** Capital Allocation score will improve further once B-track rerating KPIs are wired into the optimizer. Currently shows "Market KPIs pending" warning.

---

## Related docs

| Doc | Use |
|-----|-----|
| [`BUILD_TRACKER.md`](BUILD_TRACKER.md) | Full feature list, status, files touched |
| [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) | Momentum, Trend, Fundamental score formulas |
| [`NMS_NEXT_MULTIBAGGER_SCORE.md`](NMS_NEXT_MULTIBAGGER_SCORE.md) | NMS-MB spec and pillar mapping |
| [`Portfolio Intelligence Engine.md`](../new%20ideas/Portfolio%20Intelligence%20Engine.md) | Full Portfolio Optimizer spec |
| [`PERFORMANCE_CHART_LOADING.md`](PERFORMANCE_CHART_LOADING.md) | Why portfolio performance chart API can be slow |
