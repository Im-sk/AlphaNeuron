# 05 — Telegram notifications (updated 2026-12-19, v2)

Status: **live and sending.** Bot token + chat ID are in `backend/.env` (git-ignored, chmod 600).

## What the user wants (keep to this)

**Scanner data only, to decide buys.** NOT portfolio P&L ("I can get that anywhere").
Top 7 stocks per scanner tab, a short "what's moving" summary, and clear setups with entry/stop.

## What gets sent (all IST, Mon–Fri)

| When | What | Code |
|------|------|------|
| 08:30, every day | **Latest corporate movements**: the last week of company filings (separate message) | `_telegram_filings_in_session` |
| 08:40, Mon–Fri | **Scanner digest**: what's moving + top setups + top 7 per tab, for the last completed session (the only scheduled digest; Friday's arrives on Monday) | `_telegram_morning_digest_in_session` → `notify_scanner_digest()` |
| every 5 min, 09:00–15:55 | **Urgent**: trade-plan stop-loss / target hits only (deduped weekly) | `_telegram_urgent_in_session` |

The old morning/evening portfolio summaries (P&L headline + alert lists) are **no longer scheduled**
(code still reachable via `POST /api/telegram-alerts/notify`). Urgent no longer includes allocation alerts.

`eod_pipeline` order: `ohlcv_eod_refresh` → rerating → unified snapshot → signal alerts (no Telegram send).

## Message format: native rich messages (2026-12-19)

Sent with **`sendRichMessage`** (Bot API 10.x, `InputRichMessage.html`): `<h3>/<h4>` headings, `<ul>` bullets,
native `<table bordered striped compact>` tables (fit the phone screen, unlike monospace blocks that wrap at
~40 chars), and `<details open>` collapsible sections per scanner. Limits: 32,768 chars, 500 blocks, 20 columns.
Renderers: `render_digest_rich`, `render_morning_rich`; sender: `telegram_notifier.send_rich_message`.
If Telegram rejects it, `notify_scanner_digest` falls back automatically to the MarkdownV2 text
(`render_digest_messages`) and reports `format: "markdown"` plus `rich_error`. Escape text with `_h()` (only
&lt; &gt; &amp; named entities are supported).

## Evening digest layout (`backend/app/services/scanner_digest.py`)

1. **What's moving**: count per tab with change vs last digest, new entrants, volume surges (≥1.5x),
   day leaders, sector themes.
2. **Top setups** (max 5, score ≥ 50): type (breakout / pivot / pullback / reversal), entry
   ("buy above 52W high" for pivots), stop = 50-DMA, risk %, "extended" when risk > 12 %, which tabs list it.
   Scoring rules are in the module docstring.
3. **Four tables**, top 7 each, `*` = new since last sent digest, "+N more", "dropped:".
   Tabs: Breakout, Stage 2 (Trend Template), Recovery (Recovery Rally), Turnaround.
- Splits into 2 messages automatically if it ever exceeds the Telegram limit (currently ~2.3k chars, 1 message).
- Breakout / Recovery rules are ported from `StrategyScanner.tsx` / `NearLowScanner.tsx` (client-side in the UI) —
  change both if you change UI defaults.
- Technicals (52W high, SMA50, EMA20, relative volume) come from the Trend Template engine (daily candles).
  `WatchlistMetric.relative_volume` is unreliable (reads ~0.1x) — don't use it.

## Data fix made along the way (2026-12-19)

The latest daily candle was saved intraday (09:59 IST) and never refreshed, so volume/close were partial.
- New pipeline step `ohlcv_eod_refresh` re-downloads the last 10 candles for watchlist + holdings at 17:00.
- `market_data._with_fallback_close`: Yahoo sometimes returns the latest bar with Close=NaN; the close is
  filled from `price_cache` only if that quote was fetched after 15:30 IST and is inside the day's range (±0.1 %).
- Tests: `tests/test_ohlcv_close_fallback.py`.

