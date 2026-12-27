/**
 * Pop-out detail for the portfolio tile — mirrors KpiBasketDetailModal.
 * Shows portfolio index vs NIFTY 50 rebased to 100 at the start of the range.
 */

import { useMemo, useState, useEffect } from "react";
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
import { ArrowDown, ArrowUp, X } from "lucide-react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useChartColors, useTheme } from "@/theme/ThemeProvider";
import { fmtNum, fmtPct, signClass } from "@/lib/format";
import { fmtTrustedNavFrom } from "@/lib/trustedNav";
import { GlassModal } from "@/components/GlassModal";

const RANGES = ["1M", "3M", "6M", "1Y"] as const;
type Range = (typeof RANGES)[number];

interface Props {
  open: boolean;
  onClose: () => void;
}

type ChartPoint = { date: string; portfolio: number | null; nifty: number | null };

function fmtIndexY(v: number): string {
  const pct = v - 100;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(1)}%`;
}

export function PortfolioDetailModal({ open, onClose }: Props) {
  const [range, setRange] = useState<Range>("3M");
  const { theme } = useTheme();
  const isDark = theme === "dark";

  useEffect(() => {
    if (open) setRange("3M");
  }, [open]);

  const { data, isLoading, isError } = useQuery({
    queryKey: ["portfolio-detail-modal", range],
    queryFn: () => api.performance("all", range),
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    enabled: open,
    placeholderData: keepPreviousData,
  });

  const chartData = useMemo((): ChartPoint[] => {
    if (!data?.points?.length) return [];
    return data.points.map((p) => ({
      date: p.date,
      portfolio: p.portfolio_index ?? null,
      nifty: p.nifty_index ?? null,
    }));
  }, [data]);

  const stats = useMemo(() => {
    const rows = chartData.filter((p) => p.portfolio != null);
    if (rows.length < 2) return null;
    const vals = rows.map((p) => p.portfolio as number);
    const high = Math.max(...vals);
    const low = Math.min(...vals);
    const start = rows[0]!.portfolio!;
    const end = rows[rows.length - 1]!.portfolio!;
    const changePct = start !== 0 ? ((end / start) - 1) * 100 : 0;
    const niftyRows = chartData.filter((p) => p.nifty != null);
    const niftyStart = niftyRows[0]?.nifty ?? null;
    const niftyEnd = niftyRows[niftyRows.length - 1]?.nifty ?? null;
    const niftyChangePct =
      niftyStart != null && niftyEnd != null && niftyStart !== 0
        ? ((niftyEnd / niftyStart) - 1) * 100
        : null;
    return {
      high,
      low,
      start,
      end,
      startDate: rows[0]!.date,
      endDate: rows[rows.length - 1]!.date,
      changePct,
      niftyChangePct,
    };
  }, [chartData]);

  const glass = {
    shine: "var(--glass-modal-shine)",
    pill: isDark ? "rgba(255,255,255,0.06)" : "rgba(255,255,255,0.55)",
    pillBorder: isDark ? "rgba(255,255,255,0.12)" : "rgba(15,23,42,0.10)",
  };

  const portfolioColor = "#f59e0b"; // amber — matches KpiBasketPanel portfolio line
  const up = (stats?.changePct ?? 0) > 0;
  const down = (stats?.changePct ?? 0) < 0;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      panelClassName="max-w-3xl p-6 rounded-3xl"
      labelledBy="portfolio-detail-modal-title"
    >
      {/* Header */}
      <div
        className="flex items-start gap-4 pb-4 mb-0"
        style={{
          borderBottom: isDark
            ? "1px solid rgba(255,255,255,0.07)"
            : "1px solid rgba(0,0,0,0.06)",
        }}
      >
        <div className="min-w-0 flex-1">
          <div className="kpi-label">Portfolio</div>
          <h2 id="portfolio-detail-modal-title" className="text-xl font-semibold">
            Your Portfolio
          </h2>
          {data?.trusted_nav_from ? (
            <p className="text-xs text-muted mt-1">
              vs NIFTY from {fmtTrustedNavFrom(data.trusted_nav_from)} (daily EOD tracking)
            </p>
          ) : null}
        </div>
        <div className="text-right shrink-0">
          <div className="text-2xl font-semibold tabular-nums">
            {stats ? fmtNum(stats.end, 2) : "—"}
          </div>
          <div
            className={clsx(
              "text-sm flex items-center justify-end gap-1",
              stats ? signClass(stats.changePct) : "text-muted"
            )}
          >
            {stats ? (
              <>
                {up ? <ArrowUp size={14} /> : down ? <ArrowDown size={14} /> : null}
                <span>{fmtPct(stats.changePct)}</span>
                <span className="text-muted ml-1">over {range}</span>
              </>
            ) : (
              <span className="text-muted">—</span>
            )}
          </div>
          {stats?.niftyChangePct != null ? (
            <div className={clsx("text-xs mt-0.5", signClass(stats.niftyChangePct))}>
              NIFTY 50: {fmtPct(stats.niftyChangePct)}
            </div>
          ) : null}
        </div>
        <button
          type="button"
          onClick={onClose}
          className="shrink-0 text-muted hover:text-fg rounded-xl p-1.5 mt-0.5 glass-control"
          aria-label="Close"
        >
          <X size={16} />
        </button>
      </div>

      {/* Range selector */}
      <div className="mt-4 flex items-center justify-between gap-2">
        <div className="kpi-label">Trend vs NIFTY 50</div>
        <div
          className="flex items-center gap-[3px] p-[3px]"
          style={{
            borderRadius: 14,
            background: glass.pill,
            border: `1px solid ${glass.pillBorder}`,
            boxShadow: `inset 0 1px 0 ${glass.shine}`,
          }}
        >
          {RANGES.map((r) => {
            const active = range === r;
            return (
              <button
                key={r}
                type="button"
                onClick={() => setRange(r)}
                className={clsx(
                  "text-xs px-2.5 py-1 font-medium transition-all",
                  active ? "text-fg" : "text-muted hover:text-fg/80"
                )}
                style={{
                  borderRadius: 10,
                  background: active
                    ? isDark
                      ? "rgba(255,255,255,0.14)"
                      : "rgba(255,255,255,0.94)"
                    : "transparent",
                  border: active
                    ? isDark
                      ? "1px solid rgba(255,255,255,0.18)"
                      : "1px solid rgba(255,255,255,0.90)"
                    : "1px solid transparent",
                  boxShadow: active
                    ? isDark
                      ? "inset 0 1px 0 rgba(255,255,255,0.20), 0 2px 8px rgba(0,0,0,0.30)"
                      : "inset 0 1px 0 rgba(255,255,255,1.0), 0 2px 6px rgba(0,0,0,0.07)"
                    : undefined,
                }}
              >
                {r}
              </button>
            );
          })}
        </div>
      </div>

      {/* Chart */}
      <div className="mt-3 h-[280px]">
        {isError ? (
          <div className="h-full flex items-center justify-center text-sm text-neg">
            Couldn&apos;t load portfolio data. Try again in a bit.
          </div>
        ) : isLoading ? (
          <div className="h-full rounded-xl bg-hover animate-pulse" />
        ) : !chartData.length ? (
          <div className="h-full rounded-xl border border-dashed border-line flex items-center justify-center text-sm text-muted">
            No portfolio history available for this range yet.
          </div>
        ) : (
          <PortfolioDetailChart chartData={chartData} portfolioColor={portfolioColor} />
        )}
      </div>

      {/* Stats */}
      {stats ? (
        <div className="mt-4 grid grid-cols-2 sm:grid-cols-4 gap-3">
          <Stat label={`Start (${stats.startDate})`} value={fmtNum(stats.start, 2)} />
          <Stat label={`End (${stats.endDate})`} value={fmtNum(stats.end, 2)} />
          <Stat label={`${range} High`} value={fmtNum(stats.high, 2)} />
          <Stat label={`${range} Low`} value={fmtNum(stats.low, 2)} />
          <div className="col-span-2 sm:col-span-4 text-sm text-muted">
            Portfolio index (100 = start of range) · NIFTY 50 shown faint for comparison.
          </div>
        </div>
      ) : null}
    </GlassModal>
  );
}

function PortfolioDetailChart({
  chartData,
  portfolioColor,
}: {
  chartData: ChartPoint[];
  portfolioColor: string;
}) {
  const colors = useChartColors();
  const niftyColor = colors.axis;

  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="portfolio-detail-grad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={portfolioColor} stopOpacity={0.35} />
            <stop offset="100%" stopColor={portfolioColor} stopOpacity={0} />
          </linearGradient>
          <linearGradient id="portfolio-detail-nifty" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={niftyColor} stopOpacity={0.12} />
            <stop offset="100%" stopColor={niftyColor} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={colors.grid} vertical={false} />
        <XAxis
          dataKey="date"
          tick={{ fill: colors.axis, fontSize: 11 }}
          tickLine={false}
          axisLine={false}
          minTickGap={36}
        />
        <YAxis
          domain={["dataMin - 2", "dataMax + 2"]}
          tickFormatter={fmtIndexY}
          tick={{ fill: colors.axis, fontSize: 11 }}
          tickLine={false}
          axisLine={false}
          width={48}
        />
        <Tooltip
          cursor={{ stroke: colors.axis, strokeDasharray: 4, opacity: 0.4 }}
          contentStyle={{
            background: "var(--glass-popover-bg)",
            backdropFilter: "blur(var(--glass-popover-blur)) saturate(1.85)",
            WebkitBackdropFilter: "blur(var(--glass-popover-blur)) saturate(1.85)",
            border: "1px solid var(--glass-popover-border)",
            borderRadius: 12,
            fontSize: 12,
            boxShadow: "inset 0 1px 0 var(--glass-popover-shine), var(--glass-popover-shadow)",
          }}
          labelStyle={{ color: colors.tooltipLabel }}
          formatter={(value: number | string, name: string) => [
            typeof value === "number" && !Number.isNaN(value) ? fmtNum(value, 2) : "—",
            name === "portfolio" ? "Your Portfolio" : "NIFTY 50",
          ]}
        />
        {/* NIFTY behind portfolio */}
        <Area
          type="monotone"
          dataKey="nifty"
          name="nifty"
          stroke={niftyColor}
          strokeWidth={1}
          strokeOpacity={0.45}
          fill="url(#portfolio-detail-nifty)"
          connectNulls
          isAnimationActive={false}
        />
        {/* Portfolio in front */}
        <Area
          type="monotone"
          dataKey="portfolio"
          name="portfolio"
          stroke={portfolioColor}
          strokeWidth={2}
          fill="url(#portfolio-detail-grad)"
          connectNulls
          isAnimationActive={false}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

function Stat({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="glass-well p-2.5">
      <div className="text-[11px] uppercase tracking-wider text-muted truncate">{label}</div>
      <div className="text-sm font-semibold tabular-nums mt-0.5">{value}</div>
    </div>
  );
}
