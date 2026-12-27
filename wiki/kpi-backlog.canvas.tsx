import { useMemo, useState } from "react";
import {
  Stack, Row, Grid, H1, H2, H3, Text, Pill, Card, CardHeader, CardBody,
  Table, Stat, Callout, Divider,
} from "cursor/canvas";
import { useHostTheme } from "cursor/canvas";

// ── Data ─────────────────────────────────────────────────────────────────────
// Redesigned 2026-12-25 from new ideas/*, wiki/* and a check of the code itself.
// Items are grouped by THEME (category) and ranked by LANE (tier): Do now / Soon / Later / Needs you / Parked.
// "next" = the concrete next step; "source" = where the idea comes from. Shipped work lives in wiki/features/*.md.
// Companion docs: wiki/SIMPLIFICATION_AUDIT.md (pause big new features), KMS blueprint ("V1 first").

type Effort = "S" | "M" | "L" | "XL" | "—";
type Status = "partial" | "specced" | "needs-you" | "obsolete";
type Lane = "Do now" | "Soon" | "Later" | "Needs you" | "Parked";

interface Item {
  id: string;
  section: string;
  name: string;
  category: string;
  status: Status;
  effort: Effort;
  ai: boolean;
  tier: Lane;
  buildOrder: number | null;
  source: string;
  next: string;
  desc: string;
}

const ARCHIVED_SHIPPED = 68;

const GROUP_DESC: Record<string, string> = {
  "Housekeeping & quick wins": "Small, low-risk, high-clarity jobs.",
  "Scoring quality & calibration": "Making the existing scores trustworthy. Mostly needs a proper backtest before any change.",
  "Data & coverage gaps": "Missing or thin data that limits what the scores can say.",
  "Product features (no AI)": "New analysis features from the idea files. Deterministic, explainable.",
  "AI layer": "Everything that needs an LLM / embeddings / ML. Your docs: pause until the core is stable.",
  "Infrastructure": "Large, hard-to-reverse choices. Need your direction first.",
  "Needs you": "Only you can do these.",
  "Parked or obsolete": "Not worth doing, or already removed. Listed so nobody re-opens them by accident.",
};

