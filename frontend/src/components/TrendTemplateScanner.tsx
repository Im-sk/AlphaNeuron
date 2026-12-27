/**
 * TrendTemplateScanner — "Trend" tab: Uptrend (entry zones, default) + Downtrend (good stocks falling
 * into buying zones) + Minervini Stage-2 +
 * near-52w-high + EMA/volume sub-tabs. Every sub-tab shows a 3M chart column.
 *
 * Backend-driven scan (OHLCV SMAs + stock_momentum RS proxy). Complements
 * StrategyScanner (0–15% of high + vol days) and NearLowScanner (recovery).
 */

import { useMemo, useState, type ReactNode } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Check, ChevronDown, ChevronUp, Crosshair, Layers, Minus, RefreshCw } from "lucide-react";
import { InfoButton, InfoBands, InfoDivider, InfoSection } from "@/components/InfoButton";
import { api } from "@/api/client";
import { fmtInr } from "@/lib/format";
import { fetchTrendTemplateScan } from "@/api/trendTemplateApi";
import { RelativeStrengthHeatmap } from "@/components/RelativeStrengthHeatmap";
import { LifecycleScatter } from "@/components/LifecycleScatter";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";
import { InTrendPanel } from "@/components/InTrendPanel";
import { DowntrendPanel } from "@/components/DowntrendPanel";
import { Sparkline } from "@/components/scanner/ScannerParts";
import { StockBadges } from "@/components/scanner/StockBadges";
import { trendStrength, trendZone } from "@/lib/scannerRank";
import type {
  CriterionKey,
  EmaState,
  ProximityBucket,
  TrendStageLabel,
  TrendTemplateMode,
  TrendTemplateResult,
  TrendTemplateScope,
} from "@/types/trendTemplate";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

const CRITERION_SHORT: { key: CriterionKey; label: string }[] = [
  { key: "price_above_150_and_200", label: "P>150>200" },
  { key: "sma150_above_sma200", label: "150>200" },
  { key: "sma200_rising_1m", label: "200 rising 1m" },
  { key: "sma50_above_150_and_200", label: "50>150/200" },
  { key: "price_above_sma50", label: "P>50" },
  { key: "price_30pct_above_52w_low", label: "+30% low" },
  { key: "within_25pct_of_52w_high", label: "≤25% high" },
  { key: "rs_rank_ge_70", label: "RS≥70" },
];

const MODE_TABS: { id: TrendTemplateMode; label: string }[] = [
  { id: "template", label: "Stage-2" },
  { id: "near-high", label: "Near 52W high" },
  { id: "ema", label: "EMA + Vol" },
];

type SortKey =
  | "symbol"
  | "criteria_passed"
  | "pct_of_high"
  | "days_since_high"
  | "relvol"
  | "stage"
  | "ema_state"
  | "close";

const STAGE_ORDER: Record<TrendStageLabel, number> = {
  "Stage 2 (template met)": 0,
  "Near-template (6-7/8)": 1,
  "Not in template": 2,
};

const EMA_ORDER: Record<EmaState, number> = {
  aligned_bull: 0,
  partial_bull: 1,
  mixed: 2,
  bearish: 3,
  insufficient: 4,
};

function stageChipClass(stage: TrendStageLabel): string {
  switch (stage) {
    case "Stage 2 (template met)":
      return "chip chip-pos";
    case "Near-template (6-7/8)":
      return "chip chip-warn";
    default:
      return "chip chip-neutral";
  }
}

function bucketLabel(b: ProximityBucket | null): string {
  switch (b) {
    case "new_52w_high":
      return "New high";
    case "within_2pct":
      return "≤2%";
    case "within_5pct":
      return "≤5%";
    case "within_25pct":
      return "≤25%";
    case "beyond_25pct":
      return ">25%";
    default:
      return "—";
  }
}

function emaLabel(s: EmaState): string {
  switch (s) {
    case "aligned_bull":
      return "Aligned";
    case "partial_bull":
      return "Partial";
    case "mixed":
      return "Mixed";
    case "bearish":
      return "Bearish";
    default:
      return "—";
  }
}

