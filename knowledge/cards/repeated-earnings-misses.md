---
author: user
authority: primary
status: draft
topic: process
engine_ref: backend/app/services/exit_logic.py (_eval_earnings_misses), financials_quarterly.py
updated: 2026-12-25
---
# Repeated earnings misses (exit signal)

## What the engine does
- Takes year-on-year net-profit growth for each cached quarter (last up to 3 points).
- Fires a **medium** signal when growth fell across at least 2 consecutive quarters **and** the latest is negative.
- Quarters whose year-ago profit was zero or negative are skipped (growth over that base means nothing).
- Quarterly results of held stocks refresh weekly (Sunday 10:30 IST). Yahoo only gives ~6–7 quarters,
  so many stocks show the signal as unavailable.

## My rule
TODO — what I do when this fires: trim, review the thesis, wait one more quarter?

## When I don't
TODO — one-off hit (exceptional item, capex year), cyclical dip I expected.

## Twist vs the classic view
TODO

## Example
TODO
