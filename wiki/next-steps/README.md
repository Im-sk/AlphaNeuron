# Next steps — handoff for the next session

> **New here? Read [00-what-we-did.md](00-what-we-did.md) first** — a plain-language summary of everything done so far.

Start here. Last updated **2026-12-25 evening** (session 6 below is the newest; older sessions follow). (session 3: intraday FIFO fix, in-app tradebook + Tax P&L upload,
pluggable AI providers, known-issue fixes — all committed). Full history: [`../SIMPLIFICATION_AUDIT.md`](../SIMPLIFICATION_AUDIT.md)
(session 1) and [05-telegram.md](05-telegram.md) (session 2).

> **Since 27 Dec:** you run one file, `python3 start.py` (VS Code task **Start app**): it checks, installs and starts; `stop`, `restart`, `logs`, `pack` are words after it. Helpers are in `tools/` (`backup_and_cleanup.sh`, `protect_files.sh`, `database_layout.sh`, `import_tradebook.sh`). Older notes below use the old names (`start.sh`, `setup.sh`, `restart_backend.sh`, `prune_backups.sh`, `protect.sh`, `schema_tool.sh`, `update_tradebook.sh`, `log_summary.sh`).

> The user clears the session whenever the context fills up. **Before finishing any piece of work, update
> this README, [00-what-we-did.md](00-what-we-did.md) and the relevant task file** so the next agent can continue.

## Session 9 (2026-12-26) — G5 sector ranking check

Committed. Sector tags were already complete for held + watched stocks. Spot-check found fake ROE / sales / profit growth of exactly 10: Screener's empty or half-filled consolidated page was accepted and
"Return on Equity **10** Years" read as the value. Fixed: `fundamentals.screener_page_rank` (use standalone when more complete), lookahead against "Years", retry on HTTP 429, saved-value fallback newest-last
and ignoring old 10s. Re-fetched: ROE 104 of 109 corrected, 1 not published, 4 (ADANIENPP1, PARTYPP, ROCKPP, SILGOPP; no Screener page) still 10. Other remaining 10s confirmed genuine. 683 tests pass.
**D5 recent filings (26 Dec):** `services/corporate_filings.py` + table `corporate_filings` (`models_filings.py`). One NSE request per index covers all companies; followed stocks only; routine categories dropped by rule; PDF text (NSE hosts only, `nseindia.in`/`.com`) summarised by NaraRouter, figures not found in the document are dropped. Own Telegram message "Latest corporate movements" daily 08:30 IST (`TELEGRAM_FILINGS_TIME`, `TELEGRAM_FILINGS_ENABLED`), collapsed `<details>` per stock, holdings first; sends nothing when nothing is new; never older than 4 days. Preview: `POST /api/telegram-alerts/filings?dry_run=true`. Stock page: `RecentFilingsCard` (Stock Research + deep dive); filings older than the send window show NSE's headline only. NaraRouter limits requests per minute: calls are 6 s apart, one retry after 65 s. Not covered: BSE-only companies, zip attachments, scanned PDFs (headline + link). No score uses filings.

**Filing dots (26 Dec):** each filing shows 🟢/🔴/⚪; a colour needs the AI verdict and the app's rules (`services/filing_verdict.py`) to agree, and only for kinds past prices support: order wins >= 1% of market value, buyback/preferential/QIP, bad non-penalty events (auditor resignation, default, disruption, insolvency, lost order, downgrade), tax/penalty only >= 2% of market value. "Big" = the AI's size call, on coloured dots only. Backtest (moves vs the typical stock, on the news day): small order wins 52% up, 1%+ 63-68%; tax orders under 0.1% of value 53% up (no fall); dividends 47%; AI-only good 51% right, AI-only bad 65%; strict system on a small sample (11-23 per group) about 70% right. **No dot predicts the move after the 09:00 message.** `ai_verdict` / `rule_verdict` / `verdict` are stored per filing: re-check them after a few months. **📉 falling stock** (close < 50DMA < 200DMA) is shown on 🟢: tested on the app's own candles, such stocks beat the typical one only ~40% over 20 days with good news (48-51% with no news), in 2024-25 and 2026; uptrend + good news added nothing over the trend alone; volume, FII/DII, size and momentum score gave no consistent improvement.