const ITEMS: Item[] = [
  {
    id: "HK2", section: "HK2", name: "Commit the Docker prep + the other agent's work",
    category: "Housekeeping & quick wins", status: "needs-you", effort: "S", ai: false,
    tier: "Needs you", buildOrder: null,
    source: "git status",
    next: "Update those tests (or the defaults) together with your other agent, then one commit.",
    desc: "Docker files are staged but uncommitted; 4 tests in test_position_ranges.py fail because pie_config defaults changed (8 holdings, 25% cap).",
  },
  {
    id: "HK3", section: "HK3", name: "Earnings-misses exit signal has no data",
    category: "Housekeeping & quick wins", status: "partial", effort: "M", ai: false,
    tier: "Soon", buildOrder: 4,
    source: "exit_logic.py:151; financials_quarterly.py",
    next: "Define 'miss' from quarterly profit/margin trend; keep it independent of the GV series (the code's own rule).",
    desc: "repeated_earnings_misses in exit_logic never fires. Your new quarterly financials could feed it.",
  },
  {
    id: "HK4", section: "HK4", name: "Mobile follow-ups",
    category: "Housekeeping & quick wins", status: "specced", effort: "S", ai: false,
    tier: "Needs you", buildOrder: null,
    source: "old canvas O7",
    next: "Needs a real-phone pass first so we fix what is actually broken.",
    desc: "Popover-cell tap triggers row click; 16px inputs to stop iOS zoom; overflow at 390px; nested-modal scroll lock; sticky-column hover.",
  },
  {
    id: "HK5", section: "HK5", name: "Playbook cards (Knowledge Base, tier 1)",
    category: "Housekeeping & quick wins", status: "specced", effort: "S", ai: false,
    tier: "Needs you", buildOrder: null,
    source: "Knowledge_Base_RAG.md \u00a76",
    next: "Folder + template + 5 starter cards exist in knowledge/ (engine facts filled, your principles left as TODO). You write the rest.",
    desc: "~20 short markdown cards in your own words (e.g. 'when I ignore weak FRGS'). No infrastructure; useful even without RAG.",
  },
  {
    id: "O1", section: "O1", name: "Scoring integrity",
    category: "Scoring quality & calibration", status: "specced", effort: "M", ai: false,
    tier: "Soon", buildOrder: 3,
    source: "pie_config.py:224; portfolio_optimizer.py",
    next: "Bump version, make clamp per-day, apply boundary filter in decision history + explain.",
    desc: "SCORE_VERSION is still k3_v1 despite logic changes; the clamp is per saved run, not per day; only exit_logic honours the 2026-08-20 / 10-01 recalibration dates, so history can show false jumps.",
  },
  {
    id: "O2", section: "O2", name: "Coverage gate robustness",
    category: "Scoring quality & calibration", status: "partial", effort: "M", ai: false,
    tier: "Later", buildOrder: null,
    source: "pie_config.py:164",
    next: "Needs forward-looking inputs (order book, capex, moat) via the Research CRM, or require a forward pillar for ACCUMULATE.",
    desc: "Min coverage 0.20 equals what automatic data can reach, so one missing input caps a stock at HOLD.",
  },
  {
    id: "O3", section: "O3", name: "pie_config wiring",
    category: "Scoring quality & calibration", status: "partial", effort: "M", ai: false,
    tier: "Later", buildOrder: null,
    source: "pie_config.py; portfolio_optimizer.py:59",
    next: "WAIT \u2014 your other agent is editing pie_config right now. Do this after that lands.",
    desc: "43 of 76 config fields are never read; optimizer hardcodes 10% cap / 15 holdings.",
  },
  {
    id: "O4", section: "O4", name: "Momentum smoothing / weights / regime votes",
    category: "Scoring quality & calibration", status: "specced", effort: "L", ai: false,
    tier: "Later", buildOrder: null,
    source: "momentum.py; doc07",
    next: "Deferred by decision until a walk-forward backtest exists (see F6).",
    desc: "Smoothing depends on refresh rate; institutional share can reach 53\u201373% when channels are missing; regime weights are default OFF.",
  },
  {
    id: "H1", section: "H1", name: "Institutional-weight backtest",
    category: "Scoring quality & calibration", status: "partial", effort: "L", ai: false,
    tier: "Later", buildOrder: null,
    source: "backtest_balanced_weights.py",
    next: "Result is inconclusive; 40% kept. Revisit when the delivery/shareholding panel is longer.",
    desc: "40% weight not validated (paired \u0394 \u22120.0133, NW t \u22121.58). Needs filing dates, delisted names, longer panel.",
  },
  {
    id: "G5", section: "G5", name: "Sector ranking gate",
    category: "Scoring quality & calibration", status: "partial", effort: "M", ai: false,
    tier: "Soon", buildOrder: null,
    source: "EXECUTION_PLAN Phase-1 gate; sector_ranking.py",
    next: "Raise tag coverage (sector backfill) then spot-check.",
    desc: "Sector tags cover only ~37% of OHLCV symbols, so the 'scores differentiate within sector' check is not formally closed.",
  },
  {
    id: "G6", section: "G6", name: "Live regime detector \u2192 weights",
    category: "Scoring quality & calibration", status: "partial", effort: "M", ai: false,
    tier: "Later", buildOrder: null,
    source: "regime_detector.py",
    next: "Depends on O4's backtest.",
    desc: "regime_detector is advisory only; the weights toggle is OFF.",
  },
  {
    id: "F6", section: "F6", name: "Generic KPI backtest engine",
    category: "Scoring quality & calibration", status: "partial", effort: "L", ai: false,
    tier: "Later", buildOrder: null,
    source: "KMS blueprint Part 9",
    next: "Worth building once \u2014 O4, H1, F7, F8 all need it. The delivery-label backtest is a good template.",
    desc: "Many one-off backtest scripts, no reusable walk-forward engine with no-leakage rules.",
  },
  {
    id: "F7", section: "F7", name: "IQS \u2014 indicator quality score",
    category: "Scoring quality & calibration", status: "specced", effort: "L", ai: false,
    tier: "Later", buildOrder: null,
    source: "KMS blueprint Part 11",
    next: "After F6.",
    desc: "Scores each indicator on accuracy and consistency across cycles; detects decay.",
  },
  {
    id: "F8", section: "F8", name: "Adaptive formula evolution",
    category: "Scoring quality & calibration", status: "specced", effort: "XL", ai: false,
    tier: "Later", buildOrder: null,
    source: "KMS blueprint Part 10",
    next: "After F6 + F7. Probably last.",
    desc: "Candidate weights A/B tested in a sandbox with human approval and versioning. The blueprint forbids auto-applying changes.",
  },
  {
    id: "RV", section: "RV", name: "Open reviewer findings",
    category: "Scoring quality & calibration", status: "specced", effort: "M", ai: false,
    tier: "Later", buildOrder: null,
    source: "doc07 \u00a72",
    next: "Not individually verified yet \u2014 verify each before fixing.",
    desc: "Watchlist-health dispersion; sector-rotation coverage; trend-template RS proxy flatters some names; thin-sector benchmark double-count.",
  },
  {
    id: "D1", section: "D1", name: "IPO price history",
    category: "Data & coverage gaps", status: "partial", effort: "M", ai: false,
    tier: "Do now", buildOrder: 1,
    source: "ipo_uturn.py; nse_data bhavcopy",
    next: "Backfill from NSE bhavcopy like the new gap-fill, but it needs one file per trading day since listing \u2014 rate-limit it and store only symbols we track.",
    desc: "232 of 469 listed IPOs have no candles (Yahoo lacks most SME data). The IPO U-turn scanner is blind to them.",
  },
  {
    id: "D2", section: "D2", name: "Corporate actions",
    category: "Data & coverage gaps", status: "partial", effort: "M", ai: false,
    tier: "Soon", buildOrder: 5,
    source: "corporate_actions",
    next: "Matters because splits/bonuses distort momentum and the new gap-fill skips them.",
    desc: "808 rows but zero bonus rows; 7 symbols with no actions and no prices.",
  },
  {
    id: "D3", section: "D3", name: "Rerating covers watchlist only",
    category: "Data & coverage gaps", status: "partial", effort: "S", ai: false,
    tier: "Soon", buildOrder: 5,
    source: "rerating_service / snapshot_job",
    next: "Include holdings in the symbol set.",
    desc: "Holdings that are not on a watchlist are skipped by the rerating job.",
  },
  {
    id: "D4", section: "D4", name: "Index candles can't be gap-filled",
    category: "Data & coverage gaps", status: "partial", effort: "S", ai: false,
    tier: "Later", buildOrder: null,
    source: "candle_gap_fill.py",
    next: "Use NSE index files if the benchmark ever matters during a Yahoo outage.",
    desc: "^NSEI and other indices are not in the NSE equity bhavcopy.",
  },
  {
    id: "D5", section: "D5", name: "Filings / events / transcripts ingestion",
    category: "Data & coverage gaps", status: "specced", effort: "L", ai: false,
    tier: "Later", buildOrder: null,
    source: "turnaround thesis; turnaround_detector.py",
    next: "Blocked on a data source. This also gates MCS, catalyst engine and narrative shift.",
    desc: "The turnaround spec needs board/auditor changes, M&A, PLI, order-book events and transcripts; the detector's own docstring says these are 'not implementable' with current data.",
  },
  {
    id: "V2-1", section: "V2-1", name: "Catalyst engine ('why now?')",
    category: "Product features (no AI)", status: "specced", effort: "L", ai: false,
    tier: "Later", buildOrder: null,
    source: "Rerating KPI ideas ~L9665",
    next: "Needs D5 (events data). Check overlap with turnaround_detector first.",
    desc: "Event-driven catalyst detection feeding the decision tooltip. Top V2 priority in the KMS blueprint.",
  },
  {
    id: "V2-2", section: "V2-2", name: "Thesis invalidation engine",
    category: "Product features (no AI)", status: "partial", effort: "M", ai: false,
    tier: "Soon", buildOrder: null,
    source: "earnings_thesis.py; exit_logic.py; models_thesis_tracker.py",
    next: "Much already exists \u2014 define the gap, don't duplicate.",
    desc: "Detect when the original thesis breaks.",
  },
  {
    id: "V2-4", section: "V2-4", name: "Portfolio balancer by phase",
    category: "Product features (no AI)", status: "partial", effort: "M", ai: false,
    tier: "Later", buildOrder: null,
    source: "portfolio_optimizer.py; portfolio_health.py",
    next: "Optimizer exists but is not phase-aware.",
    desc: "Concentration across rerating phases (accumulation/momentum/euphoric\u2026).",
  },
  {
    id: "V2-5", section: "V2-5", name: "Consensus vs KMS divergence",
    category: "Product features (no AI)", status: "partial", effort: "M", ai: false,
    tier: "Soon", buildOrder: 6,
    source: "forward_estimates.py; growth_scenarios.py",
    next: "Consensus data is now being added by your other agent \u2014 natural follow-up once it lands.",
    desc: "Compare analyst consensus with our KPIs.",
  },
  {
    id: "V2-6", section: "V2-6", name: "Time horizon engine",
    category: "Product features (no AI)", status: "specced", effort: "M", ai: false,
    tier: "Later", buildOrder: null,
    source: "Rerating KPI ideas ~L10022",
    next: "",
    desc: "Expected holding window per stock (blueprint: medium-high priority).",
  },
  {
    id: "V2-7", section: "V2-7", name: "Contrarian opportunity score",
    category: "Product features (no AI)", status: "specced", effort: "M", ai: false,
    tier: "Later", buildOrder: null,
    source: "Rerating KPI ideas ~L10280",
    next: "",
    desc: "Low-crowding, high-quality candidates.",
  },
  {
    id: "V2-8", section: "V2-8", name: "Rerating checklist view",
    category: "Product features (no AI)", status: "specced", effort: "S", ai: false,
    tier: "Later", buildOrder: null,
    source: "Rerating KPI ideas ~L10165",
    next: "Cheap UI over existing KPIs.",
    desc: "Checklist of rerating conditions per stock.",
  },
  {
    id: "F2", section: "F2", name: "Lifecycle map: historical path / time-lapse",
    category: "Product features (no AI)", status: "partial", effort: "L", ai: false,
    tier: "Later", buildOrder: null,
    source: "LifecycleScatter.tsx",
    next: "Needs the rerating feature snapshots to accumulate first.",
    desc: "Scatter is built; the time-lapse / historical-trail mode is not.",
  },
  {
    id: "F3", section: "F3", name: "Historical similarity engine (real analogs)",
    category: "Product features (no AI)", status: "partial", effort: "XL", ai: false,
    tier: "Later", buildOrder: null,
    source: "similar_stocks.py",
    next: "Needs several months of stored KPI snapshots.",
    desc: "Today similar_stocks finds current peers. The spec wants past rerating winners/losers with outcome ranges.",
  },
  {
    id: "S5", section: "S5", name: "Per-KPI confidence",
    category: "Product features (no AI)", status: "partial", effort: "S", ai: false,
    tier: "Later", buildOrder: null,
    source: "rerating_service.py",
    next: "",
    desc: "Only phase and FRGS have confidence today.",
  },
  {
    id: "TT", section: "TT", name: "Turnaround gaps",
    category: "Product features (no AI)", status: "partial", effort: "L", ai: false,
    tier: "Later", buildOrder: null,
    source: "turnaround_detector.py",
    next: "Mostly blocked on D5. Threshold tightening (50/60/65) was left unchanged by your decision.",
    desc: "Governance beyond pledge/promoter buying; special-situation events; peer relative PE/PB; theme NLP; formal confidence engine. Score engine itself is built.",
  },
  {
    id: "AS", section: "AS", name: "Alpha Signals V1.5 (pattern + quant + ML)",
    category: "Product features (no AI)", status: "specced", effort: "XL", ai: true,
    tier: "Later", buildOrder: null,
    source: "Alpha_Signal_idea.md",
    next: "Big. Doc says don't skip phases (UI mock \u2192 patterns \u2192 indicators \u2192 quant \u2192 ML). The pattern/quant part alone needs no ML.",
    desc: "3\u201310 day setup scanner: bull flag, triangle, double bottom; XGBoost probability; backtests; weekly tuning.",
  },
  {
    id: "A10", section: "A10", name: "Signal lifecycle states",
    category: "Product features (no AI)", status: "specced", effort: "M", ai: false,
    tier: "Later", buildOrder: null,
    source: "Alpha_Signal_idea.md ~L508",
    next: "Part of Alpha Signals; could apply to scanner setups on its own.",
    desc: "Detected \u2192 Watching \u2192 Triggered \u2192 Confirmed \u2192 Invalidated \u2192 Expired.",
  },
  {
    id: "AI1", section: "AI1", name: "Intelligence page + AI chat",
    category: "AI layer", status: "partial", effort: "XL", ai: true,
    tier: "Later", buildOrder: null,
    source: "AI_ARCHITECTURE \u00a74\u201316",
    next: "Foundation: skills layer + context builder first.",
    desc: "Workbench, SSE chat, /api/ai/chat. Only the LLM provider layer and a 2-endpoint router exist.",
  },
  {
    id: "AI2", section: "AI2", name: "Skills layer / context builder / reasoning service",
    category: "AI layer", status: "specced", effort: "L", ai: true,
    tier: "Later", buildOrder: null,
    source: "AI_ARCHITECTURE \u00a78,11,12",
    next: "",
    desc: "10 read-only skills over existing services.",
  },
  {
    id: "AI3", section: "AI3", name: "Natural-language screener",
    category: "AI layer", status: "specced", effort: "L", ai: true,
    tier: "Later", buildOrder: null,
    source: "AI_ARCHITECTURE \u00a721.1",
    next: "After AI2.",
    desc: "'Show breakouts above \u20b9500 with rising delivery'.",
  },
  {
    id: "AI4", section: "AI4", name: "Signal outcome tracking (track record)",
    category: "AI layer", status: "specced", effort: "L", ai: false,
    tier: "Soon", buildOrder: 2,
    source: "AI_ARCHITECTURE \u00a721.2",
    next: "Cheap to start now: recommendation_log + momentum history already store most inputs. Valuable because it is the evidence for every future weight change.",
    desc: "Log each signal claim, evaluate after N days, show hit rates. The data layer needs no LLM \u2014 and it feeds F6/F7.",
  },
  {
    id: "AI5", section: "AI5", name: "Event calendar (corporate_events)",
    category: "AI layer", status: "partial", effort: "M", ai: false,
    tier: "Soon", buildOrder: null,
    source: "AI_ARCHITECTURE \u00a721.3; results_calendar.py",
    next: "Results calendar exists; extend to other events. Also feeds D5.",
    desc: "Upcoming results/dividends/splits as a table + skill.",
  },
  {
    id: "AI6", section: "AI6", name: "Morning briefing / proactive insights",
    category: "AI layer", status: "specced", effort: "XL", ai: true,
    tier: "Later", buildOrder: null,
    source: "AI_ARCHITECTURE \u00a714,22",
    next: "The Telegram digest (with AI summary) is a small first step.",
    desc: "Daily AI briefing, save scenario, expert mode, feedback loop.",
  },
  {
    id: "AI7", section: "AI7", name: "MCS \u2014 management confidence (transcripts)",
    category: "AI layer", status: "specced", effort: "XL", ai: true,
    tier: "Later", buildOrder: null,
    source: "rerating_service.py:447; KMS Part 2",
    next: "Needs transcript source (D5).",
    desc: "Guidance delta + commentary sentiment. Currently hard-coded to 50 in NMS.",
  },
  {
    id: "AI8", section: "AI8", name: "News sentiment column",
    category: "AI layer", status: "specced", effort: "L", ai: true,
    tier: "Later", buildOrder: null,
    source: "KPI_CALCULATIONS \u00a712.7",
    next: "Needs a news feed you have rights to.",
    desc: "FinBERT-style sentiment, standalone before any merge.",
  },
  {
    id: "AI9", section: "AI9", name: "RAG / Knowledge Base / Canon LLM",
    category: "AI layer", status: "specced", effort: "XL", ai: true,
    tier: "Later", buildOrder: null,
    source: "Knowledge_Base_RAG.md; KPI \u00a712.9b/13",
    next: "Start with HK5 (playbook cards). Legal: avoid full copyrighted books.",
    desc: "Chroma + embeddings + Principles Analyst agent over your playbook and PDFs. Canon score (deterministic) is built.",
  },
  {
    id: "AI10", section: "AI10", name: "Order-book / filing parser; valuation agent",
    category: "AI layer", status: "specced", effort: "XL", ai: true,
    tier: "Later", buildOrder: null,
    source: "AI_ARCHITECTURE \u00a723.1\u201323.2",
    next: "Would also feed O2's forward-looking pillars.",
    desc: "PDF \u2192 schema-validated JSON; assumptions vs facts.",
  },
  {
    id: "AI11", section: "AI11", name: "Narrative shift detection; CrewAI agents; fine-tuning",
    category: "AI layer", status: "specced", effort: "XL", ai: true,
    tier: "Later", buildOrder: null,
    source: "turnaround thesis T12; CREWAI.md; AI_Vision",
    next: "Long-horizon. No code exists (no crewai dependency).",
    desc: "Transcript comparison 'moat'; multi-agent crews; ML loops from AI_Vision phases 3\u20135.",
  },
  {
    id: "O10", section: "O10", name: "Postgres + Alembic, multi-user auth, cloud deploy, CAS import",
    category: "Infrastructure", status: "specced", effort: "XL", ai: false,
    tier: "Later", buildOrder: null,
    source: "EXECUTION_PLAN Phase 4",
    next: "Product decisions first. Docker prep is already done.",
    desc: "Nothing started. SQLite single-user today.",
  },
  {
    id: "O9", section: "O9", name: "Tax review, real-phone test, tradebook upload",
    category: "Needs you", status: "needs-you", effort: "S", ai: false,
    tier: "Needs you", buildOrder: null,
    source: "old canvas O9",
    next: "",
    desc: "Have a tax professional confirm the tax estimate assumptions; test mobile on a real phone; upload the FY2025-26 tradebook (35 unmatched sells) and the Console Tax P&L.",
  },
  {
    id: "U2", section: "U2", name: "Check the first real Telegram digest",
    category: "Needs you", status: "needs-you", effort: "S", ai: false,
    tier: "Needs you", buildOrder: null,
    source: "telegram flag enabled 2026-12-25",
    next: "./log_summary.sh shows AI-provider problems.",
    desc: "AI summary line is on; confirm it reads well under the headline.",
  },
  {
    id: "U3", section: "U3", name: "Turn on daily auto-prune on the new machine",
    category: "Needs you", status: "needs-you", effort: "S", ai: false,
    tier: "Needs you", buildOrder: null,
    source: "prune_backups.sh",
    next: "Load ~/Library/LaunchAgents/com.alphaneuron.prune.plist there.",
    desc: "launchd job exists; needs Full Disk Access for /bin/bash.",
  },
  {
    id: "H4", section: "H4", name: "BSE PDF shareholding adapter",
    category: "Parked or obsolete", status: "obsolete", effort: "\u2014", ai: false,
    tier: "Parked", buildOrder: null,
    source: "shareholding/service.py",
    next: "Do not revive.",
    desc: "Removed 2026-12-18; BSE blocks the API. Only NSE XBRL + Screener remain.",
  },
  {
    id: "O5", section: "O5", name: "price_ohlc_daily stalled at Aug 20",
    category: "Parked or obsolete", status: "obsolete", effort: "\u2014", ai: false,
    tier: "Parked", buildOrder: null,
    source: "SIMPLIFICATION_AUDIT",
    next: "",
    desc: "That table was retired; candles live in ohlcv_daily (current to Dec 24).",
  },
  {
    id: "H13", section: "H13", name: "GlowTile",
    category: "Parked or obsolete", status: "obsolete", effort: "\u2014", ai: false,
    tier: "Parked", buildOrder: null,
    source: "frontend/src",
    next: "",
    desc: "Component no longer exists.",
  },
];