## Scanner formula review (2026-12-19)

Fixed (data bugs, not formula changes):
- Partial intraday candles → `ohlcv_eod_refresh` + close fallback (see above). Relative volume is now sane (median 0.83x).
- **Double unit conversion**: `stock_unified_snapshot` stores canonical percent but keeps
  `fundamentals_source="screener"`; `turnaround_detector` and `canon_score` re-normalised with the Screener
  *ratio* rule (×100) → margins 2,000 %+, ROE 2,880 %. Both now treat snapshot values as `"unified"`.
  Effect: Turnaround SANDUMA dropped out; TITAGARH/POLYCAB/AEROFLEX −3. Regression tests added
  (`test_screener_labelled_snapshot_is_not_rescaled`, `test_screener_labelled_unified_not_rescaled`).

Formula fixes applied 2026-12-19 (user approved all five):
1. Breakout ranked by `scanner_rank.breakout_score` (proximity 35, today's volume 25, volume days 20,
   EMA50>EMA220 10, not stretched 10) instead of price/52W-high (which tied at 1.0). Shown as "Score".
2. Breakout requires EMA50 > EMA220 by default (UI toggle now defaults on); stocks > 15 % above EMA50 get
   an "Extended" badge / ⚠️ instead of being hidden.
3. Recovery ranked by `recovery_score` (sweet spot ~30 % off low, 3M momentum, volume, room to the high).
4. Trend Template RS rule also requires 6M return > Nifty 50 (`^NSEI`) 6M return (`trend_template_scanner`).
5. Setups: stop = 20-EMA (breakout/pivot) / 50-DMA (pullback) / 50-EMA (reversal), capped at 8 % (10 %);
   extended = > 15 % above 50-DMA; Breakout+Stage2 count as one confluence family.
UI and backend share the formulas: `backend/app/services/scanner_rank.py` == `frontend/src/lib/scannerRank.ts`
(`tests/test_scanner_rank.py` fails if their constants drift).

## Automatic data guard (no developer needed)

`backend/app/services/scanner_data_guard.py`, step `scanner_data_guard` in `eod_pipeline` (after
`ohlcv_eod_refresh`, before the digest). Checks: partial/stale candles (auto re-fetch once), relative-volume
sanity, implausible fundamentals, unit double-scaling (Turnaround evidence == stored value), Nifty freshness.
Result appears in every digest ("✅ Data check passed" or ⚠️/❌ with examples; errors shown at the top) and
via `GET /api/telegram-alerts/data-check?heal=false|true`. Tests: `tests/test_scanner_data_guard.py`.

## Validation 2026-12-21 (first weekday live) — breakfixes

- 08:50 morning watch was **skipped** (Mac woke 08:58, job had no misfire grace) → `misfire_grace_time` 2 h;
  `eod_pipeline` grace raised 1 h → 4 h (digest still goes out if the Mac wakes by 21:00).
- Data guard flagged all 103 stocks as "partial" during market hours → candles of a session that is still
  open (until 15:30 IST + 30 min settle) are no longer reported.
- (26 Dec) The 17:00 digest and the 08:50 short list were replaced by one full digest at 08:40; on NSE holidays it sends the closed announcer.
Limitations found in validation — fixed the same day:
- Intraday relative volume: `momentum.relative_volume` projects today's in-progress bar to a full day
  (`market_calendar.projected_day_volume`), using the share of the session elapsed **when the candle was
  fetched** (`frame.attrs["last_fetched_at"]` from `market_data.get_daily_ohlcv`). Live median went 0.45x → 0.74x.
- Holidays: `market_calendar.is_trading_day()` from NSE's holiday API, cached in `backend/data/nse_holidays.json`
  (weekly refresh). **The API returns 403 on this machine** (user: some APIs are blocked here, fine on the target
  system) → unknown = treated as a trading day, so the morning watch is sent rather than missed.
