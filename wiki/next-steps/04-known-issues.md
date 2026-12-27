# 04 — Known small issues

## Fixed (2026-12-21)
- **`test_signal_timeline.py::test_timeline_points_and_flips`** — the TEST was wrong. It hard-coded
  `now = 2026-09-30`, but `get_signal_timeline` filters with a rolling cutoff from the real clock
  (`days=30`), so once the calendar passed ~Oct 30 every row fell outside the window. Test now uses
  today (12:00 UTC) as `now`. Code was correct.
- **`tsc -b` errors** — now 0 (forced rebuild). The doc said 11; the earlier 6 were already fixed by
  concurrent work.
- **`app/routers/market.py`** unused `get_breaker` import removed.

## Investigated, no code bug
- **Home "Since yesterday" Oct 6 → Dec 18** — `get_daily_delta` already compares each symbol's latest
  two distinct trading days and returns real `prev_date`/`date` (the UI shows them). Cause was data:
  `momentum_score_history` has no rows between 2026-10-06 and 2026-12-18 (backend wasn't running or
  snapshotting). Rows exist again for 12-18, 12-20, 12-21. Optional UI idea (needs Home/DailyDeltaPanel,
  not touched): label "Since <prev_date>" instead of "Since yesterday" when the gap is > 1 trading day.

## Left alone / not fixed
- Other pyflakes warnings (unused imports/locals in fundamentals.py, growth_pillars.py,
  portfolio_optimizer.py, ohlcv_backfill.py, symbol_cleanup.py, etc.) — cosmetic; left because
  imports may be re-exports/monkeypatch targets and the user asked not to delete unfamiliar names.
  Re-run `.venv/bin/python -m pyflakes app`.
- **NSE shareholding filings 404s** (`official_filings.py`) — network blocks NSE on this machine.
- **yfinance 404 noise** for delisted BSE symbols — harmless.
- **Not done on purpose:** `scoring_config.py`, `timeutil.py`, Kite sync cadence (1 min, market hours).
