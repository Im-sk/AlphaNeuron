You are a Senior Staff Engineer + Quant Engineer + ML Engineer + Product Architect working on an EXISTING production-grade stock intelligence platform.

Your task is to DESIGN and IMPLEMENT a premium intelligence system called:

# Alpha Signals

IMPORTANT:

This is NOT a normal feature.

This is a:

# Hybrid Quant + ML Intelligence System

Goal:

Create an AI-powered stock intelligence engine that scans:

1. Portfolio Holdings
2. Watchlist Stocks

And surfaces:

> High probability bullish opportunities for next 3–10 trading days.

The system should feel like:

“An AI analyst reviewed the user's portfolio and watchlist and surfaced only the strongest opportunities.”

This feature must be:

- production grade
- explainable
- quant-driven
- ML-assisted
- premium UX
- scalable
- maintainable
- V2-ready
- performance optimized

==================================================
IMPLEMENTATION TARGET
==================================================

Feature:

# Alpha Signals

This implementation is ONLY for:

# Alpha Signals

Implementation Target:

# V1.5 (Launch Architecture)

IMPORTANT:

Alpha Signals MUST be implemented using:

# V1.5 Architecture

V1.5 is NOT optional.

V1.5 is the production launch system.

V2 is NOT a separate feature.

V2 is the future evolution of Alpha Signals.

Meaning:

TODAY:

Build Alpha Signals using V1.5.

FUTURE:

Extend same architecture into V2.

Relationship:

Alpha Signals
      ↓
V1.5 Launch
      ↓
Future V2 Evolution

==================================================
NON NEGOTIABLE SOURCE OF TRUTH
==================================================

Never deviate from these.

1. Architecture:
OPTION 3 = HYBRID QUANT + ML

2. Core Flow:

Market Data
→ Pattern Detection
→ Technical Indicators
→ Quant Engine
→ Feature Store
→ XGBoost Prediction
→ Confidence Calibration
→ Backtesting
→ Weekly Optimization
→ Signal Ranking
→ Signal Store
→ Ollama AI Layer
→ Dashboard + Chat AI
→ Frontend

3. Quant Engine mandatory

4. Pattern math mandatory

5. Screenshot/image chart recognition NOT allowed

6. XGBoost predicts

7. Ollama reasons

8. Backtesting mandatory

9. Weekly optimization mandatory

10. Portfolio + Watchlist intelligence mandatory

11. Daily dashboard mandatory

12. Analyze tile integration mandatory

13. V1.5 launch mandatory

14. Future V2 architecture supported

15. Historical similarity engine mandatory

16. Signal lifecycle tracking mandatory

17. Confidence breakdown mandatory

Never omit these.

==================================================
MANDATORY — BEFORE WRITING ANY CODE
==================================================

DO NOT immediately code.

First audit the codebase.

Inspect:

1. Analyze section architecture
2. Existing tile/card system
3. Portfolio data flow
4. Watchlist data flow
5. Existing routing
6. Existing charting library
7. State management
8. API architecture
9. Theme system
10. Existing AI/chat infra
11. Existing cron jobs
12. Existing caching
13. Existing DB schema
14. Existing analytics pipeline

After audit output:

1. Current architecture findings
2. Affected files
3. Risks/dependencies
4. Implementation strategy
5. Folder structure
6. Incremental execution plan

Only after this begin coding.

==================================================
CRITICAL ENGINEERING RULES
==================================================

DO NOT:

❌ redesign app
❌ replace architecture
❌ invent APIs without checking
❌ duplicate abstractions
❌ create breaking changes
❌ overengineer V1
❌ use screenshot/image recognition
❌ use CNN chart detection
❌ use GPT/Ollama for prediction
❌ create unnecessary wrappers

ALWAYS:

✅ reuse architecture
✅ reuse theme system
✅ reuse chart library
✅ reuse routing
✅ reuse APIs
✅ keep performance optimized
✅ design for V2
✅ follow production standards
✅ lazy load expensive components
✅ memoize heavy calculations

==================================================
PRODUCT GOAL
==================================================

Build:

# Alpha Signals

inside existing:

# Analyze Section

Current Analyze cards:

- vs benchmarks
- Attribution
- Allocation ideas

Add new tile:

# ✨ Alpha Signals

Tile description:

AI-powered trading opportunities across your portfolio and watchlist using chart pattern intelligence and probability scoring.

Footer:

