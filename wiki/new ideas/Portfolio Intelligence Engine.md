You are working on an existing investment/stock-analysis application.

IMPORTANT:
Do NOT rebuild the application.
Do NOT redesign the existing application.
Do NOT replace existing features.
Do NOT create a separate standalone portfolio app.

Your task is to extend the EXISTING "Analyse" section by adding a new analytical module called:

PORTFOLIO OPTIMIZER

The existing application already contains stock-analysis functionality including concepts such as:
- Trend Score
- Momentum Score
- Decision Signal
- Upside
- Notes
- NMS (Narrative Momentum Score)
- EGR
- FRGS
- Phase / Lifecycle Positioning
- Historical/Pattern analysis
- Watchlist
- Charts
- Sorting/filtering
- Existing API/backend
- Existing state management
- Existing caching
- Existing design system/components/tooltips

Reuse the existing architecture, components, styling, API patterns, state management, caching, authentication, database patterns and coding conventions wherever possible.

Before writing code:

1. Inspect the entire repository.
2. Understand the current frontend architecture.
3. Understand the current backend architecture.
4. Locate the existing Analyse section.
5. Locate existing stock data models.
6. Locate portfolio/holdings data if it already exists.
7. Locate existing scoring engines.
8. Locate existing NMS/EGR/FRGS/Trend/Momentum/Phase calculations.
9. Locate existing APIs and data-fetching mechanisms.
10. Locate reusable UI components.
11. Understand how the current application handles loading, errors, caching and refresh.
12. Identify where this module should be integrated with minimum disruption.

Do not duplicate functionality that already exists.

--------------------------------------------------
1. PRODUCT OBJECTIVE
--------------------------------------------------

The Portfolio Optimizer is NOT a generic stock screener.

It must ONLY optimize and analyze the user's CURRENT PORTFOLIO.

The primary question it should answer is:

"Given the companies I already own, where should my next ₹1 of capital go?"

It should also answer:

- Which holdings are becoming stronger?
- Which holdings are losing long-term growth visibility?
- Which stocks should move from HOLD → ACCUMULATE?
- Which should move from CORE → CONSOLIDATE?
- Which should eventually be exited?
- Which existing holding should be replaced if a stronger holding appears?
- Which companies have the highest probability of becoming substantially larger over 5–10 years?
- Which companies have the best 3× / 5× / 10× potential from the current business trajectory?
- Which companies deserve a larger portfolio allocation?
- Which companies are consuming portfolio slots without enough expected future growth?

The module should behave like a:

PERSONAL EQUITY CAPITAL ALLOCATION SYSTEM

rather than a simple portfolio tracker.

--------------------------------------------------
2. CORE PHILOSOPHY
--------------------------------------------------

The system must distinguish between:

A. "Is this a good business?"

and

B. "Should I allocate more capital to this business TODAY?"

These are different questions.

Example:

Stock A:
Business conviction = 94
Current portfolio weight = 14%
Valuation = expensive

Result:
HOLD / DO NOT ADD

Stock B:
Business conviction = 87
Current portfolio weight = 4%
Valuation = reasonable
Growth visibility = improving

Result:
ACCUMULATE

Therefore the optimizer must NEVER simply rank stocks by business quality.

It must consider:
- business quality
- growth
- future scalability
- valuation
- market phase
- current position size
- portfolio concentration
- relative attractiveness against other holdings

--------------------------------------------------
3. MAIN USER EXPERIENCE
--------------------------------------------------

Add a new module/tab/card under:

ANALYSE → PORTFOLIO OPTIMIZER

Do not move or break existing Analyse functionality.

The primary page should contain the following sections:

A. Portfolio Overview
B. Capital Allocation Queue
C. State Transition Monitor
D. What's Changed
E. 5–10 Year Growth Leaders
F. Replacement Queue
G. Thesis Alerts
H. Portfolio Concentration
I. Individual Stock Deep Dive

--------------------------------------------------
4. PORTFOLIO OVERVIEW
--------------------------------------------------

At the top show:

- Total invested
- Current portfolio value
- Absolute P&L
- Portfolio return %
- Number of holdings
- Target number of holdings
- Number of holdings above/below target allocation
- Portfolio Conviction Score
- Portfolio Growth Potential Score
- Portfolio Capital Efficiency Score

