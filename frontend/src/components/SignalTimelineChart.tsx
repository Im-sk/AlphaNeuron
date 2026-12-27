/**
 * Momentum score timeline with classification flip markers.
 * Omits itself when there is no history for the symbol.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceDot,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fetchSignalTimeline } from "@/api/signalTimelineApi";
import { glassPopoverTheme, isDarkTheme } from "@/lib/glassPopoverTheme";
import { GlassPopoverMiniTile } from "@/components/GlassPopover";
import { useChartColors } from "@/theme/ThemeProvider";
import { fmtNum } from "@/lib/format";
import type { SignalTimelinePoint } from "@/types/signalTimeline";

interface Props {
  symbol: string;
  days?: number;
  height?: number;
}

type ChartRow = SignalTimelinePoint & { flipLabel?: string | null };

function TimelineTooltip({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: Array<{ payload: ChartRow }>;
  label?: string | number;
}) {
  if (!active || !payload?.length) return null;
  const row = payload[0]?.payload;
  if (!row) return null;
  const dark = isDarkTheme();
  const T = glassPopoverTheme(dark);

  return (
    <div
      className="dropdown-open overflow-hidden pointer-events-none"
      style={{ borderRadius: 18, minWidth: 200, ...T.card }}
    >
      <div className="px-3.5 pt-3 pb-2" style={{ borderBottom: `1px solid ${T.divider}` }}>
        <div
          className="text-[10px] font-semibold uppercase tracking-[0.12em]"
          style={{ color: T.label }}
        >
          {String(label ?? row.date)}
        </div>
      </div>
      <div className="p-3 grid grid-cols-1 gap-2">
        <GlassPopoverMiniTile
          label="Momentum"
          value={row.momentum_score != null ? fmtNum(row.momentum_score, 1) : "—"}
          theme={T}
        />
        <GlassPopoverMiniTile
          label="Class"
          value={row.classification ?? "—"}
          theme={T}
        />
        {row.flipLabel ? (
          <GlassPopoverMiniTile label="Flip" value={row.flipLabel} theme={T} />
        ) : null}
      </div>
    </div>
  );
}

export function SignalTimelineChart({ symbol, days = 180, height = 220 }: Props) {
  const colors = useChartColors();
  const q = useQuery({
    queryKey: ["signal-timeline", symbol, days],
    queryFn: () => fetchSignalTimeline(symbol, days),
    enabled: Boolean(symbol?.trim()),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  if (!symbol?.trim()) return null;

  if (q.isLoading && !q.data) {
    return (
      <section className="card p-4" style={{ minHeight: height + 56 }}>
        <h3 className="text-sm font-semibold">Signal timeline</h3>
        <p className="mt-2 text-[11px] text-muted">Loading…</p>
      </section>
    );
  }

  const data = q.data;
  if (!data || data.points.length === 0) return null;

  const flipByDate = new Map(
    (data.flips ?? []).map((f) => [f.date, `${f.from} → ${f.to}`])
  );
  const chartData: ChartRow[] = data.points.map((p) => ({
    ...p,
    flipLabel: flipByDate.get(p.date) ?? null,
  }));
  const flipPoints = chartData.filter((p) => p.flipLabel);

  return (
    <section className="card p-4">
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold">Signal timeline</h3>
        <span className="text-[11px] text-muted">
          {data.symbol} · {data.days}d · {data.flips.length} flip
          {data.flips.length === 1 ? "" : "s"}
        </span>
      </div>
      <ResponsiveContainer width="100%" height={height}>
        <AreaChart data={chartData} margin={{ top: 12, right: 8, left: 0, bottom: 0 }}>
          <defs>
            <linearGradient id="sig-mom-grad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#0ea5e9" stopOpacity={0.35} />
              <stop offset="100%" stopColor="#0ea5e9" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke={colors.grid} vertical={false} />
          <XAxis
            dataKey="date"
            tick={{ fill: colors.axis, fontSize: 10 }}
            tickLine={false}
            axisLine={false}
            minTickGap={28}
            label={{
              value: "Date",
              position: "insideBottomRight",
              offset: -2,
              fill: colors.axis,
              fontSize: 10,
            }}
          />
          <YAxis
            domain={[0, 100]}
            tick={{ fill: colors.axis, fontSize: 10 }}
            tickLine={false}
            axisLine={false}
            width={36}
            label={{
              value: "Momentum",
              angle: -90,
              position: "insideLeft",
              fill: colors.axis,
              fontSize: 10,
            }}
          />
          <Tooltip content={<TimelineTooltip />} />
          <Area
            type="monotone"
            dataKey="momentum_score"
            name="Momentum"
            stroke="#0ea5e9"
            strokeWidth={2}
            fill="url(#sig-mom-grad)"
            connectNulls
            isAnimationActive={false}
          />
          {flipPoints.map((p) => (
            <ReferenceDot
              key={`flip-${p.date}`}
              x={p.date}
              y={p.momentum_score ?? 0}
              r={5}
              fill="#f59e0b"
              stroke="#fff"
              strokeWidth={1.5}
              ifOverflow="extendDomain"
            />
          ))}
        </AreaChart>
      </ResponsiveContainer>
      {flipPoints.length > 0 ? (
        <p className="mt-1 text-[10px] text-muted">
          Amber dots mark classification flips
          {flipPoints.slice(0, 3).map((p) => (
            <span key={p.date}>
              {" · "}
              {p.date}: {p.flipLabel}
            </span>
          ))}
          {flipPoints.length > 3 ? ` · +${flipPoints.length - 3} more` : ""}
        </p>
      ) : null}
    </section>
  );
}
