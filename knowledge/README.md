# Knowledge base — playbook cards (tier 1)

Short markdown cards in **your own words**: how you actually trade, and when you bend the engine's rules.
No infrastructure needed. They are useful as a plain checklist today, and they become the seed for the
RAG layer later (see `new ideas/Knowledge_Base_RAG.md` §6 and §10).

## How it works
- One idea per card, one file per card, in `cards/`. Name: `short-topic.md` (lowercase, dashes).
- Copy `_TEMPLATE.md`. Fill **My rule** / **When I don't** / **Twist** yourself — the app never writes these.
- Each card has a short front-matter block (`author`, `authority`, `status`, `topic`, `engine_ref`).
  `author: user` + `authority: primary` means "my own rule, prefer it over book wisdom".
- `status: draft` = the engine fact is filled in but the principle is still yours to write.
  Change to `status: final` once you are happy with it.
- **What the engine does** sections restate rules that already exist in code (with the file to check),
  so a card never drifts silently: if the code changes, update the card's date.

## Priority when used later (RAG)
1. Your playbook cards  2. Your decision log  3. Engine signals  4. Classic books (contrast only)

## Starter cards (engine facts filled, your principle left blank)
| Card | Topic |
|------|-------|
| `position-size-limits.md` | holdings count and single-stock cap |
| `repeated-earnings-misses.md` | exit signal from quarterly profit growth |
| `growth-visibility-drop.md` | exit signal from falling growth visibility |
| `strong-breakout-delivery.md` | delivery-volume bump on Strong Breakout |
| `weak-rally-no-penalty.md` | why Weak Rally has no delivery penalty |

Suggested next themes (from the design doc): when you ignore weak fundamentals on a momentum name,
adding in a sideways regime, FII/DII flow vs weak fundamentals, FOMO / averaging down / cutting losers,
journaling and skipping earnings plays.

Legal note: write principles in your own words; do not paste passages from copyrighted books.
