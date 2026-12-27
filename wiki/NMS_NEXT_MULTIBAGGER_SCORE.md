# NMS — Next Multibagger Score (future KPI)

**Status:** **Shipped** (2026-08-19, BUILD_TRACKER C1) as `nms_mb_score` — `compute_nms_mb_score` in `growth_pillars` / `multibagger_service.py`, shown on the Analyze multibagger dashboard (reweighted pillars + Promoter Quality). The checklist near the end of this doc was written before the build and was not re-ticked item by item (2026-12-25); treat the code as the source of truth.  
**Related (shipped):** [100X Multibagger Research Dashboard](ANALYZE_PAGE.md#4-100x-multibagger-research-shipped) on `/analyze` uses a **Multibagger Score (0–100)** with overlapping pillars but **different weights** and tier labels.  
**Naming note:** [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) **§12.13** defines a different **NMS = Narrative Momentum Score** (price/narrative rerating on the Portfolio watchlist). This document is **NMS = Next Multibagger Score** (fundamental multibagger lens on Analyze). Use **NMS-MB** or **Next Multibagger Score** in code/UI if both coexist.

---

## 1. Intent

Identify companies **before** they become multibaggers — not by tracking price momentum alone, but by scoring **earnings visibility, scalability, execution, order book, capacity, margins, institutions, valuation, and promoter quality**.

NMS is the **evolved headline KPI** for the Multibagger Research workflow: scanner shortlist → research CRM → quarterly snapshots → tier classification.

---

## 2. Formula (proposed v1)

Each pillar is scored **0–10** (same scale as current multibagger sub-scores). Weights sum to **1.00**.

```
NMS = 0.18 × Future Earnings Visibility
    + 0.15 × Revenue Scalability
    + 0.12 × Order Book Strength
    + 0.10 × Management Execution
    + 0.10 × Industry Runway
    + 0.10 × Capacity Expansion
    + 0.08 × Margin Expansion Potential
    + 0.07 × FII/DII Accumulation
    + 0.05 × Valuation Comfort
    + 0.05 × Promoter Quality
```

**Display:** `NMS_display = NMS × 10` → **0–100** on tiles, tables, and quarterly history (consistent with current Multibagger Score UX).

| Pillar | Weight | Role |
|--------|--------|------|
| Future Earnings Visibility | 18% | Can earnings keep compounding? (profit CAGR, ROE, guidance track record) |
| Revenue Scalability | 15% | Top-line runway (sales CAGR, addressable market proxy) |
| Order Book Strength | 12% | Demand visibility (OB / revenue, backlog growth) |
| Management Execution | 10% | Delivery vs guidance, capital allocation |
| Industry Runway | 10% | 5–10 year tailwind for the sector/theme |
| Capacity Expansion | 10% | Capex, utilisation, new lines coming online |
| Margin Expansion Potential | 8% | OPM/NPM trend, operating leverage |
| FII/DII Accumulation | 7% | Institutional conviction (QoQ holding changes) |
| Valuation Comfort | 5% | PEG / PE vs growth (lighter weight — multibagger hunt tolerates higher multiples) |
| Promoter Quality | 5% | Holding, pledge, insider alignment |

---

## 3. Tier bands (proposed — align with Multibagger Research)

| NMS (0–100) | Tier | Label |
|-------------|------|--------|
| 90–100 | A | Portfolio candidates |
| 80–89 | B | Watch closely |
| 70–79 | C | Monitor |
| &lt; 70 | Reject | Revisit later |

Optional UX copy: **NMS ≥ 75** = “multibagger candidate”; **NMS ≥ 85** = “high-conviction candidate” (product TBD).

---

## 4. Mapping to current implementation

Today’s code lives in [`backend/app/services/multibagger_service.py`](../backend/app/services/multibagger_service.py). Sub-scores are 0–10; **Multibagger Score** uses integer weights that sum to 100 (equivalent to decimal weights summing to 1).

| NMS pillar | Current sub-score key | Today | Future auto data |
|------------|----------------------|-------|------------------|
| Future Earnings Visibility | `earnings_visibility` | Auto (profit CAGR + ROE) | Quarterly PAT series, guidance vs actual |
| Revenue Scalability | `revenue_scalability` | Auto (sales CAGR) | 3Y + 5Y CAGR split when available |
| Order Book Strength | `order_book` | Manual default 5 | Exchange filings, concall disclosures |
| Management Execution | `mgmt_execution` | Manual default 5 | Transcript NLP, guidance accuracy |
| Industry Runway | `industry_tailwind` | Manual default 5 | Sector reports, theme tags |
| Capacity Expansion | `capex` | Manual default 5 | Annual report OCR, capex schedule |
| Margin Expansion Potential | `margin_expansion` | Auto (OPM, NPM, profit vs sales CAGR) | Quarterly margin series |
| FII/DII Accumulation | `institutional_conviction` | Auto (`fii_change` from `institutional_momentum`) | Add DII blend, 3Q trend |
| Valuation Comfort | `valuation_comfort` | Auto (PEG, PE fallback) | Forward PE when available |
| Promoter Quality | *(new)* | Not implemented | `promoter_holding`, `pledged_pct`, promoter_change |

**Weight delta vs shipped Multibagger Score**

| Pillar | Multibagger (shipped) | NMS (proposed) |
|--------|----------------------|----------------|
| Earnings visibility | 12% | **18%** |
| Revenue scalability | 12% | **15%** |
| Order book | 8% | **12%** |
| Management execution | 12% | **10%** |
| Industry tailwind | 8% | **10%** |
| Capacity expansion | 8% | **10%** |
| Margin expansion | 10% | **8%** |
| Institutional | 8% (FII only) | **7%** (FII + DII) |
| Valuation comfort | 10% | **5%** |
| Business moat | 12% | *(fold into Industry Runway / separate v2)* |
| Promoter quality | — | **5%** (new) |

**Product decision for v2:** Keep **Business Moat** as an 11th manual pillar, or merge moat notes into Industry Runway + Management Execution. NMS formula above **replaces moat weight** with Promoter Quality — document moat in research notes until merged.

---

## 5. Pillar scoring sketches (implementation reference)

### 5.1 Auto pillars (deterministic v1)

Reuse or extend helpers in `multibagger_service.py`:

- **Revenue Scalability:** `min(10, sales_growth / 5)` — 25% CAGR → 5/10.
- **Future Earnings Visibility:** `0.6 × profit_cagr_score + 0.4 × roe_score` (same as today).
- **Margin Expansion Potential:** OPM/NPM buckets + profit CAGR &gt; sales CAGR bonus (same as today).
- **FII/DII Accumulation:** `clamp(5 + 0.5×fii_change + 0.3×dii_change, 0, 10)` — extend current FII-only formula.
- **Valuation Comfort:** PEG bands first, PE fallback (same as today).

### 5.2 Manual / semi-manual pillars (until data pipes exist)

- **Order Book Strength:** User enters OB ₹ and revenue ₹ → `min(10, 2 × OB/Revenue)` capped; or 0–10 slider.
- **Management Execution:** Manual 0–10 + optional MCS channel from §12.13 later.
- **Industry Runway:** Manual 0–10 + `theme` tag on research row.
- **Capacity Expansion:** Manual 0–10 + `notes_capex`.
- **Promoter Quality (new):** Auto stub from shareholding: high pledge → penalty; rising promoter holding → bonus; else manual override.

### 5.3 Promoter Quality — proposed auto formula

```
base = 5
+ 2 if promoter_holding >= 50%
+ 1 if promoter_change > 0 (QoQ)
- 3 if pledged_pct > 50%
- 1 if pledged_pct > 25%
clamp 0..10
```

---

## 6. API / schema changes (future)

| Change | Detail |
|--------|--------|
| `compute_nms()` | New function alongside `compute_sub_scores()`; returns `{ nms, nms_display, pillars, tier }` |
| `multibagger_quarterly_scores` | Add `nms_score` column OR store under `auto_data_json.nms` for back-compat |
| `GET /api/multibagger/screen` | Response field `nms` + `nms_tier` (keep `multibagger_score` during transition) |
| Frontend | Tile label “NMS” with tooltip; scanner column rename; history chart dual-line optional |

**Migration:** Run both scores for one quarter; log correlation; switch UI label when product approves.

---

## 7. UI placement (future)

| Surface | Behavior |
|---------|----------|
| Analyze → Multibagger scanner | Sort/filter by **NMS**; show pillar breakdown on row expand |
| Research list cards | Headline **NMS 84 · Tier B**; sub-score bars for 10 pillars |
| Quarterly modal | Same as today + read-only auto pillars + Promoter Quality |
| Portfolio watchlist (optional) | NMS column for symbols also in research list — **TBD** vs §12.13 Narrative NMS |

---

## 8. Data gaps (blockers for full auto NMS)

| Field | Blocker | Workaround |
|-------|---------|------------|
| Order book absolute + OB/Revenue | No filing parser | Manual score + `notes_order_book` |
| Management guidance vs actuals | No transcript pipeline | Manual + §12.13 MCS later |
| 5Y vs 3Y CAGR split | Single `sales_growth` / `profit_growth` in DB | Use one CAGR until fundamentals store 3Y/5Y separately |
| Operating cash flow trend | No quarterly CF series | Exclude from NMS v1 |
| Export revenue % | Partial on Screener | Manual `export_revenue_pct` on research row |
| Customer concentration | No API | Manual `notes_customer_concentration` |

---

## 9. Implementation checklist

- [ ] Add `promoter_quality` sub-score + shareholding-based auto stub
- [ ] Implement `NMS_WEIGHTS` dict (decimal) and `compute_nms()` in `multibagger_service.py`
- [ ] Blend FII + DII in institutional pillar per §5.1
- [ ] API: expose `nms`, `nms_tier`, `nms_pillars` on screen + research list
- [ ] DB: optional `nms_score` on quarterly snapshots
- [ ] Frontend: rename headline score to NMS where product approves; update tooltips
- [ ] Document disambiguation from §12.13 Narrative Momentum Score in Portfolio UI
- [ ] Backfill test: compare NMS vs legacy Multibagger Score on research list

---

## 10. Related docs

| Doc | Use |
|-----|-----|
| [`ANALYZE_PAGE.md`](ANALYZE_PAGE.md) | Shipped Multibagger Research UI |
| [`KPI_CALCULATIONS.md`](KPI_CALCULATIONS.md) §12.13 | **Different** NMS (Narrative Momentum) for Portfolio rerating |
| [`new ideas/Rerating KPI ideas.md`](../new%20ideas/Rerating%20KPI%20ideas.md) | Broader rerating / narrative research notes |
