# 02 — Import older tradebooks — **now self-service in the app (2026-12-21)**

User: Home → Lifetime (FIFO) card → **Upload CSV** (Console → Reports → Tradebook → Equity, any range).

`POST /api/portfolio/tradebook/upload` saves the file to `backend/data/tradebooks/` (dedup by content),
then a background job (`app/services/tradebook_rebuild.run_upload_job`) runs:
validate all stored tradebooks vs live holdings (dry run) → DB backup (keeps latest 2) → import trades →
rebuild holdings snapshots + NAV → clear perf/summary caches. No restart. The card polls
`GET /tradebook/rebuild-status` and refreshes the views. If validation fails (a stock would go
negative) nothing is written and a newly uploaded file is deleted. Multi-account setups: import only.

Logic moved from `scripts/rebuild_history_from_tradebook.py` (now a thin CLI wrapper; dry run on real
data gave identical NAV) into `app/services/tradebook_rebuild.py`.

## Known limit
The rebuild needs one stored NAV row before the window; NAV rows start 2026-03-05, so a FY 2025-26 file
fixes cost basis / realized P&L / tax for pre-April positions, but does not extend the NAV chart before
March 2026 (would need seeding a base row = 100 at the first trade date + `portfolio_trusted_nav_start`).
Live upload end-to-end was not exercised by the agent (auto-mode blocked writing to the live DB); unit
tests + a real-data dry run passed. First real upload = the check.
