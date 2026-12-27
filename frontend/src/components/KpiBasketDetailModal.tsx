/**
 * Pop-out detail for one KPI basket line — mirrors IndexDetailModal glass + layout.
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
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useChartColors, useTheme } from "@/theme/ThemeProvider";
import type { BasketPerformanceSeries } from "@/types/api";
import { fmtNum, fmtPct, signClass } from "@/lib/format";
import { GlassModal } from "@/components/GlassModal";

const RANGES = ["1M", "3M", "6M", "1Y"] as const;
type Range = (typeof RANGES)[number];

export type KpiBasketSeriesId = "momentum" | "trend" | "fundamental";

interface Props {
  seriesId: KpiBasketSeriesId | null;
  label: string | null;
  open: boolean;
  onClose: () => void;
  topN?: number;
  cadence?: string;
}

type ChartPoint = { date: string; kpi: number | null; nifty: number | null };

function buildChartPoints(
  data: BasketPerformanceSeries | undefined,
  seriesId: KpiBasketSeriesId
): ChartPoint[] {
  if (!data?.series?.length) return [];
  const kpi = data.series.find((s) => s.id === seriesId);
  const nifty = data.series.find((s) => s.id === "nifty50");
  const dates = new Set<string>();
  kpi?.points.forEach((p) => dates.add(p.date));
  nifty?.points.forEach((p) => dates.add(p.date));
  const sorted = [...dates].sort();
  const kpiMap = new Map(kpi?.points.map((p) => [p.date, p.index_value ?? null]));
  const niftyMap = new Map(nifty?.points.map((p) => [p.date, p.index_value ?? null]));
  return sorted.map((date) => ({
    date,
    kpi: kpiMap.get(date) ?? null,
    nifty: niftyMap.get(date) ?? null,
  }));
}

function fmtIndexY(v: number): string {
  const pct = v - 100;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(1)}%`;
}

export function KpiBasketDetailModal({
  seriesId,
  label,
  open,
  onClose,
  topN = 7,
  cadence = "W",
}: Props) {
  const [range, setRange] = useState<Range>("3M");
  const { theme } = useTheme();
  const isDark = theme === "dark";

  useEffect(() => {
    if (open) setRange("3M");
  }, [open, seriesId]);

  const { data, isLoading, isError } = useQuery({
    queryKey: ["kpi-basket-detail-modal", range, topN, cadence],
    queryFn: () => api.basketPerformanceCached(range, topN, cadence),
    staleTime: 30_000,
    enabled: open && seriesId != null,
  });

  const chartData = useMemo(
    () => (seriesId ? buildChartPoints(data, seriesId) : []),
    [data, seriesId]
  );

  const stats = useMemo(() => {
    const rows = chartData.filter((p) => p.kpi != null && !Number.isNaN(p.kpi));
    if (rows.length < 2) return null;
    const vals = rows.map((p) => p.kpi as number);
    const high = Math.max(...vals);
    const low = Math.min(...vals);
    const start = rows[0]!.kpi!;
    const end = rows[rows.length - 1]!.kpi!;
    const changePct = start !== 0 ? ((end / start) - 1) * 100 : 0;
    return {
      high,
      low,
      start,
      end,
      startDate: rows[0]!.date,
      endDate: rows[rows.length - 1]!.date,
      changePct,
    };
  }, [chartData]);

  const glass = {
    shine: "var(--glass-modal-shine)",
    pill: isDark ? "rgba(255,255,255,0.06)" : "rgba(255,255,255,0.55)",
    pillBorder: isDark ? "rgba(255,255,255,0.12)" : "rgba(15,23,42,0.10)",
  };

  if (!open || !seriesId || !label) return null;

  const up = (stats?.changePct ?? 0) > 0;
  const down = (stats?.changePct ?? 0) < 0;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      panelClassName="max-w-3xl p-6 rounded-3xl"
      labelledBy="kpi-basket-detail-modal-title"
    >
      <div
        className="flex items-start gap-4 pb-4 mb-0"
        style={{
          borderBottom: isDark ? "1px solid rgba(255,255,255,0.07)" : "1px solid rgba(0,0,0,0.06)",
        }}
      >
        <div className="min-w-0 flex-1">
          <div className="kpi-label">KPI basket</div>
          <h2 id="kpi-basket-detail-modal-title" className="text-xl font-semibold">
            {label}
          </h2>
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

      <div className="mt-3 h-[280px]">
        {isError ? (
          <div className="h-full flex items-center justify-center text-sm text-neg">
            Couldn&apos;t load basket data. Try again in a bit.
          </div>
        ) : isLoading ? (
          <div className="h-full rounded-xl bg-hover animate-pulse" />
        ) : !chartData.length ? (
          <div className="h-full rounded-xl border border-dashed border-line flex items-center justify-center text-sm text-muted">
            No history available for this range yet.
          </div>
        ) : (
          <BasketDetailChart chartData={chartData} seriesId={seriesId} />
        )}
      </div>

      {stats ? (
        <div className="mt-4 grid grid-cols-2 sm:grid-cols-4 gap-3">
          <Stat label={`Start (${stats.startDate})`} value={fmtNum(stats.start, 2)} />
          <Stat label={`End (${stats.endDate})`} value={fmtNum(stats.end, 2)} />
          <Stat label={`${range} High`} value={fmtNum(stats.high, 2)} />
          <Stat label={`${range} Low`} value={fmtNum(stats.low, 2)} />
          <div className="col-span-2 sm:col-span-4 text-sm text-muted">
            Basket index (100 = start of range) · NIFTY 50 shown faint for context.
          </div>
        </div>
      ) : null}
    </GlassModal>
  );
}

function BasketDetailChart({
  chartData,
  seriesId,
}: {
  chartData: ChartPoint[];
  seriesId: KpiBasketSeriesId;
}) {
  const colors = useChartColors();
  const kpiColor =
    seriesId === "momentum" ? colors.brand : seriesId === "trend" ? "#22c55e" : "#f97316";
  const niftyColor = colors.axis;
  const gradKpi = `kpi-detail-${seriesId}`;

  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id={gradKpi} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={kpiColor} stopOpacity={0.35} />
            <stop offset="100%" stopColor={kpiColor} stopOpacity={0} />
          </linearGradient>
          <linearGradient id="kpi-detail-nifty" x1="0" y1="0" x2="0" y2="1">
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
            name === "kpi" ? "Basket" : "NIFTY 50",
          ]}
        />
        <Area
          type="monotone"
          dataKey="nifty"
          name="nifty"
          stroke={niftyColor}
          strokeWidth={1}
          strokeOpacity={0.45}
          fill="url(#kpi-detail-nifty)"
          connectNulls
          isAnimationActive={false}
        />
        <Area
          type="monotone"
          dataKey="kpi"
          name="kpi"
          stroke={kpiColor}
          strokeWidth={2}
          fill={`url(#${gradKpi})`}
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