"X signals detected today →"

Tile requirements:

- premium fintech feel
- responsive
- dark mode
- light mode
- subtle purple/blue AI glow
- consistent with existing card system

Route:

/analyze/alpha-signals

==================================================
ALPHA SIGNALS PAGE
==================================================

Build premium dashboard.

SECTION 1 — HERO SUMMARY

Show:

- total scanned stocks
- bullish signals
- high conviction signals
- portfolio opportunities
- watchlist opportunities
- market bias

Example:

Scanned Today: 54

Bullish Signals: 9

High Conviction: 4

Portfolio Opportunities: 3

Watchlist Opportunities: 6

Market Bias:
Bullish 72%

==================================================
SECTION 2 — FILTERS
==================================================

Filter Pills:

- All
- Portfolio
- Watchlist
- Bullish
- Breakout
- Momentum
- Reversal
- High Conviction
- Low Risk

Filters must be combinable.

==================================================
SECTION 3 — VIEW TOGGLE
==================================================

Support:

1. Cards View (default)
2. Table View

Persist preference.

==================================================
CARDS VIEW (PRIMARY EXPERIENCE)
==================================================

Each card must include:

- ticker
- company name
- signal title
- detected pattern
- confidence score
- confidence bar
- expected move range
- timeframe
- risk score
- signal reasons
- historical similar setups
- win rate
- AI summary
- CTA

Example:

RELIANCE 🟢

Strong Bullish Continuation

Pattern:
Bull Flag

Confidence:
84%

Expected Move:
+4% to +9%

Window:
3–7 Days

Risk:
Medium

Signals:
✓ Volume contraction
✓ EMA20 support
✓ Momentum strength

Historical Similar Cases:
214

Win Rate:
67%

AI Summary:
"Momentum expansion followed by controlled consolidation suggests favorable continuation probability."

CTA:
View Full Analysis →

Design style:

TradingView + Apple + premium fintech.

Minimal.
Premium.
Explainable.

==================================================
TABLE VIEW
==================================================

Columns:

- Stock
- Pattern
- Confidence
- Expected Move
- Timeframe
- Risk
- Category

Support:

- sorting
- filtering
- search
- pagination

Default sort:

Highest confidence first.

==================================================
FULL ANALYSIS SCREEN
==================================================

Clicking signal opens:

/analyze/alpha-signals/:ticker

Layout:

LEFT SIDE:

Annotated intelligent chart

RIGHT SIDE:

- AI reasoning
- confidence breakdown
- historical analogs
- risk explanation
- signal lifecycle
- technical explanation

==================================================
CHART REQUIREMENTS
==================================================

Do NOT show plain candlestick chart.

Overlay intelligence:

- support lines
- resistance lines
- breakout zone
- invalidation zone
- target zone
- risk zone
- consolidation region
- pattern boundaries

Supported timeframe switching:

- 1D
- 5D
- 1M
- 3M
- 6M

Supported patterns:

- Bull Flag
- Ascending Triangle
- Cup & Handle
- Falling Wedge
- Double Bottom
- Inverse Head & Shoulders
- EMA Bounce
- Breakout Retest

Chart must feel:

- intelligent
- premium
- explainable

==================================================
CONFIDENCE BREAKDOWN UI
==================================================

Show visual score bars.

Metrics:

Pattern Structure
Volume Confirmation
Trend Strength
Market Context
Risk Profile
Historical Similarity

Example:

Pattern Structure → 88%

Volume Confirmation → 81%

Trend Strength → 76%

Market Context → 67%

Risk Profile → 73%

Historical Similarity → 69%

Final Confidence:
84%

==================================================
SIGNAL LIFECYCLE TRACKING
==================================================

Track signal states.

States:

1. Detected
2. Watching
3. Triggered
4. Confirmed
5. Invalidated
6. Expired

Example:

RELIANCE

Detected
→ breakout near

Triggered
→ breakout occurred

Confirmed
→ volume confirmed

Expired
→ time window ended

Signal lifecycle must affect:

- ranking
- confidence
- dashboard messaging

==================================================
FINAL PRODUCTION ARCHITECTURE
==================================================

Architecture:

Market Data
        ↓
Pattern Detection Engine
        ↓
Technical Indicator Engine
        ↓
Quant Engine ⭐
        ↓
Feature Store
        ↓
XGBoost Prediction
        ↓
Confidence Calibration
        ↓
