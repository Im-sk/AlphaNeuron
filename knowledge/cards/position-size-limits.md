---
author: user
authority: primary
status: draft
topic: risk
engine_ref: backend/app/services/pie_config.py, portfolio_optimizer.py (personal override in optimizer settings)
updated: 2026-12-25
---
# How many stocks, and how big can one be

## What the engine does
- Defaults: 10 holdings, max 20% per stock, min 5% per position (`pie_config.py`).
- Both the holdings count and the max per stock are **personal settings** in the Portfolio Optimizer panel
  (count 1–200, cap 2–100%); the defaults apply only when you have not chosen your own.
- Targets are tiered: top third shares a 40% pool, middle third 35%, rest 25%, each capped at the max.
- It warns when count × cap is below 100% (cannot fully allocate).
- Research behind the defaults: practitioners run ~8–15 concentrated names; SEBI funds cap a stock at 10%;
  J.P. Morgan cites 10–20% as a common rule of thumb; half/quarter-Kelly style sizing with a hard cap.

## My rule
TODO — my number of holdings, my cap, and why they suit my situation.

## When I don't
TODO — when I let a winner run above the cap, when I hold fewer names.

## Twist vs the classic view
TODO

## Example
TODO
