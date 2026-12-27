import type { ReactNode } from "react";
import clsx from "clsx";
import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import { fmtPct } from "@/lib/format";

export type StatProps = {
  label: ReactNode;
  value: ReactNode;
  /** Signed change; colour + arrow follow its sign. `null`/`undefined` hides the delta. */
  delta?: number | null;
  /** Formats the delta. Defaults to a signed percent (`+1.25%`). */
  formatDelta?: (delta: number) => string;
  /** Treat a fall as good (e.g. drawdown, cost) — swaps the colours, not the arrow. */
  invertDelta?: boolean;
  /** Small muted line under the value (e.g. "vs cost", "as of 15:30"). */
  hint?: ReactNode;
  /** Render inside its own `.glass-card` surface. */
  bordered?: boolean;
  className?: string;
};

/**
 * KPI figure with a fixed 88px minimum height so rows of stats never jump
 * while loading. Use <Skeleton /> (88px block) as its placeholder.
 *
 * @example
 * <Stat label="Day P&L" value={fmtInr(dayPnl)} delta={dayPnlPct} hint="vs prev close" bordered />
 *
 * @example
 * <Stat label="Max drawdown" value="-12.4%" delta={-1.2} invertDelta
 *       formatDelta={(d) => `${d > 0 ? "+" : ""}${d.toFixed(1)} pp`} />
 */
export function Stat({
  label,
  value,
  delta,
  formatDelta = (d) => fmtPct(d),
  invertDelta = false,
  hint,
  bordered = false,
  className,
}: StatProps) {
  const hasDelta = delta != null && !Number.isNaN(delta);
  const dir = !hasDelta || delta === 0 ? 0 : delta > 0 ? 1 : -1;
  const good = invertDelta ? dir < 0 : dir > 0;
  const toneClass = dir === 0 ? "text-muted" : good ? "text-pos" : "text-neg";
  const Arrow = dir > 0 ? ArrowUpRight : dir < 0 ? ArrowDownRight : Minus;

  return (
    <div className={clsx("flex min-h-[88px] min-w-0 flex-col justify-between gap-1", bordered && "glass-card p-3", className)}>
      <div className="kpi-label truncate">{label}</div>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <span className="truncate text-xl font-semibold tabular-nums tracking-tight text-fg">{value}</span>
        {hasDelta && (
          <span className={clsx("inline-flex items-center gap-0.5 text-xs font-medium tabular-nums", toneClass)}>
            <Arrow aria-hidden="true" className="h-3.5 w-3.5" />
            <span className="sr-only">{dir > 0 ? "Up" : dir < 0 ? "Down" : "Unchanged"}</span>
            {formatDelta(delta as number)}
          </span>
        )}
      </div>
      <div className="min-h-[16px] truncate text-xs text-muted">{hint}</div>
    </div>
  );
}