Backtesting Engine
        ↓
Weekly Optimization
        ↓
Signal Ranking
        ↓
Signal Store
        ↓
Ollama AI Layer
        ↓
Daily Dashboard + Chat AI
        ↓
Frontend

==================================================
V1.5 IMPLEMENTATION (LAUNCH VERSION)
==================================================

We are implementing:

# V1.5

Goal:

Highest practical prediction quality with lower overfitting risk.

V1.5 =

Quant Engine
+
Technical Indicators
+
XGBoost Prediction
+
Confidence Calibration
+
Historical Backtesting
+
Weekly Controlled Optimization
+
Risk-adjusted Ranking
+
Ollama AI Reasoning
+
Daily Dashboard Intelligence

This is the production launch system.

==================================================
WHAT V1.5 IMPLEMENTS
==================================================

IMPLEMENT NOW:

✅ Mathematical Pattern Detection
✅ Technical Indicator Engine
✅ Quant Engine
✅ Feature Store
✅ XGBoost Prediction
✅ Confidence Calibration
✅ Historical Similarity Matching
✅ Signal Ranking
✅ Historical Backtesting
✅ Weekly Optimization
✅ Portfolio Intelligence
✅ Watchlist Intelligence
✅ Ollama Explainability
✅ Daily Dashboard
✅ Pre-market Summary
✅ After-market Summary
✅ Portfolio Risk Alerts
✅ Opportunity Alerts

==================================================
WHAT IS DEFERRED TO V2
==================================================

DO NOT fully implement now.

Future V2 only:

❌ Fully adaptive retraining
❌ Autonomous weight discovery
❌ Reinforcement learning
❌ Market-regime-specific models
❌ Dynamic confidence learning
❌ Self-modifying feature engineering
❌ Intraday optimization
❌ Autonomous experimentation

==================================================
STEP 1 — MARKET DATA LAYER
==================================================

Scan:

- Portfolio holdings
- Watchlist stocks

Universe:

NSE500

Data:

OHLCV candles

(open, high, low, close, volume)

Timeframes:

Daily initially

Future:

15m
1h

Data requirements:

- historical candles
- sector mapping
- market context
- index data
- volatility
- relative strength

Cache market data.

Time-series optimized storage.

==================================================
STEP 2 — PATTERN DETECTION ENGINE
==================================================

Purpose:

Mathematically detect chart patterns.

IMPORTANT:

DO NOT use screenshots.

DO NOT use image recognition.

DO NOT use CNN.

Use:

OHLCV mathematical detection only.

Folder:

src/features/alpha-signals/patterns/

Files:

bullFlag.ts
ascendingTriangle.ts
cupAndHandle.ts
fallingWedge.ts
doubleBottom.ts
inverseHeadShoulders.ts
emaBounce.ts
breakoutRetest.ts

Each detector returns:

type PatternSignal = {
  patternType: string
  confidence: number
  breakoutLevel: number
  invalidationLevel: number
  expectedWindow: string
  expectedMoveRange: {
      min: number
      max: number
  }
  signalReasons: string[]
}

==================================================
PATTERN FORMULAS
==================================================

BULL FLAG

40% Pole Strength
25% Pullback Quality
20% Volume Contraction
15% Breakout Readiness

Formula:

score =
0.40 * momentum +
0.25 * retracement +
0.20 * volume +
0.15 * breakout

Pole Strength:

Strong move before consolidation.

Pullback Quality:

Healthy retracement:

10–40%

Bad retracement:

>60%

Volume Contraction:

Volume should decline during consolidation.

Breakout Readiness:

Price near resistance.

--------------------------------------------------

ASCENDING TRIANGLE

35% Resistance Flatness
30% Higher Lows
20% Volatility Compression
15% Volume Quality

--------------------------------------------------

CUP & HANDLE

40% Cup Symmetry
25% Handle Quality
20% Breakout Volume
15% Trend Strength

--------------------------------------------------

DOUBLE BOTTOM

35% Symmetry
30% Neckline Strength
20% Volume Confirmation
15% Trend Reversal Quality

--------------------------------------------------

EMA BOUNCE

50% EMA Respect
25% Volume Confirmation
25% Momentum Continuation


==================================================
STEP 3 — TECHNICAL INDICATOR ENGINE
==================================================

Generate indicators.

TREND

- EMA20
- EMA50
- EMA200

Logic:

Bullish trend:

EMA20 > EMA50 > EMA200

Strong trend score if:

price > EMA20
AND
EMA20 > EMA50

==================================================

MOMENTUM

RSI

Bullish range:

50–70

Oversold:

<30

Overbought:

>75

MACD

Check:

- bullish crossover
- histogram expansion
- momentum acceleration

ADX

Strong trend:

ADX > 25

Weak trend:

ADX < 20

==================================================

VOLATILITY

ATR

Used for:

- risk scoring
- stop loss estimation
- volatility classification

Bollinger Width

Used for:

- volatility compression
- breakout readiness

==================================================

VOLUME

Relative Volume

Formula:

current_volume
/
average_20_day_volume

Volume Spike:

Bullish breakout:

1.5x–2x relative volume

==================================================

MARKET CONTEXT

Evaluate:

- NIFTY trend
- sector trend
- market breadth
- relative strength
- volatility environment

Example:

If NIFTY above EMA50:

market_score += 0.20

If sector outperforming:

sector_score += 0.15

==================================================
STEP 4 — QUANT ENGINE ⭐
==================================================

THIS IS CORE INTELLIGENCE.

Pattern Engine ≠ Quant Engine.

Pattern engine finds setup.

Quant engine decides:

"Is this setup actually tradable?"

Responsibilities:

1. Pattern validation
2. Trend confirmation
3. Volume confirmation
4. Breakout readiness
5. Risk scoring
6. Sector scoring
7. Market context scoring
8. Historical similarity
9. Opportunity ranking features

==================================================
QUANT ENGINE FLOW
==================================================

Pattern Engine Output:

{
 "pattern": "bull_flag",
 "confidence": 0.74
}

Indicator Output:

{
 "ema20": true,
 "rsi": 58,
 "macd": 1.4,
 "adx": 31,
 "relativeVolume": 1.8
}

Quant Engine enriches:

{
 "patternScore": 0.74,
 "trendStrength": 0.83,
 "volumeScore": 0.71,
 "marketContext": 0.69,
 "sectorStrength": 0.78,
 "riskScore": 0.58,
 "breakoutReadiness": 0.82,
 "historicalSimilarity": 0.73,
 "quantScore": 0.81
}

==================================================
QUANT ENGINE FORMULA
==================================================

Quant Score =

0.30 Pattern Quality
+
0.20 Trend Strength
+
0.15 Volume Confirmation
+
0.15 Breakout Readiness
+
0.10 Market Context
+
0.10 Risk Adjustment

Output:

{
 "quantScore": 0.81
}

==================================================
RISK ENGINE
==================================================

Risk checks:

1. ATR volatility
2. False breakout tendency
3. Drawdown history
4. Gap risk
5. Relative volatility

Formula:

risk =
ATR / current_price

Higher volatility:

Higher risk.

High confidence + high risk
must rank lower.

==================================================
BREAKOUT READINESS
==================================================

Question:

How close is stock to breakout?

Example:

Bad:

15% below breakout level

Good:

1–3% below breakout

Formula:

distance_to_breakout =
(
 resistance - current_price
)
/
resistance

Closer = stronger score

==================================================
SECTOR STRENGTH ENGINE
==================================================

Check:

- sector momentum
- sector relative strength
- outperforming sector

Example:

BEL

Sector:

Defense

Question:

Is defense sector strong?

If yes:

confidence ↑

==================================================
HISTORICAL SIMILARITY ENGINE ⭐
==================================================

Build similarity search.

Purpose:

Find historically similar setups.

Inputs:

- pattern type
- RSI range
- EMA alignment
- volume profile
- volatility
- market regime
- sector strength
- trend quality

Example:

Current Setup:

Bull Flag
RSI 58
EMA20 support
Volume contraction

Search:

Historical database

Output:

214 similar setups

67% win rate

Average Gain:
+5.4%

Average Loss:
−2.3%

Historical similarity contributes to:

- confidence
- ranking
- AI explanation

==================================================
STEP 5 — FEATURE STORE
==================================================

Purpose:

Store ML-ready features.

Store:

- pattern features
- quant score
- indicators
- market regime
- historical outcomes
- signal metadata
- sector performance
- volatility

Folder:

src/features/alpha-signals/feature-store/

Example output:

{
  patternScore: 0.81,
  quantScore: 0.78,
  rsi: 58,
  macd: 1.4,
  relativeVolume: 1.7,
  marketContext: 0.72
}

