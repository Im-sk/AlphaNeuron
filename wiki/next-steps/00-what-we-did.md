# What we did so far — plain-language summary (session of 2026-12-18)

Read this first for the story; then [README.md](README.md) for rules, commands and open tasks.
The detailed technical log (file names, numbers, decisions) is in
[`../SIMPLIFICATION_AUDIT.md`](../SIMPLIFICATION_AUDIT.md).

---

## 1. The goal

AlphaNeuron is the user's local Zerodha portfolio dashboard (FastAPI + SQLite backend, React frontend).
The user asked for a deep review: find logic and formulas that are duplicated, confusing or not useful,
and simplify — **without losing any Analyze page or stock-tracking view**.

We wrote the findings to `wiki/SIMPLIFICATION_AUDIT.md`, then worked through them in phases, each with
a backup → change → tests → restart → verify cycle.

## 2. What changed, phase by phase

### Phase 1 — Quick clean-up
- Removed 17 "coming soon" placeholder tabs and dead code (unused components, 9 unused API methods).
- One shared helper for stock symbols (`symbols.py`) replaced 43 copy-pasted `.replace(".NS","")` chains.
- One shared set of number helpers (`numeric.py`) replaced 16 copies.
- Fixed a crash bug (missing import in the fundamentals router).

### Phase 2 — Make the numbers agree
- **Portfolio PE** was 71.4 on Home and 57.7 on the Fundamentals panel. Now one rule everywhere
  (harmonic average, loss-makers skipped, no outlier cap) → both show **62.8**.
- **Realized P&L vs Tax report** used two different "long-term" rules. Now one FIFO engine and the
  Indian rule (held > 12 calendar months).
- **Price maths** (SMA, EMA, returns, percentile ranks, RSI) had several copies; now one module.
  RSI switched to Wilder's method (matches Kite/TradingView). Fixed a ranking bug where tied momentum
  values were ranked by list order.
- Added tests for the Home numbers and the NAV chain.

### Phase 3 — Simpler screens (nothing removed)
- Four scanner pages share the same chart pieces.
- Home's three alert panels became one tabbed **Updates** card.
- Watchlist table got a **Compact / Full** switch (Compact = 11 key columns, Full = all 26; remembered).

### Phase 4 — Backend clean-up, which uncovered real data bugs
- **Evening jobs:** five clock-timed jobs became one ordered job (`eod_pipeline`, 17:00), so a slow
  step can't leave the next one with stale data.
- **Price history:** a second price table had silently stored only one day for 4 months and caused a
  "one-day series" bug → retired; one daily price table remains.
- **Daily portfolio tables:** four overlapping tables → one (`portfolio_nav_daily` now holds NAV,
  value and invested).