// Docs that still describe shipped things as "planned / not built" (refresh them, small job).
const STALE_DOCS: [string, string][] = [
  ["Fixed 2026-12-25", "KPI_CALCULATIONS §12.1, EXECUTION_PLAN, AI_ARCHITECTURE (plus a built-vs-design snapshot), NMS doc header, BUILD_TRACKER, SIMPLIFICATION_AUDIT, doc 07, broken links."],
  ["Not re-verified", "Individual checklist boxes in NMS_NEXT_MULTIBAGGER_SCORE section 9 and EXECUTION_PLAN Report-track steps 4-6. The Phase 2/3 text in EXECUTION_PLAN is the original plan, not what exists."],
];

const RECENTLY_DONE: string[] = [
  "Stale docs refreshed (KPI section 12.1, EXECUTION_PLAN, AI_ARCHITECTURE, BUILD_TRACKER, NMS, audit, doc 07)",
  "Pre-change DB copy now taken inside the app right before any table/column change (one per code-change cycle); missing nullable columns added at startup",
  "NSE bhavcopy candle fallback \u2014 fills candles Yahoo missed (validated against 212 real candles, 0 mismatches)",
  "Plain-language health summary (./log_summary.sh + /api/system/summary) and readable logs",
  "Race fixes: delivery cache and OHLCV upsert no longer abort on concurrent writers",
  "O8 hygiene: Kite order_id, watchlist-health .NS price lookup, dead delivery bumps, stale integration notes",
  "Strong Breakout delivery bump +10 (backtested; independent validator: keep as a consistency fix only)",
  "Telegram AI summary on (NaraRouter); Docker prep; schema roll-back tool; protected-files registry; auto-prune",
];

