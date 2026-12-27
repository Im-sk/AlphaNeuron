/**
 * RelativeStrengthHeatmap — Flagship ranked green → orange → red heatmap.
 * Apple HIG Two-Layer Neutral Monochrome standard with WCAG AA >= 4.5:1 tile contrast.
 */

import { useEffect, useMemo, useState } from "react";
import clsx from "clsx";
import type { WatchlistMetric } from "@/types/api";

export type HeatmapMetricKey =
  | "momentum_score"
  | "rank_1m"
  | "rank_3m"
  | "rank_6m"
  | "rank_1y"
  | "nms";

const METRIC_OPTIONS: { key: HeatmapMetricKey; label: string }[] = [
  { key: "momentum_score", label: "Momentum" },
  { key: "rank_1m", label: "1M rank" },
  { key: "rank_3m", label: "3M rank" },
  { key: "rank_6m", label: "6M rank" },
  { key: "rank_1y", label: "1Y rank" },
  { key: "nms", label: "NMS" },
];

type MetricWithSector = WatchlistMetric & { sector?: string | null };

function readValue(m: WatchlistMetric, key: HeatmapMetricKey): number | null {
  const v = m[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** Round to the exact displayed value so tiles showing the same number always share one colour & summary bucket. */
function displayNum(v: number | null): number | null {
  if (v == null) return null;
  const clamped = Math.max(0, Math.min(100, v));
  return clamped >= 10 ? Math.round(clamped) : Math.round(clamped * 10) / 10;
}

/** Map 0–100 score/rank to a WCAG-AA (>= 5.5:1) heat ramp (strong green → amber → orange → weak red). */
function heatColour(v: number | null): string {
  const n = displayNum(v);
  if (n == null) return "bg-subtle text-muted border border-line";
  if (n >= 80) return "bg-emerald-700 text-white dark:bg-emerald-600/80 dark:text-emerald-50";
  if (n >= 65) return "bg-emerald-300 text-emerald-950 dark:bg-emerald-500/45 dark:text-emerald-50";
  if (n >= 50) return "bg-lime-200 text-lime-950 dark:bg-lime-500/35 dark:text-lime-100";
  if (n >= 35) return "bg-amber-200 text-amber-950 dark:bg-amber-500/35 dark:text-amber-100";
  if (n >= 20) return "bg-orange-300 text-orange-950 dark:bg-orange-500/45 dark:text-orange-50";
  return "bg-red-700 text-white dark:bg-red-600/75 dark:text-white";
}

function fmt(v: number | null): string {
  if (v == null) return "—";
  return v.toFixed(v >= 10 ? 0 : 1);
}

function resolveSector(
  m: WatchlistMetric,
  sectorBySymbol?: Record<string, string>
): string {
  const ext = m as MetricWithSector;
  const raw = (sectorBySymbol?.[m.symbol] ?? ext.sector ?? "").trim();
  return raw || "Unknown";
}

export interface RelativeStrengthHeatmapProps {
  metrics: WatchlistMetric[];
  sectorBySymbol?: Record<string, string>;
  /** Initial grouping mode; defaults to false (Ranked flat green → red heatmap!). */
  groupBySector?: boolean;
  /** Show a Ranked | By sector pill toggle when sector data exists (default true). */
  allowSectorToggle?: boolean;
  defaultMetric?: HeatmapMetricKey;
  onSelectSymbol?: (symbol: string) => void;
  title?: string;
  subtitle?: string;
  /** Omit outer .card chrome when embedded inside a parent card. */
  embedded?: boolean;
  className?: string;
}

export function RelativeStrengthHeatmap({
  metrics,
  sectorBySymbol,
  groupBySector = false,
  allowSectorToggle = true,
  defaultMetric = "momentum_score",
  onSelectSymbol,
  title,
  subtitle,
  embedded = false,
  className,
}: RelativeStrengthHeatmapProps) {
  const [metric, setMetric] = useState<HeatmapMetricKey>(defaultMetric);
  const [grouped, setGrouped] = useState(groupBySector);

  useEffect(() => {
    setGrouped(groupBySector);
  }, [groupBySector]);

  const metricLabel = useMemo(
    () => METRIC_OPTIONS.find((o) => o.key === metric)?.label ?? metric,
    [metric]
  );

  const hasSectorData = useMemo(
    () =>
      metrics.some((m) => {
        const s = resolveSector(m, sectorBySymbol);
        return s.toLowerCase() !== "unknown";
      }),
    [metrics, sectorBySymbol]
  );

  const showSectorToggle = allowSectorToggle && hasSectorData;
  const isGrouped = grouped && hasSectorData;

  const { rankedItems, groups, summary } = useMemo(() => {
    const items = metrics
      .map((m) => ({
        symbol: m.symbol,
        sector: resolveSector(m, sectorBySymbol),
        value: readValue(m, metric),
      }))
      .sort((a, b) => {
        if (a.value == null && b.value == null) return a.symbol.localeCompare(b.symbol);
        if (a.value == null) return 1;
        if (b.value == null) return -1;
        if (b.value !== a.value) return b.value - a.value;
        return a.symbol.localeCompare(b.symbol);
      })
      .map((it, idx) => ({
        ...it,
        rank: it.value != null ? idx + 1 : null,
      }));

    let strong = 0;
    let mid = 0;
    let weak = 0;
    for (const it of items) {
      const n = displayNum(it.value);
      if (n == null) continue;
      if (n >= 65) strong += 1;
      else if (n >= 35) mid += 1;
      else weak += 1;
    }

    if (!isGrouped) {
      return {
        rankedItems: items,
        groups: [{ sector: "All", items }],
        summary: { strong, mid, weak },
      };
    }

    const map = new Map<string, typeof items>();
    for (const it of items) {
      const list = map.get(it.sector) ?? [];
      list.push(it);
      map.set(it.sector, list);
    }
    const groupedList = Array.from(map.entries())
      .sort(([a], [b]) => {
        if (a.toLowerCase() === "unknown") return 1;
        if (b.toLowerCase() === "unknown") return -1;
        return a.localeCompare(b);
      })
      .map(([sector, sectItems]) => ({ sector, items: sectItems }));

    return {
      rankedItems: items,
      groups: groupedList,
      summary: { strong, mid, weak },
    };
  }, [metrics, metric, isGrouped, sectorBySymbol]);

  if (metrics.length === 0) return null;

  const gridClass =
    rankedItems.length <= 12
      ? "grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2"
      : "grid grid-cols-3 sm:grid-cols-5 md:grid-cols-7 lg:grid-cols-9 xl:grid-cols-10 gap-1.5";

  return (
    <section
      className={clsx(
        embedded ? "w-full min-w-0" : "card p-4 sm:p-5 w-full min-w-0",
        className
      )}
    >
      {/* Header row */}
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-fg leading-5">
            {title ?? "Relative strength"}
          </h3>
          <p className="text-xs text-muted mt-0.5">
            {subtitle ?? "Ranked strongest to weakest · click any stock for deep dive"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Metric segmented pill bar */}
          <div
            role="tablist"
            aria-label="Heatmap metric"
            className="glass-well inline-flex flex-wrap items-center gap-0.5 rounded-full p-0.5"
          >
            {METRIC_OPTIONS.map((o) => {
              const active = metric === o.key;
              return (
                <button
                  key={o.key}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  className={clsx(
                    "rounded-full px-2.5 py-1 text-[11px] leading-none transition-colors",
                    active
                      ? "bg-brand text-on-brand font-semibold"
                      : "text-muted hover:text-fg font-medium"
                  )}
                  onClick={() => setMetric(o.key)}
                >
                  {o.label}
                </button>
              );
            })}
          </div>

          {/* Optional Ranked | By sector toggle */}
          {showSectorToggle ? (
            <div
              role="group"
              aria-label="Heatmap grouping"
              className="glass-well inline-flex items-center gap-0.5 rounded-full p-0.5"
            >
              <button
                type="button"
                aria-pressed={!isGrouped}
                className={clsx(
                  "rounded-full px-2.5 py-1 text-[11px] leading-none transition-colors",
                  !isGrouped
                    ? "bg-brand text-on-brand font-semibold"
                    : "text-muted hover:text-fg font-medium"
                )}
                onClick={() => setGrouped(false)}
              >
                Ranked
              </button>
              <button
                type="button"
                aria-pressed={isGrouped}
                className={clsx(
                  "rounded-full px-2.5 py-1 text-[11px] leading-none transition-colors",
                  isGrouped
                    ? "bg-brand text-on-brand font-semibold"
                    : "text-muted hover:text-fg font-medium"
                )}
                onClick={() => setGrouped(true)}
              >
                By sector
              </button>
            </div>
          ) : null}
        </div>
      </div>

      {/* Legend & quick distribution summary row */}
      <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex items-center gap-2 text-[11px] text-muted">
          <span>Weak</span>
          <div className="flex h-2 w-32 sm:w-40 overflow-hidden rounded-full border border-line">
            <span className="flex-1 bg-red-700 dark:bg-red-600/75" />
            <span className="flex-1 bg-orange-300 dark:bg-orange-500/45" />
            <span className="flex-1 bg-amber-200 dark:bg-amber-500/35" />
            <span className="flex-1 bg-lime-200 dark:bg-lime-500/35" />
            <span className="flex-1 bg-emerald-300 dark:bg-emerald-500/45" />
            <span className="flex-1 bg-emerald-700 dark:bg-emerald-600/80" />
          </div>
          <span>Strong</span>
          <span className="tabular-nums text-muted/80">(0–100)</span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="glass-well rounded-full px-2.5 py-0.5 font-medium tabular-nums text-pos-strong dark:text-pos">
            Strong ≥65: {summary.strong}
          </span>
          <span className="glass-well rounded-full px-2.5 py-0.5 font-medium tabular-nums text-muted">
            Mid: {summary.mid}
          </span>
          <span className="glass-well rounded-full px-2.5 py-0.5 font-medium tabular-nums text-neg-strong dark:text-neg">
            Weak &lt;35: {summary.weak}
          </span>
        </div>
      </div>

      {/* Heatmap grid */}
      <div className="space-y-4">
        {groups.map((g) => (
          <div key={g.sector}>
            {isGrouped ? (
              <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold text-muted uppercase tracking-wider">
                <span>{g.sector}</span>
                <span className="font-normal normal-case tabular-nums text-muted/80">
                  ({g.items.length})
                </span>
              </div>
            ) : null}
            <div className={gridClass}>
              {g.items.map((it) => {
                const rankPrefix = it.rank != null ? `#${it.rank} · ` : "";
                return (
                  <button
                    key={it.symbol}
                    type="button"
                    title={`${rankPrefix}${it.symbol} · ${metricLabel}: ${fmt(it.value)}`}
                    className={clsx(
                      "rounded-lg px-2 py-2.5 text-center transition-transform duration-150",
                      heatColour(it.value),
                      onSelectSymbol
                        ? "cursor-pointer hover:scale-[1.02] hover:shadow-sm"
                        : "cursor-default"
                    )}
                    onClick={() => onSelectSymbol?.(it.symbol)}
                  >
                    <div className="text-[11px] font-semibold truncate leading-tight">
                      {it.symbol}
                    </div>
                    <div className="text-xs font-bold tabular-nums mt-0.5 leading-tight">
                      {fmt(it.value)}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
