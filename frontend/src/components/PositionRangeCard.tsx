/**
 * PositionRangeCard — Visual Portfolio Sizing Hub.
 *
 * Replaces the sparse 5-column table with:
 * - A proportional 100% Portfolio Allocation Ribbon color-coded by sizing status
 * - Interactive Action filter pills (All · Add candidate · Hold · Trim · Reduce)
 * - 2–3 column Target-Zone Radial Gauge Ring cards showing each stock's shaded
 *   ideal target zone arc vs live current weight arc, signed gap, directly
 *   readable rationale, and 1-click Inspect ↗ deep dive.
 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight } from "lucide-react";
import clsx from "clsx";
import { ADVISORY_NOTE, displayState } from "@/lib/stateLabels";
import { fetchPositionRanges } from "@/api/pieConfigApi";
import type { PositionRangeAction, PositionRangeItem } from "@/types/pieConfig";
import { fmtNum } from "@/lib/format";

type ActionFilter = "ALL" | "ACCUMULATE" | "HOLD" | "TRIM" | "REDUCE";

const ACTION_META: Record<
  string,
  {
    chipCls: string;
    strokeCls: string;
    barCls: string;
    dotCls: string;
    accentBorder: string;
  }
> = {
  ACCUMULATE: {
    chipCls: "bg-pos/15 text-pos-strong dark:text-pos",
    strokeCls: "stroke-pos",
    barCls: "bg-pos",
    dotCls: "bg-pos",
    accentBorder: "border-l-pos",
  },
  HOLD: {
    chipCls: "bg-brand/15 text-brand",
    strokeCls: "stroke-brand",
    barCls: "bg-brand",
    dotCls: "bg-brand",
    accentBorder: "border-l-brand",
  },
  TRIM: {
    chipCls: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
    strokeCls: "stroke-warn",
    barCls: "bg-warn",
    dotCls: "bg-warn",
    accentBorder: "border-l-warn",
  },
  REDUCE: {
    chipCls: "bg-neg/15 text-neg-strong dark:text-neg",
    strokeCls: "stroke-neg",
    barCls: "bg-neg",
    dotCls: "bg-neg",
    accentBorder: "border-l-neg",
  },
};

function metaForAction(action: PositionRangeAction) {
  return (
    ACTION_META[String(action).toUpperCase()] ?? {
      chipCls: "bg-fg/[0.07] dark:bg-white/[0.09] text-muted",
      strokeCls: "stroke-muted",
      barCls: "bg-muted",
      dotCls: "bg-muted",
      accentBorder: "border-l-line-strong",
    }
  );
}

/**
 * Target-Zone Radial Gauge Ring (`58×58` SVG):
 * - Outer track = 0 → scaleMax
 * - Shaded inner target-zone arc = [target_low_pct, target_high_pct]
 * - Solid outer progress arc = current_pct colored by action status
 * - Center = live current_pct%
 */
