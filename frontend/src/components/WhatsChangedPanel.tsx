/**
 * Post-earnings score changes ("After results") — Semantic transition cards
 * with Before→After DeltaRing donuts, Red/Amber/Green classification, filter
 * pills, ticker search, and 1-click jump straight to the stock's Financials tab.
 */

import { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  Search,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import clsx from "clsx";
import { api } from "@/api/client";
import type { MetricChangeDetail, StockMetricChangeItem } from "@/types/api";
import { DeltaRing } from "@/components/ui/DeltaRing";

const LABELS: Record<string, string> = {
  growth_visibility: "GV",
  mps: "MPS",
  nms: "NMS",
  frgs: "FRGS",
  phase_label: "Phase",
  nms_band: "NMS band",
  egr_label: "EGR",
  risk_label: "Risk",
};

const DEFAULT_VISIBLE = 6;

type SemanticTone = "pos" | "warn" | "neg" | "neutral";
type ResultsFilter = "all" | "upgrades" | "downgrades" | "shifts";

/**
 * Strict semantic classification for both numeric deltas AND label transitions
 * (fixes EGR expensive / Risk High / Phase Euphoric previously rendering blue).
 */
function classifyChange(k: string, c: MetricChangeDetail): SemanticTone {
  if (typeof c.delta === "number" && Number.isFinite(c.delta)) {
    if (c.delta > 0) return "pos";
    if (c.delta < 0) return "neg";
    return "neutral";
  }
  const after = String(c.after ?? "").trim().toLowerCase();
  const before = String(c.before ?? "").trim().toLowerCase();

  if (k === "egr_label") {
    if (after === "dangerous" || after === "expensive") return "neg";
    if (after === "strong" || after === "healthy") return "pos";
    if (after === "fair") return "warn";
    return "neutral";
  }
  if (k === "risk_label") {
    if (after.includes("high") || after.includes("elevated")) return "neg";
    if (after.includes("med")) return "warn";
    if (after.includes("low")) return "pos";
    return "neutral";
  }
  if (k === "phase_label") {
    if (after === "euphoric" || after === "post-mania") return "neg";
    if (after === "recognition" || after === "momentum") return "pos";
    if (after === "accumulation") {
      if (before === "recognition" || before === "momentum") return "warn";
      return "pos";
    }
    return "neutral";
  }
  if (k === "nms_band") {
    if (after.includes("euphor") || after.includes("weak")) return "neg";
    if (after.includes("recognition") || after.includes("emerging")) return "pos";
    if (after.includes("late")) return "warn";
    return "neutral";
  }
  return "neutral";
}

function tonePillClass(tone: SemanticTone): string {
  if (tone === "pos") return "bg-pos/15 text-pos-strong dark:text-pos";
  if (tone === "neg") return "bg-neg/15 text-neg-strong dark:text-neg";
  if (tone === "warn") return "bg-amber-500/15 text-amber-700 dark:text-amber-300";
  return "bg-fg/[0.07] dark:bg-white/[0.09] text-muted";
}

function itemOverallTone(it: StockMetricChangeItem): SemanticTone {
  const entries = Object.entries(it.changes);
  const tones = entries.map(([k, c]) => classifyChange(k, c));
  if (tones.includes("neg") && !tones.includes("pos")) return "neg";
  if (tones.includes("pos") && !tones.includes("neg")) return "pos";
  const primary = entries.find(([, c]) => c.delta != null) ?? entries[0];
  return primary ? classifyChange(primary[0], primary[1]) : "neutral";
}

/** Shared with HomeUpdatesCard (tab count) — same key, one request. */
export function useWhatsChanged(days = 30, symbols?: string[]) {
  return useQuery({
    queryKey: ["whats-changed", days, symbols?.join(",") ?? "all"],
    queryFn: () => api.whatsChanged(days, symbols),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });
}

function ResultShiftCard({
  item,
  expanded,
  onToggleExpand,
  onSelectSymbol,
}: {
  item: StockMetricChangeItem;
  expanded: boolean;
  onToggleExpand: () => void;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const entries = Object.entries(item.changes);
  const numericPrimary = entries.find(([, c]) => typeof c.delta === "number");
  const primary = numericPrimary ?? entries[0];
  const extraCount = Math.max(0, entries.length - 1);

  const primaryKey = primary?.[0] ?? "";
  const primaryDetail = primary?.[1];
  const primaryTone = primaryDetail ? classifyChange(primaryKey, primaryDetail) : "neutral";
  const hasNumericRing =
    primaryDetail != null &&
    typeof primaryDetail.before === "number" &&
    typeof primaryDetail.after === "number";

  const Icon =
    primaryTone === "pos"
      ? TrendingUp
      : primaryTone === "neg"
        ? TrendingDown
        : AlertTriangle;

  return (
    <div className="glass-well p-3.5 flex flex-col gap-2.5 transition-colors hover:border-line-strong">
      <div className="flex items-center gap-3.5">
        {/* Left circular visual: DeltaRing for numeric score change, or semantic circle badge */}
        {hasNumericRing ? (
          <DeltaRing
            before={primaryDetail.before as number}
            after={primaryDetail.after as number}
            delta={primaryDetail.delta}
            size={48}
            centerMode="delta"
            ariaLabel={`${item.symbol} ${LABELS[primaryKey] ?? primaryKey} changed from ${primaryDetail.before} to ${primaryDetail.after}`}
          />
        ) : (
          <div
            className={clsx(
              "w-12 h-12 rounded-full flex items-center justify-center shrink-0",
              tonePillClass(primaryTone)
            )}
          >
            <Icon size={18} aria-hidden />
          </div>
        )}

        {/* Right body */}
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-baseline gap-2 min-w-0">
              <span className="text-xs font-semibold text-fg truncate">
                {item.symbol}
              </span>
              <span className="text-[10px] text-muted tabular-nums shrink-0">
                {item.quarter_label ?? item.change_date}
              </span>
            </div>
            {onSelectSymbol ? (
              <button
                type="button"
                onClick={() => onSelectSymbol(item.symbol)}
                className="text-[11px] font-medium text-brand hover:underline inline-flex items-center gap-0.5 shrink-0"
                title={`Open ${item.symbol} Financials`}
              >
                <span>Financials</span>
                <ArrowUpRight size={12} aria-hidden />
              </button>
            ) : null}
          </div>

          {/* Primary transition visual */}
          {primaryDetail ? (
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <span className="text-[11px] font-medium text-muted">
                {LABELS[primaryKey] ?? primaryKey}
              </span>
              <span
                className={clsx(
                  "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold tabular-nums capitalize",
                  tonePillClass(primaryTone)
                )}
              >
                <span>{String(primaryDetail.before ?? "—")}</span>
                <ArrowRight size={10} aria-hidden />
                <span>{String(primaryDetail.after ?? "—")}</span>
              </span>
              {extraCount > 0 ? (
                <button
                  type="button"
                  onClick={onToggleExpand}
                  className="inline-flex items-center gap-0.5 text-[11px] font-medium text-muted hover:text-fg ml-auto"
                >
                  <span>+{extraCount} more</span>
                  {expanded ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>

      {/* Expanded all-metrics tray */}
      {expanded && entries.length > 1 ? (
        <div className="pt-2 border-t border-line flex flex-wrap gap-1.5">
          {entries.map(([k, c]) => {
            const tone = classifyChange(k, c);
            const isNum = typeof c.delta === "number";
            return (
              <span
                key={k}
                className={clsx(
                  "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium tabular-nums capitalize",
                  tonePillClass(tone)
                )}
              >
                <span>{LABELS[k] ?? k}</span>
                <span>
                  {String(c.before ?? "—")}→{String(c.after ?? "—")}
                </span>
                {isNum ? (
                  <span className="font-semibold">
                    ({(c.delta as number) > 0 ? "+" : ""}
                    {c.delta})
                  </span>
                ) : null}
              </span>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

export function WhatsChangedPanel({
  symbols,
  days = 30,
  embedded = false,
  onSelectSymbol,
}: {
  symbols?: string[];
  days?: number;
  embedded?: boolean;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const [filter, setFilter] = useState<ResultsFilter>("all");
  const [search, setSearch] = useState("");
  const [expandedKey, setExpandedKey] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  const q = useWhatsChanged(days, symbols);
  const items = q.data?.items ?? [];
  const loading = q.isLoading && !q.data;

  const counts = useMemo(() => {
    let up = 0;
    let down = 0;
    let shifts = 0;
    for (const it of items) {
      const t = itemOverallTone(it);
      if (t === "pos") up += 1;
      else if (t === "neg") down += 1;
      if (
        Object.keys(it.changes).some((k) =>
          ["phase_label", "egr_label", "risk_label"].includes(k)
        )
      ) {
        shifts += 1;
      }
    }
    return { up, down, shifts };
  }, [items]);

  const filtered = useMemo(() => {
    const qStr = search.trim().toUpperCase();
    return items.filter((it) => {
      if (qStr && !it.symbol.toUpperCase().includes(qStr)) return false;
      if (filter === "upgrades") return itemOverallTone(it) === "pos";
      if (filter === "downgrades") return itemOverallTone(it) === "neg";
      if (filter === "shifts") {
        return Object.keys(it.changes).some((k) =>
          ["phase_label", "egr_label", "risk_label"].includes(k)
        );
      }
      return true;
    });
  }, [items, filter, search]);

  const visible = showAll ? filtered : filtered.slice(0, DEFAULT_VISIBLE);

  return (
    <section
      className={clsx(
        embedded ? "flex flex-col min-w-0 gap-3" : "card p-4 flex flex-col min-w-0 gap-3",
        "transition-opacity",
        q.isPlaceholderData && "opacity-75"
      )}
    >
      {/* Filter Pills + Ticker Search */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 pb-2.5 border-b border-line">
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {(
            [
              { id: "all" as const, label: `All (${items.length})`, tone: "brand" },
              { id: "upgrades" as const, label: `↑ ${counts.up} Upgrades`, tone: "pos" },
              { id: "downgrades" as const, label: `↓ ${counts.down} Downgrades`, tone: "neg" },
              { id: "shifts" as const, label: `${counts.shifts} Risk/Phase`, tone: "warn" },
            ]
          ).map((f) => {
            const active = filter === f.id;
            return (
              <button
                key={f.id}
                type="button"
                onClick={() => {
                  setFilter(f.id);
                  setShowAll(false);
                }}
                className={clsx(
                  "px-2.5 py-1 rounded-full font-medium transition-colors border",
                  active
                    ? f.tone === "pos"
                      ? "bg-pos/15 text-pos-strong dark:text-pos border-pos/35"
                      : f.tone === "neg"
                        ? "bg-neg/15 text-neg-strong dark:text-neg border-neg/35"
                        : f.tone === "warn"
                          ? "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/35"
                          : "bg-brand text-on-brand border-brand"
                    : "border-line text-muted hover:text-fg hover:bg-hover"
                )}
              >
                {f.label}
              </button>
            );
          })}
        </div>

        <div className="relative w-full sm:w-44">
          <Search
            size={12}
            className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
            aria-hidden
          />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setShowAll(false);
            }}
            placeholder="Filter ticker…"
            aria-label="Filter post-results ticker"
            className="input-base h-8 w-full rounded-full pl-7 pr-3 py-0 text-xs uppercase placeholder:normal-case"
          />
        </div>
      </div>

      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="glass-well h-20 animate-pulse" />
          ))}
        </div>
      ) : q.isError ? (
        <p className="py-8 text-xs text-neg text-center">Unavailable</p>
      ) : filtered.length === 0 ? (
        <div className="glass-well py-8 px-4 text-center text-xs text-muted">
          No post-results score changes match your filter in the last {days} days.
        </div>
      ) : (
        <>
          <div
            className={clsx(
              showAll && "max-h-[440px] overflow-y-auto pr-1 [scrollbar-gutter:stable]"
            )}
          >
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {visible.map((it) => {
                const rowKey = `${it.symbol}-${it.change_date}`;
                return (
                  <ResultShiftCard
                    key={rowKey}
                    item={it}
                    expanded={expandedKey === rowKey}
                    onToggleExpand={() =>
                      setExpandedKey((cur) => (cur === rowKey ? null : rowKey))
                    }
                    onSelectSymbol={onSelectSymbol}
                  />
                );
              })}
            </div>
          </div>

          <div className="pt-2 border-t border-line flex items-center justify-between text-[11px] text-muted">
            <span>Last {days}d · Click Financials ↗ to inspect quarterly results</span>
            {filtered.length > DEFAULT_VISIBLE ? (
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                className="text-brand font-medium hover:underline shrink-0"
              >
                {showAll ? "Show less" : `Show all (${filtered.length})`}
              </button>
            ) : (
              <span className="shrink-0">{filtered.length} shown</span>
            )}
          </div>
        </>
      )}
    </section>
  );
}