Example:

PORTFOLIO OPTIMIZER

23 Holdings
Target: 15

Portfolio Conviction: 82/100
Multibagger Potential: 84/100
Capital Efficiency: 68/100

Current Value: ₹8.53L
Invested: ₹7.48L
Return: +14.14%

The numbers above are examples only. Use live portfolio data.

--------------------------------------------------
5. TARGET PORTFOLIO SIZE
--------------------------------------------------

Allow the user to define:

Target number of holdings

Default:
15

Do not force the portfolio to exactly 15.

The optimizer should identify:
- excess holdings
- low-conviction holdings
- duplicate/thematically overlapping holdings
- potential consolidation candidates

The system should say:

"23 holdings → 15 target"

and explain which 8 positions are candidates for consolidation.

--------------------------------------------------
6. STOCK STATE SYSTEM
--------------------------------------------------

Every holding must have one state:

ACCUMULATE
CORE HOLD
HOLD
CONSOLIDATE
TRIM
EXIT WATCH
EXIT

These are portfolio decisions, not trading signals.

Definitions:

ACCUMULATE:
High long-term conviction + attractive current allocation opportunity.

CORE HOLD:
High-quality long-term holding but current allocation may already be sufficient or valuation may not justify adding.

HOLD:
Business remains acceptable but no strong reason to add capital.

CONSOLIDATE:
Business may still be good, but another portfolio holding has superior risk-adjusted growth potential.

TRIM:
Position size is excessive or valuation/risk has become unfavorable.

EXIT WATCH:
Thesis is materially weakening and should be monitored for exit.

EXIT:
Long-term thesis has broken or opportunity cost is clearly too high.

--------------------------------------------------
7. STATE TRANSITION ENGINE
--------------------------------------------------

This is a critical feature.

The system must track historical states.

Example:

Previous:
HOLD

Current:
ACCUMULATE

Display:

HOLD → ACCUMULATE

Reason:
Growth visibility improved.

Track transitions over time.

Examples:

CONSOLIDATE → ACCUMULATE
ACCUMULATE → CORE HOLD
CORE HOLD → HOLD
HOLD → CONSOLIDATE
CONSOLIDATE → EXIT WATCH
EXIT WATCH → EXIT

Every transition must have an explanation.

Never change a state silently.

--------------------------------------------------
8. "WHAT CHANGED?" ENGINE
--------------------------------------------------

This should be one of the most important sections.

The user should not need to read every quarterly report.

Instead show only material changes.

Example:

WHAT CHANGED

🟢 VINTAGE COFFEE
CONSOLIDATE → ACCUMULATE

Why:
+ Revenue growth acceleration
+ Capacity expansion
+ Demand visibility
+ Margin improvement

Watch:
- Debt/capex
- Cash conversion

--------------------------------------------------

🟡 OLECTRA
CORE HOLD → HOLD

Why:
+ Strong order book
+ Capacity expansion
- Execution risk
- Working capital
- Valuation

--------------------------------------------------

🔴 PARAS DEFENCE
ACCUMULATE → CONSOLIDATE

Why:
- Earnings acceleration weakened
- Valuation remains elevated
- Relative portfolio opportunity declined

The system should prioritize:
MATERIAL changes only.

Do not generate noise for tiny changes.

--------------------------------------------------
9. FUNDAMENTAL ANALYSIS ENGINE
--------------------------------------------------

Each portfolio company must receive a structured fundamental assessment.

Evaluate:

1. Revenue growth
2. Revenue growth acceleration
3. EBITDA growth
4. PAT growth
5. EPS growth
6. Margin trend
7. ROCE
8. ROE
9. Cash flow
10. CFO/PAT
11. Debt
12. Net debt/EBITDA
13. Working capital
14. Receivables
15. Inventory
16. Capacity
17. Capacity utilization
18. Capex
19. Order book
20. Order inflow
21. Order-book conversion
22. Customer concentration
23. Export opportunity
24. TAM
25. Competitive advantage
26. Management execution
27. New products
28. New geographies
29. Industry growth
30. Regulatory dependence

Normalize each factor.

