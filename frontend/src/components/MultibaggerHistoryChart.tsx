/**
 * Quarterly multibagger score trend chart.
 */

import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useChartColors } from "@/theme/ThemeProvider";
import type { MultibaggerSnapshot } from "@/types/api";
import { fmtNum } from "@/lib/format";

interface Props {
  snapshots: MultibaggerSnapshot[];
  height?: number;
}

export function MultibaggerHistoryChart({ snapshots, height = 200 }: Props) {
  const colors = useChartColors();
  const data = snapshots.map((s) => ({
    label: s.quarter_label,
    score: s.multibagger_score,
    delta: s.score_delta,
  }));

  if (data.length < 2) {
    return (
      <div
        className="flex items-center justify-center text-sm text-muted rounded-xl border border-border bg-muted/5"
        style={{ height }}
      >
        Save at least two quarterly snapshots to see the trend.
      </div>
    );
  }

  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="mb-score-grad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#6366f1" stopOpacity={0.35} />
            <stop offset="100%" stopColor="#6366f1" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={colors.grid} vertical={false} />
        <XAxis
          dataKey="label"
          tick={{ fill: colors.axis, fontSize: 10 }}
          tickLine={false}
          axisLine={false}
        />
        <YAxis
          domain={[0, 100]}
          tick={{ fill: colors.axis, fontSize: 10 }}
          tickLine={false}
          axisLine={false}
          width={36}
        />
        <Tooltip
          contentStyle={{
            background: colors.tooltipBg,
            border: `1px solid ${colors.tooltipBorder}`,
            borderRadius: 8,
            fontSize: 12,
          }}
          formatter={(value: number) => [fmtNum(value, 1), "Score"]}
        />
        <Area
          type="monotone"
          dataKey="score"
          stroke="#6366f1"
          strokeWidth={2}
          fill="url(#mb-score-grad)"
          connectNulls
          isAnimationActive={false}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}