==================================================
STEP 6 — XGBOOST PREDICTION
==================================================

IMPORTANT:

# XGBoost = Prediction Engine

XGBoost predicts.

Ollama NEVER predicts.

Purpose:

Predict:

Probability of positive move
in next:

3–10 trading days.

Input:

Quant features.

NOT raw chart.

Example input:

{
  quantScore: 0.81,
  rsi: 58,
  macd: 1.4,
  relativeVolume: 1.7,
  marketContext: 0.72,
  sectorStrength: 0.81
}

Output:

{
  bullishProbability: 0.84,
  confidence: 0.82,
  expectedMoveRange: {
      min: 4,
      max: 9
  }
}

==================================================
ML TRAINING
==================================================

Train using:

Past 5–10 years

Universe:

NSE500

Target:

label = 1

if next_5_day_return > 4%

else 0

Validation:

1. Train/Test Split

2. Out-of-sample validation

DO NOT deploy model if degraded.

Save model artifact.

Example:

model.pkl

Backend loads model.

==================================================
CONFIDENCE CALIBRATION
==================================================

Raw ML confidence can mislead.

Calibrate using:

- reliability curves
- historical accuracy
- calibration layer

Goal:

84% confidence behaves like ~84%.

==================================================
STEP 7 — SIGNAL RANKING
==================================================

V1.5 Starting Weights:

35% ML Probability

25% Pattern Confidence

15% Volume Confirmation

15% Market Context

10% Risk Score

Formula:

FinalScore =

0.35 MLProbability
+
0.25 PatternConfidence
+
0.15 Volume
+
0.15 MarketContext
+
0.10 RiskScore

Risk-adjusted ranking mandatory.

High probability but dangerous
stocks rank lower.

==================================================
STEP 8 — BACKTESTING ENGINE
==================================================

Every signal must be tracked.

Store:

- prediction date
- prediction
- confidence
- expected move
- actual move
- timeframe
- success/failure
- signal state

Metrics:

- Win Rate
- Sharpe Ratio
- Precision
- Recall
- Drawdown
- Risk-adjusted return

Example:

Prediction:

RELIANCE

Date:
2025-08-01

Probability:
81%

Expected:
+5%

Actual:
+6.8%

Result:
Success

==================================================
BACKTESTING REQUIREMENTS
==================================================

Backtest:

Past 3–10 years

Universe:

NSE500

Backtest:

- every pattern
- every indicator combo
- signal confidence
- market regimes
- sector behavior

Evaluate:

Which combinations historically work best.

Example:

Bull Flag
+
EMA20 support
+
Volume spike

Win rate:

73%

Improve confidence.

Weak volume breakout:

48%

Reduce score.

==================================================
STEP 9 — WEEKLY OPTIMIZATION
==================================================

Every Sunday:

Run:

Backtest last 3 years

Workflow:

Compare signal performance
        ↓
Evaluate weight quality
        ↓
Tune weights slightly
        ↓
Validate
        ↓
Deploy if improved

==================================================
OPTIMIZATION RULES
==================================================

Never change:

>10% weight
in one cycle.

Must pass:

Out-of-sample validation.

Rollback if:

Performance worsens.

Prevent:

Overfitting.

Controlled adaptation only.

Example:

Current:

35%
25%
15%
15%
10%

Optimized:

33%
27%
14%
16%
10%

Small safe adjustments only.

==================================================
STEP 10 — OLLAMA AI LAYER
==================================================

IMPORTANT:

# OLLAMA NEVER PREDICTS

Ollama ONLY:

- explain signals
- explain rankings
- generate dashboard
- explain portfolio opportunities
- explain watchlist opportunities
- explain market conditions
- explain risk
- answer questions

==================================================
OLLAMA CONTEXT
==================================================

Ollama must receive:

- ranked signals
- portfolio holdings
- watchlist
- confidence breakdown
- historical similarity
- market context
- sector strength
- risk profile
- backtesting outcomes

==================================================
EXAMPLES
==================================================

User asks:

Why is RELIANCE ranked #1?

Ollama:

"RELIANCE formed a bullish flag after strong momentum expansion. Volume contracted during consolidation while price remained above EMA20. Historically similar setups performed favorably in similar market conditions."

--------------------------------------------------

User asks:

Why is INFY lower ranked?

Ollama:

"INFY shows weakening momentum and lower volume confirmation despite a favorable setup."