// Suggested order: [#, item, effort, why]
const SUGGESTED_ORDER: string[][] = [
  ["1", "D1 IPO price history", "M", "Biggest data gap; IPO U-turn is blind to half the universe."],
  ["2", "AI4 Signal outcome tracking", "L", "Creates the evidence every later weight change needs; no LLM required."],
  ["3", "O1 Scoring integrity", "M", "Small, removes false jumps in history."],
  ["4", "HK3 Earnings-misses feed", "M", "Uses your new quarterly financials; completes an exit signal."],
  ["5", "D2 / D3 corporate actions + holdings in rerating", "S\u2013M", "Data quality for everything downstream."],
  ["6", "V2-5 Consensus divergence", "M", "After your other agent's forward-estimates work lands."],
  ["\u2014", "Everything under 'AI layer'", "XL", "Per your own audit: not until the core above is stable. HK5 playbook cards can start anytime."],
];

// ── Helpers ───────────────────────────────────────────────────────────────────

const EFFORT_LABEL: Record<Effort, string> = { S: "Small", M: "Medium", L: "Large", XL: "Extra-large", "—": "n/a" };
const EFFORT_TONE: Record<Effort, "success" | "info" | "warning" | "renamed"> = {
  S: "success", M: "info", L: "warning", XL: "renamed", "—": "info",
};
const STATUS_TONE: Record<Status, "success" | "warning" | "info" | "neutral"> = {
  partial: "warning", specced: "info", "needs-you": "warning", obsolete: "neutral",
};
const STATUS_LABEL: Record<Status, string> = {
  partial: "Partial", specced: "Not started", "needs-you": "Needs you", obsolete: "Obsolete",
};
const LANES: Lane[] = ["Do now", "Soon", "Later", "Needs you", "Parked"];
const LANE_TONE: Record<Lane, "success" | "info" | "neutral" | "warning"> = {
  "Do now": "success", Soon: "info", Later: "neutral", "Needs you": "warning", Parked: "neutral",
};

