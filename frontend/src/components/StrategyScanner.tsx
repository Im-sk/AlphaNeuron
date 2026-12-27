/**
 * StrategyScanner — "Breakout" strategy scanner
 *
 * Pivot-based breakout scan (2026-12-21 rework; rules in lib/scannerRank.ts, mirrored in
 * backend scanner_rank.py so the Telegram digest lists the same names).
 * Pivot = highest close of the prior year excluding the last 2 weeks.
 *
 * Default filter (= isBreakoutCandidate)
 *   - price vs pivot          −5 % … +8 %  (just under the old high, or just broken above it)
 *   - high_vol_days_30d       ≥ 2
 *   - strict trend            EMA50 > EMA220, price > EMA50, 1M return ≥ 0
 * Stage: Breaking out / At pivot / Near pivot (real base only). Trend continuation names
 * ("New high (trend)", "Above pivot") are listed in Trend → Uptrend instead.
 * Stop-loss displayed as the EMA 220 price level. Condition badges on the name (StockBadges):
 * Extended (> 15 % over EMA50 or > 40 % over EMA220), Buy zone, Consolidating, and for falling quality
 * stocks Multiple bottoms / At 200-DMA (see Trend → Downtrend).
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { InfoButton, InfoBands, InfoDivider, InfoSection } from "@/components/InfoButton";
import { ScanLine, ChevronDown, ChevronUp, Crosshair, ExternalLink, RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import { fmtInr } from "@/lib/format";
import type { WatchlistMetric } from "@/types/api";
import { Sparkline, DistBar, StopRiskBar } from "@/components/scanner/ScannerParts";
import { StockBadges } from "@/components/scanner/StockBadges";
import { RelativeStrengthHeatmap } from "@/components/RelativeStrengthHeatmap";
import { LifecycleScatter } from "@/components/LifecycleScatter";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";
import {
  BREAKOUT_MIN_VOL_DAYS,
  BREAKOUT_PIVOT_MAX,
  BREAKOUT_PIVOT_MIN,
  breakoutScore,
  breakoutStage,
  breakoutTier,
  isExtended,
  isUptrend,
  pctAboveEma50,
} from "@/lib/scannerRank";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

// ── Config ────────────────────────────────────────────────────────────────────

const HIGH_VOL_MIN = BREAKOUT_MIN_VOL_DAYS; // minimum high-volume days in last 30 sessions

const STAGE_TONE: Record<string, string> = {
  "Breaking out": "bg-pos/15 text-pos-strong dark:text-pos",
  "Above pivot": "bg-brand/15 text-brand",
  "At pivot": "bg-emerald-500/15 text-emerald-700 dark:text-lime-400",
  "Near pivot": "bg-subtle text-fg/80",
  "New high (trend)": "bg-subtle text-muted",
};

function ResultRow({
  m,
  rank,
  onPlanTrade,
}: {
  m: WatchlistMetric;
  rank: number;
  onPlanTrade?: (symbol: string) => void;
}) {
  const dist = m.distance_from_52w_high ?? 0;
  const hasStopLoss = m.ema_220_price != null;

  return (
    <tr className="border-b border-line/50 tr-hover group">
      <td className="py-2.5 px-3 text-center text-muted text-xs tabular-nums w-8">{rank}</td>
      <td className="sticky left-0 z-[5] bg-table-sticky group-hover:bg-subtle transition-colors py-2.5 px-3 min-w-[140px] text-left">
        <div className="font-semibold text-sm text-fg leading-tight">
          {m.symbol}
          <StockBadges m={m} className="ml-1.5" />
        </div>
        {m.display_name && (
          <div className="text-xs text-muted truncate max-w-[160px]" title={m.display_name}>
            {m.display_name}
          </div>
        )}
      </td>
      <td className="py-2.5 px-3 tabular-nums text-sm font-semibold text-fg text-right whitespace-nowrap">
        {m.last_price != null ? fmtInr(m.last_price) : "—"}
      </td>
      <td className="py-2.5 px-3 w-[130px] text-center">
        <div className="flex justify-center">
          <Sparkline points={m.trend_3m ?? []} />
        </div>
      </td>
      <td className="py-2.5 px-3 whitespace-nowrap text-center">
        {(() => {
          const stage = breakoutStage(m);
          const pv = m.pct_vs_pivot;
          return stage ? (
            <div className="inline-flex flex-col items-center gap-0.5">
              <span
                className={`text-[11px] font-medium px-1.5 py-0.5 rounded ${STAGE_TONE[stage] ?? ""}`}
                title={
                  stage === "New high (trend)"
                    ? "Making new highs without a real base (pivot < 15 sessions old or < 5% pullback)"
                    : `Pivot set ${m.pivot_age_sessions ?? "?"} sessions ago · base depth ${m.pivot_base_depth_pct?.toFixed(0) ?? "?"}%`
                }
              >
                {stage}
              </span>
              {pv != null && (
                <span className="text-[11px] sm:text-[10px] text-muted tabular-nums">
                  {pv > 0 ? "+" : ""}
                  {pv.toFixed(1)}% vs pivot
                </span>
              )}
            </div>
          ) : (
            <span className="text-muted text-xs">—</span>
          );
        })()}
      </td>
      <td className="py-2.5 px-3 whitespace-nowrap text-center">
        <div className="inline-flex flex-col items-center">
          <DistBar dist={dist} />
          <div className="text-[11px] sm:text-[10px] text-muted mt-0.5">
            {m.prior_52w_high_completed != null ? `52W high ≈ ${fmtInr(m.prior_52w_high_completed)}` : ""}
          </div>
        </div>
      </td>
      <td className="py-2.5 px-3 whitespace-nowrap text-right tabular-nums align-middle">
        {hasStopLoss ? (
          <div className="inline-flex flex-col items-end text-right">
            <span className="text-sm font-semibold tabular-nums text-warn-strong dark:text-amber-400">
              {fmtInr(m.ema_220_price!)}
            </span>
            {m.last_price != null && (
              <div className="text-[11px] sm:text-[10px] text-muted">
                {(((m.last_price - m.ema_220_price!) / m.last_price) * 100).toFixed(1)}% below CMP
              </div>
            )}
          </div>
        ) : (
          <span className="text-muted text-xs">
            {m.last_price != null && m.return_1y_pct != null
              ? "~Need 220d history"
              : "—"}
          </span>
        )}
      </td>
      <td className="py-2.5 px-3 whitespace-nowrap text-center">
        {hasStopLoss && m.last_price != null ? (
          <div className="flex justify-center">
            <StopRiskBar cmp={m.last_price} stop={m.ema_220_price!} />
          </div>
        ) : (
          <span className="text-muted text-xs">—</span>
        )}
      </td>
      <td className="py-2.5 px-3 text-right tabular-nums whitespace-nowrap">
        {m.high_vol_days_30d != null ? (
          <div className="flex items-center justify-end gap-1">
            <span
              className={`text-sm font-semibold tabular-nums ${
                m.high_vol_days_30d >= 5
                  ? "text-pos-strong dark:text-pos"
                  : m.high_vol_days_30d >= 3
                    ? "text-emerald-700 dark:text-lime-400"
                    : "text-muted"
              }`}
            >
              {m.high_vol_days_30d}
            </span>
            <span className="text-[11px] sm:text-[10px] text-muted">days</span>
          </div>
        ) : (
          <span className="text-muted text-xs">—</span>
        )}
      </td>
      <td className="py-2.5 px-3 text-right tabular-nums text-sm font-semibold text-fg" title="Breakout score (0–100)">
        {breakoutScore(m).toFixed(0)}
      </td>
      <td className="py-2.5 px-3 text-right whitespace-nowrap">
        <div className="inline-flex items-center gap-2">
          {onPlanTrade ? (
            <button
              type="button"
              onClick={() => onPlanTrade(m.symbol)}
              className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2 py-0.5 text-[11px] font-medium text-muted hover:text-brand hover:border-brand/40 transition-colors"
              title={`Plan ${m.symbol} trade in Exit Planner`}
            >
              <Crosshair size={11} aria-hidden />
              Plan
            </button>
          ) : null}
          <a
            href={`https://www.tradingview.com/chart/?symbol=NSE%3A${encodeURIComponent(m.symbol)}`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex text-brand opacity-60 hover:opacity-100 transition-opacity"
            title="Open on TradingView"
          >
            <ExternalLink size={13} />
          </a>
        </div>
      </td>
    </tr>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

export function StrategyScanner({
  alwaysOpen = false,
  onPlanTrade,
}: {
  alwaysOpen?: boolean;
  onPlanTrade?: (symbol: string) => void;
}) {
  const [expanded, setExpanded] = useState(alwaysOpen);
  const [pivotMin, setPivotMin] = useState(BREAKOUT_PIVOT_MIN);
  const [pivotMax, setPivotMax] = useState(BREAKOUT_PIVOT_MAX);
  const [minVolDays, setMinVolDays] = useState(HIGH_VOL_MIN);
  const [requireEmaUptrend, setRequireEmaUptrend] = useState(true);
  const [deepDiveSymbol, setDeepDiveSymbol] = useState<string | null>(null);

  // Fetch all watchlist items across all lists (listId omitted = all lists)
  const itemsQ = useQuery({
    queryKey: ["scanner-watchlist-items"],
    queryFn: () => api.watchlist(),
    staleTime: 5 * 60 * 1000,
  });

  const symbols = itemsQ.data?.map((i) => i.symbol) ?? [];
  const uniqueSymbols = [...new Set(symbols)];

  const metricsQ = useWatchlistMetrics(["scanner-metrics", uniqueSymbols.join(",")], uniqueSymbols, {
    // Serve stale DB data on open — data is kept fresh by the 15-min scheduler.
    // User clicks Refresh to explicitly pull latest.
    staleTime: 60 * 60 * 1000,
    enabled: uniqueSymbols.length > 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });

  const allMetrics: WatchlistMetric[] = metricsQ.data ?? [];

  const results = allMetrics
    .filter((m) => {
      // Defaults reproduce isBreakoutCandidate() (same rules as the Telegram digest).
      const pv = m.pct_vs_pivot;
      if (pv == null || pv < pivotMin || pv > pivotMax) return false;
      if (m.high_vol_days_30d == null || m.high_vol_days_30d < minVolDays) return false;
      if (requireEmaUptrend) {
        if (!isUptrend(m)) return false;
        if (m.last_price == null || m.ema_50_price == null || m.last_price <= m.ema_50_price) return false;
        if (m.return_1m_pct == null || m.return_1m_pct < 0) return false;
      }
      // Real base setups only — trend continuation names live in Trend → Uptrend.
      if (breakoutTier(m) !== 0) return false;
      return true;
    })
    // Real base setups first, then trend names; by score (pivot zone, base, volume, momentum) within.
    .sort(
      (a, b) =>
        breakoutTier(a) - breakoutTier(b) ||
        breakoutScore(b) - breakoutScore(a) ||
        a.symbol.localeCompare(b.symbol),
    );

  const loading = itemsQ.isLoading || metricsQ.isLoading;
  const refreshing = itemsQ.isFetching || metricsQ.isFetching;

  const subtitle = `Stocks ${Math.abs(pivotMin)}% under to ${pivotMax}% above their pivot (prior-year high excl. last 2 weeks), rising and above EMA 50 — stop-loss at EMA 220.`;

  const infoPopover = (
    <InfoButton width={320}>
      <InfoSection title="Breakout">
        Finds stocks sitting just under, or just breaking above, their pivot — the highest close of the prior year excluding the last 2 weeks — while still rising. Falling stocks that happen to be near an old high are excluded.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Entry criteria">
        Price −5% to +8% vs pivot, at least 2 high-volume days (≥1.5× avg) in 30 sessions, EMA 50 above EMA 220, price above EMA 50 and a non-negative 1-month return.
      </InfoSection>
      <InfoSection title="Stage">
        Breaking out = crossed the pivot within 5 days after a real base (pivot ≥ 15 sessions old, ≥ 5% pullback). At / Near pivot = 0–2% / 2–5% under it. New high (trend) = making new highs without a base.
      </InfoSection>
      <InfoSection title="Stop-loss">
        EMA 220 shown as reference stop level. Risk = distance from current price to EMA 220.
      </InfoSection>
      <InfoBands
        title="How to use"
        bands={[
          { color: "green", range: "Breaking out", label: "Crossed the pivot after a base — confirm with volume" },
          { color: "brand", range: "At / Near pivot", label: "Just under the old high — watch for a volume push through it" },
          { color: "amber", range: "New high (trend)", label: "Already trending — buy pullbacks, not breakouts" },
        ]}
      />
    </InfoButton>
  );

  function handleRefresh() {
    itemsQ.refetch();
    if (uniqueSymbols.length > 0) metricsQ.refetch();
  }

  return (
    <div className={alwaysOpen ? "card-data flex flex-col gap-0 min-w-0 overflow-hidden" : "card flex flex-col gap-0 overflow-hidden"}>
      {/* Header: compact section header in alwaysOpen mode, collapsible tile otherwise */}
      {alwaysOpen ? (
        <div className="px-4 sm:px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 border-b border-line">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
              <ScanLine size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-sm sm:text-base font-semibold text-fg leading-tight">Breakout</h2>
                {loading ? (
                  <span className="chip chip-neutral animate-pulse">scanning…</span>
                ) : (
                  <span className="chip chip-neutral tabular-nums">
                    {results.length} match{results.length !== 1 ? "es" : ""}
                  </span>
                )}
                {infoPopover}
              </div>
              <p className="mt-0.5 text-xs text-muted leading-relaxed truncate">
                {subtitle}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleRefresh}
            disabled={refreshing}
            className="btn-ghost btn-sm rounded-full shrink-0"
            title="Refresh Breakout scan"
          >
            <RefreshCw size={12} className={refreshing ? "animate-spin" : ""} aria-hidden />
            Refresh
          </button>
        </div>
      ) : (
        <button
          type="button"
          className="p-3 sm:p-5 text-left w-full hover:bg-hover/30 transition-colors"
          onClick={() => setExpanded((v) => !v)}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3 min-w-0">
              <div className="mt-0.5 w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
                <ScanLine size={16} aria-hidden />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-fg text-sm">Breakout</span>
                  {infoPopover}
                </div>
                <p className="mt-1 text-xs text-muted leading-relaxed truncate">
                  {subtitle}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0 mt-1">
              {loading ? (
                <span className="text-xs text-muted animate-pulse">scanning…</span>
              ) : (
                <span className="chip chip-neutral tabular-nums">
                  {results.length} match{results.length !== 1 ? "es" : ""}
                </span>
              )}
              {expanded ? <ChevronUp size={15} className="text-muted" /> : <ChevronDown size={15} className="text-muted" />}
            </div>
          </div>
        </button>
      )}

      {/* Expanded scanner */}
      {expanded && (
        <div className={alwaysOpen ? "" : "border-t border-line"}>
          {/* Filter controls */}
          <div className="px-4 sm:px-5 py-3 flex flex-wrap items-center gap-2.5 sm:gap-4 border-b border-line bg-subtle/60">
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted">vs pivot</span>
              <div className="flex items-center gap-1">
                <input
                  type="number"
                  min={-20}
                  max={0}
                  step={1}
                  value={pivotMin}
                  onChange={(e) => setPivotMin(Math.max(-20, Math.min(0, Number(e.target.value))))}
                  className="w-12 text-xs text-center rounded-md px-1 py-0.5 bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand"
                />
                <span className="text-muted text-xs">% to +</span>
                <input
                  type="number"
                  min={0}
                  max={30}
                  step={1}
                  value={pivotMax}
                  onChange={(e) => setPivotMax(Math.max(0, Math.min(30, Number(e.target.value))))}
                  className="w-12 text-xs text-center rounded-md px-1 py-0.5 bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand"
                />
                <span className="text-muted text-xs">%</span>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted">High-vol days ≥</span>
              <input
                type="number"
                min={1}
                max={20}
                step={1}
                value={minVolDays}
                onChange={(e) => setMinVolDays(Math.max(1, Number(e.target.value)))}
                className="w-12 text-xs text-center rounded-md px-1 py-0.5 bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand"
              />
              <span className="text-xs text-muted">in last 30 sessions (1.5× avg)</span>
            </div>
            <button
              type="button"
              onClick={() => setRequireEmaUptrend((v) => !v)}
              aria-pressed={requireEmaUptrend}
              className={`inline-flex items-center gap-1.5 text-xs font-medium px-3 py-2 min-h-[40px] sm:min-h-0 sm:py-1 rounded-full border transition-colors ${
                requireEmaUptrend
                  ? "bg-brand text-on-brand border-brand"
                  : "bg-card dark:bg-subtle text-muted border-line hover:text-fg hover:border-line-strong"
              }`}
            >
              Rising trend (EMA 50 &gt; 220, above EMA 50, 1M ≥ 0)
            </button>
          </div>

          {/* Results */}
          {loading ? (
            <div className="px-5 py-8 text-center text-muted text-sm">
              Scanning all watchlists…
            </div>
          ) : results.length === 0 ? (
            <div className="px-5 py-8 text-center">
              <div className="text-muted text-sm">No matches with current filters.</div>
              <div className="text-muted text-xs mt-1">
                Try widening the pivot range or reducing the min high-volume days.
              </div>
            </div>
          ) : (
            <>
              <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
                <table className="w-full min-w-[860px] text-sm">
                  <thead className="sticky top-0 z-10 bg-table-sticky">
                    <tr className="border-b border-line text-muted text-xs">
                      <th className="py-2.5 px-3 text-center font-medium w-8 whitespace-nowrap">#</th>
                      <th className="sticky left-0 z-20 bg-table-sticky py-2.5 px-3 text-left font-medium min-w-[140px] whitespace-nowrap">Stock</th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">Price</th>
                      <th className="py-2.5 px-3 text-center font-medium w-[130px] whitespace-nowrap">3M chart</th>
                      <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap" title="Pivot = highest close of the prior year excluding the last 2 weeks">
                        Stage
                      </th>
                      <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap">
                        % below 52W high
                      </th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">
                        EMA 220 stop-loss
                      </th>
                      <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap">
                        Stop-loss risk
                      </th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">
                        Vol days (30d)
                      </th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap" title="0–100: pivot zone, base quality, today's volume, volume days, 1M momentum, not stretched">
                        Score
                      </th>
                      <th className="py-2.5 px-3 w-8 text-center font-medium" aria-label="Link" />
                    </tr>
                  </thead>
                  <tbody>
                    {results.map((m, i) => (
                      <ResultRow key={m.symbol} m={m} rank={i + 1} onPlanTrade={onPlanTrade} />
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="border-t border-line p-4 sm:p-5 space-y-5">
                <RelativeStrengthHeatmap
                  metrics={results}
                  groupBySector={false}
                  allowSectorToggle={false}
                  embedded
                  title="Breakout relative strength"
                  subtitle={`Ranked strongest to weakest across the ${results.length} filtered match${results.length !== 1 ? "es" : ""} · click any stock for deep dive`}
                  onSelectSymbol={setDeepDiveSymbol}
                />
                <div className="border-t border-line pt-5">
                  <LifecycleScatter
                    metrics={results}
                    embedded
                    height={340}
                    title="Breakout lifecycle map"
                    subtitle="Expectations vs acceleration — each dot is a filtered match from this scanner"
                    onSelectSymbol={setDeepDiveSymbol}
                  />
                </div>
              </div>
            </>
          )}

          {/* Footer note */}
          <div className="px-5 py-2.5 border-t border-line/60 text-[11px] sm:text-[10px] text-muted">
            Universe: all stocks in all your watchlists · High-vol days = sessions where volume &gt; 1.5× 3M avg · Stop-loss = EMA 220 price level · Not investment advice.
          </div>
        </div>
      )}

      <StockDeepDiveModal
        symbol={deepDiveSymbol ?? ""}
        open={deepDiveSymbol !== null}
        onClose={() => setDeepDiveSymbol(null)}
      />
    </div>
  );
}