function CriteriaTicks({ row }: { row: TrendTemplateResult }) {
  return (
    <div className="flex items-center gap-0.5 justify-center" title={`${row.criteria_passed}/8`}>
      {CRITERION_SHORT.map(({ key, label }) => {
        const ok = row.criteria?.[key]?.pass === true;
        return (
          <span
            key={key}
            title={`${label}: ${ok ? "pass" : "fail"}`}
            className={`w-4 h-4 rounded-[4px] inline-flex items-center justify-center border ${
              ok
                ? "bg-pos/15 text-pos-strong dark:text-pos border-pos/30"
                : "bg-subtle text-muted/60 border-line"
            }`}
          >
            {ok ? (
              <Check size={10} strokeWidth={2.5} aria-hidden />
            ) : (
              <Minus size={9} aria-hidden />
            )}
          </span>
        );
      })}
    </div>
  );
}

export default function TrendTemplateScanner({
  alwaysOpen = false,
  onPlanTrade,
}: {
  alwaysOpen?: boolean;
  onPlanTrade?: (symbol: string) => void;
}) {
  const [expanded, setExpanded] = useState(alwaysOpen);
  const initialSub =
    typeof window !== "undefined"
      ? new URLSearchParams(window.location.search).get("sub")
      : null;
  const [mode, setMode] = useState<TrendTemplateMode>(() =>
    initialSub === "near-high" || initialSub === "ema" ? initialSub : "template"
  );
  // "Uptrend" (entry zones) is the default view, then "Downtrend"; the others are the template scan modes.
  const [view, setView] = useState<"in-trend" | "downtrend" | "scan">(() => {
    if (initialSub === "downtrend") return "downtrend";
    if (initialSub === "template" || initialSub === "near-high" || initialSub === "ema") {
      return "scan";
    }
    return "in-trend";
  });
  const scanActive = view === "scan";
  const [scope, setScope] = useState<TrendTemplateScope>("watchlist");
  const [minCriteria, setMinCriteria] = useState(7);
  const [sortKey, setSortKey] = useState<SortKey>("criteria_passed");
  const [sortAsc, setSortAsc] = useState(false);
  const [deepDiveSymbol, setDeepDiveSymbol] = useState<string | null>(null);

  const { data, isLoading, isFetching, refetch, error } = useQuery({
    queryKey: ["trend-template-scan", mode, scope, minCriteria],
    queryFn: () =>
      fetchTrendTemplateScan({
        mode,
        scope,
        min_criteria: minCriteria,
        limit: 100,
      }),
    staleTime: 1000 * 60 * 5,
    enabled: (alwaysOpen || expanded) && scanActive,
  });

  const rows = useMemo(() => data?.results ?? [], [data?.results]);
  const filteredSymbols = useMemo(() => rows.map((r) => r.symbol), [rows]);
  const filteredKey = filteredSymbols.join(",");
  const filteredSet = useMemo(
    () => new Set(filteredSymbols.map((s) => s.toUpperCase())),
    [filteredSymbols]
  );

  const metricsQ = useWatchlistMetrics(["scanner-metrics", "trend-template", filteredKey], filteredSymbols, {
    enabled: (alwaysOpen || expanded) && scanActive && filteredSymbols.length > 0,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });

  const chartMetrics = useMemo(
    () => (metricsQ.data ?? []).filter((m) => filteredSet.has(m.symbol.toUpperCase())),
    [metricsQ.data, filteredSet]
  );
  const metricBySymbol = useMemo(
    () => new Map(chartMetrics.map((m) => [m.symbol.toUpperCase(), m])),
    [chartMetrics]
  );

  const sorted = useMemo(() => {
    const copy = [...rows];
    copy.sort((a, b) => {
      let cmp = 0;
      switch (sortKey) {
        case "symbol":
          cmp = a.symbol.localeCompare(b.symbol);
          break;
        case "criteria_passed":
          cmp = a.criteria_passed - b.criteria_passed;
          break;
        case "pct_of_high":
          cmp = (a.pct_of_high ?? 0) - (b.pct_of_high ?? 0);
          break;
        case "days_since_high":
          cmp = (a.days_since_high ?? 9999) - (b.days_since_high ?? 9999);
          break;
        case "relvol":
          cmp = (a.relvol ?? 0) - (b.relvol ?? 0);
          break;
        case "stage":
          cmp = (STAGE_ORDER[a.stage] ?? 9) - (STAGE_ORDER[b.stage] ?? 9);
          break;
        case "ema_state":
          cmp = (EMA_ORDER[a.ema_state] ?? 9) - (EMA_ORDER[b.ema_state] ?? 9);
          break;
        case "close":
          cmp = (a.close ?? 0) - (b.close ?? 0);
          break;
      }
      return sortAsc ? cmp : -cmp;
    });
    return copy;
  }, [rows, sortKey, sortAsc]);

  function toggleSort(key: SortKey) {
    if (sortKey === key) setSortAsc((v) => !v);
    else {
      setSortKey(key);
      setSortAsc(key === "symbol" || key === "days_since_high");
    }
  }

  function SortTh({
    k,
    children,
    align = "center",
  }: {
    k: SortKey;
    children: ReactNode;
    align?: "left" | "center" | "right";
  }) {
    const active = sortKey === k;
    return (
      <th
        className={`${k === "symbol" ? "sticky left-0 z-20 bg-table-sticky " : ""}py-2.5 px-3 whitespace-nowrap cursor-pointer select-none hover:text-fg text-muted text-xs font-medium ${
          align === "left" ? "text-left" : align === "right" ? "text-right" : "text-center"
        }`}
        onClick={() => toggleSort(k)}
      >
        <span className="inline-flex items-center gap-1">
          {children}
          {active &&
            (sortAsc ? (
              <ChevronUp size={12} aria-hidden className="text-brand" />
            ) : (
              <ChevronDown size={12} aria-hidden className="text-brand" />
            ))}
        </span>
      </th>
    );
  }

  const matchCount = data?.match_count ?? 0;
  const loading = isLoading || isFetching;
  const subtitle = scanActive
    ? "Stage-2 template, proximity to 52W high, and EMA/volume alignment."
    : "Stocks trending at highs without a base — entry zone and trend strength.";

  const infoPopover = (
    <InfoButton width={340}>
      <InfoSection title="Minervini Stage-2 Trend Template">
        Eight SMA / 52-week / RS criteria computed from daily OHLCV. Charts the
        Stage-2 screener plus near-52w-high buckets and EMA 20/50/100/200
        alignment with relative volume.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="8 Criteria (left to right)">
        {CRITERION_SHORT.map((c) => c.label).join(" · ")}
      </InfoSection>
      <InfoDivider />
      <InfoBands
        title="Stage labels"
        bands={[
          { color: "green", range: "8/8", label: "Stage 2 (template met)" },
          { color: "amber", range: "6–7/8", label: "Near-template" },
          { color: "muted", range: "<6", label: "Not in template" },
        ]}
      />
      <InfoSection title="RS proxy">
        Uses stock_momentum rank_1y / rank_benchmark ≥ 70 (local percentile), not IBD RS.
      </InfoSection>
    </InfoButton>
  );

  // Stable height while loading — reserve table area
  const bodyMinH = 280;

  return (
    <div className={alwaysOpen ? "card-data flex flex-col gap-0 min-w-0 overflow-hidden" : "card flex flex-col gap-0 overflow-hidden"}>
      {alwaysOpen ? (
        <div className="px-4 sm:px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 border-b border-line">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
              <Layers size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-sm sm:text-base font-semibold text-fg leading-tight">Trend</h2>
                {!scanActive ? null : loading && !data ? (
                  <span className="chip chip-neutral animate-pulse">scanning…</span>
                ) : (
                  <span className="chip chip-neutral tabular-nums">
                    {matchCount} match{matchCount !== 1 ? "es" : ""}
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
            onClick={() => refetch()}
            disabled={loading}
            className="btn-ghost btn-sm rounded-full shrink-0"
            title="Re-run Trend scan"
          >
            <RefreshCw size={12} className={loading ? "animate-spin" : ""} aria-hidden />
            Refresh
          </button>
        </div>
      ) : (
        <button
          type="button"
          className="p-3 sm:p-5 text-left w-full hover:bg-hover/30 transition-colors"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3 min-w-0">
              <div className="mt-0.5 w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
                <Layers size={16} aria-hidden />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-fg text-sm">Trend</span>
                  {infoPopover}
                </div>
                <p className="mt-1 text-xs text-muted leading-relaxed truncate">
                  {subtitle}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0 mt-1">
              {loading && expanded ? (
                <span className="text-xs text-muted animate-pulse">scanning…</span>
              ) : (
                <span className="chip chip-neutral tabular-nums">
                  {matchCount} match{matchCount !== 1 ? "es" : ""}
                </span>
              )}
              {expanded ? <ChevronUp size={15} className="text-muted" /> : <ChevronDown size={15} className="text-muted" />}
            </div>
          </div>
        </button>
      )}

      {(alwaysOpen || expanded) && (
        <div className={alwaysOpen ? "" : "border-t border-line"}>
          {/* Mode tabs + controls */}
          <div className="px-4 sm:px-5 py-3 flex flex-wrap items-center gap-3 border-b border-line bg-subtle/60">
            <SegmentedControl<"in-trend" | "downtrend" | TrendTemplateMode>
              value={scanActive ? mode : view}
              onChange={(val) => {
                if (val === "in-trend" || val === "downtrend") {
                  setView(val);
                } else {
                  setMode(val);
                  setView("scan");
                }
              }}
              size="sm"
              aria-label="Trend scanner views"
              options={[
                {
                  value: "in-trend",
                  label: "Uptrend",
                  title: "Trending at highs without a base — entry zone + trend strength",
                },
                {
                  value: "downtrend",
                  label: "Downtrend",
                  title: "Good-quality stocks that are falling — flagged at buying zones (multiple bottoms, 200-DMA, basing)",
                },
                ...MODE_TABS.map(
                  (t): SegmentedOption<"in-trend" | "downtrend" | TrendTemplateMode> => ({
                    value: t.id,
                    label: t.label,
                  })
                ),
              ]}
            />

            {scanActive && mode === "template" && (
              <div className="flex items-center gap-2">
                <span className="text-xs text-muted">Min criteria</span>
                <input
                  type="number"
                  min={0}
                  max={8}
                  step={1}
                  value={minCriteria}
                  onChange={(e) => setMinCriteria(Math.max(0, Math.min(8, Number(e.target.value) || 0)))}
                  className="w-12 text-xs text-center rounded-md px-1 py-0.5 bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand"
                />
                <span className="text-xs text-muted">/ 8</span>
              </div>
            )}

            {scanActive && (
            <div className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5">
              {(["watchlist", "all"] as TrendTemplateScope[]).map((s) => {
                const active = scope === s;
                return (
                  <button
                    key={s}
                    type="button"
                    onClick={() => setScope(s)}
                    aria-pressed={active}
                    className={`text-xs font-medium px-3 py-1.5 min-h-[36px] sm:min-h-0 sm:py-1 rounded-full transition-colors ${
                      active
                        ? "bg-brand text-on-brand"
                        : "text-muted hover:text-fg"
                    }`}
                  >
                    {s === "all" ? "All OHLCV" : "Watchlist"}
                  </button>
                );
              })}
            </div>
            )}

            {!alwaysOpen && (
              <button
                type="button"
                onClick={() => refetch()}
                className="ml-auto btn-ghost btn-sm rounded-full"
                disabled={loading}
              >
                <RefreshCw size={12} className={loading ? "animate-spin" : ""} aria-hidden />
                Refresh
              </button>
            )}
          </div>

          {view === "in-trend" ? (
            <div key="in-trend" className="glass-tab-enter">
              <InTrendPanel onPlanTrade={onPlanTrade} onSelectSymbol={setDeepDiveSymbol} />
            </div>
          ) : view === "downtrend" ? (
            <div key="downtrend" className="glass-tab-enter">
              <DowntrendPanel onPlanTrade={onPlanTrade} onSelectSymbol={setDeepDiveSymbol} />
            </div>
          ) : (
          <div key={`scan-${mode}`} className="glass-tab-enter">
          {/* Calm muted 1-line criteria hint */}
          <div className="px-4 sm:px-5 py-2 border-b border-line/50 text-[11px] text-muted truncate">
            Criteria (L→R): {CRITERION_SHORT.map((c) => c.label).join(" · ")}
          </div>

          {/* Results — fixed min height while loading */}
          <div style={{ minHeight: bodyMinH }}>
            {error ? (
              <div className="px-5 py-8 text-center text-sm text-neg-strong dark:text-neg">
                {(error as Error).message || "Scan failed"}
              </div>
            ) : loading && !data ? (
              <div className="px-5 py-8 text-center text-muted text-sm animate-pulse">
                Scanning OHLCV for Stage-2 / near-high / EMA…
              </div>
            ) : sorted.length === 0 ? (
              <div className="px-5 py-8 text-center">
                <div className="text-muted text-sm">No matches with current filters.</div>
                <div className="text-muted text-xs mt-1">
                  Try lowering min criteria, switching mode, or using All OHLCV scope.
                </div>
              </div>
            ) : (
              <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
                <table className="w-full min-w-[1040px] text-sm">
                  <thead className="sticky top-0 z-10 bg-table-sticky">
                    <tr className="border-b border-line">
                      <th className="py-2.5 px-3 text-center text-muted text-xs font-medium w-8 whitespace-nowrap">#</th>
                      <SortTh k="symbol" align="left">
                        Stock
                      </SortTh>
                      <SortTh k="close" align="right">Price</SortTh>
                      <th className="py-2.5 px-3 text-center text-muted text-xs font-medium w-[130px] whitespace-nowrap">
                        3M chart
                      </th>
                      <SortTh k="criteria_passed">n/8</SortTh>
                      <th className="py-2.5 px-3 text-center text-muted text-xs font-medium whitespace-nowrap">
                        Criteria
                      </th>
                      <SortTh k="stage">Stage</SortTh>
                      <th className="py-2.5 px-3 text-center text-muted text-xs font-medium whitespace-nowrap" title="Entry zone (same rules as Trend → Uptrend)">
                        Zone
                      </th>
                      <th className="py-2.5 px-3 text-center text-muted text-xs font-medium whitespace-nowrap" title="Trend strength 0–100: 3M 30 · 6M 20 · vs NIFTY 20 · EMA alignment 15 · near high 15">
                        Strength
                      </th>
                      <SortTh k="pct_of_high">% of high</SortTh>
                      <th className="py-2.5 px-3 text-center text-muted text-xs font-medium whitespace-nowrap">
                        Bucket
                      </th>
                      <SortTh k="days_since_high">Days@high</SortTh>
                      <SortTh k="ema_state">EMA</SortTh>
                      <SortTh k="relvol">RelVol</SortTh>
                      {onPlanTrade ? <th className="py-2.5 px-3 text-right font-medium bg-table-sticky" aria-label="Plan" /> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {sorted.map((r, i) => (
                      <tr key={r.symbol} className="border-b border-line/50 tr-hover group">
                        <td className="py-2.5 px-3 text-center text-muted text-xs tabular-nums">{i + 1}</td>
                        <td className="sticky left-0 z-[5] bg-table-sticky group-hover:bg-subtle transition-colors py-2.5 px-3 text-left font-semibold text-sm text-fg min-w-[120px]">
                          {r.symbol}
                          <StockBadges m={metricBySymbol.get(r.symbol.toUpperCase())} className="ml-1.5" />
                        </td>
                        <td className="py-2.5 px-3 text-right tabular-nums text-sm font-semibold text-fg whitespace-nowrap">
                          {r.close != null ? fmtInr(r.close) : "—"}
                        </td>
                        <td className="py-2.5 px-3 text-center">
                          <div className="flex justify-center">
                            <Sparkline points={metricBySymbol.get(r.symbol.toUpperCase())?.trend_3m ?? []} />
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-sm font-semibold text-fg">
                          {r.criteria_passed}/{r.criteria_total}
                        </td>
                        <td className="py-2.5 px-3">
                          <CriteriaTicks row={r} />
                        </td>
                        <td className="py-2.5 px-3 text-center whitespace-nowrap">
                          <span className={stageChipClass(r.stage)}>
                            {r.criteria_passed >= 8
                              ? "Stage 2"
                              : r.criteria_passed >= 6
                                ? "Near"
                                : "Out"}
                          </span>
                        </td>
                        {(() => {
                          const mm = metricBySymbol.get(r.symbol.toUpperCase());
                          const z = mm ? trendZone(mm) : null;
                          const st = mm ? trendStrength(mm) : null;
                          return (
                            <>
                              <td className="py-2.5 px-3 text-center text-xs whitespace-nowrap text-fg/85">{z ?? "—"}</td>
                              <td
                                className={`py-2.5 px-3 text-center tabular-nums text-xs font-semibold ${
                                  st == null ? "text-muted" : st >= 70 ? "text-pos-strong dark:text-pos" : st >= 50 ? "text-fg" : "text-muted"
                                }`}
                              >
                                {st == null ? "—" : st.toFixed(0)}
                              </td>
                            </>
                          );
                        })()}
                        <td className="py-2.5 px-3 text-center tabular-nums text-xs text-fg">
                          {r.pct_of_high != null ? `${r.pct_of_high.toFixed(1)}%` : "—"}
                        </td>
                        <td className="py-2.5 px-3 text-center text-xs text-muted whitespace-nowrap">
                          {bucketLabel(r.proximity_bucket)}
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-xs text-muted">
                          {r.days_since_high != null ? r.days_since_high : "—"}
                        </td>
                        <td className="py-2.5 px-3 text-center text-xs text-fg whitespace-nowrap">
                          {emaLabel(r.ema_state)}
                        </td>
                        <td className="py-2.5 px-3 text-center tabular-nums text-xs text-muted">
                          {r.relvol != null ? r.relvol.toFixed(2) : "—"}
                        </td>
                        {onPlanTrade ? (
                          <td className="py-2.5 px-3 text-right whitespace-nowrap">
                            <button
                              type="button"
                              onClick={() => onPlanTrade(r.symbol)}
                              className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2 py-0.5 text-[11px] font-medium text-muted hover:text-brand hover:border-brand/40 transition-colors"
                              title={`Plan ${r.symbol} trade in Exit Planner`}
                            >
                              <Crosshair size={11} aria-hidden />
                              Plan
                            </button>
                          </td>
                        ) : null}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {!error &&
            sorted.length > 0 &&
            (chartMetrics.length > 0 || metricsQ.isLoading || metricsQ.isFetching) && (
              <div className="border-t border-line p-4 sm:p-5 space-y-5">
                {chartMetrics.length === 0 ? (
                  <p className="text-xs text-muted animate-pulse">
                    Loading relative strength &amp; lifecycle map for filtered matches…
                  </p>
                ) : (
                  <>
                    <RelativeStrengthHeatmap
                      metrics={chartMetrics}
                      groupBySector={false}
                      allowSectorToggle={false}
                      embedded
                      title="Trend Template relative strength"
                      subtitle={`Ranked strongest to weakest across the ${chartMetrics.length} filtered match${chartMetrics.length !== 1 ? "es" : ""} · click any stock for deep dive`}
                      onSelectSymbol={setDeepDiveSymbol}
                    />
                    <div className="border-t border-line pt-5">
                      <LifecycleScatter
                        metrics={chartMetrics}
                        embedded
                        height={340}
                        title="Trend Template lifecycle map"
                        subtitle="Expectations vs acceleration — each dot is a filtered match from this scanner"
                        onSelectSymbol={setDeepDiveSymbol}
                      />
                    </div>
                  </>
                )}
              </div>
            )}

          <div className="px-5 py-2.5 border-t border-line/60 text-[11px] sm:text-[10px] text-muted flex flex-wrap gap-x-3 gap-y-1">
            <span>
              Eval {data?.evaluated ?? "—"} / univ {data?.universe_count ?? "—"}
              {data?.meta?.elapsed_ms != null ? ` · ${data.meta.elapsed_ms}ms` : ""}
            </span>
            <span>DMA = SMA · RS = local rank_1y/rank_benchmark ≥ 70 · Not investment advice.</span>
          </div>
          </div>
          )}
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