==================================================
STEP 11 — DAILY DASHBOARD
==================================================

Generate:

1. Pre-market dashboard
2. After-market dashboard
3. Portfolio risk alerts
4. Watchlist opportunities
5. High conviction signals
6. Portfolio intelligence

==================================================
PRE-MARKET DASHBOARD
==================================================

Example:

Good Morning.

4 high conviction opportunities detected.

RELIANCE:

Bull flag continuation setup strengthened.

BEL:

Volume breakout confirmation improved confidence.

INFY:

Momentum weakening — monitor downside risk.

==================================================
AFTER-MARKET DASHBOARD
==================================================

Example:

Today:

2 holdings strengthened technically.

1 watchlist stock moved into high conviction.

Market sentiment:
Bullish.

==================================================
PORTFOLIO INTELLIGENCE
==================================================

Monitor holdings.

Examples:

"Your TCS position shows weakening relative strength."

"HDFC Bank improving momentum quality."

==================================================
WATCHLIST INTELLIGENCE
==================================================

Example:

"BEL upgraded from medium conviction to high conviction after breakout confirmation."

==================================================
DAILY WORKFLOW
==================================================

Run:

4:15 PM IST

Workflow:

Portfolio + Watchlist
        ↓
Pattern Detection
        ↓
Indicators
        ↓
Quant Engine
        ↓
Feature Store
        ↓
XGBoost
        ↓
Confidence Calibration
        ↓
Historical Similarity
        ↓
Signal Ranking
        ↓
Cache Results
        ↓
Ollama Dashboard

==================================================
API CONTRACTS
==================================================

GET /alpha-signals

Returns:

{
 signals: []
}

--------------------------------------------------

GET /alpha-signals/:ticker

Returns:

full stock analysis

--------------------------------------------------

POST /alpha-signals/refresh

Triggers manual refresh.

--------------------------------------------------

GET /alpha-signals/dashboard

Returns:

daily dashboard summary.

--------------------------------------------------

GET /alpha-signals/backtests

Returns:

historical performance.

==================================================
DATABASE SCHEMA
==================================================

Tables:

signals

signal_results

backtests

pattern_metadata

optimization_runs

daily_dashboards

market_regimes

feature_store

signal_lifecycle

historical_similarity

==================================================
FOLDER STRUCTURE
==================================================

src/features/alpha-signals/

components/
pages/
charts/
patterns/
quant-engine/
feature-store/
xgboost/
backtesting/
optimization/
dashboard/
services/
hooks/
types/
utils/

==================================================
MARKET REGIME PLACEHOLDER (V2)
==================================================

Prepare architecture for:

1. Bull Market
2. Bear Market
3. Sideways Market
4. High Volatility

Future dynamic weights:

Bull Market:

Momentum weight ↑

Bear Market:

Risk filter ↑

Sideways:

Breakout confidence ↓

High Volatility:

Risk adjustment ↑

Architecture MUST support this.

DO NOT fully implement now.

==================================================
IMPLEMENTATION PHASES
==================================================

Phase 1:
UI + mocked data

Phase 2:
Backend foundation

Phase 3:
Pattern engine

Phase 4:
Indicator engine

Phase 5:
Quant engine

Phase 6:
Feature store

Phase 7:
XGBoost integration

Phase 8:
Confidence calibration

Phase 9:
Backtesting

Phase 10:
Weekly optimization

Phase 11:
Ollama integration

Phase 12:
Daily dashboard

==================================================
DONE CRITERIA
==================================================

DONE only if:

✅ Analyze tile added

✅ Portfolio/watchlist integrated

✅ Cards view works

✅ Table view works

✅ Full analysis page works

✅ Confidence breakdown works

✅ Historical similarity works

✅ Signal lifecycle works

✅ Pattern engine works

✅ Indicator engine works

✅ Quant engine works

✅ XGBoost integrated

✅ Confidence calibrated

✅ Backtesting works

✅ Weekly optimization works

✅ Ollama integrated

✅ Daily dashboard works

✅ Responsive

✅ Dark mode supported

✅ V2-ready architecture

==================================================
FINAL EXECUTION ORDER
==================================================

Step 1:
Audit codebase.

Step 2:
Show findings.

Step 3:
Show affected files.

Step 4:
Show implementation plan.

Step 5:
Begin Phase 1 only.

DO NOT jump phases.

Complete one phase at a time.