/**
 * Daily momentum movers — Interactive Before→After DeltaRing donut cards,
 * Gainers vs Losers breadth bar, and 0–100 dumbbell tracks.
 */

import { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Zap } from "lucide-react";
import clsx from "clsx";
import { fetchDailyDelta } from "@/api/signalTimelineApi";
import type { DailyDeltaItem, DailyDeltaScope } from "@/types/signalTimeline";
import { DeltaDumbbell, DeltaRing } from "@/components/ui/DeltaRing";

const DEFAULT_VISIBLE = 6;

type MoverFilter = "all" | "gainers" | "losers" | "flips";

function shortDate(iso?: string | null): string {
  if (!iso) return "";
  const parts = iso.split("-");
  if (parts.length !== 3) return iso;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const m = parseInt(parts[1], 10) - 1;
  const d = parseInt(parts[2], 10);
  return months[m] ? `${months[m]} ${d}` : iso;
}

/** Shared with HomeUpdatesCard (tab count) — same key, one request. */
export function useDailyDelta(scope: DailyDeltaScope = "all", minAbs = 5, limit = 50) {
  return useQuery({
    queryKey: ["daily-delta", scope, minAbs, limit],
    queryFn: () => fetchDailyDelta({ scope, min_abs: minAbs, limit }),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });
}

function MoverCard({
  item,
  onSelectSymbol,
}: {
  item: DailyDeltaItem;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const up = (item.delta ?? 0) > 0;
  const down = (item.delta ?? 0) < 0;

  return (
    <button
      type="button"
      onClick={() => onSelectSymbol?.(item.symbol)}
      className={clsx(
        "glass-well p-3.5 text-left flex items-center gap-3.5 transition-all hover:border-line-strong group",
        onSelectSymbol && "cursor-pointer"
      )}
    >
      {/* Paired-arc Before → After Donut */}
      <DeltaRing
        before={item.momentum_before}
        after={item.momentum_after}
        delta={item.delta}
        size={52}
        centerMode="delta"
        ariaLabel={`${item.symbol} momentum moved from ${item.momentum_before ?? "?"} to ${item.momentum_after ?? "?"}`}
      />

      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="text-xs font-semibold text-fg truncate">
              {item.symbol}
            </span>
            {item.flipped ? (
              <span
                className={clsx(
                  "inline-flex items-center gap-0.5 text-[10px] font-semibold px-1.5 py-0.5 rounded-full shrink-0",
                  up
                    ? "bg-pos/15 text-pos-strong dark:text-pos"
                    : down
                      ? "bg-neg/15 text-neg-strong dark:text-neg"
                      : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                )}
              >
                <Zap size={10} aria-hidden />
                {item.classification_before ?? "—"} → {item.classification_after ?? "—"}
              </span>
            ) : null}
          </div>
          {onSelectSymbol ? (
            <ArrowUpRight
              size={13}
              className="text-muted group-hover:text-brand shrink-0 transition-colors"
              aria-hidden
            />
          ) : null}
        </div>

        {/* Visual 0–100 Before ○━━● After Dumbbell Track */}
        <DeltaDumbbell before={item.momentum_before} after={item.momentum_after} />
      </div>
    </button>
  );
}

export function DailyDeltaPanel({
  scope = "all",
  minAbs = 5,
  limit = 50,
  embedded = false,
  onSelectSymbol,
}: {
  scope?: DailyDeltaScope;
  minAbs?: number;
  limit?: number;
  embedded?: boolean;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const [filter, setFilter] = useState<MoverFilter>("all");
  const [showAll, setShowAll] = useState(false);

  const q = useDailyDelta(scope, minAbs, limit);
  const items = q.data?.items ?? [];
  const loading = q.isLoading && !q.data;
  const missing = q.data?.symbols_without_history?.length ?? 0;

  const { gainers, losers, flips } = useMemo(() => {
    let g = 0;
    let l = 0;
    let f = 0;
    for (const it of items) {
      if ((it.delta ?? 0) > 0) g += 1;
      else if ((it.delta ?? 0) < 0) l += 1;
      if (it.flipped) f += 1;
    }
    return { gainers: g, losers: l, flips: f };
  }, [items]);

  const filtered = useMemo(() => {
    if (filter === "gainers") return items.filter((it) => (it.delta ?? 0) > 0);
    if (filter === "losers") return items.filter((it) => (it.delta ?? 0) < 0);
    if (filter === "flips") return items.filter((it) => Boolean(it.flipped));
    return items;
  }, [items, filter]);

  const visible = showAll ? filtered : filtered.slice(0, DEFAULT_VISIBLE);
  const first = items[0];
  const sessionSpan =
    first?.prev_date && first?.date
      ? `${shortDate(first.prev_date)} → ${shortDate(first.date)}`
      : null;
  const totalMoves = Math.max(1, gainers + losers);

  return (
    <section
      className={clsx(
        embedded ? "flex flex-col min-w-0 gap-3" : "card p-4 flex flex-col min-w-0 gap-3",
        "transition-opacity",
        q.isPlaceholderData && "opacity-75"
      )}
    >
      {/* Breadth Split Bar + Filter Pills */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 pb-2.5 border-b border-line">
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {(
            [
              { id: "all" as const, label: `All (${items.length})`, tone: "brand" },
              { id: "gainers" as const, label: `↑ ${gainers} Gainers`, tone: "pos" },
              { id: "losers" as const, label: `↓ ${losers} Losers`, tone: "neg" },
              ...(flips > 0
                ? [{ id: "flips" as const, label: `⚡ ${flips} Flips`, tone: "warn" }]
                : []),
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

        {/* Gainers vs Losers Breadth Bar */}
        <div className="flex items-center gap-2.5 text-[11px] text-muted">
          {items.length > 0 ? (
            <div
              className="w-24 h-1.5 rounded-full overflow-hidden flex bg-subtle"
              title={`${gainers} advancing · ${losers} declining`}
            >
              <div className="bg-pos" style={{ width: `${(gainers / totalMoves) * 100}%` }} />
              <div className="bg-neg" style={{ width: `${(losers / totalMoves) * 100}%` }} />
            </div>
          ) : null}
          <span className="tabular-nums shrink-0">{sessionSpan ?? `|Δ| ≥ ${minAbs}`}</span>
        </div>
      </div>

      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="glass-well h-20 animate-pulse" />
          ))}
        </div>
      ) : q.isError ? (
        <p className="py-8 text-xs text-neg text-center">
          {q.error instanceof Error ? q.error.message : "Unavailable"}
        </p>
      ) : filtered.length === 0 ? (
        <div className="glass-well py-8 px-4 text-center text-xs text-muted">
          No momentum moves match this filter.
        </div>
      ) : (
        <>
          <div
            className={clsx(
              showAll && "max-h-[440px] overflow-y-auto pr-1 [scrollbar-gutter:stable]"
            )}
          >
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
              {visible.map((it) => (
                <MoverCard
                  key={`${it.symbol}-${it.date}`}
                  item={it}
                  onSelectSymbol={onSelectSymbol}
                />
              ))}
            </div>
          </div>

          <div className="pt-2 border-t border-line flex items-center justify-between text-[11px] text-muted">
            <span>
              Inner ring = prior session · outer highlight = change (|Δ| ≥ {minAbs})
              {missing > 0 ? ` · ${missing} no history` : ""}
            </span>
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
