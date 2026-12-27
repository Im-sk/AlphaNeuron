# AlphaNeuron — KPI Calculations Reference

Single source of truth for every score, signal, and ranking the dashboard
displays.  When you come back in 6 months and ask *"how is Momentum score
calculated again?"*, this is the file to read.

For every KPI the document captures:

1. **What it is** (one-line definition).
2. **Formula** (exact maths and weights).
3. **Where it's shown** (which dashboard column / panel).
4. **Why we chose it** (design rationale, alternatives considered, backtest
   evidence where available).

Last reviewed: 2026-05-22. Whenever an engine changes, update this file in
the same commit — that is the rule.

---

## Table of Contents

- [1. Momentum Score (Balanced) — composite](#1-momentum-score-balanced--composite)
- [2. Momentum Score (Short mode toggle)](#2-momentum-score-short-mode-toggle)
- [3. Trend Score (pure-price 9-factor)](#3-trend-score-pure-price-9-factor)
- [4. Institutional Accumulation Score](#4-institutional-accumulation-score)
- [5. Decision Signal](#5-decision-signal)
- [6. Delivery Analytics](#6-delivery-analytics)
- [7. Penalties applied to the composite](#7-penalties-applied-to-the-composite)
- [8. Confidence Scoring](#8-confidence-scoring)
- [9. Smoothing](#9-smoothing)
- [10. Backtest results](#10-backtest-results)
- [11. Upside Potential score](#11-upside-potential-score)
- [12. Open questions / future work](#12-open-questions--future-work)
- [13. Research backlog — feasibility & requirements](#13-research-backlog--feasibility--requirements)

---

## 1. Momentum Score (Balanced) — composite

**What it is** — The default canonical momentum score on the watchlist.  A
0-100 composite blending price action, institutional flow, delivery, and
trend / volume quality.  Targets a roughly **3-6 month forward view**.

**Formula**

```
balanced_score = (
    0.35 × price_score              # 9-factor pure-price percentile composite
  + 0.40 × institutional_score      # FII/DII/promoter/retail trend (smoothed)
  + 0.15 × delivery_score           # NSE delivery participation + signal bumps
  + 0.10 × trend_volume_score       # RVOL + EMA + breakout + 52W
)
```

When a channel is missing (e.g. institutional unavailable for a small-cap),
the weights are renormalised over the channels that ARE present so the
score stays comparable.

After this raw composite the engine applies:

1. `penalty_total` (see §7) — subtracted from the score, floored at 0.
2. EWMA smoothing — `final = previous × 0.7 + new × 0.3` (see §9).

**Where it's shown** — `Momentum score` column on the watchlist table.  In
**Balanced** mode the displayed value is `momentum_score` straight from the
backend (`StockMomentum.momentum_score`).

**Why we chose it**

- **35% on price**: pure price momentum has historically over-fitted in our
  market (mean-reversion-friendly regimes).  Backtests in
  `backend/scripts/backtest_balanced_weights.py` showed pure-price-only
  produced the *worst* forward 1M and 3M spread among 5 schemes (−1.43% over
  fwd-3M).  Diluting price helped on every horizon.
- **40% on institutional**: FII/DII/promoter ownership trends are the
  closest proxy we have for "smart money" positioning.  They lead price by
  a quarter or more in liquid Indian large/mid caps.  Validated qualitatively
  on real symbols (RELIANCE, INFY, TCS) — multi-quarter institutional
  accumulation aligns with later breakouts.
- **15% on delivery**: NSE delivery participation differentiates positional
  buying from day-trade churn.  Acts mostly as a regime filter, not a primary
  driver — hence only 15%.
- **10% on trend/volume**: RVOL + EMA stack + breakout strength catch
  early-stage moves.  Small but real edge.

Source code: `backend/app/services/momentum.py::_score_symbols`.

---

## 2. Momentum Score (Short mode toggle)

**What it is** — A frontend-only re-weighting of the same channels biased
toward 1W/1M for breakout-catching.  Activated via the `Balanced | Short`
toggle on the legend bar.  Does **not** mutate the persisted Balanced score.

**Price-channel weights when Short is active** (renormalised):

```
1W return: 20%
1M return: 35%
3M return: 25%
RVOL:      10%
Breakout:  5%
52W:       5%
```

**Composite when Short is active**:

```
short_score = (
    0.45 × price_score         # short-tilted, above
  + 0.25 × institutional_score # reduced — quarterly cadence is noise on 1W
  + 0.15 × delivery_score
  + 0.15 × trend_volume_score  # raised — volume/breakout matter for setups
)
```

**Where it's shown** — Same `Momentum score` column.  When toggle is on
**Short**, a small `SHORT` pill appears in the header and the score column
re-ranks live.  Tooltip on the cell shows the breakdown and explicitly
notes "Mode: Short".

**Why we chose it (and why these specific weights)**

Backtested 5 candidate schemes over 117 weekly rebalances on a 32-stock
Indian universe (May-2025 → Apr-2026), forward 1W horizon:

| Scheme                  | top   | bot   | spread | IR    |
|-------------------------|-------|-------|--------|-------|
| Balanced (current)      | 0.15% | -0.10%| 0.25%  | 0.75  |
| Short — 1W 25%          | 0.28% | -0.02%| 0.31%  | 1.02  |
| **Short — 1W 15%**      | 0.30% | -0.07%| **0.37%**| **1.24** |
| Short — 1W 35%          | 0.26% | -0.03%| 0.29%  | 1.02  |
| Short — no 1W (1M+3M)   | 0.21% | -0.04%| 0.24%  | 0.78  |

Light-1W (15%) had the best IR, but felt under-weighted vs the user's
intuition of "catching breakouts".  We landed at **20%** — middle ground
between the empirical winner and the originally proposed 25%.

The 2-week sanity check showed all Short variants flip negative at 10-day
horizon — short-term breakouts fade.  This is *exactly* why Short is a
**toggle and not the default**.

Source code: `frontend/src/lib/momentumModes.ts::computeShortScores`.

---

## 3. Trend Score (pure-price 9-factor)

**What it is** — The original pure-price percentile composite.  No
institutional, no delivery, no smoothing.  Visible as a **separate column**
next to Momentum score so the user can sort/compare.

**Formula** — 9-factor percentile composite, computed across the visible
universe:

```
trend_score = (
    0.12 × rank_1m       # 1-month return percentile rank
  + 0.22 × rank_3m       # 3-month return percentile rank
  + 0.22 × rank_6m       # 6-month return percentile rank
  + 0.16 × rank_1y       # 1-year return percentile rank
  + 0.05 × rank_rvol     # relative volume vs 20-day avg
  + 0.05 × rank_52w      # distance from 52-week high
  + 0.05 × rank_ema      # EMA stack alignment (20 > 50 > 200)
  + 0.08 × rank_bench    # 3M return relative to NIFTY benchmark
  + 0.05 × rank_sector   # 3M return relative to sector peers
)
```

Each factor is a 0-100 percentile rank over symbols cached in the database.

**Where it's shown** — `Trend Score` column with a `Pure Price · ~3-6M` pill.

**Why we kept it (alongside the composite)**

Pure-price is the most intuitive view: "how is this chart doing vs the
universe".  It can mislead when institutional flow contradicts the chart,
which is exactly why we ALSO have the composite.  Showing both side-by-side
lets the user see disagreement at a glance.

For example, KIRLOSENG just crossing 52W high:
- **Trend Score** → ~90 (Strong Bullish — chart is screaming)
- **Momentum score** → ~79 (Bullish — composite tempers it because delivery
  participation is weak this quarter)

Both honest reads, different time-horizon emphasis.

Source code: `frontend/src/lib/momentumModes.ts::computeTrendScores`.

---

## 4. Institutional Accumulation Score

**What it is** — Sub-score (0-100) for the institutional channel of the
composite.  Quantifies whether smart money (FIIs, DIIs, promoters) is
accumulating or distributing the stock over the trailing 4 quarters.

**Inputs** — Quarterly shareholding pattern from
`shareholding_history`, reconciled across NSE → Tickertape → Screener.

**Per-bucket scoring (each maps to 0-100)**:

```
FII Δ (latest QoQ, percentage points):
  ≥ +4 → 100   ≥ +2 → 85    ≥ +1 → 70    ≥ 0 → 55
  ≥ -1 → 40    ≥ -2 → 25    else → 10

FII trailing 4Q cumulative (percentage points):
  ≥ +8 → 100   ≥ +5 → 90    ≥ +3 → 80    ≥ +1 → 65    ≥ 0 → 55
  ≥ -1 → 45    ≥ -3 → 30    else → 15

DII Δ + DII 4Q cumulative: same scale as FII

Promoter Δ (latest QoQ):
  ≥ +1   → 95    ≥ +0.5 → 85
  |Δ| ≤ 0.5 → 70    (stable holding == positive signal)
  ≥ -1   → 55    ≥ -2  → 35    else → 10

Retail Δ (inverse — retail exit is bullish):
  ≤ -2 → 90    ≤ -0.5 → 75    |Δ| ≤ 0.5 → 55
  ≤ +1 → 40    ≤ +2 → 25    else → 15
```

**Per-bucket blend**:

```
bucket_score = (
    0.45 × latest_score
  + 0.45 × cumulative_4q_score
  + 0.10 × persistence_floor (50)
) + persistence_bonus
```

Where `persistence_bonus` is:
- `+15` if 3+ consecutive quarters of accumulation
- `+8` if 2 consecutive
- `-15` if 3+ consecutive distribution
- `-7` if 2 consecutive

For retail the persistence is inverted (multi-quarter retail exits are bullish).

**Composite** (the institutional score itself):

```
institutional_score = (
    0.40 × fii_score
  + 0.25 × dii_score
  + 0.20 × promoter_score
  + 0.15 × retail_score
)
```

**Long-term FII dominance floor** — when FII has been accumulating heavily
across 1Y, the composite is floored:

```
fii_cum_4q ≥ +10pp                          → floor 78
fii_cum_4q ≥ +5pp AND streak ≥ 2            → floor 68
fii_cum_4q ≥ +3pp AND streak ≥ 3            → floor 62
```

This implements the explicit policy: *"FII +10pp 1Y, DII −1pp latest →
still bullish"*.

**Pledged-promoter penalty** — applied AFTER the floor:

```
pledged ≥ 25%  →  −5
pledged ≥ 50%  → −12
pledged ≥ 75%  → −18
+ 6pp QoQ rise → additional −6
total cap     → −22
```

**Falling-knife guard** — if the bullish primary signal would fire BUT the
chart is in a clear downtrend (rank_3m < 30 AND return_3m < -10%, or
return_6m < -15%), the institutional score is capped at 55 AND the signal
label is rewritten to `Inst. Buying vs Price Weakness` with a
`Falling Knife Risk` tag.

**Smoothing** — `prev × 0.7 + new × 0.3` (same as Balanced composite).

**Where it's shown**

- Numeric value: contributes 40% to Balanced composite (25% in Short mode).
- Categorical signal label: shown in Watchlist tooltip and on Shareholding
  page.  Possible values:
  - `Elite Accumulation Setup`
  - `Long-Term Institutional Build-up`
  - `Persistent FII Accumulation`
  - `Institutional Conviction Setup`
  - `Strong Conviction Setup`
  - `Institutional Accumulation`
  - `Multi-Quarter Smart Money Buying`
  - `Smart Money Buying`
  - `Inst. Buying vs Price Weakness` (falling-knife override)
  - `Distribution Risk`
  - `Weak Hands Rally`
  - `Neutral Holding` / `Mixed Signals` / `Insufficient Data`

**Why we chose this design**

- **Multi-quarter trend, not just latest QoQ** — single-quarter blips are
  noisy.  Real institutional accumulation plays out over 4-8 quarters.
- **Long-term FII dominance** — explicit policy from the user; matches
  observed behaviour in names like Clean Science (sustained FII build, DII
  noise).
- **Falling-knife guard** — empirically TCS in early 2026 had DII 4-quarter
  accumulation streak BUT was down 23% in 3 months.  Without the guard, the
  signal would have read "Multi-Quarter Smart Money Buying", misleading.
- **Pledged penalty** — high promoter pledge is one of the most consistent
  predictors of downside in Indian small/mid-caps.  Only a soft penalty
  (-22 max) so it can't single-handedly turn a high-quality name bearish.

Source code: `backend/app/services/institutional_momentum.py`.

---

## 5. Decision Signal

**What it is** — A single combined verdict on the right side of the table:
"is this stock worth touching".  Combines momentum classification +
delivery signal + 1M delivery threshold to avoid emitting conflicting
badges.

**Logic** (priority order, first match wins):

```
52W Breakout / Continuation   if  momentum NOT in {Bearish, Weak}
                  AND close / trailing 52W high ≥ 0.997
                  AND ≥ 4 consecutive sessions at ≥ 99.8% of then-current
                      trailing 252d high (filters 1–2 day pokes)
                  AND either:
                    • 8%–48% peak-to-trough pullback in last ~60 completed
                      sessions **before** the current high-streak tail (so a
                      multi-day pin at highs does not zero out the pullback), OR
                    • ≥ 20% max drawdown vs trailing 52W high over last ~126
                      sessions (deep base → reclaim path)

                  → Structural “new bull run” **price** read; not a fundamental
                    “what changed” flag.  **Takes priority** over “Near 52-week
                    high” and Over-Extended so recovery → highs is not mis-read.

Near 52-week high   if  momentum NOT in {Bearish, Weak}
                    AND NOT already 52W Breakout / Continuation above
                    AND either:
                      • distance_from_52w_high ≥ 0.97  (within ~3% of trailing
                        52W high close), OR
                      • last_price > prior_52w_high_completed  (max close over
                        last 252 *completed* sessions, IST reference — first
                        print strictly above that ceiling)

                    → One glance: pinning the year’s range vs a structural
                      continuation read.  Suppresses Over-Extended the same way.

Over-Extended     if  momentum NOT in {Bearish, Weak}
                  AND NOT superseded by Near 52-week high or 52W Breakout /
                      Continuation above
                  AND any of:
                    • 1M return > 35%  (unchanged spine from original research)
                    • 1M > 20% AND RSI > 70 AND close ≥ 85% of 52W high
                      AND drawdown from 52W high ≤ 17% (not a deep recovery)
                    • rally from 52W low ≥ 85% AND close ≥ 90% of 52W high
                      AND 1M > 12% AND RSI > 65  (euphoric reclaim of highs)
                    • close ≥ 97% of 52W high AND 1M > 22%  (parabolic pin)
                    • (sparse 52W data) 1M > 42%

The middle legs use `return_from_52w_low_pct` from the backend (trailing
~252 sessions) so “100%+ off the lows” only reads as risk when price is
already **into** the top of the year’s range — not while still far under the
52W high on a recovery path.

Distribution Risk if  delivery == Distribution

High Conviction   if  momentum ∈ {Strong Bullish, Bullish}
                  AND (delivery ∈ {Strong Breakout, Accumulation}
                       OR avg_delivery_1m ≥ 55)

Momentum Watch    if  momentum ∈ {Strong Bullish, Bullish}

Accumulation      if  delivery ∈ {Accumulation} OR avg_delivery_1m ≥ 55

Avoid / Weak      if  momentum ∈ {Bearish, Weak}

Neutral           otherwise
```

**Over-Extension empirical basis** — Short-horizon heat (1M return, RSI)
correlates with weak forward 1M when the stock is already **at the top of
its own 52-week range**. The same 1M/RSI readings during a **recovery**
(still >~13% below the 52W high) are mostly trend continuation, not the same
risk profile. Run `PYTHONPATH=. python scripts/backtest_overextended_rule.py` from `backend/`
against local `ohlcv_daily` to compare rule variants (hit rate, mean forward ~1M).

Legacy table (unconditioned on 52W proximity, 47 Indian stocks / 10.5k obs,
May-2025 → Apr-2026) — the **>35% 1M** bucket is kept verbatim in the UI rule:

| Trailing 1M return | Mean fwd 1M | Win rate |
|---------------------|-------------|----------|
| > +35%              | -0.84%      | 45.0%    |
| +20% to +35%        | -0.84%      | 45.0%    |
| +10% to +20%        | -0.56%      | 47.2%    |
| 0 to +10%           | -0.18%      | 48.8%    |
| -10% to 0           | +1.30%      | 55.3%    |
| -20% to -10%        | +5.03%      | 68.8%    |

RSI > 70 independently shows -0.73% mean fwd-1M (46.3% win rate).
The **UI rule** now gates those signals on 52-week **high proximity** and
**rally-from-low** context so the pill matches “worry at the highs”, not
“any strong month”.

**Where it's shown** — `Decision Signal` column.

**Why we chose it** — Users need a one-glance "should I look closer at
this" pill.  Showing two separate badges (one for momentum, one for
delivery) led to confusion when they conflicted.  The combined logic
prefers conservative reads (Caution / Avoid override anything else when
fundamentals are weak).

Note: the Short toggle does NOT change the Decision Signal — it deliberately
stays anchored to the canonical Balanced classification because "should I
touch this" is a long-term call, not a short-term breakout call.

Source code: `frontend/src/lib/decisionSignal.ts` (`evaluateBreakoutContinuation`,
`evaluateNear52WeekHigh`, `evaluateNew52WeekHighCross` as helper,
`evaluateOverextended`), wired from
`CustomWatchlistPanel.tsx::decisionSignal`.  Backend metrics on `WatchlistMetric`:
`prior_52w_high_completed`, `sessions_near_52w_high`,
`pullback_from_local_peak_60d_pct`, `max_drawdown_vs_trailing_52w_high_126d_pct`,
`return_from_52w_low_pct` (`momentum.py`, `yfinance_client.py`).  Parameter sweep:
`PYTHONPATH=. python scripts/backtest_breakout_thesis.py` (63d forward return,
subsampled OHLCV — use as a sanity check, not a guarantee).

---

## 6. Delivery Analytics

**What it is** — NSE delivery participation analytics.  High delivery %
suggests positional buying (buyers willing to take settlement); low delivery
% indicates day-trading churn.

**Inputs** — NSE MTO archive files (cached in `delivery_daily_metrics`).

**Aggregations** stored in `delivery_metrics`:
- `avg_delivery_1w` — mean delivery % over last 5 trading days
- `avg_delivery_1m` — mean over last 21 trading days
- `delivery_trend` — comparing 1W avg vs 1M avg (`Increasing` / `Stable` / `Decreasing`)
- `delivery_strength` — categorical: `Strong Accumulation` (>= 70%),
  `Healthy Buying` (>= 55%), `Neutral`, `Weak Participation` (<= 35%),
  `Speculative Activity` (very low)
- `delivery_spike` — boolean: today's delivery >= 1.5x 20-day average
- `delivery_divergence` — `Up Delivery, Down Price` / `Down Delivery, Up Price`
  / `Aligned`
- `ai_delivery_signal` — combined: `Strong Breakout`, `Accumulation`,
  `Distribution`, `Weak Delivery`, `Neutral`

**Delivery score (used in composite)**:

```
base = clamp((avg_delivery_1m - 30) / 50 × 100, 0, 100)
bumps = {
  "Strong Accumulation": +15,
  "Accumulation":        +10,
  "Heavy Delivery":       +8,
  "Distribution":        -10,
  "Weak Delivery":        -8,
}
delivery_score = clamp(base + bumps[ai_delivery_signal], 0, 100)
```

**Where it's shown**
- Raw averages: `1W Delivery %`, `1M Delivery %` columns
- `delivery_strength` pill on each `1W Delivery %` cell
- Drives the `Decision Signal` combined verdict

**Why we chose it** — Delivery participation is the cleanest indicator of
"real" demand vs day-trade noise.  NSE publishes the data daily.  The 30%-
to-80% mapping captures empirical thresholds where stocks transition from
churn to genuine accumulation.

Source code: `backend/app/services/delivery.py`.

---

## 7. Penalties applied to the composite

After the raw composite is computed, the following penalties are subtracted
(each is bounded; total is capped at 35 points):

| Penalty                     | Trigger                                          | Points |
|-----------------------------|--------------------------------------------------|--------|
| High Volatility             | annualised volatility > 70%                       | -10    |
| Deep Drawdown               | drawdown from 52W high > 35%                      | -15    |
| Low Liquidity               | avg 1M volume < 100,000 shares                    | -15    |
| Pump-and-dump Risk          | 1M return > 50% AND RVOL > 3                      | -10    |
| Weak Delivery Participation | avg 1M delivery < 40%                             | -10    |

Penalties are tagged on the `WatchlistMetric.penalties[]` array and shown
in the momentum tooltip.

Source: `backend/app/services/momentum.py::_penalties`.

---

## 8. Confidence Scoring

A 0-1 confidence is computed for every momentum row as the fraction of
non-null inputs (returns, ranks, EMA, RVOL, 52W) minus a 0.15 penalty if
1M average volume < 50,000 shares (very illiquid).

A separate confidence is computed for fundamentals (`StockFundamentals.
confidence_score`) reflecting source priority + coverage + anomaly count.

**Where shown** — In the momentum tooltip; affects display but not the
final score directly.

**Why** — Sparse data should not be silently scored; the user should know
when a row is being computed off partial inputs.

---

## 9. Smoothing

EWMA-style: `final = previous × 0.7 + new × 0.3`.

Applied to:
- `momentum_score` (the canonical Balanced composite) — by the backend
- `institutional_score` — by the institutional engine

**Why** — Quarterly inputs (institutional) and weekly inputs (delivery
rolling) drift over short windows.  Without smoothing, the composite
oscillates jaggedly day-to-day.  70/30 smoothing is gentle enough that a
genuine regime change still flows through within ~3 refreshes.

---

## 10. Backtest results

Two scripts live in `backend/scripts/`:

### `backtest_short_weights.py`

**Universe**: 32 stocks  
**Window**: May 2025 → Apr 2026 (117 weekly rebalances)  
**Forward horizon**: 1 week (5 trading days)  
**Metric**: top-quintile vs bottom-quintile spread on forward returns

| Scheme                          | spread | IR     |
|---------------------------------|--------|--------|
| Balanced (current)              | +0.25% | 0.75   |
| **Short (final, 1W 20%)**       | ≈ +0.34% | ≈ 1.15 |
| Short — 1W 15% (best IR)        | +0.37% | 1.24   |
| Short — 1W 25% (originally proposed) | +0.31% | 1.02 |
| Short — 1W 35% (degrades)       | +0.29% | 1.02   |

**Conclusion**: a 15-25% weight on 1W return delivers a real edge for
breakout catching at the 1-week horizon.  The final 20% sits in the sweet
spot.  Spread evaporates / inverts at 2-week horizon (mean reversion) which
is why Short is a toggle, not the default.

### `backtest_balanced_weights.py`

**Universe**: 50 stocks  
**Window**: same  
**Forward horizon**: 1M and 3M  
**Metric**: same

Forward 3-month results:

| Scheme                          | spread  | IR     |
|---------------------------------|---------|--------|
| A. Pure Price (9-factor)        | -1.43%  | -0.46  |
| B. Price 90 / Trend 10          | -1.38%  | -0.47  |
| C. Price 70 / Trend 30          | -1.02%  | -0.36  |
| D. Price 55 / Trend 45          | -0.55%  | -0.23  |
| E. Price 45 / Trend 55          | -0.46%  | -0.20  |

**Caveat** — institutional and delivery historical data unavailable in
cache, so the 35/40/15/10 composite couldn't be tested directly.  Closest
proxy is Scheme D.

**Conclusion** — May 2025 → Jan 2026 was a mean-reversion regime; *every*
scheme had negative top-bot spread.  Pure-price was the WORST performer.
Diluting price with non-price channels improved performance materially.
This is the empirical case for keeping the composite multi-channel; rolling
back to pure price would have made things worse in this regime.

**Limitations**
- Single regime — would differ in a 2017 / 2020-21 trending bull regime.
- Universe of 50 is decent but not a fully replicated factor study.
- Institutional / delivery historical data unavailable; future work to scrape
  prior Screener pages would let us properly test those channels.

---

## 11. Upside Potential score

**What it is** — A 0-100 score answering "how much room does this stock
have left to run?"  Computed entirely in the frontend from data already on
`WatchlistMetric`, percentile-ranked within the visible watchlist universe.

**Column**: `Upside` — displayed next to Decision Signal with a colour-
coded label: `High` (green, ≥ 70), `Moderate` (yellow, 45-69), `Limited`
(red, < 45).

**Formula (Version B — research-informed)**:

```
upside_potential = (
    0.30 × inv_rank(deceleration)     # slowing momentum → less upside
  + 0.20 × inv_rank(momentum_age)     # longer streak → higher reversal prob
  + 0.15 × rank(dist_52w)             # near 52W high = anchoring underreaction (NOT inverted)
  + 0.10 × inv_rank(rsi)              # higher RSI → slightly less room
  + 0.10 × inv_rank(ret_1y)           # bigger 1Y rally → slightly less room
  + 0.15 × inv_rank(ret_3m)           # recent valuation stretch → less room
)
```

Where `inv_rank(x) = 100 - percentile_rank(x)` (so lower raw values get
higher upside scores for factors where "less" means "more room").

**Factor definitions**:

- `deceleration`: `return_1m - (return_3m / 3)`.  Positive = price is
  accelerating (recent month faster than the 3M average); negative = losing
  steam.  INVERTED: decelerating stocks get lower upside.
- `momentum_age`: a streak proxy counting how many return horizons (1W, 1M,
  3M, 6M, 1Y) are positive, weighted by duration. Range 0-12. INVERTED:
  longer unbroken uptrends → higher reversal probability.
- `dist_52w`: `current_price / 52_week_high` (0..1). **NOT inverted** — per
  George & Hwang (2004) and the Indian-equities replication (SSRN 4587697),
  stocks near their 52W high outperform due to investor anchoring bias.
- `rsi`: standard RSI(14). INVERTED lightly (10% weight).
- `ret_1y`: 1-year total return. INVERTED at light 10% weight.
- `ret_3m`: 3-month total return. INVERTED — proxy for recent stretch.

**Why these factors and weights (academic evidence)**:

| Finding | Source | Impact on formula |
|---------|--------|-------------------|
| Momentum most effective at 3M; weakens at 12M; decay is time-based not magnitude-based | Shades of Momentum (SSRN 4977717, 2024, Indian equities) | Momentum age (20%) > 1Y magnitude (10%) |
| 52W high proximity dominates raw returns for forward prediction; near-high stocks outperform | George & Hwang (2004); Indian replication (SSRN 4587697, 2023) | dist_52w NOT inverted (15%) |
| RSI > 70 does NOT reliably predict reversal in Indian equities at 10-day horizon | StockPatri (1.4M datapoints, 500 NSE stocks, 15 years) | RSI weight reduced to 10% |
| PE alone has weak standalone predictive validity on BSE (2020-25) | ACR Journal (2025) | PE dropped; ret_3m used as stretch proxy |
| Low PE outperforms high PE over longer horizons; CAPE predictive at 6-12M | SSRN 4284806 (2022) | Keep valuation proxy at 15% via ret_3m |
| Multi-factor composites (value+momentum+quality) outperform single factors | AlphaScala methodology; Fama-French+Carhart framework | Blend 6 factors, don't rely on any one |

**Backtest results** (`backend/scripts/backtest_upside_potential.py`):

Universe: 48 mid/small-cap Indian stocks, 37 weekly rebalances, May-2025 →
Feb-2026.

| Version | Fwd-1M spread | Fwd-1M hit | Fwd-3M spread | Fwd-3M hit | IR (3M) |
|---------|:---:|:---:|:---:|:---:|:---:|
| **A — Naive (penalize big rallies)** | -1.19% | 43.2% | -2.46% | 35.1% | -0.67 |
| **B — Research-informed (this)** | **+0.47%** | 48.6% | **+3.66%** | **64.9%** | **+0.84** |

Version A is destructive — it literally picks losers.  Version B delivers
the strongest forward-looking signal of any scoring system in this project.

**Key insight**: "How much upside is left" is NOT "how far has it moved" —
it's "is the move still gaining energy or losing it?"  A stock up 130% in
1Y but still accelerating (recent month faster than the 3M trend) AND near
its 52W high AND in a young trend → MORE upside than a flat stock whose
momentum is stale.

Source code: `frontend/src/lib/momentumModes.ts::computeUpsidePotential`.

---

## 12. Open questions / future work

Backlog beyond the shipped KPIs in §1–§11.  **§12.1** is the **status register**
(update it when delivery changes).  **§12.2–§12.13** are narrative specs; deep
feasibility matrices live in **§13**.

**In this section:** [12.1 Status](#121-delivery-and-research-status) ·
[12.2 NSE XBRL](#122-nse-xbrl-parser-stage-2-shareholding) ·
[12.3 BSE PDF](#123-bse-pdf-parser-shareholding) ·
[12.4 Inst. backtest](#124-historical-institutional-backtest) ·
[12.5 Sector rank](#125-sector-relative-ranking) ·
[12.6 Regime](#126-live-regime-detector) ·
[12.7 Sentiment](#127-news-sentiment-integration) ·
[12.8 KPI Baskets](#128-kpi-baskets-watchlist-factor-portfolios) ·
[12.9 Canon](#129-canon-library-score-classic-books-composite) ·
[12.10 Position planner](#1210-position-and-exit-planner) ·
[12.11 Realized P&L](#1211-realized-pl--lifetime-portfolio-return-portfolio--report-tab) ·
[12.12 Fundamental stock score](#1212-fundamental-stock-score-fundamentals-heavy-composite) ·
[12.13 AI Rerating Intelligence](#1213-ai-rerating-intelligence-nms-phase-egr-frgs-risk)

### 12.1 Delivery and research status

*Legend: **Shipped** = built and in use; **Partial** = some code or UI exists but the subsection’s “done”
criteria are not met; **Specced only** = requirements live in this doc only; **Removed** = built once, deliberately taken out.
Status re-checked against the code on **2026-12-25**; open work is tracked in [`kpi-backlog.canvas.tsx`](kpi-backlog.canvas.tsx).*

| § | Initiative | Status | Notes |
|---|------------|--------|-------|
| 12.2 | NSE XBRL parser (Stage 2 shareholding) | **Partial** | `services/shareholding/` — official NSE XBRL is the primary source, Screener is the multi-quarter fallback (priority order in `service.py`). Tickertape and the NSE/BSE JSON adapters were removed 2026-12-18. |
| 12.3 | BSE PDF parser (shareholding) | **Removed** | Removed 2026-12-18: BSE announcement APIs return 403 (WAF), the adapter never produced data (see `SIMPLIFICATION_AUDIT.md`). Do not revive. |
| 12.4 | Historical institutional backtest | **Partial** | `scripts/backtest_balanced_weights.py` runs; verdict is **inconclusive** (40% weight not validated: paired Δ −0.0133, NW t −1.58, 31 dates / 11 independent). 40% kept. Needs filing dates, delisted names and a longer panel. |
| 12.5 | Sector relative ranking | **Partial** | `services/sector_ranking.py`, `sector_rotation.py` and `rank_sector` are built; sector tags still cover only ~37% of OHLCV symbols, so the “scores differentiate within a sector” check is not formally closed. |
| 12.6 | Live regime detector | **Partial** | `services/regime_detector.py` classifies the regime (advisory). Breadth-driven weights exist in `momentum.py` but are **off by default** (`MOMENTUM_REGIME_WEIGHTS=false`) until a walk-forward backtest justifies them. |
| 12.7 | News sentiment integration | **Specced only** | Still no sentiment column or news feed; roadmap. |
| 12.8 | KPI Baskets (Analyze tab) | **Shipped** | `services/basket_service.py`, `basket_cache_job.py` (EOD refresh + review-day membership log), `routers/basket_aggregates.py`, `KpiBasketPanel.tsx`. |
| 12.9 | Canon library score | **Shipped (deterministic)** | `services/canon_score.py` + `CanonScoreCard.tsx`. The LLM explanation / RAG layer (§13) is **not** built. |
| 12.10 | Position and exit planner | **Shipped** | `services/position_ranges.py`, `exit_logic.py`, `PositionExitPlanner.tsx`, `PositionRangeCard.tsx`, `ExitWatchCard.tsx`. |
| 12.11 | Realized P&L & lifetime portfolio return | **Shipped** | Tradebook CSV import, FIFO matching with intraday-first (`services/tradebook.py`), realized P&L report (`routers/realized_pnl.py`), tax report (`services/tax_report.py`). Long-term rule (>12 calendar months) is shared by both reports via `tradebook.is_long_term`. |
| 12.12 | Fundamental stock score (fundamentals-heavy) | **Shipped (v1 + v2)** | **Stock Score** (v1) + **Fund. Score** (v2, price-free, pledge-aware governance) columns; `fundamental_score.py`; fields on `WatchlistMetric`. |
| 12.13 | AI Rerating Intelligence (NMS, Phase, EGR, FRGS, Risk) | **Shipped (v1, deterministic)** | `services/rerating_service.py` (NMS, EGR, FRGS, Risk, Phase, lifecycle coords), `score_explain.py`, `KpiPopover.tsx`, `LifecycleScatter.tsx`. **MCS is a stub (fixed 50)**; narrative crowding is a price/volume proxy; historical-analog similarity and the lifecycle time-lapse are not built. Spec in **§12.13**. |

**Already shipped (related):** watchlist / Shareholding **values** use **Screener
/ Tickertape** reconciliation and existing APIs—that is **not** a gap in the
rows above (those rows target **official** NSE/BSE parser tracks).

### 12.2 NSE XBRL parser (Stage 2 shareholding)

**Goal** — Extract **numeric** shareholding from official **NSE** filings for Stage
2 reconciliation.  **Today:** second box on Shareholding shows filing metadata;
numbers still come from Tickertape / Screener (**Partial**, see §12.1).

**Scope** — XBRL mapping, graceful degradation when NSE blocks or URLs change.
**Out of scope** — flipping the primary pipeline before accuracy is proven.

**Risks** — Taxonomy drift; anti-bot / operational monitoring.

### 12.3 BSE PDF parser (shareholding)

**Goal** — Same as §12.2 for **BSE** quarterly **PDF**s (**Partial**).

**Scope** — Text extraction, bucket/keyword routing, confidence flags.  **Later**
— OCR for scans; legal review for excerpt display.

### 12.4 Historical institutional backtest

**Goal** — Time-aligned backtest of the **40% institutional** channel in the
Balanced composite (**Partial** — §12.1).

**Needs** — Hundreds of cached quarters per symbol; aligned filing vs momentum
dates; publish tables in §10 style before changing live weights.

### 12.5 Sector relative ranking

**Goal** — Make `rank_sector` meaningful with **multiple peers per sector**
(**Partial** — field exists, coverage often thin).

**Needs** — Authoritative sector map; watch query cost on large universes.

### 12.6 Live regime detector

**Goal** — Tilt composite weights with **regime** (e.g. breadth above 200-DMA)
(**Partial** — detector built, weights toggle **off by default**; §12.1).

**Needs** — Reliable breadth input; §10 evidence; kill-switch to static weights.

### 12.7 News sentiment integration

**Goal** — **Standalone** sortable watchlist sentiment column (e.g. FinBERT-class)
before any merge into momentum (**Specced only** — still not built).

**Needs** — Feed rights, latency, cost; optional overlap with §13 RAG news.

### 12.8 KPI Baskets (watchlist factor portfolios)

**Summary** — Top **7** names per KPI from the **watchlist**, sorted descending
(ties by symbol); **Analyze** (`/analyze`) dashboard for composition and forward
performance vs snapshots; **cadence backtests** on `ohlcv_daily` (weekly default +
manual rebalance; script later for daily/biweekly/monthly).  Aligns with
**AlphaNeuron Signals** / **Analytics** in [`PROJECT.md`](PROJECT.md).
**Shipped** — §12.1.

| Basket id | Sort key / rule | Notes |
|-----------|-----------------|--------|
| `momentum` | `momentum_score` (Balanced; Short = display re-rank only) | Default baskets use Balanced for stability |
| `trend` | `trend_score` (9-factor frontend) | Matches Trend column |
| `upside` | `upside_potential` | Universe = visible watchlist percentiles |
| `delivery` | `avg_delivery_1m` (fallback `delivery_pct`) | |
| `institutional` | `institutional_smoothed_score` or `institutional_score` | Quarterly; sparse |
| `high_conviction` | `Decision Signal == High Conviction` then `momentum_score` desc; max 7 | May be fewer |
| `composite` | Mean percentile ranks: momentum, trend, upside, delivery 1M, institutional | Meta-basket |

**Universe** — Phase A: watchlist only (`CustomWatchlistPanel`, `watchlistStore`).
Phase B: optional global toggle (`ohlcv_daily` coverage), do not conflate with
watchlist baskets.

**Engineering sketch** — **Performance:** mark-to-market vs equal-weight
watchlist and NIFTY proxy; persist equity curves and rebalance history.
**UI:** `AnalyzePage.tsx` cards + Recharts or lightweight-charts + leaderboard.
**Backend:** e.g. `basket_snapshots` + `GET/POST /api/baskets/*` (greenfield).
**Frontend:** same sort keys as [`watchlistStore.ts`](../frontend/src/stores/watchlistStore.ts)
and computed maps as [`CustomWatchlistPanel.tsx`](../frontend/src/components/CustomWatchlistPanel.tsx);
MVP can be read-only on load.  **Disclaimer:** research construct, not advice.

### 12.9 Canon library score (classic books composite)

**Summary** — One **0–100** watchlist score + **sub-scores** for named frameworks
(value, quality, trend, breakout structure, risk)—**rules first**, not a black
box.  **AlphaNeuron Signals** + optional narrative per [`PROJECT.md`](PROJECT.md)
§14.  **Shipped (deterministic score; LLM layer not built)** — §12.1.

**Phases** — (1) Deterministic composite from `WatchlistMetric` + `StockFundamentals`
+ OHLCV; published weights like §1–§11.  (2) Optional LLM **explains** scores only.
(3) Optional RAG / curated KB with rights; never paste proprietary book text.
PDF / retrieval feasibility: **§13** *RAG over user-supplied PDFs*.

**UI** — Column **Canon** / **Books**, sort `canon_library_score`, presets (e.g.
Graham tilt) as weighted sub-score blends.

**Validation** — §10-style deciles + regime notes; version rule pack with code.

**Disclaimer** — Ideas from literature ≠ endorsement or guaranteed returns.

### 12.10 Position and exit planner

**Names** — UI working title **Buy / Sell analyzer**; alternates: **Execution
planner**, **Size & risk lab**.  **Shipped** — §12.1.

**Summary** — Pre-trade **calculator + report** on **Analyze**: risk sizing
(capital, entry, stop, **% account risk**, **simultaneous trades** → SL distance,
max qty, `min(capital/trades, maxQty × entry)` style capital), **breakout
context** from `ohlcv_daily` + signals, **portfolio**-aware **[q_min, q_max]**,
weak-breakout **size multiplier**, **trim list** if cash short, **sell context
card** (fundamentals, vol, recovery stats where data allows—see §13).  Never
blocks broker execution.

**Phases** — **A** deterministic risk math.  **B** breakout vs weak/extended +
stops + evidence table.  **C** holdings + concentration / sector / liquidity;
align with **PyPortfolioOpt** allocator in [`PROJECT.md`](PROJECT.md) §2.
**D** ranked trims from weak Momentum/Trend/Delivery/decision flags.

**Output** — One-page report (PDF later).  **Disclaimers** — not order routing,
not advice, not SEBI research substitute.  **Feasibility:** §13 *Position & exit
planner*.

### 12.11 Realized P&L & lifetime portfolio return (Portfolio → Report tab)

**Status** — **Shipped** (§12.1).  **Not** on Summary hero, Analyze, or
Holdings / Watchlist / Shareholding tabs.

**Problem** — Today, portfolio KPIs and `total_pnl` reflect **open positions only**
(unrealized). When shares are sold, profit leaves the holdings book and is **not**
shown anywhere. Users who rotate capital see flat portfolio value while lifetime
gains are invisible.

**Product placement (confirmed)** — All advanced tracking lives under:

| Route | UI | Code |
|-------|-----|------|
| **`/portfolio`** | Top nav → **Report** (dropdown) | [`WatchlistPage.tsx`](../frontend/src/pages/WatchlistPage.tsx) `section === "report"` |
| Report sub-pages | See table below | [`PortfolioReportPanels.tsx`](../frontend/src/components/PortfolioReportPanels.tsx) `subId` switch |
| Report menu items | [`WatchlistSectionNav.tsx`](../frontend/src/components/WatchlistSectionNav.tsx) `SECTION_DROPDOWNS.report` |

**Report sub-pages to add or extend**

| `subId` (proposed) | Menu label | Content |
|--------------------|------------|---------|
| `summary` | Summary (existing) | Add cards: **Realized P&L**, **Total return** (realized + unrealized), keep unrealized breakdown |
| `realized-pnl` | **Realized P&L** (new) | Trade ledger, closed lots (FIFO), realized by symbol / period, win rate, import status |
| `performance` | Performance (replace placeholder) | Cumulative realized curve, realized vs unrealized over time, optional XIRR later |
| *(optional later)* | Tax summary | Phase 3 STCG/LTCG — same ledger |

**Out of scope for §12.11 UI** — Do not duplicate full trade analytics on **Home**
(`/`) except one optional headline KPI (“Lifetime return”) once the Report backend
exists. **Weighted ROE/ROCE** on Summary stay **Yahoo fundamentals** on current
holdings — not the user’s trading ROI (label clearly).

**Data sources**

| Source | Role |
|--------|------|
| Kite `GET /portfolio/holdings` | Open book: qty, `avg_price` (sync replaces rows) |
| Kite `GET /trades` | **Current day only** — append on each sync (dedupe `trade_id`) |
| Zerodha Console **tradebook CSV** | Backfill historical BUY/SELL (required for past sells) |
| `trades` table | Canonical ledger per account |

**Calculations (v1)**

- **Cost basis on sell:** FIFO lots per symbol per account (India tax–aligned default).
- **Realized P&L (per sell):** `(sell_price − matched_cost) × qty` (pre-charges v1).
- **Unrealized P&L:** unchanged — `(mark − avg_cost) × open_qty` from [`portfolio.py`](../backend/app/services/portfolio.py).
- **Total P&L:** `realized_all_time + unrealized_now`.
- **Portfolio ROI % (lifetime):** `total_pnl / capital_base` where `capital_base` is
  documented (e.g. peak invested or net contributions); refine with XIRR in a later
  sub-phase.

**Backend (proposed)**

- Service: `realized_pnl.py` — replay `Trade` rows, emit closed lots + aggregates.
- APIs: `GET /api/portfolio/pnl-breakdown`, `GET /api/portfolio/trades`, `POST /api/portfolio/trades/import` (CSV).
- Extend `PortfolioSummary` with `realized_pnl`, `total_pnl_combined`, `lifetime_roi_pct` (names TBD).

**Phased delivery**

| Phase | Deliverable |
|-------|-------------|
| **12.11a** | CSV import + FIFO engine + Report **Realized P&L** panel |
| **12.11b** | Report **Summary** + **Performance** charts; Portfolio KPI strip: Realized + Total return |
| **12.11c** | Optional Home lifetime return KPI (same API) |
| **Phase 3** | STCG/LTCG, charges — [`PROJECT.md`](PROJECT.md) tax reports; reuse ledger |

**Risks** — Incomplete CSV → show coverage warning; splits/bonus v1 ignored with disclaimer; Kite has no historical trades API.

### 12.12 Fundamental stock score (fundamentals-heavy composite)

**Status** — **Implemented v1 + v2**.  Both computed on each `get_watchlist_metrics` call — no extra column on `stock_momentum` / `stock_fundamentals`.

**What it is** — A **0–100 score** answering: *“Is this a financially strong business?”* — not *“Is price moving right now?”* (that remains **Momentum** §1 and **Trend** §3).

---

#### v1 — Stock Score column (`~6–24M` badge)

Price is a 10% guardrail.

```
fundamental_score = (
    0.35 × quality_score
  + 0.30 × valuation_score
  + 0.15 × growth_score
  + 0.10 × governance_score          ← promoter 4Q cumulative trend only
  + 0.10 × price_score               ← distance_from_52w_high + EMA alignment
)
```

| Pillar | Inputs (percentile rank 0–100 within peer group) |
|--------|---------------------------------------------------|
| **Quality** | ROE, ROCE, operating_margin (higher better); debt_to_equity (**inverted**). Average of available ranks. |
| **Valuation** | P/E, PEG, P/B inverted (lower ratio ranks higher). P/B = `last_price / book_value` when both > 0. |
| **Growth** | sales_growth, profit_growth (higher better). Average of available ranks. |
| **Governance** | Promoter 4Q cumulative Δ clamped to **[-10, +10]** then mapped linearly to **[0, 100]**. |
| **Price** | Average of `distance_from_52w_high × 100` and `ema_alignment × 100` from `stock_momentum`. |

---

#### v2 — Fund. Score column (`v2` green badge)

**Price channel removed entirely.** Quality heavier (proxies Piotroski profitability/leverage checks). Governance upgraded with pledge signals.

```
fundamental_score_v2 = (
    0.35 × quality_score_v2          ← ROE, ROCE, OPM, D/E (inverted)
  + 0.22 × governance_score_v2       ← upgraded: trend + pledge level + pledge change
  + 0.18 × growth_score_v2           ← sales_growth, profit_growth
  + 0.15 × valuation_score_v2        ← P/E, PEG, P/B (all inverted)
  + 0.10 × delivery_score_v2         ← 1Y actual return, sector-relative rank
)
```

**Business Delivery pillar** — Answers: *"Has this business actually created wealth for shareholders over a full year?"*
A stock with strong ROE/ROCE that has delivered zero returns vs sector peers scores near 0 on delivery, which drags the composite down and surfaces **value traps**. Based on a Spearman ρ = 0.43 correlation analysis on our 93-stock universe, strong-fundamental stocks (Q5) delivered **+80.6% avg 1Y return** vs **+15.2% for Q2 (the value trap quintile)** — confirming both that the score works and that a delivery sanity-check is needed to separate true compounders from paper-quality names.

**Governance v2 sub-score** (each component 0–100 before weighting):

| Component | Weight | Logic |
|-----------|-------:|-------|
| Promoter 4Q trend | 50% | cumulative Δ [-10,+10] → [0,100] |
| Pledge level inverted | 30% | 0% pledge → 100 pts; ≥75% pledge → 0 pts (linear) |
| Pledge change penalty | 20% | −4 pts per +1 pp QoQ rise, floor 0; stable/falling → 100 pts |

A company where promoters hold 60% pledged shares **and** pledge is rising quarter-on-quarter scores near **0** in Governance regardless of ROE — dragging the composite down meaningfully. This directly captures the *promoters exiting via pledge* scenario.

---

**Peer group / sector rule** — Ranks computed **within `stock_momentum.sector`** (normalised). Fewer than **5** sector peers → fall back to full universe.

**Where it's shown** — Watchlist **Fund. Score** column (`v2` green badge, sortable) and **Stock Score** column (`~6–24M` grey badge, sortable). Hover tooltip shows composite + pillar breakdown.

**Source code** — `backend/app/services/fundamental_score.py` (`compute_fundamental_scores` for v1, `compute_fundamental_scores_v2` for v2), `backend/app/services/momentum.py::get_watchlist_metrics`, schema `WatchlistMetric` in [`backend/app/schemas/common.py`](../backend/app/schemas/common.py), UI [`frontend/src/components/CustomWatchlistPanel.tsx`](../frontend/src/components/CustomWatchlistPanel.tsx).

**Not yet** — Full Piotroski F-Score (needs OCF/ROA/current ratio — not in DB), Altman Z, EV/EBITDA, Portfolio Fundamentals sub-tab (§12.12d backlog).

---

#### Design history (pre-ship research — still valid for extensions)

**Why a separate KPI** — Today's shipped scores skew toward **price + flow**:

| Existing KPI | Primary lens | Fundamental weight |
|--------------|--------------|-------------------|
| **Momentum (Balanced)** §1 | 3–6M forward; price + institutional + delivery | **Low** — no ROE/ROCE/debt/growth in composite |
| **Trend** §3 | Pure price 9-factor | **None** |
| **Institutional** §4 | Shareholding trends | **Indirect** (smart money, not P&L quality) |
| **Upside Potential** §11 | Room left to run (technical) | **None** |
| **Summary weighted ROE/ROCE** | Portfolio holdings only | Point-in-time Yahoo; **not** per-stock ranked score |

Investors screening for **quality at reasonable valuation** (Buffett / Munger / Piotroski-style) need a score that **does not re-rank purely on 1M/3M returns**.


### 12.13 AI Rerating Intelligence (NMS, Phase, EGR, FRGS, Risk)

> **Naming:** This section’s **NMS = Narrative Momentum Score** (Portfolio watchlist rerating).  
> A separate **NMS = Next Multibagger Score** for the Analyze multibagger workflow is specced in [`NMS_NEXT_MULTIBAGGER_SCORE.md`](NMS_NEXT_MULTIBAGGER_SCORE.md).

**Status** — **Shipped v1, deterministic** (§12.1; MCS stub, no LLM).  **Single source of truth:** this subsection (**§12.13**) holds product intent, formulas, allowed enums, data contract, compute order, persistence sketch, AI boundaries, and open decisions.  Edit **§12.13** only (the old `New_Prompt.md` stub no longer exists).

**Intent** — Extend the **Portfolio** route (`/portfolio`) → **watchlist** KPI table ([`WatchlistHoldingsTable.tsx`](../frontend/src/components/WatchlistHoldingsTable.tsx)) so users spot **recognition-phase** rerating **before** euphoric crowding.  **Not** a screener replacement; **not** a shell redesign — additive columns and optional panels below existing chart + table (details below).

**Primary UI (v1)**

| Area | Change |
|------|--------|
| Table column order | **Trend Score** → **NMS** → **Phase** → **EGR** → **FRGS** → **Risk** → **Decision Signal** → **Upside** → **Note** (insert five columns after Trend; keep existing signals). |
| MCS | **Internal to NMS only** — no watchlist column. |
| Tooltips | Reuse Trend Score tooltip UX pattern (definition, why, confidence, risks). |
| Below table | **Lifecycle positioning map** (scatter); **Historical similarity** panel (V1 rule-based). |

---

#### KPI definitions (stable)

**NMS — Narrative Momentum Score (0–100)**  
Composite after normalizing each sub-component to 0–100:

```
NMS = 0.25×PriceRegime + 0.20×EarningsAcceleration + 0.15×MCS + 0.15×FRGS
    + 0.10×EGR_norm + 0.10×NarrativeCrowding + 0.05×HistoricalSimilarity
```

- **Display rule:** higher is **not** greener by default. Bands (UX): 0–40 weak (red), 40–60 emerging (amber), **60–75 recognition best zone (green)**, 75–85 late momentum (orange), 85–100 euphoric risk (red).
- **EGR in NMS:** use `EGR_norm` = 0–100 mapping from raw EGR ratio (see EGR thresholds below), not raw ratio inside the sum.

**MCS — Management Confidence Score (0–100, internal)**  
Used only inside NMS. **Channel weights (v1):** Guidance delta 30%; commentary sentiment 25%; forecast accuracy 15%; capex confidence 10%; tone consistency 10%; promoter/insider 10% optional.  **Data gap:** transcripts and structured guidance are not first-class in the repo today — v1 must support **null channels + confidence penalty** or optional LLM/keyword path (see AI boundaries).

**Phase — Stock lifecycle (deterministic V1)**  
Six labels only: **Dormant**, **Accumulation**, **Recognition**, **Momentum**, **Euphoric**, **Post-Mania**.  Output: `{ label, color_token, confidence ∈ {High, Medium, Low} }`.  **Does not replace** §5 Decision Signal (different question: *stage of story* vs *action*).  Rule engine: weighted thresholds on inputs **NMS, Trend Score, FRGS, EGR, Risk, ValuationStretch, NarrativeCrowding, PriceRegime** — start from **phase / threshold sketches** captured in implementation issues (avoid duplicating a second prose spec); finalize rule precedence table in code review before ship (avoid overlapping regions; define tie-break order).

**EGR — Expected Growth vs Rerating**  
`EGR = ExpectedGrowth / PriceRerating` (both constructed indices ≥ 0; guard divide-by-zero → null + Low confidence).  **PEG must not appear** in this ratio or its sub-indices (see **Decision log** below for global PEG UI scope).  Display thresholds: &gt;1.8 strong; 1.2–1.8 healthy; 0.9–1.2 fair; 0.7–0.9 expensive; &lt;0.7 dangerous (frozen in this subsection).

**FRGS — Forward Rerating Growth Score (0–100)**  
Weighted blend: guidance upgrade 25%; orderbook growth 20%; EPS revision 20%; margin expansion 10%; capex expansion 10%; management commentary 10%; sector tailwind 5%.  Same data-availability rules as MCS where overlapping.

**Risk — ordinal label only**  
Allowed: **Low**, **Medium**, **High**, **Severe** (UI may use 🟢🟡🟠🔴).  Rename legacy **“Danger”** copy to **Risk** where it refers to this dimension (global copy vs column-only — **TBD**, see decision log).  Inputs: valuation stretch, crowding, EGR deterioration, overheating, volatility spikes (deterministic rules v1).

**Decision Signal (§5 extension)**  
Keep existing taxonomy; **enhance** mapping to consume NMS, Phase, EGR, FRGS, Risk, Trend, Upside.  Optional unified display format `[Market State] - [Action]` — **TBD** vs internal mapping only.

**Upside (§11 extension)**  
Keep existing calculation; enrich tooltip with bull/base/bear scenarios and confidence when data exists.

---

#### Feature 2 — Lifecycle positioning map

- **Placement:** below Top-20 chart and below watchlist table (Portfolio watchlist context).
- **Axes:** X = *expectations priced in* (valuation + crowding + hype proxy); Y = *business acceleration* (earnings acceleration, FRGS, guidance proxies, margins, revisions).
- **Zones:** Gold zone (top-middle), Euphoria (top-right), Value trap (bottom-left), Momentum chase (bottom-middle-right) — exact polygon or quadrant rules TBD in implementation issue.
- **Interactions:** per-stock dot; hover shows name, phase, NMS, EGR, FRGS, Risk, short interpretation.
- **Historical path mode:** same scatter with time slider or multi-point trail (year labels); data from stored daily feature vectors once persistence exists.

---

#### Feature 3 — Historical similarity (V1)

- **No ML model v1** — weighted **feature vector** + distance to **curated reference profiles** (positive archetypes + risk archetypes — **TBD** named list in implementation; document alongside code).  “Thousands of snapshots” = **V2** (accumulate `rerating_feature_snapshot` rows over time).
- **Output:** ranked matches + optional bull/base/bear outcome bands derived from **historical forward returns of matched archetypes** (disclaimer: illustrative, not forecast guarantee).
- **Similarity vector channels (prompt):** price structure 25%; business acceleration 25%; expectation expansion 20%; narrative/crowding 15%; ownership change 15% — map to existing OHLCV, fundamentals trends, PE/EV expansion, institutional/shareholding trends, delivery/volume proxies where applicable.

---

#### Data contract (API extension)

Prompt `Expected normalized stock object` maps to extending **`WatchlistMetric`** (and/or parallel `ReratingIntelligence` object returned embedded in the same endpoint) with nullable fields, for example:

| Field | Type | Notes |
|-------|------|--------|
| `nms` | float? | 0–100 |
| `nms_band` | enum? | weak / emerging / recognition / late_momentum / euphoric_risk |
| `phase` | string? | one of six labels |
| `phase_confidence` | enum? | High / Medium / Low |
| `egr` | float? | ratio or null |
| `frgs` | float? | 0–100 |
| `risk_label` | enum? | Low … Severe |
| `lifecycle_x` | float? | for scatter |
| `lifecycle_y` | float? | for scatter |
| `similarity_matches` | array? | top K `{ id, label, score, outcome_note }` |
| Sub-scores for tooltips | object? | optional breakdown JSON for explainability |

Reuse existing fields already on `WatchlistMetric`: `trend_score`, decision signal, upside, momentum, institutional, delivery, fundamentals-backed numbers where present.

---

#### Confidence engine (cross-cutting)

Every surfaced KPI carries **High / Medium / Low** where applicable.  Downgrade when: missing financials, conflicting signals (e.g. high FRGS but negative revisions), thin analyst coverage, inconsistent trend structure, stale fundamentals timestamp.  **Never fabricate High confidence** to fill UI.

---

#### Compute dependency order (nightly / on-demand)

1. Ingest / refresh OHLCV and existing §1–§6 / §11 pipeline outputs.  
2. **FRGS** and **EGR** subcomponents (null-tolerant).  
3. **MCS** (or stub with Low confidence).  
4. **NMS** (needs normalized sub-scores including small-weight **HistoricalSimilarity** — can be same engine as Feature 3 with capped contribution).  
5. **Phase** (reads NMS, Trend, FRGS, EGR, Risk, crowding, valuation stretch).  
6. **Risk** label.  
7. **Decision Signal** mapper refresh.  
8. **Lifecycle** coordinates + **Similarity** panel payload.  

Avoid circular dependencies (Phase must not feed back into FRGS v1).

---

#### Persistence sketch (implementation phase)

| Logical store | Purpose |
|----------------|---------|
| `holdings_snapshot_daily` / existing momentum storage | Already used elsewhere; rerating may add **per-symbol daily feature row** or JSON on `stock_momentum` — **decision:** new table `rerating_kpi_daily(symbol, as_of, payload_json, confidence_json)` vs widen `stock_momentum`; prefer separate table for cleaner rollbacks. |
| `rerating_similarity_cache` | Store last similarity output + input hash for invalidation. |
| `transcript_nlp_cache` | `(symbol, document_hash)` → structured MCS features for cost control. |

---

#### AI boundaries ([`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) alignment)

- **Deterministic first:** all numbers shown in the table must be **reproducible** from stored inputs + versioned rule pack.  
- **LLM allowed for:** transcript summarization, guidance tone extraction, commentary sentiment, optional “why this phase” narrative **if** grounded in a bullet list of true predicates computed in Python.  
- **LLM forbidden from:** inventing guidance numbers, PE history, or “crowding” without a defined proxy; if retrieval empty, return **insufficient data** per existing AI guardrails.  
- **Caching:** short modular prompts; batch symbols; store compressed structured outputs in `transcript_nlp_cache`.

---

#### Implementation phases

| Phase | Deliverable |
|-------|-------------|
| **A** | Table columns NMS, Phase, EGR, FRGS, Risk + sort/filter + color rules |
| **B** | Tooltips (reuse Trend pattern) + confidence strings |
| **C** | Decision Signal mapper extension + Upside tooltip enrichment |
| **D** | Lifecycle scatter + zone legend + hover |
| **E** | Historical similarity panel + curated reference library + persistence |
| **F** | Backtesting / outcome validation (script + §10-style evidence) |

---

#### Decision log (TBD — close before coding)

| ID | Question | Default if silent |
|----|----------|-------------------|
| D1 | **PEG:** ban in EGR only vs remove PEG from all UI? | EGR-only ban for v1 |
| D2 | **Transcripts:** manual upload v1 vs third-party API? | Manual / deferred with Low MCS confidence |
| D3 | **Reference archetypes:** fixed small set (10–20) for V1? | Yes |
| D4 | **Decision Signal string format:** adopt `[State] - [Action]` everywhere? | Extend mapper internally; display format optional |
| D5 | **NMS vs Feature 3:** embed HistoricalSimilarity in NMS **and** show full similarity panel? | Yes both; weight 5% in NMS per prompt |

---

#### Related sections

- §3 Trend Score — overlap with **PriceRegime**; spec must define reuse vs duplicate to avoid double-counting.  
- §5 Decision Signal — extension point.  
- §11 Upside — tooltip extension.  
- §12.7 News sentiment — optional input to **NarrativeCrowding**.  
- §12.12 Fundamental score — orthogonal quality lens; do not merge into NMS without explicit product decision.

---


## 13. Research backlog — feasibility & requirements

**What this section is** — A place for **larger future initiatives** that need
a deliberate **feasibility** pass (technical risk, data, legal, cost, effort)
and a written **requirements** sketch before they graduate into committed
build work.  **§12** starts with a short **in-section link line** and **§12.1
status register**, then **§12.2–§12.13** in compact narrative form; **§13** holds
cross-cutting feasibility tables and long-form questions.

**Product and architecture spec** — When filing PDFs, order-book extraction, thesis
tracking, valuation scenarios, or Telegram notifications move from backlog to
implementation, follow [`AI_ARCHITECTURE.md`](AI_ARCHITECTURE.md) §23 (Research &
Filings Intelligence): pipelines, skills, palette components, `parsing_profile`
discipline, and server-only alert configuration. **§13** remains the place for
**legal, licensing, security, and broad RAG feasibility** questions; it does not
duplicate the full feature design in §23.

**How to use it** — For each initiative below, when you are ready to implement,
add a short **Decision** block (go / defer / no-go), **owner**, and **date**,
then either move the agreed spec into a numbered KPI section above or keep §13
as the living requirements doc until code ships.

### RAG over user-supplied PDFs (canon books / playbooks)

**Intent** — Support **user-provided PDFs** (e.g. trading or investing books
the user **lawfully** obtained) as **private knowledge** for an agent or
explanation layer: **ingest → chunk → embed → index**; at query time **retrieve**
the most relevant passages, then let an LLM **reason and cite** from those
chunks (**retrieval-augmented generation**, RAG).  This is **not** “train a
model on the whole book” in the fine-tuning sense; it is **search the book,
then answer**—auditable and bounded.

**Why this pattern** — Full copyrighted works are not assumed safe to scrape,
redistribute, or bake into **public** weights without rights.  RAG keeps prose
**behind your retrieval layer**; optional follow-on: an **offline** pipeline
proposes **structured rule candidates** from retrieved sections → **human
review** → versioned rules for the **Canon library** KPI (§12.9), so the live
watchlist score can remain **deterministic** while the PDF still powers
**research Q&A** and **rationale text**.

**Feasibility dimensions** (analyse before writing production code)

| Dimension | Questions to resolve |
|-----------|----------------------|
| **Legal / licensing** | Personal/local-only vs multi-user product; terms of purchased ebooks; whether **embedding storage** and **snippet display** need publisher permission; maximum **verbatim** quote length in UI; jurisdiction. |
| **Technical** | Text vs scanned PDFs (**OCR**); tables and figures; ideal **chunk size** / overlap; **embedding** model (cloud API vs local); **vector store** (e.g. Chroma, LanceDB, Qdrant, pgvector) vs SQLite extension; reindex on file replace. |
| **Security** | Upload authentication, **virus/malware** scan, max file size, **encryption at rest**, per-tenant isolation when Phase 3 multi-user exists. |
| **Product** | Surfaces: **agent side panel** only vs also **Canon column** tooltips; **one index per PDF** vs merged “library” index; languages other than English. |
| **Quality** | Hallucination guardrails when retrieval is weak; **empty retrieval** behaviour; prompt templates that **force citations** to chunk IDs. |
| **Ops / cost** | Embedding API spend; background reindex jobs; logging and redaction of prompts in production. |

**Requirements sketch** (draft — refine when prioritised)

1. **Ingestion** — Upload endpoint (or local folder watch) → parse (e.g. PyMuPDF,
   pdfplumber) → normalize text → **chunk** with metadata (title, page,
   `source_file_id`) → **embed** → upsert vector store keyed by **user /
   account** (once multi-user exists).
2. **Retrieval API** — Input: natural-language query + optional context
   (`symbol`, `framework_id`, date).  Output: **top-k** chunks with scores and
   stable **chunk IDs** for UI citations.
3. **Agent contract** — Responses that use book content **must** reference
   retrieved chunk IDs or short **citations** (page/section); if retrieval is
   empty, respond with **insufficient context** rather than inventing quotes.
4. **Optional rule extraction** — Batch or interactive job: LLM proposes YAML
   / checklist rows from selected chunks → **human approve** → commit to repo
   as part of Canon rule pack versioning (same discipline as formula changes in
   §1–§11).
5. **Empirical note** — Any **numeric** watchlist KPI that claims book alignment
   still needs **§10-style** validation once rules exist; RAG alone does not
   replace backtests.

**Suggested stack** (non-binding — pick at feasibility time) — Chunking +
embeddings + vector DB; orchestration via LangChain / LlamaIndex / custom
FastAPI tool calls; LLM for generation only **after** retrieval.

### Position & exit planner (buy/sell analyzer) — feasibility notes

**Cross-reference** — Product narrative and phased scope: **§12.10**.

| Dimension | Questions to resolve |
|-----------|----------------------|
| **Regulatory / product** | Copy for “suggestion not advice”; whether any output resembles **research report** triggers; disclaimers on every export. |
| **Data** | Daily-only `ohlcv_daily` vs need for **intraday** to score “recoveries from day low”; corporate **event calendar** source for sell-side context. |
| **Optimisation** | Discrete **share quantities** vs continuous optimiser; objective function (marginal Sharpe vs max weight constraints); interaction with existing **allocation** Phase 2 work. |
| **Breakout definition** | Rule set versioning; walk-forward test to avoid over-fit; peer universe for small caps. |
| **UX** | Single-flow calculator vs wizard; Kite **paper** / hypothetical P&L only—no auto-orders. |

**Requirements sketch** (when §12 item is prioritised) — API: `POST /api/plan/trade-frame` with body `{symbol, entry, stop, risk_pct, max_parallel, use_portfolio}` → response with qty band, trim list IDs, breakout evidence JSON; persist optional **audit** row in `signal_history` or new table.

### Template for additional §13 initiatives

When adding another research item, mirror this structure:

- **Intent** — one short paragraph.  
- **Feasibility dimensions** — table or bullets (legal, technical, product, ops).  
- **Requirements sketch** — numbered list.  
- **Links** — §12.2–§12.13 subsections as applicable, [`PROJECT.md`](PROJECT.md) §14, relevant code paths.

---

## How to update this file

1. Whenever you change any weight in `momentum.py`,
   `institutional_momentum.py`, `delivery.py`, or
   `frontend/src/lib/momentumModes.ts`, edit the matching section here in
   the same commit.
2. When you re-run a backtest, paste the new spread/IR table into §10.
3. When you add a new column to the watchlist, document it in the right
   section (formula + where it's shown + why).
4. When you start **serious design** on a §12 backlog item that needs legal,
   security, or multi-system analysis, add or extend **§13** with feasibility
   and requirements before coding.
5. When you add a **new** §12 initiative, update **§12 subsection map**, add a
   **§12.n** subsection, add a **row** to the **§12.1 status table**, and bump
   **Last reviewed** if the change is material.

This file *is* the spec.  Code that disagrees with it is a bug to fix in
one direction or the other.

## Addendum 2026-09-30 — D12 / B5 / A1

- **What's Changed (D12):** per-symbol before/after of GV, MPS, NMS, FRGS (material if |Δ|≥5) and Phase, NMS band, EGR, Risk label flips; compared at each unified-snapshot rebuild.
- **Decision Signal (B5):** label = Phase · Action. Action from base signal (High Conviction/Accumulation Watch/Breakout → Accumulate; Momentum Watch → Hold; Over-Extended → Trim; Distribution/Weak → Avoid). Euphoric/Post-Mania downgrade Accumulate to Hold.
- **Realized P&L (A1):** FIFO lot matching per symbol. **XIRR:** dated flows (buys −, sells +) plus open-lot market value today; flagged when history < 1 year.

## Addendum 2026-09-30 (parallel build) — D11 / A3 / A2 / B6

- **Growth scenarios (D11):** 5y/10y; bear/base/bull scale current growth by 0.5/1.0/1.5; EPS CAGR clamped to 50%; price_implied = future EPS x terminal PE (PE scaled from current). Revenue is an index (today = 100). Assumptions are echoed in the API response.
- **Sector ranking (A3):** percentile and rank/N per metric (momentum, fundamental score, GV, MPS, ROE) among tracked sector peers; composite = equal-weight mean of available percentiles.
- **Regime (A2):** votes from price vs 50/200DMA, 1M/3M return, drawdown from 52w high, breadth (EMA-aligned, positive 1M, near 52w high) and MMI. Output Risk-On/Neutral/Risk-Off with an advisory basket tilt (Risk-Off: aggressive -15%, defensive +20%, equity multiplier 0.85). Does not alter basket math.
- **Lifecycle scatter (B6):** x = (valuation_stretch x 0.6 + narrative_crowding x 0.4)/100; y = (earnings_acceleration x 0.6 + FRGS x 0.4)/100.
