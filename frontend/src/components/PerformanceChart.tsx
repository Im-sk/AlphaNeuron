import { useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import clsx from "clsx";
import type { PerformanceSeries } from "@/types/api";
import { fmtCompactInr, fmtPct } from "@/lib/format";
import {
  dayMovementBorderClass,
  dayMovementTileSurfaceClass,
  type DayMovement,
} from "@/lib/dayMovement";
import { useChartColors } from "@/theme/ThemeProvider";
import { ChartGlassTooltip } from "@/components/ChartGlassTooltip";

const RANGES = ["1W", "1M", "3M", "6M", "1Y", "3Y", "ALL"] as const;
type Range = (typeof RANGES)[number];

const MODES = [
  { id: "value" as const, label: "Value (₹)" },
  { id: "return" as const, label: "Performance (%)" },
];
type ChartMode = (typeof MODES)[number]["id"];

interface Props {
  data: PerformanceSeries | undefined;
  loading?: boolean;
  range: Range;
  onRangeChange: (r: Range) => void;
  /** Left accent for portfolio day P&L direction (from parent summary). */
  dayMovement?: DayMovement | undefined;
}

function fmtIndexTick(v: number): string {
  if (Math.abs(v - 100) < 0.05) return "100";
  const pct = v - 100;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(1)}%`;
}

export function PerformanceChart({ data, loading, range, onRangeChange, dayMovement }: Props) {
  const colors = useChartColors();
  const points = data?.points ?? [];
  const [mode, setMode] = useState<ChartMode>("value");

  const isReturnMode = mode === "return";
  const returnMethod = data?.return_method ?? "price_chain";
  const showLedgerNote =
    isReturnMode &&
    returnMethod !== "twr_ledger" &&
    returnMethod !== "eod_nav" &&
    returnMethod !== "price_chain_gap";

  /** Recharts often draws nothing useful with a single point; pad for visibility. */
  const chartData = useMemo(() => {
    if (points.length === 0) return [];
    const mapped = points.map((p) => ({
      ...p,
      portfolio_index: p.portfolio_index ?? null,
      nifty_index: p.nifty_index ?? null,
    }));
    if (mapped.length >= 2) return mapped;
    const p = mapped[0];
    const d = new Date(`${p.date}T12:00:00`);
    d.setDate(d.getDate() - 1);
    const prev = d.toISOString().slice(0, 10);
    return [{ ...p, date: prev }, p];
  }, [points]);

  const { minY, maxY } = useMemo(() => {
    if (chartData.length === 0) return { minY: 0, maxY: 1 };
    if (isReturnMode) {
      const vals = chartData.flatMap((p) =>
        [p.portfolio_index, p.nifty_index].filter(
          (v): v is number => v != null && Number.isFinite(v)
        )
      );
      if (vals.length === 0) return { minY: 98, maxY: 102 };
      const min = Math.min(...vals);
      const max = Math.max(...vals);
      const pad = (max - min) * 0.08 || 2;
      return { minY: min - pad, maxY: max + pad };
    }
    const vals = chartData.flatMap((p) => [p.invested, p.current_value]);
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const pad = (max - min) * 0.05 || Math.max(max * 0.05, 1);
    return { minY: min - pad, maxY: max + pad };
  }, [chartData, isReturnMode]);

  const subtitle = isReturnMode
    ? returnMethod === "eod_nav"
      ? "Daily TWR from stored EOD NAV (100 = range start). Auto after 4pm IST Mon–Fri."
      : returnMethod === "price_chain_gap"
        ? "Includes estimated days filled from Yahoo prices + last saved holdings (no Kite needed)."
        : "Daily return chained from 100 at range start. EOD NAV builds after market close."
    : "Day-to-day portfolio value in ₹ — today matches the Summary page.";

  return (
    <div
      className={clsx(
        "p-4 sm:p-5 h-full min-w-0 flex flex-col overflow-hidden",
        dayMovementTileSurfaceClass(dayMovement, "light", false),
        dayMovementBorderClass(dayMovement, "light")
      )}
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="kpi-label">Portfolio Performance</div>
          <div className="text-sm text-muted">{subtitle}</div>
          {showLedgerNote ? (
            <div className="text-xs text-amber-800 dark:text-amber-200 mt-1 max-w-xl">
              Based on today&apos;s holdings history (no trade ledger yet). Import
              tradebook or sync trades for cash-aware returns after sells.
            </div>
          ) : null}
        </div>
        <div className="flex flex-col items-stretch sm:items-end gap-2 shrink-0">
          <div className="flex items-center gap-1 bg-fg/[0.04] dark:bg-white/[0.05] border border-line rounded-xl p-1">
            {MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                onClick={() => setMode(m.id)}
                className={clsx(
                  "text-xs font-medium px-2.5 py-1 rounded-lg transition-all whitespace-nowrap",
                  mode === m.id
                    ? "bg-brand text-on-brand shadow-sm shadow-brand/25"
                    : "text-muted hover:text-fg hover:bg-fg/[0.04] dark:hover:bg-white/[0.06]"
                )}
              >
                {m.label}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-1 bg-fg/[0.04] dark:bg-white/[0.05] border border-line rounded-xl p-1">
            {RANGES.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => onRangeChange(r)}
                className={clsx(
                  "text-xs font-medium px-2.5 py-1 rounded-lg transition-all",
                  range === r
                    ? "bg-brand text-on-brand shadow-sm shadow-brand/25"
                    : "text-muted hover:text-fg hover:bg-fg/[0.04] dark:hover:bg-white/[0.06]"
                )}
              >
                {r}
              </button>
            ))}
          </div>
        </div>
      </div>

      {isReturnMode ? (
        <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-muted">
          <span className="inline-flex items-center gap-1.5">
            <span
              className="inline-block w-5 h-0.5 rounded"
              style={{ background: colors.brand }}
            />
            Portfolio
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span
              className="inline-block w-5 h-0.5 rounded"
              style={{ background: colors.investedStroke }}
            />
            Nifty 50
          </span>
        </div>
      ) : null}

      <div className="mt-4 w-full min-h-[260px] h-[300px] sm:h-[320px] shrink-0">
        {loading ? (
          <div className="h-full flex items-center justify-center text-muted">
            Loading…
          </div>
        ) : points.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center text-muted">
            <div className="text-sm">No performance history yet.</div>
            <div className="text-xs mt-1 max-w-md">
              Add holdings or widen the range. Daily snapshots still improve
              accuracy once they accumulate.
            </div>
          </div>
        ) : isReturnMode &&
          chartData.every(
            (p) => p.portfolio_index == null && p.nifty_index == null
          ) ? (
          <div className="h-full flex flex-col items-center justify-center text-center text-muted">
            <div className="text-sm">Return index unavailable.</div>
            <div className="text-xs mt-1 max-w-md">
              Need price history for this range. Try a shorter window or sync
              holdings.
            </div>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%" minHeight={260}>
            <AreaChart
              data={chartData}
              margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
            >
              <defs>
                <linearGradient id="gCurrent" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={colors.brand} stopOpacity={0.5} />
                  <stop offset="100%" stopColor={colors.brand} stopOpacity={0} />
                </linearGradient>
                <linearGradient id="gInvested" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={colors.investedFill} stopOpacity={1} />
                  <stop offset="100%" stopColor={colors.investedFill} stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke={colors.grid} vertical={false} />
              <XAxis
                dataKey="date"
                tick={{ fill: colors.axis, fontSize: 11 }}
                tickLine={false}
                axisLine={false}
                minTickGap={24}
              />
              <YAxis
                domain={[minY, maxY]}
                tickFormatter={(v: number) =>
                  isReturnMode ? fmtIndexTick(v) : fmtCompactInr(v)
                }
                tick={{ fill: colors.axis, fontSize: 11 }}
                tickLine={false}
                axisLine={false}
                width={isReturnMode ? 52 : 60}
              />
              <Tooltip
                cursor={{ stroke: colors.axis, strokeDasharray: 4, opacity: 0.5 }}
                content={<ChartGlassTooltip isReturnMode={isReturnMode} />}
              />
              {isReturnMode ? (
                <>
                  {/* Nifty = the faded "shadow" area (same look as Invested in Value mode), drawn first so it sits behind */}
                  <Area
                    type="monotone"
                    dataKey="nifty_index"
                    stroke={colors.investedStroke}
                    strokeWidth={1.5}
                    fill="url(#gInvested)"
                    connectNulls
                    isAnimationActive={false}
                  />
                  <Area
                    type="monotone"
                    dataKey="portfolio_index"
                    stroke={colors.brand}
                    strokeWidth={2}
                    fill="url(#gCurrent)"
                    connectNulls
                    isAnimationActive={false}
                  />
                </>
              ) : (
                <>
                  <Area
                    type="monotone"
                    dataKey="invested"
                    stroke={colors.investedStroke}
                    strokeWidth={1.5}
                    fill="url(#gInvested)"
                    isAnimationActive={false}
                  />
                  <Area
                    type="monotone"
                    dataKey="current_value"
                    stroke={colors.brand}
                    strokeWidth={2}
                    fill="url(#gCurrent)"
                    isAnimationActive={false}
                  />
                </>
              )}
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </div>
  );
}

export type { Range };
export { RANGES };
