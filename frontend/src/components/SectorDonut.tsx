import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { SectorSlice } from "@/types/api";
import { SpotlightCard } from "@/components/SpotlightCard";
import { fmtCompactInr } from "@/lib/format";
import { glassPopoverTheme } from "@/lib/glassPopoverTheme";
import { useTheme } from "@/theme/ThemeProvider";

const PALETTE_DARK = [
  "#7c9cff",
  "#22c55e",
  "#f59e0b",
  "#ef4444",
  "#14b8a6",
  "#a78bfa",
  "#f472b6",
  "#38bdf8",
  "#fb923c",
  "#84cc16",
  "#e879f9",
  "#94a3b8",
];

const PALETTE_LIGHT = [
  "#4f6bed",
  "#16a34a",
  "#d97706",
  "#dc2626",
  "#0d9488",
  "#7c3aed",
  "#db2777",
  "#0284c7",
  "#ea580c",
  "#65a30d",
  "#c026d3",
  "#64748b",
];

interface Props {
  sectors: SectorSlice[];
  title?: string;
  /** Sidebar: stacked chart + 2-col legend for narrow right column. */
  layout?: "default" | "sidebar";
}

export function SectorDonut({
  sectors,
  title = "Sector Allocation",
  layout = "default",
}: Props) {
  const { theme } = useTheme();
  const isDark = theme === "dark";
  const popover = glassPopoverTheme(isDark);
  const palette = isDark ? PALETTE_DARK : PALETTE_LIGHT;
  const data = sectors.length > 0 ? sectors : [];
  const total = data.reduce((s, x) => s + x.value, 0);

  return (
    <SpotlightCard className="w-full min-w-0 max-w-full">
      <div className="card w-full p-4 min-w-0 max-w-full overflow-hidden">
      <div className="kpi-label">{title}</div>
      {data.length === 0 ? (
        <div className="mt-6 h-40 flex items-center justify-center text-muted text-sm">
          No sector data available
        </div>
      ) : layout === "sidebar" ? (
        <div className="mt-3 flex flex-col gap-4 min-w-0 w-full">
          <div className="flex justify-center w-full">
            <div className="w-[168px] h-[168px] shrink-0">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={data}
                    dataKey="value"
                    nameKey="sector"
                    innerRadius={44}
                    outerRadius={72}
                    paddingAngle={1}
                    stroke="none"
                  >
                    {data.map((_, i) => (
                      <Cell key={i} fill={palette[i % palette.length]} />
                    ))}
                  </Pie>
                  <Tooltip
                    contentStyle={{
                      ...popover.card,
                      borderRadius: 12,
                      fontSize: 12,
                      color: popover.heading,
                    }}
                    itemStyle={{ color: popover.heading }}
                    formatter={(value: number, _name, item: any) => [
                      `${fmtCompactInr(value)} (${item.payload.pct.toFixed(1)}%)`,
                      item.payload.sector,
                    ]}
                  />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-x-3 gap-y-2 w-full min-w-0">
            {data.map((s, i) => (
              <div key={s.sector} className="flex items-center gap-2 text-xs min-w-0">
                <span
                  className="w-2.5 h-2.5 rounded-full shrink-0"
                  style={{ background: palette[i % palette.length] }}
                />
                <span className="truncate flex-1 min-w-0">{s.sector}</span>
                <span className="text-muted tabular-nums shrink-0">
                  {((s.value / (total || 1)) * 100).toFixed(1)}%
                </span>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="mt-2 flex flex-wrap gap-4 min-w-0">
          <div className="w-[160px] h-[160px] shrink-0 mx-auto sm:mx-0">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={data}
                  dataKey="value"
                  nameKey="sector"
                  innerRadius={42}
                  outerRadius={70}
                  paddingAngle={1}
                  stroke="none"
                >
                  {data.map((_, i) => (
                    <Cell key={i} fill={palette[i % palette.length]} />
                  ))}
                </Pie>
                <Tooltip
                  contentStyle={{
                    ...popover.card,
                    borderRadius: 12,
                    fontSize: 12,
                    color: popover.heading,
                  }}
                  itemStyle={{ color: popover.heading }}
                  formatter={(value: number, _name, item: any) => [
                    `${fmtCompactInr(value)} (${item.payload.pct.toFixed(1)}%)`,
                    item.payload.sector,
                  ]}
                />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="flex-1 min-w-0 space-y-1.5 overflow-auto max-h-[180px] pr-1">
            {data.map((s, i) => (
              <div key={s.sector} className="flex items-center gap-2 text-xs">
                <span
                  className="w-2.5 h-2.5 rounded-full shrink-0"
                  style={{ background: palette[i % palette.length] }}
                />
                <span className="truncate flex-1">{s.sector}</span>
                <span className="text-muted tabular-nums">
                  {((s.value / (total || 1)) * 100).toFixed(1)}%
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
    </SpotlightCard>
  );
}
