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
import { ArrowDown, ArrowUp, X } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useChartColors } from "@/theme/ThemeProvider";
import type { IndexHistory, IndexTile } from "@/types/api";
import { fmtCompactInr, fmtNum, fmtPct, signClass } from "@/lib/format";
import { GlassModal } from "@/components/GlassModal";

const RANGES = ["1M", "3M", "6M", "1Y", "3Y", "5Y"] as const;
type Range = (typeof RANGES)[number];

interface Props {
  tile: IndexTile | null;
  open: boolean;
  onClose: () => void;
}

export function IndexDetailModal({ tile, open, onClose }: Props) {
  const [range, setRange] = useState<Range>("3M");

  const { data, isLoading, isError } = useQuery({
    queryKey: ["indices-history", range],
    queryFn: () => api.indicesHistory(range),
    staleTime: 5 * 60 * 1000,
    enabled: open,
  });

  const history: IndexHistory | undefined = useMemo(() => {
    if (!tile || !data) return undefined;
    return data.find((h) => h.symbol === tile.symbol);
  }, [data, tile]);

  if (!open || !tile) return null;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      panelClassName="max-w-3xl p-6 rounded-3xl"
      labelledBy="index-detail-modal-title"
    >
      <Header tile={tile} onClose={onClose} />

      {/* Range switcher — unified neutral Liquid Glass pill track */}
      <div className="mt-4 flex items-center justify-between gap-2">
        <div className="kpi-label">Trend over time</div>
        <div className="glass-well inline-flex items-center gap-0.5 rounded-full p-1">
          {RANGES.map((r) => {
            const active = range === r;
            return (
              <button
                key={r}
                type="button"
                onClick={() => setRange(r)}
                className={clsx(
                  "rounded-full px-2.5 py-1 text-xs font-medium transition-all",
                  active
                    ? "glass-lens-thumb text-fg"
                    : "text-muted hover:text-fg",
                )}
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
            Couldn't load history. Try again in a bit.
          </div>
        ) : isLoading || !history ? (
          <div className="h-full w-full rounded-xl skeleton" />
        ) : (
          <DetailChart history={history} />
        )}
      </div>

      {history && history.points.length > 1 ? (
        <RangeStats history={history} range={range} />
      ) : !isError && (isLoading || !history) ? (
        <RangeStatsSkeleton />
      ) : null}
    </GlassModal>
  );
}

function Header({
  tile,
  onClose,
}: {
  tile: IndexTile;
  onClose: () => void;
}) {
  const up = (tile.day_change ?? 0) > 0;
  const down = (tile.day_change ?? 0) < 0;

  return (
    <div className="flex items-start gap-4 pb-4 mb-0 border-b border-line">
      {/* left: symbol + name */}
      <div className="min-w-0 flex-1">
        <div className="kpi-label">{tile.symbol}</div>
        <h2 id="index-detail-modal-title" className="text-xl font-semibold">
          {tile.display_name}
        </h2>
      </div>

      {/* centre-right: price + change — stays clear of the close button */}
      <div className="text-right shrink-0">
        <div className="text-2xl font-semibold tabular-nums">
          {fmtNum(tile.last_price, 2)}
        </div>
        <div
          className={clsx(
            "text-sm flex items-center justify-end gap-1",
            signClass(tile.day_change)
          )}
        >
          {up ? <ArrowUp size={14} /> : down ? <ArrowDown size={14} /> : null}
          <span>
            {tile.day_change !== null ? tile.day_change.toFixed(2) : "—"} (
            {fmtPct(tile.day_change_pct)})
          </span>
          <span className="text-muted ml-1">today</span>
        </div>
      </div>

      {/* close button — lives in the flow, never overlaps price */}
      <button
        type="button"
        onClick={onClose}
        className="shrink-0 text-muted hover:text-fg rounded-xl p-1.5 mt-0.5 glass-control"
        aria-label="Close"
      >
        <X size={16} />
      </button>
    </div>
  );
}

function DetailChart({ history }: { history: IndexHistory }) {
  const colors = useChartColors();
  const up = (history.change ?? 0) > 0;
  const down = (history.change ?? 0) < 0;
  const color = up ? "var(--pos)" : down ? "var(--neg)" : colors.brand;
  const gradId = `idx-grad-${history.symbol.replace(/[^a-zA-Z0-9]/g, "")}`;

  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart
        data={history.points}
        margin={{ top: 10, right: 12, left: 0, bottom: 6 }}
      >
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.35} />
            <stop offset="100%" stopColor={color} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={colors.grid} vertical={false} />
        <XAxis
          dataKey="date"
          tick={{ fill: colors.axis, fontSize: 11 }}
          tickLine={false}
          axisLine={false}
          tickMargin={8}
          padding={{ left: 10, right: 8 }}
          minTickGap={40}
        />
        <YAxis
          domain={[(min: number) => min * 0.995, (max: number) => max * 1.005]}
          tickFormatter={(v: number) => fmtCompactInr(v).replace("₹", "")}
          tick={{ fill: colors.axis, fontSize: 11 }}
          tickLine={false}
          axisLine={false}
          tickMargin={6}
          width={56}
        />
        <Tooltip
          cursor={{ stroke: colors.axis, strokeDasharray: 4, opacity: 0.4 }}
          contentStyle={{
            background: "var(--glass-popover-bg)",
            backdropFilter: "blur(var(--glass-popover-blur)) saturate(1.8)",
            WebkitBackdropFilter: "blur(var(--glass-popover-blur)) saturate(1.8)",
            border: "1px solid var(--glass-popover-border)",
            borderRadius: 12,
            fontSize: 12,
            boxShadow: "var(--glass-popover-shadow)",
          }}
          labelStyle={{ color: colors.tooltipLabel }}
          formatter={(v: number) => [fmtNum(v, 2), "Close"]}
        />
        <Area
          type="monotone"
          dataKey="close"
          stroke={color}
          strokeWidth={2}
          fill={`url(#${gradId})`}
          isAnimationActive={false}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

function RangeStats({
  history,
  range,
}: {
  history: IndexHistory;
  range: string;
}) {
  const stats = useMemo(() => {
    const closes = history.points.map((p) => p.close);
    const high = Math.max(...closes);
    const low = Math.min(...closes);
    const start = history.points[0];
    const end = history.points[history.points.length - 1];
    return { high, low, start, end };
  }, [history]);

  return (
    <div className="mt-4 grid grid-cols-2 sm:grid-cols-4 gap-3">
      <Stat label={`Start (${stats.start.date})`} value={fmtNum(stats.start.close, 2)} />
      <Stat label={`End (${stats.end.date})`} value={fmtNum(stats.end.close, 2)} />
      <Stat label={`${range} High`} value={fmtNum(stats.high, 2)} />
      <Stat label={`${range} Low`} value={fmtNum(stats.low, 2)} />
      <div className="col-span-2 sm:col-span-4 text-sm text-muted">
        Over {range}:{" "}
        <span className={clsx("font-medium", signClass(history.change_pct))}>
          {fmtPct(history.change_pct)}
        </span>{" "}
        ({fmtNum(history.change, 2)} points)
      </div>
    </div>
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
      <div className="text-[11px] uppercase tracking-wider text-muted truncate">
        {label}
      </div>
      <div className="text-sm font-semibold tabular-nums mt-0.5">{value}</div>
    </div>
  );
}

function RangeStatsSkeleton() {
  return (
    <div className="mt-4 grid grid-cols-2 sm:grid-cols-4 gap-3" aria-hidden>
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="glass-well skeleton h-[58px] rounded-[0.875rem]" />
      ))}
      <div className="col-span-2 sm:col-span-4 h-5 w-48 skeleton" />
    </div>
  );
}