function TargetZoneRing({
  current,
  low,
  high,
  scaleMax,
  strokeCls,
  symbol,
}: {
  current: number;
  low: number;
  high: number;
  scaleMax: number;
  strokeCls: string;
  symbol: string;
}) {
  const size = 58;
  const cx = size / 2;
  const cy = size / 2;
  const outerW = 5;
  const innerW = 3;
  const rOuter = (size - outerW) / 2;
  const rInner = rOuter - 5.5;
  const circOuter = 2 * Math.PI * rOuter;
  const circInner = 2 * Math.PI * rInner;

  const safeMax = Math.max(scaleMax, 1);
  const curFrac = Math.max(0, Math.min(1, current / safeMax));
  const lowFrac = Math.max(0, Math.min(1, low / safeMax));
  const highFrac = Math.max(lowFrac, Math.min(1, high / safeMax));

  const curLen = curFrac * circOuter;
  const bandStartDeg = -90 + lowFrac * 360;
  const bandLen = Math.max(3, (highFrac - lowFrac) * circInner);

  return (
    <div
      className="relative inline-flex items-center justify-center shrink-0"
      style={{ width: size, height: size }}
      role="img"
      aria-label={`${symbol} current ${fmtNum(current, 1)}% vs target ${fmtNum(low, 1)}–${fmtNum(high, 1)}%`}
      title={`Current ${fmtNum(current, 1)}% · Target band ${fmtNum(low, 1)}–${fmtNum(high, 1)}%`}
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
        {/* Outer base track */}
        <circle
          cx={cx}
          cy={cy}
          r={rOuter}
          fill="none"
          stroke="var(--track-bg)"
          strokeWidth={outerW}
        />
        {/* Inner faint full guide */}
        <circle
          cx={cx}
          cy={cy}
          r={rInner}
          fill="none"
          className="stroke-fg/[0.06] dark:stroke-white/[0.07]"
          strokeWidth={innerW}
        />
        {/* Shaded ideal target-zone arc on inner track */}
        <circle
          cx={cx}
          cy={cy}
          r={rInner}
          fill="none"
          className="stroke-brand/60"
          strokeWidth={innerW + 0.5}
          strokeLinecap="round"
          strokeDasharray={`${bandLen} ${circInner}`}
          transform={`rotate(${bandStartDeg} ${cx} ${cy})`}
        />
        {/* Current weight arc on outer track */}
        {curFrac > 0 ? (
          <circle
            cx={cx}
            cy={cy}
            r={rOuter}
            fill="none"
            className={clsx(strokeCls, "transition-[stroke-dasharray] duration-300")}
            strokeWidth={outerW}
            strokeLinecap="round"
            strokeDasharray={`${curLen} ${circOuter}`}
            transform={`rotate(-90 ${cx} ${cy})`}
          />
        ) : null}
      </svg>
      <span className="absolute inset-0 flex items-center justify-center text-[11px] font-semibold tabular-nums text-fg leading-none">
        {current >= 10 ? `${Math.round(current)}%` : `${current.toFixed(1)}%`}
      </span>
    </div>
  );
}