type FilterKey = "all" | "no-ai" | "ai";

function sortItems(items: Item[]): Item[] {
  return [...items].sort((a, b) => {
    const la = LANES.indexOf(a.tier) - LANES.indexOf(b.tier);
    if (la !== 0) return la;
    if (a.buildOrder != null && b.buildOrder != null) return a.buildOrder - b.buildOrder;
    if (a.buildOrder != null) return -1;
    if (b.buildOrder != null) return 1;
    return a.name.localeCompare(b.name);
  });
}

// ── Canvas ────────────────────────────────────────────────────────────────────

export default function KpiBacklog() {
  useHostTheme();
  const [filter, setFilter] = useState<FilterKey>("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("All");
  const [laneFilter, setLaneFilter] = useState<string>("All");

  const visible = useMemo(() => {
    const filtered = ITEMS.filter((item) => {
      const passAi = filter === "all" || (filter === "no-ai" && !item.ai) || (filter === "ai" && item.ai);
      const passCat = categoryFilter === "All" || item.category === categoryFilter;
      const passLane = laneFilter === "All" || item.tier === laneFilter;
      return passAi && passCat && passLane;
    });
    return sortItems(filtered);
  }, [filter, categoryFilter, laneFilter]);

  const openItems = ITEMS.filter((i) => i.tier !== "Parked");
  const noAiCount = openItems.filter((i) => !i.ai).length;
  const aiCount = openItems.filter((i) => i.ai).length;
  const laneCount = (l: Lane) => ITEMS.filter((i) => i.tier === l).length;

  const categories = ["All", ...Array.from(new Set(ITEMS.map((i) => i.category)))];

  const tableRows = visible.map((item) => [
    <Stack gap={2}>
      <Text size="small" weight="semibold">{item.buildOrder != null ? `#${item.buildOrder}` : "—"}</Text>
      <Text size="small" tone="tertiary">{item.section}</Text>
    </Stack>,
    <Stack gap={2}>
      <Text size="small" weight="semibold">{item.name}</Text>
      <Text size="small" tone="tertiary">{item.desc}</Text>
      {item.next ? <Text size="small" tone="secondary">Next: {item.next}</Text> : null}
      <Text size="small" tone="tertiary">Source: {item.source}</Text>
    </Stack>,
    <Pill size="sm" tone={LANE_TONE[item.tier]}>{item.tier}</Pill>,
    <Text size="small" tone="secondary">{item.category}</Text>,
    <Pill size="sm" tone={STATUS_TONE[item.status]}>{STATUS_LABEL[item.status]}</Pill>,
    <Pill size="sm" tone={EFFORT_TONE[item.effort]}>{EFFORT_LABEL[item.effort]}</Pill>,
    <Pill size="sm" tone={item.ai ? "warning" : "success"}>{item.ai ? "AI" : "No AI"}</Pill>,
  ]);

  return (
    <Stack gap={24} style={{ padding: 24, maxWidth: 1040, margin: "0 auto" }}>

      <Stack gap={4}>
        <H1>AlphaNeuron — KPI &amp; Feature Backlog</H1>
        <Text tone="secondary">
          Redesigned 2026-12-25 from new ideas/*, wiki/* and the code. Only items that are not fully done. Shipped work is documented in wiki/features/*.md.
        </Text>
      </Stack>

      <Grid columns={6} gap={12}>
        <Stat value={ARCHIVED_SHIPPED} label="Shipped (see wiki/features)" tone="success" />
        <Stat value={openItems.length} label="Open items" tone="info" />
        <Stat value={laneCount("Do now")} label="Do now" tone="success" />
        <Stat value={laneCount("Soon")} label="Soon" tone="info" />
        <Stat value={laneCount("Needs you")} label="Needs you" tone="warning" />
        <Stat value={aiCount} label="Needs AI" tone="warning" />
      </Grid>

      <Callout tone="info" title="Guard-rails from your own docs">
        <Text size="small">
          (1) SIMPLIFICATION_AUDIT: pause big new features until its phases are done. (2) KMS blueprint: "V1 first" — start V2 modules only when the core is stable.
          (3) The LLM never computes scores, it only explains. (4) No auto-trading. All AI-layer items are therefore in the Later lane.
        </Text>
      </Callout>

      <Stack gap={8}>
        <H2>Do next (suggested order)</H2>
        <Table
          headers={["#", "Item", "Effort", "Why"]}
          rows={SUGGESTED_ORDER}
          columnAlign={["left", "left", "left", "left"]}
          striped
          style={{ fontSize: 13 }}
        />
      </Stack>

      <Divider />

      <Stack gap={12}>
        <H2>Filters</H2>
        <Row gap={8} wrap>
          {([
            ["all", `All (${ITEMS.length})`],
            ["no-ai", `No AI (${ITEMS.filter((i) => !i.ai).length})`],
            ["ai", `Needs AI (${ITEMS.filter((i) => i.ai).length})`],
          ] as [FilterKey, string][]).map(([f, label]) => (
            <Pill key={f} active={filter === f} onClick={() => setFilter(f)}>{label}</Pill>
          ))}
        </Row>
        <Row gap={8} wrap>
          {["All", ...LANES].map((l) => (
            <Pill key={l} size="sm" active={laneFilter === l} onClick={() => setLaneFilter(l)}>
              {l === "All" ? "All lanes" : `${l} (${laneCount(l as Lane)})`}
            </Pill>
          ))}
        </Row>
        <Row gap={8} wrap>
          {categories.map((cat) => (
            <Pill key={cat} size="sm" active={categoryFilter === cat} onClick={() => setCategoryFilter(cat)}>
              {cat}
            </Pill>
          ))}
        </Row>
        {categoryFilter !== "All" && GROUP_DESC[categoryFilter] ? (
          <Text size="small" tone="secondary">{GROUP_DESC[categoryFilter]}</Text>
        ) : null}
      </Stack>

      <Stack gap={8}>
        <Row gap={8} align="center">
          <H2>Backlog</H2>
          <Text tone="secondary" size="small">— {visible.length} shown (by lane, then suggested order)</Text>
        </Row>
        <Table
          headers={["Order", "Name & Description", "Lane", "Theme", "Status", "Effort", "AI"]}
          rows={tableRows}
          columnAlign={["left", "left", "left", "left", "left", "left", "left"]}
          striped
          stickyHeader
          style={{ fontSize: 13 }}
        />
      </Stack>

      <Divider />

      <Stack gap={8}>
        <H3>Doc status</H3>
        <Text size="small" tone="secondary">The stale-status pass is done; what is left to double-check is below.</Text>
        <Table
          headers={["Doc", "What is wrong"]}
          rows={STALE_DOCS.map(([doc, why]) => [
            <Text size="small" weight="semibold">{doc}</Text>,
            <Text size="small" tone="secondary">{why}</Text>,
          ])}
          columnAlign={["left", "left"]}
          striped
          style={{ fontSize: 13 }}
        />
      </Stack>

      <Divider />

      <Stack gap={8}>
        <H3>Recently finished (don't redo)</H3>
        <Grid columns={2} gap={8}>
          {RECENTLY_DONE.map((d) => (
            <Card key={d}>
              <CardBody>
                <Text size="small">{d}</Text>
              </CardBody>
            </Card>
          ))}
        </Grid>
      </Stack>

      <Divider />

      <Stack gap={8}>
        <H3>Where things are documented</H3>
        <Grid columns={2} gap={8}>
          <Card>
            <CardHeader>Shipped features</CardHeader>
            <CardBody>
              <Text size="small">wiki/features/01–07 (what was built, how, why, how to change it safely). Specs: wiki/BUILD_TRACKER.md, wiki/KPI_CALCULATIONS.md, wiki/EXECUTION_PLAN.md.</Text>
            </CardBody>
          </Card>
          <Card>
            <CardHeader>Run it / resume on another machine</CardHeader>
            <CardBody>
              <Text size="small">SETUP.md: ./setup.sh then ./start.sh (VS Code tasks are in .vscode). Health: ./log_summary.sh. Safe restart: ./restart_backend.sh. Hand-off notes: wiki/next-steps/README.md.</Text>
            </CardBody>
          </Card>
        </Grid>
      </Stack>

    </Stack>
  );
}