**Later, not started (user, 26 Dec): find where an uptrend starts.** The aim is to understand how stocks behave and invest at the right time, not to trade; a one-week move matters little. Study, on the saved data (`training_data/`, fixed at 26 Dec, so top it up first), where months-long uptrends began and what showed then (price against its averages, delivery, filings). The user said wait for now.

**Filing results and layout (26 Dec, evening):** the user wants the message very simple: one drop-down per stock (dots, ⭐, headline, Big, 📈/📉), a few points, price and delivery from a week before the filing to up to a week after (`week_view`; news is often out before the filing), so every stock has a delivery line. The message is the full last-7-days summary every day (and on the button), with 🆕 on stocks not sent before. Follow-up sections were built and removed as confusing. `services/filing_outcome.py` stores trend, `delivery_x`, `day1_pct`, `week_pct` on each filing (week shown on the stock page only). Unused DB columns `reaction_sent_at`, `week_sent_at` remain. Test data (full history) and re-runnable tests: `training_data/README.md` (`data/` is gitignored).

**G5b (26 Dec):** sector rank = growth, quality, price trend (`sector_ranking.PILLARS`); quality gets -1 point per 10% pledged and +10 if debt-free and strong (D/E <= 0.1, ROCE >= 20, profit growth >= 15); P/E tag, growth visibility and MPS sit beside the rank. Pledge reader fixed (`nse_xbrl_adapter`: current SEBI field was not read, so no pledge above 0 was ever saved); followed stocks re-read. Mid-quarter NSE filings are now kept (calendar quarter), fileless NSE entries are skipped, Screener's pledge sentence is read, and a known pledge carries forward one quarter. momentum_score already holds the institutional score (40%). Backtest 26 Dec (stored data, 2023Q4-2026Q2): top third by institutional score did no better than bottom third over 20/60 days, so no 4th part advised. Done 26 Dec: ties share a rank, card leads with top/middle/bottom third, 'too few to compare' under 6. **Validation done 26 Dec** (price replay 2021-2026): Breakout, Uptrend, Stage 2, Telegram setups have a small steady edge; Recovery none - names >20% under the 52W high now marked ▼ (`REC_WEAK_DIST`), list unchanged. Institutional score showed no predictive value at 40% of momentum; keep weight. Not proven, not done: setup-score extension penalty, low-liquidity penalty, stricter weak-price cap. Fixed 26 Dec: momentum and institutional scores smooth once per trading session. Downtrend names with sales >=10% and profit >=15% growth are marked and tracked as `downtrend_growing` (untested; read Track Record after ~60 sessions). Price/FII-DII turnaround signals in beaten-down stocks showed no consistent edge. Backlog page has a new **Marked for later** section (`MARKED_LATER`: HK10, U3).

**Rule from the user:** before building any feature, explain its purpose and what it improves, then wait for a go-ahead.

## Session 8 (2026-12-25 night) — V2-5 Analyst View

Committed. Analyze > Portfolio & Strategy > **Analyst View** (`services/analyst_view.py`, `routers/analyst_view.py`, `AnalystViewPanel.tsx`). Analysts positive = average target >= 15% above the latest
close, negative = >= 5% below; app view = saved recommendation for holdings, else phase + momentum trend; no flag under 3 analysts. New columns `forward_estimate_cache.target_mean_price / analyst_count`.
Weekly job `analyst_view_weekly` (Sun 11:30 IST); flags are recorded in the track record (source `analyst`, version `div_v1`). First run: 107 stocks, 69 with 3+ analysts, 17 "analysts more positive"
(all in a falling price trend, so likely late target cuts) and 3 "app more positive". 678 tests pass. Screen not yet checked in a browser by the agent.

## Session 7 (2026-12-25 night) — O1 scoring integrity, D2 corporate actions