function RangeCard({
  item,
  scaleMax,
  onSelectSymbol,
}: {
  item: PositionRangeItem;
  scaleMax: number;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const meta = metaForAction(item.action);
  const sym = item.symbol ?? "—";
  const g = item.gap_pct;
  const gapTone =
    g < -0.05
      ? "text-pos-strong dark:text-pos"
      : g > 0.05
        ? "text-neg-strong dark:text-neg"
        : "text-muted";

  const lowPct = Math.max(0, Math.min(100, (item.target_low_pct / scaleMax) * 100));
  const highPct = Math.max(lowPct, Math.min(100, (item.target_high_pct / scaleMax) * 100));
  const bandW = Math.min(100 - lowPct, Math.max(4, highPct - lowPct));
  const curPct = Math.max(0, Math.min(100, (item.current_pct / scaleMax) * 100));

  return (
    <div
      className={clsx(
        "glass-well p-3.5 border-l-[3px] flex flex-col gap-2.5 transition-colors hover:border-line-strong",
        meta.accentBorder
      )}
    >
      <div className="flex items-center gap-3.5">
        <TargetZoneRing
          current={item.current_pct}
          low={item.target_low_pct}
          high={item.target_high_pct}
          scaleMax={scaleMax}
          strokeCls={meta.strokeCls}
          symbol={sym}
        />

        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="text-sm font-semibold text-fg tracking-tight truncate">
                {sym}
              </span>
              <span
                className={clsx(
                  "text-[10px] font-semibold px-2 py-0.5 rounded-full shrink-0",
                  meta.chipCls
                )}
              >
                {displayState(String(item.action))}
              </span>
            </div>
            {onSelectSymbol && item.symbol ? (
              <button
                type="button"
                onClick={() => onSelectSymbol(item.symbol!)}
                className="text-[11px] font-medium text-brand hover:underline inline-flex items-center gap-0.5 shrink-0"
                title={`Open ${sym} deep dive`}
              >
                <span>Inspect</span>
                <ArrowUpRight size={12} aria-hidden />
              </button>
            ) : null}
          </div>

          {/* Target band visual bar + exact target & gap */}
          <div className="space-y-1">
            <div className="flex items-center justify-between text-[11px] tabular-nums">
              <span className="text-muted">
                Target{" "}
                <strong className="font-medium text-fg">
                  {fmtNum(item.target_low_pct, 1)}–{fmtNum(item.target_high_pct, 1)}%
                </strong>
              </span>
              <span className={clsx("font-semibold", gapTone)}>
                {g > 0 ? "+" : ""}
                {fmtNum(g, 1)}pp
              </span>
            </div>
            <div
              className="relative h-2 w-full rounded-full"
              style={{ background: "var(--track-bg)" }}
            >
              <div
                className="absolute top-0 bottom-0 rounded-full bg-brand/30"
                style={{ left: `${lowPct}%`, width: `${bandW}%` }}
              />
              <span
                className={clsx(
                  "absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-2.5 h-2.5 rounded-full ring-2 ring-card shadow-sm",
                  meta.dotCls
                )}
                style={{ left: `clamp(5px, ${curPct}%, calc(100% - 5px))` }}
              />
            </div>
          </div>
        </div>
      </div>

      {item.rationale ? (
        <p className="text-[11px] text-muted leading-snug border-t border-line/70 pt-2">
          {item.rationale}
        </p>
      ) : null}
    </div>
  );
}

export function PositionRangeCard({
  accounts = "all",
  onSelectSymbol,
}: {
  accounts?: string;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const [filter, setFilter] = useState<ActionFilter>("ALL");

  const q = useQuery({
    queryKey: ["pie-position-ranges", accounts],
    queryFn: () => fetchPositionRanges(accounts),
    staleTime: 5 * 60_000,
  });

  const data = q.data;
  const items = data?.items ?? [];

  const counts = useMemo(() => {
    const c = { ACCUMULATE: 0, HOLD: 0, TRIM: 0, REDUCE: 0 };
    for (const it of items) {
      const k = String(it.action).toUpperCase() as keyof typeof c;
      if (k in c) c[k] += 1;
    }
    return c;
  }, [items]);

  const filtered = useMemo(() => {
    if (filter === "ALL") return items;
    return items.filter((it) => String(it.action).toUpperCase() === filter);
  }, [items, filter]);

  const totalWeight = useMemo(
    () => items.reduce((s, it) => s + Math.max(0, it.current_pct), 0),
    [items]
  );

  if (q.isLoading) {
    return (
      <section className="card-data p-4 space-y-3">
        <h3 className="kpi-label font-semibold">Position ranges</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="glass-well h-28 animate-pulse" />
          ))}
        </div>
      </section>
    );
  }

  if (q.isError) {
    return (
      <section className="card-data p-4">
        <h3 className="kpi-label font-semibold">Position ranges</h3>
        <p className="mt-2 text-xs text-neg-strong dark:text-neg">
          {q.error instanceof Error ? q.error.message : "Failed to load position ranges"}
        </p>
      </section>
    );
  }

  if (!data || items.length === 0) return null;

  const maxTargetHigh = items.reduce((m, it) => Math.max(m, it.target_high_pct), 0);
  const maxCurrent = items.reduce((m, it) => Math.max(m, it.current_pct), 0);
  const scaleMax = Math.max(
    data.max_position_pct * 1.15,
    maxTargetHigh * 1.25,
    maxCurrent * 1.15,
    25
  );

  const filterOptions: Array<{ id: ActionFilter; label: string; count: number; tone: string }> = [
    { id: "ALL", label: "All", count: items.length, tone: "brand" },
    ...(counts.ACCUMULATE ? [{ id: "ACCUMULATE" as const, label: "Add candidate", count: counts.ACCUMULATE, tone: "pos" }] : []),
    ...(counts.HOLD ? [{ id: "HOLD" as const, label: "Hold", count: counts.HOLD, tone: "brand" }] : []),
    ...(counts.TRIM ? [{ id: "TRIM" as const, label: "Trim review", count: counts.TRIM, tone: "warn" }] : []),
    ...(counts.REDUCE ? [{ id: "REDUCE" as const, label: "Reduce review", count: counts.REDUCE, tone: "neg" }] : []),
  ];

  return (
    <section className="card-data p-4 sm:p-5 space-y-4">
      {/* Header + Constraints */}
      <div className="flex flex-wrap items-baseline justify-between gap-2 pb-3 border-b border-line">
        <div>
          <h3 className="text-sm font-semibold text-fg tracking-tight">Position Ranges</h3>
          <p className="text-[11px] text-muted mt-0.5">
            Outer ring = live weight · inner blue arc = ideal target band
          </p>
        </div>
        <span className="chip chip-neutral tabular-nums text-[11px]">
          Target {data.target_holdings} · Min {fmtNum(data.min_position_pct, 0)}% · Max{" "}
          {fmtNum(data.max_position_pct, 0)}%
        </span>
      </div>

      {/* Proportional 100% Portfolio Allocation Ribbon */}
      {totalWeight > 0 ? (
        <div className="space-y-2">
          <div className="h-3 w-full rounded-full overflow-hidden flex gap-[2px] bg-subtle p-[1px]">
            {items.map((it) => {
              const meta = metaForAction(it.action);
              const pct = (Math.max(0, it.current_pct) / totalWeight) * 100;
              return (
                <button
                  key={it.symbol ?? it.current_pct}
                  type="button"
                  onClick={() => it.symbol && onSelectSymbol?.(it.symbol)}
                  style={{ width: `${pct}%` }}
                  className={clsx(
                    "h-full first:rounded-l-full last:rounded-r-full transition-opacity hover:opacity-85",
                    meta.barCls
                  )}
                  title={`${it.symbol}: ${fmtNum(it.current_pct, 1)}% (${displayState(String(it.action))})`}
                  aria-label={`${it.symbol} ${fmtNum(it.current_pct, 1)}%`}
                />
              );
            })}
          </div>

          {/* Action Filter Pills */}
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            {filterOptions.map((f) => {
              const active = filter === f.id;
              return (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setFilter(f.id)}
                  className={clsx(
                    "px-2.5 py-1 rounded-full font-medium transition-colors border tabular-nums",
                    active
                      ? f.tone === "pos"
                        ? "bg-pos/15 text-pos-strong dark:text-pos border-pos/35"
                        : f.tone === "warn"
                          ? "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/35"
                          : f.tone === "neg"
                            ? "bg-neg/15 text-neg-strong dark:text-neg border-neg/35"
                            : "bg-brand text-on-brand border-brand"
                      : "border-line text-muted hover:text-fg hover:bg-hover"
                  )}
                >
                  {f.label} ({f.count})
                </button>
              );
            })}
          </div>
        </div>
      ) : null}

      {/* Radial Target-Zone Card Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
        {filtered.map((it) => (
          <RangeCard
            key={it.symbol ?? `${it.current_pct}-${it.target_low_pct}`}
            item={it}
            scaleMax={scaleMax}
            onSelectSymbol={onSelectSymbol}
          />
        ))}
      </div>

      {/* Warnings + Advisory Note */}
      <div className="border-t border-line pt-3 space-y-1">
        {data.warnings && data.warnings.length > 0 ? (
          <ul className="space-y-0.5">
            {data.warnings.slice(0, 3).map((w) => (
              <li key={w} className="text-[11px] text-warn-strong dark:text-warn">
                {w}
              </li>
            ))}
          </ul>
        ) : null}
        <p className="text-[11px] text-muted">{ADVISORY_NOTE}</p>
      </div>
    </section>
  );
}