Do not blindly reward high order books.

Order book should be evaluated through:

Order book
→ Executability
→ Capacity
→ Historical execution
→ Customer readiness
→ Revenue conversion
→ Cash conversion

--------------------------------------------------
10. GROWTH VISIBILITY ENGINE
--------------------------------------------------

Create a score:

GROWTH VISIBILITY SCORE
0–100

It should answer:

"How visible is the company's future growth from here?"

Components:

- Current revenue growth
- Earnings acceleration
- Industry growth
- TAM
- Capacity expansion
- Order book
- New products
- New customers
- Export expansion
- Management guidance
- Historical execution
- Competitive positioning

Suggested weighting:

Revenue/Earnings trajectory: 20%
Industry/TAM: 15%
Capacity expansion: 15%
Order book/revenue visibility: 15%
New products: 10%
Customer/export expansion: 10%
Management guidance/execution: 10%
Competitive advantage: 5%

Make weights configurable.

--------------------------------------------------
11. MULTIBAGGER POTENTIAL ENGINE
--------------------------------------------------

Create a separate:

MULTIBAGGER POTENTIAL SCORE (MPS)

0–100

This does NOT predict that a stock will become a multibagger.

It measures:

"How strong is the evidence that this business can become substantially larger over 5–10 years?"

Evaluate:

A. Growth runway — 25%
B. Earnings scalability — 20%
C. Future revenue visibility — 20%
D. Competitive advantage — 15%
E. Balance sheet/cash quality — 10%
F. Valuation versus growth — 10%

MPS should also calculate:

3X Potential
5X Potential
10X Potential

These should be probability-style scores, NOT promises.

Example:

3X Potential: 78%
5X Potential: 52%
10X Potential: 19%

Use calibrated language:

"Potential"
"Probability"
"Scenario"

Never state:
"This will become 5X."

--------------------------------------------------
12. 5–10 YEAR GROWTH MAP
--------------------------------------------------

For every company show:

Current:
Revenue
PAT
Market Cap
Capacity

Then model scenarios:

Bear
Base
Bull

For each scenario:

Revenue CAGR
PAT CAGR
Margin assumption
Capacity expansion
Market size
Potential earnings scale

The purpose is not to create a target price.

The purpose is to answer:

"What has to happen for this company to become 3× larger?"

Example:

CURRENT
Revenue: ₹500Cr
PAT: ₹50Cr

5-YEAR BASE CASE

Revenue CAGR: 25%
PAT CAGR: 28%
Capacity: 2.5×
Margin: +200bps

Result:
Potential business scale: ~3×+

Then explain the assumptions.

--------------------------------------------------
13. EXISTING APP METRICS
--------------------------------------------------

Do not replace existing metrics.

Reuse and integrate:

- NMS
- EGR
- FRGS
- Trend Score
- Momentum Score
- Phase
- Lifecycle Positioning
- Historical Similarity
- Decision Signal

These should feed the Portfolio Optimizer.

Do not create duplicate versions of these metrics.

If they already exist in the backend, consume them.

--------------------------------------------------
14. SEPARATION OF ENGINES
--------------------------------------------------

Keep these logically separate:

FUNDAMENTAL ENGINE
↓
GROWTH ENGINE
↓
MARKET ENGINE
↓
MULTIBAGGER ENGINE
↓
PORTFOLIO ENGINE
↓
DECISION ENGINE

Fundamental Engine:
Business quality

Growth Engine:
Future growth visibility

Market Engine:
NMS / trend / momentum / valuation

Multibagger Engine:
5–10 year scalability

Portfolio Engine:
Position size / concentration / relative ranking

Decision Engine:
Final portfolio action

Do not mix market momentum with business quality.

A weak business can have strong momentum.

A great business can have weak momentum.

The system must understand this distinction.

--------------------------------------------------
15. PORTFOLIO CONVICTION SCORE
--------------------------------------------------

Create:

PORTFOLIO CONVICTION SCORE

Suggested:

Business Quality: 25%
Growth Visibility: 25%
Multibagger Potential: 25%
Valuation: 10%
Execution: 10%
Market/Phase: 5%

Make the weights configurable.

--------------------------------------------------
16. CAPITAL ALLOCATION SCORE
--------------------------------------------------