Committed. Backend restarted on the new code, 674 tests pass, frontend `tsc -b` clean.
- **O1:** `SCORE_VERSION = k3_v2`, `SCORE_RECALIBRATION_BOUNDARIES` now in `pie_config.py`; one promotion step per day; decision history, transitions, thesis log and score explain hide
  GV/allocation changes across a boundary; `SCANNER_VERSION` stored on track-record signals, "today's rules only" switch on Track Record.
- **D2:** new weekly job `corporate_actions_weekly` (Sun 11:00 IST, `corporate_actions.refresh_and_repair`) records splits/bonuses for held, watched, traded and tracked stocks and re-downloads history
  for splits in the last 60 days. `market_data.junk_bar_filter` skips flat zero-volume candles on holidays or >30% off the nearest traded price. Track-record stops/triggers are re-scaled after a split.
  KMEW, POCL, TEMBO, TDPOWERSYS, ONEGLOBAL history re-downloaded. Holdings quantities come from Kite; tradebook matches for 4 of 7 (ACUTAAS, PARAS, APOLLO differ, not caused by splits).
- **Data cleanup done (user-approved):** removed 1,622 flat zero-volume candles on 10 NSE holidays of 2026; replaced TANFACIND 8-14 Dec (14.45) with BSE values; recalculated momentum for KMEW and TDPOWERSYS.
- Left as is (Yahoo's own data or demergers): big one-day jumps in GICL, HEG, MOTILALOFS, OLIL, PARAS, SANOFI, SILVERTUC, TRIVENI, VEDL, VMARCIND, POCL (2023).

## Session 6 (2026-12-25, long session) — backlog cleanup, position limits, earnings feed, Telegram closed-day, IPO history

State at hand-over: `main` has 3 signed commits (hashes change at every squash, see `git log --oneline`), working tree clean,
backend running (`./restart_backend.sh`), **658 tests pass** (`cd backend && PYTHONPATH=. .venv/bin/python -m pytest -q`), frontend `cd frontend && ./node_modules/.bin/tsc -b` clean.
**Backlog page: `wiki/KPI_BACKLOG.html`** (open in a browser; tick "Done" on cards, saved in that browser; lists what is pending and the suggested order). The old `wiki/kpi-backlog.canvas.tsx` was rewritten too (Cursor only).

What was built (all committed):
- **Position limits (HK2/HK6):** optimizer reads cap/holdings/tier pools from `pie_config` (defaults now **10 holdings, 20% max, 5% min**). Holdings count (1-200) and **"Max per stock"** are
  *personal settings* per portfolio scope (`portfolio_optimizer_settings.max_position_pct`, panel in Portfolio Optimizer; Reset cap button). Optimizer, position ranges and portfolio alerts all honour it.
  The user's saved scope "all" = 10 holdings, 20%.
- **Earnings-misses exit signal (HK3):** `exit_logic._eval_earnings_misses` now fed by `financials_quarterly.quarterly_yoy_profit_growth` (fires when YoY profit growth fell 2 quarters in a row and the latest < 0).
  Weekly job `holdings_quarterlies_weekly` (Sun 10:30 IST) refreshes quarterlies for holdings.
- **Docs refreshed (HK1)**, **`knowledge/` playbook cards (HK5):** folder + template + 5 starter cards; the user must write the "My rule / When I don't" parts (HK7).
- **Telegram:** on a market-closed day (holiday/weekend) the morning job and manual "Send now" send ONE "Market closed · next session · setups to watch" announcer (not a digest of zeros); the scheduled
  the 08:40 digest sends a short closed announcer on NSE holidays. AI summary line is **enabled** (`TELEGRAM_LLM_SUMMARIES_ENABLED=true`, NaraRouter).
- **D1 IPO price history:** `services/ipo_history_backfill.py` (+ `scripts/backfill_ipo_history.py`, dry-run by default, `--apply` writes). NSE's `sec_bhavdata_full` has all series (SME = `SM`/`ST`); Yahoo has none of them.
  59k candles for 230 of 232 IPOs. Nightly extension runs inside `_ohlcv_gap_fill_in_session`. Guards: NSE serves the PREVIOUS session's file under a holiday's date (checked via the `DATE1` column; also applied to
  `candle_gap_fill`), weekend special sessions are tried, a >25% one-day move stops a symbol (split/bonus; NSE's PREV_CLOSE is NOT adjusted). 627 post-action rows for 6 symbols were deleted (user-approved).
- Other: Docker prep, `add_missing_columns` + in-app pre-change DB copy (`db.py`), candle gap-fill from NSE, race fixes, Strong Breakout delivery bump +10, signal-alert tests aligned with the suppressed alert types.

- **AI4 signal track record (built after the hand-over above; committed 2026-12-25):** `services/signal_track.py`, table `signal_episode`, step `signal_track` in `eod_pipeline`,
  `GET /api/signal-track`, `POST /api/signal-track/record`, UI `SignalTrackPanel` (Analyze → Portfolio & Strategy → Track Record). Entry = next session's open; outcomes computed on read;
  verdict only with ≥30 results over ≥10 signal days. Recorded from 2026-12-24; holding history seeded from `recommendation_log` (from 10-01). 665 tests pass.

**Design direction from the user (future, nothing to build yet):** Telegram AI = NaraRouter (about 3M tokens/day, add a summary only when needed). **All other AI features use the user's local LM Studio endpoint**
(`lmstudio` provider already in `services/llm/config.py`); the model must be changeable by config only, never hardcoded. Saved in the auto-memory `ai-routing-telegram-vs-local`.

**What is pending:** `wiki/KPI_BACKLOG.html` lists only work that is not built yet (refreshed 2026-12-26, 48 items; finished items removed).

Things to know before acting:
- **Another agent edits this repo in parallel** (UI, alerts, forward estimates). Do not touch its in-progress files; commit only when the user asks; stage by explicit path; check `git diff --cached --name-status --diff-filter=D`.
- **Commits are signed** (global `commit.gpgsign`, x509 via `/opt/uber/bin/signingfx`; if it says "no ssh cert", ask the user to run `! ussh`). `./prune_backups.sh` keeps them signed when it squashes
  (`commit-tree -S`); if signing fails it leaves history untouched and tries again next run. The repo has no remote.
- One pre-change DB copy `backend/data/backups/portfolio_20261225_201433.db` is kept on purpose (user decision: git holds only `schema.sql`, not data). Weekly copy in `backups/weekly/`.
- NSE bhavcopy quirk above; Yahoo also writes flat zero-volume candles on some NSE holidays (old, untouched).
- API needs a login (401 without it); tests use in-memory sessions. Ask before installing anything.

## Session 5 (2026-12-25) — storage, safety, NaraRouter

- **Storage:** project 3.8 GB → 2.7 GB. `./prune_backups.sh` (run by `start.sh` + `restart_backend.sh`) keeps ONE weekly DB copy in
  `backend/data/backups/weekly/` (since 26 Dec refreshed daily at 20:15, job `db_copy_daily`), ONE pre-change copy per kind (app-made / manual / tradebook-update), max 3 `refs/backups/*`, and squashes `main` to 3 commits.
  Daily launchd run is blocked by macOS (needs Full Disk Access for /bin/bash) — startup/restart triggers only.
- **Protected files:** `PROTECTED_FILES.txt` + `./protect.sh list|check|verify|rm`. Run `./protect.sh check <path>` before deleting anything; add new important files to the registry.
- **NaraRouter + Telegram AI summary** ported from `ext_agent_work_done/` (its work lived in that repo's *git stash*, not its working tree):
  provider `nararouter` (4 approved free models, catalogue check, fallback), opt-in `TELEGRAM_LLM_SUMMARIES_ENABLED` (**now true**, enabled in session 6) adds an
  "AI summary" line to the scanner digest and appends (never replaces) it on alerts; "Send scanner digest" button → `POST /api/telegram-alerts/send-now`
  (`save_baseline=False`, so it never changes the scheduled digest's new/dropped baseline). `AI_TIMEOUT_SECONDS=20` caps the LLM wait (digest holds a lock).
- `backend/pyproject.toml` had corrupt leftover text (broke pytest) — fixed. Tests: **597 passed**.
- `ext_agent_work_done/` shares our Telegram bot — never run its backend. Delete it only after the user confirms (2.1 GB).
- Home "Since yesterday" now shows "Since <date>" when the gap > 1 trading day (`sinceLabel` in `lib/format.ts`). `ext_agent_work_done/` was deleted by the user.
- **Logs:** `backend/logs/alphaneuron.log` (rotating 5 MB x 3, git-ignored, full tracebacks); console shows one line per error. Set up in `app/logging_setup.py`. yfinance's own "possibly delisted" errors are silenced (they also fire on plain network outages) and replaced by one throttled summary; Kite sync network failures log one warning per 15 min instead of a traceback per minute. Audit the 17:00 `eod_pipeline` with `grep eod_pipeline backend/logs/alphaneuron.log`. momentum_score_history has no 2026-12-24 rows (candles do) — unverified why.
- **Health summary (new):** `./log_summary.sh [hours] [--ai]` or `GET /api/system/summary?hours=24&format=text&ai=true&probe=true` — problems grouped with cause + plain-English meaning, scheduler job health (`backend/data/job_health.json`, fed by `app/services/job_health.py`), data freshness, DNS probe, optional NaraRouter paragraph. Verdict covers the whole window (use `6` hours to see only recent state). Fixed a real bug it surfaced: delivery cache insert race (`delivery.py`, now `ON CONFLICT DO NOTHING`).
- **Candle fallback (done):** `services/candle_gap_fill.py` fills candles Yahoo missed (last 10 sessions, tracked symbols) from the NSE bhavcopy. Insert-only (never edits existing rows), stored as `source='yahoo'` with `corporate_action_adjusted=False`; Yahoo's evening refresh overwrites them in place. Skips a symbol/day if NSE `PREV_CLOSE` disagrees >3% with our last close (split/bonus). Runs in `eod_pipeline` (17:00), a 19:45 IST job `ohlcv_gap_fill_evening`, and before the morning digest. Limits: `^NSEI` index can't be filled; today's bhavcopy is usually published after 17:00. Validated: 212 filled candles matched real Yahoo ones (O/H/L/C/V). Tests: `tests/test_candle_gap_fill.py`.
- To enable summaries: set `TELEGRAM_LLM_SUMMARIES_ENABLED=true` in `backend/.env`, `./restart_backend.sh`, check one real digest.

## First thing to check in the next session (older list from 2026-12-21; the session 6 block above is newer)

1. **Did the 2026-12-21 17:00 `eod_pipeline` run end-to-end?** It was the first fully automatic evening run.
   `grep -a "eod_pipeline finished\|scanner data guard\|telegram scanner digest" /tmp/alpha_backend.log | tail`
   Expect steps `ohlcv_eod_refresh → scanner_data_guard → rerating_kpis → unified_snapshot → signal_alerts_scan →
   telegram_scanner_digest` and `sent: True, format: rich`. Then check the 2026-12-22 08:50 morning watch.
2. Ask the user the two open decisions below if still unanswered.
3. If the user uploaded a Tax P&L statement, open Tax report → check the reconcile strip (`GET /api/tax-report/reconcile?fy=2026-27`).

## Open decisions (ask the user)

- `backend/data/portfolio.db` is **no longer tracked by git** (1.1 GB). Data safety = weekly + pre-change DB copies and a tracked `backend/data/schema.sql`; see `wiki/LOCAL_GIT.md` → "Going back".
- Deleted 2026-12-25 (unused, user-approved): `portfolio-report-2026-05-04.pdf`, `Trendlyne_parameters_masterlist_v2.xlsx`. `wiki/LOCAL_GIT.md` is kept (restored).

## Open tasks (in priority order)

| # | Task | File | Needs from user |
|---|------|------|-----------------|
| 1 | **Verify** intraday FIFO numbers: user uploads Console Tax P&L in the Tax report panel → app shows Console vs App per head. Investigate only if it says "Differs" | [01-intraday-fifo-tax.md](01-intraday-fifo-tax.md) | Uploads it themselves (no agent input needed) |
| 2 | Older tradebook: user uploads it on Home → Lifetime (FIFO) → Upload CSV; app validates, backs up DB, imports, rebuilds history | [02-older-tradebook.md](02-older-tradebook.md) | Uploads it themselves |
| 3 | ~~Frontend de-dup~~ — **DONE 2026-12-25**: all 11 `api.watchlistMetrics` call sites now use `hooks/useWatchlistMetrics.ts` (keys/options unchanged). Local `fmt*` helpers were reviewed earlier and are intentionally kept | [03-frontend-dedup.md](03-frontend-dedup.md) | — |
| 4 | Small known issues (remaining) | [04-known-issues.md](04-known-issues.md) | — |
| 5 | LLM commentary on the scanner digest — **on hold** (user: keep Telegram as is until fully integrated). Provider layer is ready | [06-ai-providers.md](06-ai-providers.md) | Picks a provider + model in `.env` |
| — | **Done 2026-12-19…21:** Telegram scanner digest, scanner ranking fixes, data guard, NSE holidays, volume projection (session 2); intraday FIFO, uploads, AI provider layer (session 3); Breakout rework, Trend tab Uptrend/Downtrend, good zones + badges, Recovery + Turnaround fixes, bullet Telegram key, validation agent (session 4) | [05-telegram.md](05-telegram.md), [00-what-we-did.md](00-what-we-did.md) | — |

## Ground rules (user decisions — follow them)

- **Never remove any Analyze tab or stock-tracking view** while simplifying.
- **Backups:** keep only the last 2–3 restore points and ~2 DB copies.
  - Code restore point (most files are *untracked*, so `git stash` does not protect them):
    ```bash
    export GIT_INDEX_FILE=/tmp/alpha_backup_index; git read-tree HEAD
    git add -A . ':!backend/data/portfolio.db'
    git update-ref refs/backups/<name> $(git commit-tree $(git write-tree) -p HEAD -m "backup: <name>")
    unset GIT_INDEX_FILE      # then delete the oldest refs/backups/* and: git gc --prune=now
    ```
  - DB copy (SQLite online backup) into git-ignored `backend/data/backups/` — **not /tmp** (wiped on reboot).
- **Never commit** `backend/data/tradebooks/*.csv` (personal trade data; git-ignored) or `.env`.
- **Don't commit to git unless the user asks.** Local-only repo (no remote). **User rule: keep at most
  3 commits.** When a new commit makes it 4, squash the oldest two into one base commit (build with
  `git commit-tree` + `update-ref` so the working tree and live DB are untouched), then
  `git reflog expire --expire=now --all && git gc --prune=now --aggressive`. History was squashed to 3 on
  2026-12-21 (`.git` 260 MB → 52 MB); see `git log --oneline`. The user also edits the frontend from
  another place — commit those edits too, they are intentional.
  Commit normally, **signed** — do not bypass signing (if it fails, ask the user to run `! ussh`). Never commit `.env`,
  tradebooks, `backend/data/backups/`, runtime JSON state (all git-ignored).
- **NO DELETION WITHOUT THE USER'S EXPLICIT CONFIRMATION** (user rule, 2026-12-21). Creating/editing is fine.
  This includes committing deletions already on disk (`D` in git status) and `rm` during cleanup.
  Stage by explicit file path (never `git add <folder>` / `-A`), and before every commit run
  `git diff --cached --name-status --diff-filter=D`. If it lists anything, unstage it and ask.
  (Incident: `wiki/LOCAL_GIT.md` was committed as deleted via `git add wiki`; restored the same day.)
- Look before deleting; untracked files cannot be recovered.
- User decisions already taken: harmonic portfolio PE (skip PE ≤ 0, no outlier cap); Wilder RSI;
  Indian long-term rule (held > 12 calendar months); Home alerts = one tabbed "Updates" card;
  Watchlist table Compact/Full toggle (default Compact).

## How to work in this repo

| Task | Command (from project root) |
|---|---|
| Restart backend safely (import check, graceful, supervised loop) | `./restart_backend.sh` (`--backup` also copies the DB) |
| Backend tests | `cd backend && PYTHONPATH=. .venv/bin/python -m pytest -q` → expect **585 passed** (2026-12-21 evening) |
| Validate scanner changes | Ask Claude to run the **scanner-validator** agent (`.claude/agents/scanner-validator.md`, read-only checklist) after any scanner / digest / Analyze-tab change |
| Frontend typecheck | `cd frontend && ./node_modules/.bin/tsc -b` — 0 errors as of 2026-12-21 (`npx` fails: no `~/.npmrc`, use local binaries) |
| Frontend build | `cd frontend && ./node_modules/.bin/vite build` |
| Backend log | `/tmp/alpha_backend.log` |
| Tradebook update | In the app: Home → Lifetime (FIFO) → Upload CSV (background validate → DB backup → import → rebuild). CLI fallback: `./update_tradebook.sh` / `--apply` |

- Backend: FastAPI + SQLite (`backend/data/portfolio.db`, ~1.1 GB) + APScheduler; venv `backend/.venv` (Python 3.14).
  Runs under a detached loop named `alphaneuron-backend-loop` (or `start.sh`). No `--reload`: **restart after backend edits.**
- Frontend: React/TS/Vite on :5173 (hot reload).
- Local login for API checks: admin / admin@123 (local dev default) → `POST /api/auth/login`.
- Single account (Zerodha, Kite-synced every minute in market hours).

## State of the data (important context)

- Holdings snapshots + NAV for **2026-04-01 → 2026-12-17** were rebuilt from the Console tradebook
  (`return_method = 'tradebook_rebuild'`); chart inception is 2026-04-01 (`portfolio_trusted_nav_start`).
  Mar 5–31 rows are original (file starts Apr 1).
- From 2026-12-18 on, every Kite sync writes today's holdings snapshot (qty + avg_price), and the 16:00
  job writes the NAV row (with `invested`). The 16:00 job survives Kite errors; misfire window 4 h.
- `portfolio_nav_daily` is the single daily portfolio table (NAV, holdings_mtm = value, invested).
  `price_ohlc_daily`, `portfolio_value_daily`, `portfolio_snapshots` were dropped.
- Evening chain is one ordered job `eod_pipeline` (17:00 IST, misfire grace 4 h): `ohlcv_eod_refresh` (final
  candles) → `scanner_data_guard` (checks + self-heal) → rerating → unified snapshot → signal alerts (no Telegram send).
- Telegram: 08:30 company filings, 08:40 full scanner digest (Mon–Fri, grace 2 h; no 17:00 send), urgent stop/target
  hits every 5 min in market hours. Scanner data only — no portfolio P&L (user decision). Details: [05-telegram.md](05-telegram.md).

## Restore points right now

- Git commits (preferred now): `git log --oneline`. File backups before session-2 rewrites:
  `backend/data/backups/telegram_before_v2_20261219/`, `backend/data/backups/scanner_fixes_20261219/` (`*.bak`).

- Code: `refs/backups/phase4-done`, `refs/backups/pre-tradebook-rebuild`, `refs/backups/tradebook-done`
- DB: `backend/data/backups/portfolio_20261218_1442_before_nav_schema_change.db`,
  `backend/data/backups/portfolio_20261218_before_tradebook_rebuild.db`
- **Pre-change DB copy now lives in the app** (`backend/app/db.py`: `backup_before_structure_change`). It is taken right before the first table/column change on ANY start path, one per code-change cycle (an earlier copy newer than the last commit is kept). Startup also adds missing nullable model columns (`add_missing_columns`) so an older/restored DB works; NOT NULL-without-default columns are logged and need a hand-written migration. `restart_backend.sh` no longer makes its own automatic copy (only `--backup`, saved as `portfolio_manual_*.db`). Tests: `tests/test_pre_change_backup.py`.