- Close fallback: the morning job first re-fetches the last 10 candles, so a close filled from the live quote is
  replaced by Yahoo's official close once Yahoo has it.
Remaining limitation: the Trend Template tab's own `relvol` (computed from candles in `trend_template_scanner`)
is not projected intraday; it is only used for display/setups, and the digest runs after the close.

## LLM hook (planned, not built)

`collect_scanner_digest(db, prev)` returns plain JSON (moving, setups, sections) = LLM input;
`render_digest_messages(data)` is the template fallback. Suggested model: Claude Haiku 5.5 (`claude-haiku-5-5`).
Needs an Anthropic API key in a new `.env` section.

## Manual controls (login token; see README)

- `POST /api/telegram-alerts/scanner-digest?dry_run=true|false&mode=evening|morning`
- `POST /api/telegram-alerts/test`, `GET /api/telegram-alerts/status`
- State: `backend/data/telegram_state.json` (`"scanners"` = new/dropped baseline; morning never changes it).

## Backups / tests

Pre-v2 copies: `backend/data/backups/telegram_before_v2_20261219/*.bak`; pre-formula-fix copies: `backend/data/backups/scanner_fixes_20261219/*.bak`.
Full suite: **551 passed** (known-failing `test_timeline_points_and_flips` deselected). Nothing committed.

## Ideas not done yet

LLM-written summary; midday digest; per-tab tuning of setup scoring after the user sees a few days of output.
Note from user: some external APIs are blocked on this machine; ignore those failures, they will work on the
target system.

## Breakout rework — 2026-12-21 (user report: DIXON listed, GLAND not a breakout, BSE missing)

**Root cause:** "Breakout" was really "within 15 % of the 52W high + ≥ 3 high-volume days + EMA50 > EMA220".
DIXON qualified at exactly 15 % below, while below its EMA50 and falling over the month. GLAND (6.9 % below, flat)
qualified too. BSE (2.4 % under a 145-session pivot, rising) was excluded by having 2 volume days.
Volume was also counted on down days (NH: −6.5 % on 13.6× volume scored as "demand").

**New rules** (`backend/app/services/scanner_rank.py` ⇄ `frontend/src/lib/scannerRank.ts`, constants test in
`tests/test_scanner_rank.py`):
- **Pivot** = highest completed close in sessions [−252, −10) → `momentum._pivot_features` adds `pct_vs_pivot`,
  `pivot_age_sessions`, `pivot_base_depth_pct`, `sessions_above_pivot` to WatchlistMetric (computed live, not stored).
- **Candidate:** EMA50 > EMA220, price > EMA50, 1M ≥ 0, −5 % ≤ vs pivot ≤ +8 %, ≥ 2 high-volume days, and no
  heavy-volume selloff today (≤ −4 % on ≥ 2× volume). `breakout_reject_reason()` says which rule failed.
- **Stage:** with a real base (pivot ≥ 15 sessions, ≥ 5 % pullback): Breaking out (above ≤ 5 days) / Above pivot /
  At pivot (0..−2 %) / Near pivot (−2..−5 %); otherwise "New high (trend)".
- **Score:** pivot zone 30 · base 15 · today vol 20 (up days only) · vol days 15 · 1M momentum 10 · not stretched 10.
- **Order:** real setups (Breaking out / At / Near) first, then trend/above-pivot; by score within.
- Telegram breakout table columns are now Stage / Pivot / Score. The Analyze Breakout tab has a Stage column;
  its filter inputs are now "vs pivot" (−5..+8) and the toggle is "Rising trend".

Result on 2026-12-21: 24 → 13 names. Top: ASTRAMICRO (At pivot), DATAPATTNS (Breaking out), BSE, PERSISTENT
(Near pivot), then trend names. DIXON, GLAND and NH are out.

## In Trend tab + Breakout = base setups only — 2026-12-21 (user idea)
> Superseded later the same day: In Trend → **Uptrend**, and "At 200-DMA" moved to the **Downtrend** tab (see the last section).