Create:

CAPITAL ALLOCATION SCORE

This is the most important score for the optimizer.

It answers:

"If I have ₹1 of fresh capital, how attractive is this stock compared with my other holdings?"

Include:

Business Conviction
Growth Visibility
MPS
Valuation
Current Position Weight
Target Position Weight
Risk
Phase
NMS
EGR
FRGS
Portfolio overlap
Opportunity cost

Important:

A stock with the highest business score does NOT automatically get the highest allocation score.

Position sizing must matter.

--------------------------------------------------
17. "WHERE SHOULD MY NEXT ₹1 GO?"
--------------------------------------------------

Create a dedicated section.

Example:

WHERE SHOULD THE NEXT ₹1 GO?

1. ACUTAAS — 92
2. AZAD — 90
3. VINTAGE — 88
4. KMEW — 86
5. RISHABH — 84

For each:

Current allocation
Target allocation
Recommended allocation
Reason
Risk
Valuation

Example:

ACUTAAS

Current: 5.2%
Target: 8%

Recommendation:
ACCUMULATE

Reason:
Highest growth visibility + strong long-term scalability + current allocation below target.

--------------------------------------------------
18. REPLACEMENT ENGINE
--------------------------------------------------

This is critical.

If a new portfolio holding is added, the system must compare it against existing holdings.

Example:

NEW / CANDIDATE:
Vintage Coffee
MPS: 91

Existing lowest-conviction holdings:

Gabriel: 68
Sonata: 64
Alkyl: 61
Paushak: 59
SG Finserv: 56

Then show:

BEST REPLACEMENT:

SG Finserv → Vintage Coffee

Reason:

Vintage:
+ Growth visibility
+ Scalability
+ TAM
+ Earnings trajectory

SG Finserv:
- Lower portfolio fit
- Different risk profile
- Lower 5–10Y growth visibility

Do not automatically sell anything.

Label it:

"Potential Replacement"

The user makes the final decision.

--------------------------------------------------
19. PORTFOLIO OVERLAP ENGINE
--------------------------------------------------

Identify thematic overlap.

Examples:

Defence:
Paras
Astra
Azad
Apollo

Chemicals:
Acutaas
Deepak Nitrite
Alkyl Amines
Paushak

Electronics:
Dixon
Syrma
Rishabh
CG Power

Auto:
Gabriel
Shriram Pistons
KOEL

Show:

THEMATIC CONCENTRATION

Defence:
4 holdings
XX% portfolio

Chemicals:
4 holdings
XX%

This is not automatically bad.

The system should only flag:

"Multiple holdings competing for the same capital."

Then compare their relative growth potential.

--------------------------------------------------
20. PORTFOLIO SLOT EFFICIENCY
--------------------------------------------------

Create:

SLOT EFFICIENCY SCORE

For each holding:

Expected Growth
×
Conviction
×
Allocation Opportunity

relative to:

Capital Occupied

A stock consuming 6% portfolio weight but having weak growth visibility should rank lower than a stock with similar weight and much stronger growth visibility.

--------------------------------------------------
21. EXIT LOGIC
--------------------------------------------------

Never trigger EXIT because of one bad quarter.

Use a thesis-break framework.

Potential EXIT WATCH conditions:

- Structural growth deterioration
- Repeated earnings misses
- Order book deterioration
- Major customer loss
- Margin collapse
- Balance-sheet deterioration
- Persistent negative cash conversion
- Governance concerns
- Management guidance cuts
- Long-term TAM deterioration
- Competitive advantage erosion
- Better replacement with materially superior growth opportunity

Require multiple signals before EXIT.

Display:

"Why this is approaching EXIT"

rather than simply:

SELL.

--------------------------------------------------
22. THESIS HEALTH
--------------------------------------------------

Every holding should have:

THESIS HEALTH

0–100

Categories:

🟢 Strong
🟡 Stable
🟠 Weakening
🔴 Broken

Track historical thesis health.

Example:

Q1:
82

Q2:
85

Q3:
87

Q4:
71

Then:

"Thesis weakened 16 points."

Explain why.

--------------------------------------------------
23. THESIS CHANGE LOG
--------------------------------------------------

