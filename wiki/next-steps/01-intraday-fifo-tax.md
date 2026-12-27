# 01 — Intraday trades in the FIFO engine — **FIXED 2026-12-21**, awaiting user verification

## What changed
`tradebook.match_fifo` now groups trades per (account, symbol, day):
- The day's buys become ONE lot at the day's average price (same as Kite avg cost / NAV rebuild).
- That day's sells consume the same-day lot first → `LotMatch.intraday` (buy_date == sell_date).
  Intraday qty = min(day buy, day sell); trade order within the day doesn't matter.
- Only the remaining sell qty consumes older delivery lots (FIFO); unsold same-day buys stay open.

Consumers: tax report term `INTRADAY` (excluded from STCG/LTCG set-off and estimated tax;
`summary.intraday_total` + `intraday_note`, `applicable_rate: null`), realized-P&L term `intraday`
(`intraday_count`, `intraday_pnl`), tradebook summary unchanged shape.

## Result on real data (2026-12-21)
- Open-lot quantities = live holdings for every symbol except ACUTAAS (pre-file shares → task 02).
- open_lots_cost ₹5.20L (Kite ₹5.52L; gap = pre-file positions), XIRR 301% → 83%.
- FY 2026-27: STCG −₹22,576, Intraday −₹28,782, LTCG 0. Lifetime realized −₹51,358.
- 32 sells remain unmatched = sells of shares bought before 2026-04-01 (tradebook starts there).
  Uploading the FY 2025-26 tradebook (task 02) gives them a cost basis.

## Verification (no agent input needed)
User uploads Console → Reports → Tax P&L (Equity, XLSX/CSV) via Tax report panel → "Upload Tax P&L".
`app/services/tax_statement.py` parses Intraday/Short/Long term profit by label (stdlib XLSX reader,
no openpyxl), stores `backend/data/tax_statements/<FY>.json` (git-ignored), and
`GET /api/tax-report/reconcile?fy=` shows Console vs App per head (±₹1). If it differs: likely the
pre-file sells (do task 02 first), a missing corporate action, or Console's statement format changed
(check `matched_labels` in the stored JSON). Tests: `tests/test_tax_report.py` (5 same-day cases),
`tests/test_tax_statement.py`.