User: names like AUROPHARMA/GROWW that sit at highs with shallow dips are not breakouts; BSE / ASTRAMICRO /
DATAPATTNS (time spent below the 52W high) are. Split them:
- **Breakout** now lists only real base stages (Breaking out / At pivot / Near pivot) — `breakout_tier == 0`.
- **In Trend** (`scanner_rank.is_in_trend / trend_zone / trend_strength`, TS mirror): EMA50 > EMA220, price > EMA50,
  3M ≥ 10 %, ≤ 15 % off the 52W high, not a Breakout setup. Zone: Buy zone (3–10 % off high, ≤ 3 % above EMA20 or
  below it) · Riding highs (< 3 % off) · Pulling back · Extended (> 15 % above EMA50). Strength 0–100:
  3M 30 · 6M 20 · vs Nifty 3M 20 · EMA alignment 15 · near high 15. Order: zone, then strength.
  New metric field `ema_20_price`.
- UI: Analyze tab "Trend Template" renamed **"Trend"**; sub-tabs **In Trend (default, `InTrendPanel.tsx`)** ·
  Stage-2 · Near 52W high · EMA + Vol. 3M chart column added to all sub-tabs. Telegram: new 📶 In Trend
  section (Zone / Str columns) after Breakout; FAMILY "trend" for setup confluence.
- 2026-12-21 live: Breakout 4 (ASTRAMICRO, DATAPATTNS, BSE, PERSISTENT); In Trend 14 (Buy zone: LAURUSLABS,
  KPL, GLAND); no overlap.

**Done (user approved 2026-12-21):** Near 52W high mode tightened to ≤ 10 % (51 → 24); EMA + Vol limited to
aligned/partial bull (68 → 32); Stage-2 table has Zone + Strength columns; Telegram "Stage 2" section hidden
(still collected in the digest JSON and still feeds Top setups).

## Good-zone formulas + stock badges — 2026-12-21 (user: "consistent buying at good zones makes money")
- **Extended** = > 15 % over EMA50 (short) OR > 40 % over EMA220 (long-term: sharp rallies consolidate for months
  or revert to the 200-DMA). LAURUSLABS / KPL / SANSERA / ACUTAAS moved from Buy zone/Riding highs to Extended.
- **Consolidating** = 25-session close range ≤ 10 % after a 6M run ≥ 15 %, ≤ 20 % off high, above EMA220.
- **At 200-DMA** = −4..+6 % vs a RISING EMA220 (20-session slope > 0), 1Y ≥ 15 %, steadying (range ≤ 12 %, 1M ≥ −5 %)
  — excludes falling knives (STLTECH −18 %, MODISON −14 % on 2026-12-21). These join In Trend even if far off the high.
- New metric fields `range_25d_pct`, `ema_220_slope_20d_pct`. Zone order: Buy zone, At 200-DMA, Consolidating,
  Riding highs, Pulling back, Extended.
- **Badges** (`stock_badges` / `stockBadges`, `components/scanner/StockBadges.tsx`) on the stock name in Breakout,
  In Trend and the Stage-2/Near-high/EMA tables: Extended · At 200-DMA · Buy zone · Consolidating (hover = why).
- **Top setups**: −10 if > 40 % over EMA220, +10 in a good zone; extended flag uses both rules.