Maintain historical records.

Example:

VINTAGE COFFEE

16 Aug 2026

State:
ACCUMULATE

Previous:
HOLD

Changes:

+ Growth visibility
+ Capacity
+ Earnings acceleration
- Debt/capex

MPS:
83 → 91

Growth Visibility:
78 → 89

Capital Allocation:
72 → 86

This historical record is important.

--------------------------------------------------
24. INDIVIDUAL STOCK DEEP DIVE
--------------------------------------------------

Clicking a stock should open:

STOCK ANALYSIS

1. Investment Thesis
2. Current State
3. Growth Engine
4. 5–10Y Opportunity
5. MPS
6. Growth Visibility
7. Financial Quality
8. Order Book
9. Capacity
10. Valuation
11. Risks
12. What Changed
13. Historical Scores
14. Portfolio Role
15. Capital Allocation Recommendation

At the top:

ACUTAAS

ACCUMULATE

Conviction: 92
MPS: 94
Growth Visibility: 91
Thesis Health: 93

"Why?"

Then concise explanation.

--------------------------------------------------
25. EXPLAINABILITY
--------------------------------------------------

Every score must be explainable.

Never show:

MPS = 91

without allowing the user to understand why.

Hover/click tooltip:

MPS 91

Growth runway: 23/25
Earnings scalability: 18/20
Revenue visibility: 18/20
Competitive advantage: 14/15
Cash quality: 9/10
Valuation: 9/10

Also show:

WHAT CHANGED

+6 growth visibility
+4 capacity
+3 order book
-2 working capital

Net:
+11

--------------------------------------------------
26. DATA MODEL
--------------------------------------------------

Design clean backend models.

Suggested entities:

Portfolio
PortfolioHolding
StockFundamentals
GrowthMetrics
GrowthVisibility
MultibaggerScore
ValuationMetrics
MarketMetrics
ThesisHealth
PortfolioDecision
DecisionHistory
ScoreHistory
StateTransition
CapitalAllocation
PortfolioOverlap
StockRisk
GrowthScenario
ResearchEvent

Do not create duplicate tables if equivalent models already exist.

Extend existing models where appropriate.

--------------------------------------------------
27. PORTFOLIO HOLDING MODEL
--------------------------------------------------

Each holding should support:

stock_id
symbol
quantity
average_cost
current_price
invested_value
current_value
portfolio_weight
target_weight
max_weight
min_weight

plus:

conviction_score
growth_visibility_score
mps
thesis_health
capital_allocation_score
current_state
previous_state
recommended_action

--------------------------------------------------
28. DECISION HISTORY
--------------------------------------------------

Store:

stock_id
previous_state
new_state
timestamp
trigger
reason
score_changes
confidence

Example:

RISHABH

HOLD → ACCUMULATE

Trigger:
Q1 earnings

Reason:
Revenue acceleration + order visibility + capacity expansion.

--------------------------------------------------
29. API ARCHITECTURE
--------------------------------------------------

Create APIs following the existing backend conventions.

Suggested endpoints:

GET /analyse/portfolio-optimizer
GET /analyse/portfolio-optimizer/summary
GET /analyse/portfolio-optimizer/rankings
GET /analyse/portfolio-optimizer/changes
GET /analyse/portfolio-optimizer/transitions
GET /analyse/portfolio-optimizer/replacements
GET /analyse/portfolio-optimizer/allocation
GET /analyse/portfolio-optimizer/stock/{symbol}
GET /analyse/portfolio-optimizer/stock/{symbol}/history
GET /analyse/portfolio-optimizer/alerts

If existing API conventions differ, follow the existing architecture instead.

--------------------------------------------------
30. CACHING
--------------------------------------------------

Reuse existing caching architecture.

Do not recalculate expensive fundamental analysis on every page render.

Separate:

REAL-TIME DATA

from

SLOW ANALYTICS.

Real-time:
Price
Portfolio value
P&L

Periodic:
Fundamental scores
MPS
Growth Visibility
Thesis Health
Portfolio Decision

Store calculated scores with timestamps.

Show:

"Analysis updated: X"

--------------------------------------------------
31. REFRESH LOGIC
--------------------------------------------------

Support:

Refresh Portfolio Analysis

But do not unnecessarily recalculate everything.

Use dependency-based recalculation.

Example:

Price changes:
Update valuation / market metrics.

Quarterly result:
Recalculate fundamental + growth + MPS + thesis.

New order book:
Recalculate growth visibility.

Portfolio quantity changes:
Recalculate capital allocation only.

--------------------------------------------------
32. UI DESIGN
--------------------------------------------------

Follow the existing design system.

Do not introduce a new visual language.

Use existing:
- cards
- badges
- charts
- tooltips
- tables
- dropdowns
- tabs
- modals
- colors
- typography

The UI should feel like it was always part of the application.

Use color semantically:

Green:
Improvement / accumulate

Yellow:
Watch / hold

Orange:
Weakening

Red:
Exit risk

Do not overuse colors.

--------------------------------------------------
33. RESPONSIVENESS
--------------------------------------------------

Must work on:

Desktop
Laptop
Tablet

Do not create excessively wide tables.

On smaller screens:

Convert tables into cards where necessary.

--------------------------------------------------
34. PERFORMANCE
--------------------------------------------------

Do not perform N×M API calls from the frontend.

Portfolio page should ideally load through aggregated endpoints.

Bad:

23 stocks × 10 endpoints = 230 requests.

Good:

1 portfolio summary request
1 rankings request
1 changes request
1 allocation request

Then load detailed stock data lazily.

--------------------------------------------------
35. ERROR HANDLING
--------------------------------------------------

If fundamental data is unavailable:

Do not fabricate scores.

Show:

"Insufficient data"

and reduce confidence.

Every score should also have:

Confidence:
High / Medium / Low

Example:

MPS:
89

Confidence:
Medium

Reason:
Limited historical data.

--------------------------------------------------
36. CONFIDENCE ENGINE
--------------------------------------------------

Every major analytical score should have:

Score
Confidence
Data freshness

Example:

Growth Visibility:
88/100

Confidence:
High

Data:
Updated 12 Aug 2026

This is extremely important for avoiding false precision.

--------------------------------------------------
37. PORTFOLIO OPTIMIZATION RULES
--------------------------------------------------

Default portfolio constraints:

Target holdings:
15

Maximum individual position:
10%

Minimum meaningful position:
3%

These must be configurable.

Do not force a stock to 10%.

The optimizer should recommend a range.

Example:

Target:
7–9%

Current:
4.2%

Recommendation:
ACCUMULATE

--------------------------------------------------
38. RELATIVE RANKING
--------------------------------------------------

Every holding must be ranked relative to the user's other holdings.

Do NOT compare only against the market.

The key ranking should be:

"Best opportunities inside my portfolio."

For example:

1. Acutaas
2. Azad
3. Vintage
4. KMEW
5. Rishabh

This ranking should be recalculated whenever material fundamental information changes.

--------------------------------------------------
39. DECISION MATRIX
--------------------------------------------------

Create deterministic rules around the scores.

Example:

IF:
MPS > 85
AND Growth Visibility > 80
AND Thesis Health > 80
AND Allocation < Target
AND Valuation is not severely stretched

THEN:
ACCUMULATE

IF:
MPS > 80
AND Thesis Health > 80
AND Allocation >= Target

THEN:
CORE HOLD

IF:
MPS < 70
AND another portfolio company has materially better MPS
AND Thesis Health is declining

THEN:
CONSOLIDATE

IF:
Thesis Health < 50
AND multiple fundamental deterioration signals exist

THEN:
EXIT WATCH

Never use one metric alone.

--------------------------------------------------
40. DO NOT OVERFIT THE RULES
--------------------------------------------------

The scoring engine should remain configurable.

Put weights and thresholds in configuration rather than hardcoding everywhere.

Example:

PORTFOLIO_CONFIG

target_holdings = 15
max_position = 0.10
accumulate_mps = 85
accumulate_growth_visibility = 80
exit_watch_thesis_health = 50

etc.

--------------------------------------------------
41. NO AUTOMATIC TRADING
--------------------------------------------------

This system is an analytical recommendation engine.

It must NOT place trades.

It must NOT automatically sell or buy.

The final user decision remains manual.

Use language:

