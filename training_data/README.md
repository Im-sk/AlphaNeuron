# Test data for the filing signals

History used to check the rules behind the dots, the trend mark and the delivery line.
**No model is trained on it.** It lets us re-test without downloading anything again.

## Re-run the tests

```bash
backend/.venv/bin/python -I training_data/scripts/run_tests.py              # last 6 months
backend/.venv/bin/python -I training_data/scripts/run_tests.py --months 30  # everything
```

Takes a few seconds, uses the app's own rule functions, downloads nothing, changes nothing.

## What is saved (`data/`, about 24 MB compressed)

The full history, saved on 26 Dec 2026. The folder is not committed to git, so it exists only in this
project folder: copy it along if you move or re-clone the project.

| File | What it is | Range |
|---|---|---|
| `filings.csv.gz` | NSE corporate announcements, 666 followed stocks, routine ones included (132,793) | Jul 2024 – 26 Dec 2026 |
| `delivery.csv.gz` | Traded and delivered shares per day, from NSE's daily MTO files (338,293) | Apr 2024 – 24 Dec 2026 |
| `prices.csv.gz` | Daily close, copied from the app's database (355,596) | 2021 – 24 Dec 2026 (only some stocks before 2024) |
| `ai_readings_app_prompt.jsonl` | 172 AI good/bad readings with the app's prompt, the rule's reading and the price result | 2024 – 2026 |
| `ai_readings_first_prompt.jsonl` | 194 readings with an earlier test prompt, with price results | 2024 – 2026 |
| `order_penalty_documents.jsonl.gz` | Text of 895 order-win and penalty documents, with price results and market value | 2024 – 2026 |
| `derived/` | Worked-out results of the earlier tests (can be re-made from the files above) | 2024 – 2026 |

`scripts/save_data.py` records how these were made.

## How long to keep it

Keep up to **5 years**; older rows can be cleaned out. Nothing cleans or adds to these files
automatically: they are a fixed copy as of 26 Dec 2026. Today the only rows older than 5 years are
some 2021 prices.

## What we found

"Beat" means the stock did better than the typical stock over the same days. 50% is a coin flip.
Figures are for good news as read by the app's rules, last 12 months. The 30-month run shows the same
picture (day-1 beat quiet 54%, normal 56%, heavy 62%; falling 41% against 51% with no news).

| Test | Result | What the app does with it |
|---|---|---|
| Delivery on the day | Day-1 beat: quiet 53%, normal 56%, heavy (2x+) 62%. Order wins: 57 / 61 / 74% | The message shows delivery from a week before to a week after the filing (rising = average 1.5x or more); these figures test the reaction day only |
| Does a heavy-delivery rise last? | After a day-1 rise, days 2–5 beat: quiet 41%, heavy 43%. Order wins: 41% and 30% | Delivery is shown as "market noticed", never as a buy signal |
| Trend before the news (next 20 days) | Good news: uptrend 55%, falling 40%. No news at all: 53% and 46% | Shows 📈 uptrend / 📉 falling. The uptrend adds nothing from the news itself |
| Order size | 1%+ of market value beat on the day 65%, smaller 52% | 🟢 for an order only at 1% or more |
| AI reading alone | Good right 51%, bad right 65% | A colour needs the AI and the rules to agree |

Other checks made before this data was saved (from the same history, not re-run by the script):

- News moves the price when it is released. After the evening message there was little left
  (order wins: +1.2% on the news, 42–43% beat afterwards).
- Falling stock with good news beat about 40% over 20 days, in both 2024–25 and 2026.
- Volume, FII/DII buying, company size and the momentum score gave no consistent gain.

## Does last week's price or delivery belong in the score? (26 Dec 2026)

No. `scripts/test_week_in_score.py` replays the Breakout and Recovery rules weekly, Apr 2025 – Dec 2026
(about 3,600 and 5,100 picks). Splitting picks by the past week's price or delivery, or adding points for them
when ranking a weekly top 10, gave no result that held in both 2025 and 2026. The score is unchanged.

Also seen: Recovery picks did not beat the typical stock (46–48% over 1 and 4 weeks), and in 2026 the
top 10 by its score did worse still (38% over 4 weeks). Worth a separate look.

Not tested: the momentum composite (it needs quarterly holding history). The replay uses closing prices
and today's followed stocks, so dropped or delisted names are missing.

## Limits

- The cut-offs (order size, heavy = 2x) were chosen from this same history, so real results are
  likely weaker.
- Heavy-delivery and order-size groups are small (80–400 filings); a few points either way is noise.
- 65% of filings arrive after market hours, so "day 1" is usually the next trading day.
- NSE only. BSE-only companies are not covered.

From now on the app saves delivery, day-1 and one-week results on every filing it stores
(table `corporate_filings`), so later tests can also use its own records.