## Uptrend / Downtrend split, Recovery + Turnaround fixes, bullet legend — 2026-12-21 (evening)
User asked: rename In Trend → **Uptrend** and take "At 200-DMA" out of it (falling stocks don't belong there);
add a **Downtrend** tab for good stocks falling into a buying zone (CGPOWER at the 200-DMA; "multiple
bounces at the same price, e.g. ₹800"); fix Recovery Rally (only 2 names); Turnaround 3M chart + formula review;
Telegram key as bullets (term bold, description plain); add a validation agent.

- **Investor research (web, background agent)** shaped the Downtrend rules: value investors
  (Buffett/Marks/Lynch/Kedia) pick the quality stock and the zone. Trend traders (Weinstein/O'Neil/Wyckoff/Raschke)
  say don't buy Stage 4 (price under a falling 200-day average) and wait for confirmation. The rules do both.
- **New metric** `momentum._support_features`: swing lows (lowest close within ±5 sessions, last 180 sessions).
  Lows within ±3 % and ≥ 8 sessions apart count as the same level. The level is ignored once a close goes > 3 % below it.
  Fields: `support_level`, `support_touches`, `pct_above_support`, `support_last_touch_sessions`.
  CGPOWER → ₹785 ×4 on 2026-12-21.
- **Downtrend** (`scanner_rank.is_downtrend_watch / downtrend_zone / downtrend_signals`, TS mirror):
  - Candidate: ≥ 15 % off the high, price < EMA50 (or EMA50 < EMA220), `fundamental_score` ≥ 50, and not a Recovery name.
  - Zones: **Multiple bottoms** (≥ 2 touches, price −2..+5 % from the level, touched within 60 sessions) ·
    **At 200-DMA** (±4 % of EMA220, 25-session range ≤ 12 %, 1M ≥ −5 %) · **Basing** (range ≤ 10 %, 1M ≥ −3 %) ·
    **Still falling** (none of these, or 1M ≤ −15 %, or stage 4 = > 4 % under an EMA220 that fell > 1.5 % in 20 sessions).
  - "Bounce started" (↗) = back above EMA20.
  - UI: `DowntrendPanel.tsx`, default filter "In a buying zone". Telegram: 📉 Downtrend section.
  - Live 2026-12-21: 43 watched, 10 in a zone (CAPLIPOINT, GANDHITUBE, POLYCAB, SIRCA, INDNIPPON, ADANIPOWER, VINCOFE,
    PARACABLES, CGPOWER, JSWENERGY). 20 names are stage 4.
- **Uptrend** = the old In Trend minus the 200-DMA zone. Telegram key stays `in_trend`, so the new/dropped baseline carries over.
- **Recovery Rally**:
  - The old "3M ≥ 10 %" rule rejected stocks that bottomed 1–3 months ago, because 3 months back they were still higher.
  - New rule (`recovery_reject_reason`): 15–60 % off the 52W low, < 95 % of the high, > EMA50, ≥ EMA20 −1 %, 1M ≥ 0, ≥ 1 volume day.
  - Score: momentum term now uses 1M (25 × r1/12).
  - 2 → 10 names (SWIGGY, TRIVENI, FORTIS, GRSE, SIEMENS, DEEPAKNTR, FRACTAL, DSSL, FSL, NETWEB).
- **Turnaround**:
  - The score is ~95 % fundamentals, so 50/104 stocks were "Confirming", including stage-4 falling knives.
  - New price gate (`scanner_rank.gated_turnaround_stage`, applied in `turnaround_detector._apply_price_gate`):
    - price Falling → Confirming/Re-rating becomes Early turnaround.
    - price Confirmed + Confirming + score ≥ 65 → Re-rating underway.
  - The API now also returns `fundamental_stage`, `price_state`, `trend_3m`, `return_3m_pct`.
  - UI: 3M chart, Price and 3M columns; `*` marks a stage changed by the gate.
  - Re-rating 2 → 6 and Confirming 28 → 14 (score ≥ 60).
- **Telegram key**: a `<ul>` with one `<li><b>term</b> — description</li>` per term (`_LEGEND_COMMON` + `_COL_HELP`).
  The footer is now only the disclaimer.
- **Validation agent**: `.claude/agents/scanner-validator.md` (read-only checklist: Python↔TS parity, same list
  in UI and Telegram, tab overlaps, formula sanity on real names, edge cases, digest render, tests, UI wiring).
  Run it after every scanner change.
- The parity test now compares **every** numeric constant in scanner_rank.py against scannerRank.ts automatically.
