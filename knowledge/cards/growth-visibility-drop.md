---
author: user
authority: primary
status: draft
topic: risk
engine_ref: backend/app/services/exit_logic.py (structural_growth_deterioration)
updated: 2026-12-25
---
# Growth visibility falling (exit signal)

## What the engine does
- Uses the growth-visibility score history for a holding (needs enough snapshots after the latest scoring recalibration).
- Triggers when it dropped 8+ points oldest-to-newest (or first-half vs last-half average), together with
  non-positive current sales/profit growth, or both growth rates below 2%.
- High severity when the drop is 15+ points or growth is −5% or worse; otherwise medium.

## My rule
TODO

## When I don't
TODO

## Twist vs the classic view
TODO

## Example
TODO