"Recommended Action"

"Potential Replacement"

"Consider Consolidating"

rather than:

"Sell immediately."

--------------------------------------------------
42. IMPORTANT DISTINCTION
--------------------------------------------------

Do not confuse:

STOCK QUALITY

with

PORTFOLIO ALLOCATION.

Do not confuse:

FUNDAMENTAL GROWTH

with

PRICE MOMENTUM.

Do not confuse:

ORDER BOOK

with

GUARANTEED REVENUE.

Do not confuse:

HIGH MPS

with

AUTOMATIC BUY.

Do not confuse:

ONE BAD QUARTER

with

BROKEN THESIS.

These distinctions are core requirements.

--------------------------------------------------
43. EXAMPLE PORTFOLIO
--------------------------------------------------

Use the user's actual portfolio dynamically.

Current example portfolio contains holdings such as:

Acutaas
Paras Defence
Astra Microwave
Azad Engineering
Kirloskar Oil Engines
Deepak Nitrite
Apollo Micro Systems
Gabriel India
KMEW
Motilal Oswal
Dixon
SG Finserv
CG Power
Granules
Shriram Pistons
Sonata Software
Syrma SGS
Alkyl Amines
Paushak
Senores Pharma
BSE
Rishabh Instruments
Olectra

Do not hardcode this list.

Read the user's actual portfolio from the existing portfolio data source.

--------------------------------------------------
44. VINTAGE COFFEE USE CASE
--------------------------------------------------

The system must support this exact workflow:

User wants to add Vintage Coffee.

Current holdings = 23.

Target = 15.

The optimizer should NOT simply add Vintage as holding #24.

Instead:

1. Analyze Vintage.
2. Calculate MPS.
3. Calculate Growth Visibility.
4. Calculate Thesis Health.
5. Calculate Capital Allocation Score.
6. Rank Vintage against current holdings.
7. Identify the lowest-value portfolio slots.
8. Show potential replacements.

Example:

Vintage Coffee
MPS: 91
Growth Visibility: 89
Capital Allocation: 87

Potential replacement:

SG Finserv
MPS: 56

Recommendation:

"Vintage Coffee has materially higher 5–10 year growth visibility than SG Finserv and may be a stronger use of a portfolio slot."

The user decides.

--------------------------------------------------
45. DASHBOARD PRIORITY
--------------------------------------------------

The page should answer these questions within 10 seconds:

1. What should I add?
2. What should I hold?
3. What should I consolidate?
4. What changed recently?
5. Which companies have the best 5–10 year potential?
6. Where should my next ₹1 go?
7. Which holding is weakening?
8. Which existing holding should potentially be replaced?

Do not bury these answers below charts.

--------------------------------------------------
46. EXECUTION PLAN
--------------------------------------------------

Implement in phases.

PHASE 1:
Repository discovery

- Inspect frontend
- Inspect backend
- Inspect database
- Inspect existing Analyse section
- Inspect existing score engines
- Document architecture
- Identify reusable components

Do not code before completing this analysis.

PHASE 2:
Data model

Implement/extend:
PortfolioHolding
ScoreHistory
ThesisHealth
PortfolioDecision
StateTransition
GrowthScenario

Use existing database conventions.

PHASE 3:
Analytical engines

Implement:

Growth Visibility Engine
MPS Engine
Thesis Health Engine
Capital Allocation Engine
Portfolio Ranking Engine
Replacement Engine
State Transition Engine

Reuse existing:
NMS
EGR
FRGS
Trend
Momentum
Phase

PHASE 4:
Backend APIs

Implement aggregated portfolio endpoints.

Test them independently.

PHASE 5:
Analyse UI

Add:

Portfolio Optimizer tab/module.

Build:

Overview
Rankings
Changes
Transitions
Replacement Queue
Allocation
Alerts

PHASE 6:
Stock deep dive

Integrate with existing stock analysis page.

Add:

Portfolio Role
MPS
Growth Visibility
Thesis Health
State
Allocation recommendation
Historical transition

PHASE 7:
Historical tracking

Store score snapshots.

Display score changes over time.

PHASE 8:
Testing

