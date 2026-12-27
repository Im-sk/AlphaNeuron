# 03 — Frontend de-duplication (remaining from the audit)

Low risk, no data changes. **Don't remove any Analyze tab / tracking view.**

## Status (2026-12-21 pass)
Almost every consumer file had uncommitted edits by the user (parallel UI work), so adoption was
skipped there. Rule: re-run `git status --short frontend` and only touch clean files.

- **`watchlistMetrics` shared hook** — ADDED `frontend/src/hooks/useWatchlistMetrics.ts`
  (`useWatchlistMetrics(queryKey, symbols, options)`; caller keeps queryKey + options so the cache is
  unchanged; `enabled` defaults to `symbols.length > 0`). NOT yet adopted, because every call site
  was dirty: TrendTemplateScanner, PositionExitPlanner (x2), NearLowScanner, CustomWatchlistPanel,
  IpoStrategyScanner, StrategyScanner, TurnaroundScanner, pages/WatchlistPage. Options differ per site
  (staleTime 60s vs 1h, refetchInterval, placeholderData), so migrate one at a time, copying options verbatim.
- **Local `fmt*` formatters** — reviewed the clean files (PortfolioFundamentalsPanel `fmt`,
  RelativeStrengthHeatmap `fmt`, EarningsThesisTracker `fmtVal`, WatchlistHoldingsTable `fmtCompact`,
  RegimeBadge, SectorRotationPanel...). None is output-identical to `lib/format.ts` (they use plain
  `toFixed` with no en-IN grouping, different units like `Cr`/`L` without the rupee sign, or conditional
  decimals), so nothing replaced. Dirty files with local formatters were not examined.
- **Hand-rolled modal overlays** — only `AlertsBell.tsx` still has a `fixed inset-0` overlay; it was
  dirty, skipped. All other modals already use `GlassModal`.
- **Popover shell** (FundScorePopover / MomentumScorePopover in `KpiPopover.tsx` / TrendScorePopover) —
  `KpiPopover.tsx` was dirty, skipped.
- Already done earlier: shared scanner parts, Home Updates card, Watchlist Compact/Full toggle.
- Not touched on purpose: Home.tsx (has its own `fmtWeightedPct/fmtSignedPct/fmtCapture`), TradebookUpload,
  RealizedPnlReport, tax-report components, api/client.ts.

Verify each step: `./node_modules/.bin/tsc -b`, `./node_modules/.bin/vite build`.