- **The big bug:** the 16:00 job (the only writer of each day's holdings snapshot) rarely succeeded,
  and the app copied an old snapshot forward every day. So **from June onward the NAV / performance
  chart was computed on an old portfolio**. Fixed going forward: every Kite sync now saves the day's
  real holdings, and the 16:00 job can no longer be stopped by a Kite error.
- **Momentum clean-up race:** a 15-minute job kept deleting rows the IPO pages had just created
  (caused errors). Now it only deletes rows unused for 14 days.
- **Shareholding:** only two sources ever produced data (NSE XBRL, Screener); three dead adapters removed.
- Removed 4 unused Python packages.

### Repairing history with the tradebook
- The user provided the Zerodha Console tradebook (Apr 1 → Dec 4, 2026; 3,622 trades).
- Verified it completely matches reality (rebuilding backwards from live Kite holdings never goes
  negative and reproduces a real old snapshot exactly).
- Imported the 2,140 missing trades and **rebuilt holdings + NAV + value + invested for
  Apr 1 → Dec 17**. Charts now start Apr 1.
- Result: Dec 17 NAV is **131.7** (old, wrong chart said 156.3). Apr 1 → Dec 17: portfolio **+38.1 %**
  vs Nifty **+13.1 %**. Today's value and invested match Kite.

## 3. Tools and processes created

| What | Why |
|---|---|
| `./restart_backend.sh` | Safe backend restart: checks the code loads first, stops gracefully, waits for it to come back. |
| `./update_tradebook.sh` | Drop new Console CSVs in `backend/data/tradebooks/`, run it (dry run), then `--apply`. Validates, backs up, imports, rebuilds, restarts. |
| `backend/scripts/rebuild_history_from_tradebook.py` | The engine behind the above (re-running on the same data changes nothing). |
| Backup routine | Code restore points as `refs/backups/*` (keep 2–3), DB copies in `backend/data/backups/` (keep ~2). `.git` was cleaned from 2.5 GB to 52 MB. |
| `start.sh` fix | Its restart loop used to die when the backend stopped. |

## 4. What is NOT done yet

1. **Intraday trades break Realized P&L / Tax report / XIRR** (same-day buy+sell handled in the wrong
   order). A fix is designed but needs the user's **Console Tax P&L statement** to verify → task 01.
2. Optional: import last year's tradebook for exact cost of pre-Apr holdings → task 02.
3. Frontend tidy-up (shared formatters/modals) → task 03.
4. Small pre-existing issues → task 04.

## 5. Things to remember about the user

- Wants simplification but **never** loses an Analyze/tracking page.
- Prefers few backups (last 2–3 restore points, ~2 DB copies).
- Asked for local git commits on 2026-12-21 (local-only repo, no remote). Clears the session when the
  context fills up — always leave the wiki handoff updated.
- Tradebook CSVs are personal data — keep them out of git (folder is git-ignored).
- Likes clear, plain explanations and a confirmation before big data changes.


---

# Session 2 (2026-12-19 → 2026-12-21) — Telegram + scanner quality

Details and file names: [05-telegram.md](05-telegram.md).

## What the user wanted
A short, phone-friendly Telegram update with **scanner data only** (not portfolio P&L) to decide buys:
what is moving, the best setups with entry/stop, and the top 7 of each Scanner tab
(Breakout, Stage 2 / Trend Template, Recovery Rally, Turnaround).

## What was built
- **Telegram**: bot configured (`backend/.env`, reorganised into sections). Evening scanner digest after
  17:00 and an 08:50 "Today's watch", sent as **native rich messages** (Bot API `sendRichMessage`: real
  tables that fit the phone) with a plain-text fallback. Urgent alerts only for trade-plan stop/target hits.
- **Scanner formulas fixed** (user approved): Breakout and Recovery now ranked by a 0-100 score (shared
  between app and Telegram), Breakout requires an uptrend and flags "Extended", Stage 2 must beat the
  Nifty over 6 months, setup stops at 20-EMA/50-DMA capped at 8 % risk.
- **Data bugs fixed**: the day's candle was saved mid-session and never refreshed (now an evening refresh +
  close fallback); Turnaround/Canon read percentages 100x too big (fixed).
- **Automatic data guard**: runs every evening, re-fetches bad candles itself and puts a "Data check" line
  in the digest — the user does not want to have to ask a developer.
- **Validation breakfixes (2026-12-21)**: morning job was skipped when the Mac woke late (grace added);
  guard no longer false-alarms during market hours; evening digest skips holidays; NSE holiday calendar
  (API blocked on this machine → fails safe); intraday relative volume projected to a full day using the
  candle's fetch time; morning job refreshes candles so fallback closes get Yahoo's official close.

## Still open
See the README task table: FIFO/tax fix (needs the Console Tax P&L statement), older tradebook import,
frontend de-dup, LLM commentary for the digest (needs an Anthropic API key), plus two open decisions.

## Session 3 — 2026-12-21 (late)

User asked: do tasks 3+4; for 1+2 no agent input every time → upload in the app with instant recalculation;
Telegram stays as is; build a pluggable AI provider setup (OpenRouter, OmniRoute, LM Studio, …) via env vars.

- **Intraday FIFO fixed** (task 01): same-day buys/sells pair first, day buys = one avg-price lot. Holdings
  now reconcile (except ACUTAAS pre-file). Tax report has an Intraday (speculative) head.
- **Upload Tax P&L** (Tax report panel) → Console vs App reconciliation strip.
- **Upload tradebook** (Home) → background validate → backup → import → rebuild history, no restart.
- **AI provider layer** `backend/app/services/llm/` + `/api/ai/providers`, `/api/ai/test` — see
  [06-ai-providers.md](06-ai-providers.md). Off by default; not wired into Telegram.
- **Known issues:** timeline test fixed (hard-coded date), `tsc -b` now 0 errors, unused import removed.
  "Since yesterday" gap = no momentum snapshots Oct 6–Dec 18 (data gap, not a code bug).
- **Dedup (task 03)** mostly skipped: the user is editing those UI files in parallel from another agent.
- Git: history kept at 3 commits (user rule).

## Session 6 (2026-12-25) in plain words
- Cleaned up the backlog (`wiki/KPI_BACKLOG.html`, with tick-boxes) and finished the small items: your own max-per-stock limit (default 10 holdings / 20%), the "repeated earnings misses" sell signal now has data,
  playbook-card folder `knowledge/`, stale docs fixed.
- Telegram no longer sends a page of zeros on a holiday: one short "market closed, next session, stocks to watch" message instead.
- IPO price history: about 59,000 daily candles added for 230 small IPOs that Yahoo does not carry, taken from NSE's own daily file.
- Everything is committed (3 commits kept). Details and what is left: `wiki/next-steps/README.md` (Session 6 block).