Test:
- empty portfolio
- 1 holding
- 15 holdings
- 23 holdings
- missing fundamentals
- missing order book
- stale data
- price-only updates
- earnings updates
- position size changes
- new stock added
- stock removed

PHASE 9:
Performance optimization

Verify:
- API count
- frontend rendering
- caching
- database queries
- recalculation frequency

PHASE 10:
Final QA

Ensure existing application features have not changed.

--------------------------------------------------
47. TEST CASES
--------------------------------------------------

Test this exact scenario:

Portfolio:
23 holdings

Target:
15

New candidate:
Vintage Coffee

Expected system behavior:

- Do not blindly add
- Analyze Vintage
- Rank against current portfolio
- Identify weakest portfolio slots
- Produce potential replacements
- Show relative MPS
- Show growth visibility
- Show allocation opportunity
- Explain decision

Test state transition:

Previous:
HOLD

New:
ACCUMULATE

Expected:

Display transition
Display reason
Store transition history

--------------------------------------------------
48. ACCEPTANCE CRITERIA
--------------------------------------------------

The feature is complete only if:

[ ] Existing Analyse section still works.
[ ] Existing watchlist still works.
[ ] Existing Trend Score still works.
[ ] Existing Momentum Score still works.
[ ] Existing NMS still works.
[ ] Existing EGR still works.
[ ] Existing FRGS still works.
[ ] Existing Phase engine still works.
[ ] No duplicate scoring logic was unnecessarily created.
[ ] Portfolio is dynamically loaded.
[ ] Target portfolio size is configurable.
[ ] Portfolio holdings can be ranked.
[ ] Growth Visibility is calculated.
[ ] MPS is calculated.
[ ] Thesis Health is calculated.
[ ] Capital Allocation Score is calculated.
[ ] State transitions are tracked.
[ ] "What's Changed" is available.
[ ] Replacement candidates are available.
[ ] "Where should my next ₹1 go?" is available.
[ ] 5–10 year scenarios are available.
[ ] Scores are explainable.
[ ] Confidence is shown.
[ ] Data freshness is shown.
[ ] Historical scores are stored.
[ ] No automatic trades are executed.
[ ] Missing data does not result in fabricated scores.
[ ] Performance is acceptable.
[ ] Responsive UI works.
[ ] Existing application styling is preserved.

--------------------------------------------------
49. FINAL IMPLEMENTATION RULE
--------------------------------------------------

Do not implement everything as one giant component.

Use clean separation:

/portfolio-optimizer
    /components
    /pages
    /hooks
    /services
    /utils
    /types

Backend:

/portfolio_optimizer
    /engines
        fundamental.py
        growth_visibility.py
        multibagger.py
        thesis_health.py
        allocation.py
        replacement.py
        transitions.py
    /services
    /models
    /schemas
    /api

Adapt these paths to the existing project structure.

Keep business logic out of UI components.

Keep scoring logic testable independently.

--------------------------------------------------
50. FINAL OUTPUT REQUIRED FROM THE AGENT
--------------------------------------------------

Before implementation:

Provide a concise repository analysis:

1. Existing architecture
2. Relevant files
3. Existing Analyse architecture
4. Existing scoring engines
5. Existing portfolio data
6. Reusable components
7. Proposed integration points
8. Data-model changes
9. API changes
10. Implementation plan

Then implement the feature.

After implementation provide:

1. Files created
2. Files modified
3. Architecture implemented
4. New APIs
5. New database models/migrations
6. Scoring formulas
7. State-transition logic
8. Tests performed
9. Any limitations
10. How to run/test locally

IMPORTANT:
Do not stop after creating the UI.

The core value of this feature is the analytical engine and decision logic.

The UI is only the presentation layer.

Build the system so that the Portfolio Optimizer can eventually become the central capital-allocation intelligence layer of the existing investment application.


example --------------
NEW EVENT
↓
Q1 Results
↓
Revenue +42%
PAT +67%
Order Book +18%
Margin +180bps
↓
Growth Visibility: 81 → 88
MPS: 84 → 89
Thesis Health: 86 → 91
↓
State:
HOLD → ACCUMULATE
↓
Portfolio Rank:
#7 → #3
↓
Capital Allocation:
5% → target 7–8%
↓
"Consider allocating next capital here"