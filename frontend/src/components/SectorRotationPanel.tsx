/**
 * H9 — Sector rotation dashboard (deterministic).
 * Lead mounts on Analyze → "Sector Rotation"; this lane does not wire routes/pages.
 */

import { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import {
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";
import { sectorRotationApi } from "@/api/sectorRotationApi";
import type {
  RotationQuadrant,
  SectorRotationRow,
  SectorRotationWindowMetrics,
} from "@/types/sectorRotation";
import { useChartColors, useTheme } from "@/theme/ThemeProvider";
import { glassPopoverTheme, isDarkTheme } from "@/lib/glassPopoverTheme";
import { GlassPopoverMiniTile } from "@/components/GlassPopover";

const CHART_HEIGHT = 360;

const QUAD_COLORS: Record<RotationQuadrant, { light: string; dark: string; chipClass: string }> = {
  Leading: {
    light: "#15803d",
    dark: "#30d158",
    chipClass: "chip-pos text-pos-strong dark:text-pos",
  },
  Weakening: {
    light: "#92400e",
    dark: "#ffb340",
    chipClass: "chip-warn text-warn-strong dark:text-warn",
  },
  Lagging: {
    light: "#b91c1c",
    dark: "#ff453a",
    chipClass: "chip-neg text-neg-strong dark:text-neg",
  },
  Improving: {
    light: "#0071e3",
    dark: "#2997ff",
    chipClass: "chip-brand text-brand",
  },
};

type SortKey =
  | "sector"
  | "rs5"
  | "rs10"
  | "rs20"
  | "rank5"
  | "rank10"
  | "rank20"
  | "d5"
  | "d10"
  | "d20"
  | "quadrant";

type ScatterPt = {
  sector: string;
  x: number;
  y: number;
  quadrant: RotationQuadrant;
  member_count: number;
  thin_coverage: boolean;
};

function pct(v: number | null | undefined, digits = 2): string {
  if (v == null || Number.isNaN(v)) return "—";
  return `${(v * 100).toFixed(digits)}%`;
}

function fmtRankChange(d: number | null | undefined): { text: string; cls: string } {
  if (d == null || Number.isNaN(d)) return { text: "—", cls: "text-muted" };
  if (d > 0) return { text: `↑${d}`, cls: "text-pos-strong dark:text-pos font-medium" };
  if (d < 0) return { text: `↓${Math.abs(d)}`, cls: "text-neg-strong dark:text-neg font-medium" };
  return { text: "•", cls: "text-muted" };
}

function win(
  row: SectorRotationRow,
  w: number
): SectorRotationWindowMetrics | undefined {
  return row.windows[String(w)];
}

function RotationTooltip({ active, payload }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const row = payload[0]?.payload as ScatterPt | undefined;
  if (!row) return null;
  const dark = isDarkTheme();
  const T = glassPopoverTheme(dark);
  return (
    <div
      className="glass-popover dropdown-open overflow-hidden pointer-events-none"
      style={{ borderRadius: 18, minWidth: 220 }}
    >
      <div className="px-3.5 pt-3 pb-2" style={{ borderBottom: `1px solid ${T.divider}` }}>
        <div className="text-sm font-semibold" style={{ color: T.heading }}>
          {row.sector}
        </div>
        <div
          className="text-[11px] font-semibold uppercase tracking-[0.12em] mt-0.5"
          style={{ color: T.label }}
        >
          {row.quadrant}
          {row.thin_coverage ? " · thin" : ""}
        </div>
      </div>
      <div className="p-3 grid grid-cols-2 gap-2">
        <GlassPopoverMiniTile
          label="RS level"
          value={pct(row.x)}
          theme={T}
        />
        <GlassPopoverMiniTile
          label="RS change"
          value={pct(row.y)}
          theme={T}
        />
        <GlassPopoverMiniTile
          label="Members"
          value={String(row.member_count)}
          theme={T}
        />
      </div>
    </div>
  );
}

function SortHeader({
  label,
  active,
  dir,
  onClick,
  className,
}: {
  label: string;
  active: boolean;
  dir: "asc" | "desc";
  onClick: () => void;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={clsx(
        "text-[11px] font-semibold uppercase tracking-wide transition-colors py-1.5 sm:py-0",
        active ? "text-fg" : "text-muted hover:text-fg",
        className
      )}
    >
      {label}
      {active ? (dir === "asc" ? " ↑" : " ↓") : ""}
    </button>
  );
}

export interface SectorRotationPanelProps {
  windows?: string;
  height?: number;
  className?: string;
}

export function SectorRotationPanel({
  windows = "5,10,20",
  height = CHART_HEIGHT,
  className,
}: SectorRotationPanelProps) {
  const colors = useChartColors();
  const { theme } = useTheme();
  const dark = theme === "dark";
  const [sortKey, setSortKey] = useState<SortKey>("rank20");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");

  const q = useQuery({
    queryKey: ["sector-rotation", windows],
    queryFn: () => sectorRotationApi.snapshot(windows),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  const points: ScatterPt[] = useMemo(() => {
    const rows = q.data?.sectors ?? [];
    return rows
      .filter(
        (
          r
        ): r is SectorRotationRow & {
          rs_level: number;
          rs_change: number;
          quadrant: RotationQuadrant;
        } =>
          r.rs_level != null &&
          r.rs_change != null &&
          r.quadrant != null &&
          Number.isFinite(r.rs_level) &&
          Number.isFinite(r.rs_change)
      )
      .map((r) => ({
        sector: r.sector,
        x: r.rs_level,
        y: r.rs_change,
        quadrant: r.quadrant,
        member_count: r.member_count,
        thin_coverage: r.thin_coverage,
      }));
  }, [q.data]);

  const sortedRows = useMemo(() => {
    const rows = [...(q.data?.sectors ?? [])];
    const mul = sortDir === "asc" ? 1 : -1;
    const num = (v: number | null | undefined) =>
      v == null || Number.isNaN(v) ? (sortDir === "asc" ? 1e9 : -1e9) : v;
    rows.sort((a, b) => {
      switch (sortKey) {
        case "sector":
          return mul * a.sector.localeCompare(b.sector);
        case "rs5":
          return mul * (num(win(a, 5)?.rs) - num(win(b, 5)?.rs));
        case "rs10":
          return mul * (num(win(a, 10)?.rs) - num(win(b, 10)?.rs));
        case "rs20":
          return mul * (num(win(a, 20)?.rs) - num(win(b, 20)?.rs));
        case "rank5":
          return mul * (num(win(a, 5)?.rank) - num(win(b, 5)?.rank));
        case "rank10":
          return mul * (num(win(a, 10)?.rank) - num(win(b, 10)?.rank));
        case "rank20":
          return mul * (num(win(a, 20)?.rank) - num(win(b, 20)?.rank));
        case "d5":
          return mul * (num(win(a, 5)?.rank_change) - num(win(b, 5)?.rank_change));
        case "d10":
          return mul * (num(win(a, 10)?.rank_change) - num(win(b, 10)?.rank_change));
        case "d20":
          return mul * (num(win(a, 20)?.rank_change) - num(win(b, 20)?.rank_change));
        case "quadrant":
          return mul * (a.quadrant ?? "").localeCompare(b.quadrant ?? "");
        default:
          return 0;
      }
    });
    return rows;
  }, [q.data, sortKey, sortDir]);

  function toggleSort(key: SortKey) {
    if (sortKey === key) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key.startsWith("rank") || key === "sector" ? "asc" : "desc");
    }
  }

  const domainX = useMemo(() => {
    if (!points.length) return [-0.05, 0.05] as [number, number];
    const xs = points.map((p) => p.x);
    const m = Math.max(0.02, ...xs.map(Math.abs)) * 1.15;
    return [-m, m] as [number, number];
  }, [points]);

  const domainY = useMemo(() => {
    if (!points.length) return [-0.05, 0.05] as [number, number];
    const ys = points.map((p) => p.y);
    const m = Math.max(0.02, ...ys.map(Math.abs)) * 1.15;
    return [-m, m] as [number, number];
  }, [points]);

  const coverage = q.data?.coverage;
  const primary = q.data?.primary_window ?? 20;

  return (
    <div className={clsx("card-data w-full p-4 sm:p-5 min-w-0 overflow-hidden", className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <div className="kpi-label font-semibold">Sector rotation</div>
          <p className="text-xs text-muted mt-1 max-w-2xl leading-relaxed">
            Equal-weight RS vs NIFTY over {windows.replace(/,/g, "/")} sessions —
            RRG quadrants on RS level vs RS change (primary {primary}d).
          </p>
        </div>
        {coverage ? (
          <p className="text-[11px] text-muted shrink-0 tabular-nums">
            Coverage {coverage.with_sector}/{coverage.ohlcv_symbols} (
            {coverage.coverage_pct.toFixed(0)}%)
            {q.data?.as_of ? ` · as of ${q.data.as_of}` : ""}
          </p>
        ) : null}
      </div>

      {/* Chart inset */}
      <div className="mt-4 glass-well p-3 sm:p-4">
        {q.isLoading ? (
          <div
            className="flex items-center justify-center text-sm text-muted h-[260px] sm:h-[var(--ch)]"
            style={{ ["--ch" as string]: `${height}px` }}
          >
            Loading sector rotation…
          </div>
        ) : q.isError ? (
          <div
            className="flex items-center justify-center text-sm text-neg-strong dark:text-neg h-[260px] sm:h-[var(--ch)]"
            style={{ ["--ch" as string]: `${height}px` }}
          >
            {q.error instanceof Error ? q.error.message : "Unavailable"}
          </div>
        ) : points.length === 0 ? (
          <div
            className="flex items-center justify-center text-sm text-muted h-[260px] sm:h-[var(--ch)]"
            style={{ ["--ch" as string]: `${height}px` }}
          >
            No eligible sectors (≥3 members with OHLCV).
          </div>
        ) : (
          <div
            className="w-full h-[260px] sm:h-[var(--ch)]"
            style={{ ["--ch" as string]: `${height}px` }}
          >
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 12, right: 16, bottom: 28, left: 8 }}>
                <CartesianGrid stroke={colors.grid} strokeDasharray="3 3" />
                <ReferenceLine x={0} stroke={colors.axis} strokeOpacity={0.45} />
                <ReferenceLine y={0} stroke={colors.axis} strokeOpacity={0.45} />
                <XAxis
                  type="number"
                  dataKey="x"
                  name="RS level"
                  domain={domainX}
                  tickFormatter={(v: number) => `${(v * 100).toFixed(0)}%`}
                  tick={{ fill: colors.axis, fontSize: 11 }}
                  tickLine={false}
                  axisLine={{ stroke: colors.grid }}
                  label={{
                    value: `RS level (eq − NIFTY, ${primary}d)`,
                    position: "insideBottom",
                    offset: -16,
                    fill: colors.axis,
                    fontSize: 11,
                  }}
                />
                <YAxis
                  type="number"
                  dataKey="y"
                  name="RS change"
                  domain={domainY}
                  tickFormatter={(v: number) => `${(v * 100).toFixed(0)}%`}
                  tick={{ fill: colors.axis, fontSize: 11 }}
                  tickLine={false}
                  axisLine={{ stroke: colors.grid }}
                  width={52}
                  label={{
                    value: "RS change (now − prev)",
                    angle: -90,
                    position: "insideLeft",
                    offset: 4,
                    fill: colors.axis,
                    fontSize: 11,
                  }}
                />
                <Tooltip
                  cursor={{ strokeDasharray: "4 4", stroke: colors.axis }}
                  content={<RotationTooltip />}
                />
                <Scatter name="Sectors" data={points} isAnimationActive={false}>
                  {points.map((p) => (
                    <Cell
                      key={p.sector}
                      fill={
                        dark
                          ? QUAD_COLORS[p.quadrant].dark
                          : QUAD_COLORS[p.quadrant].light
                      }
                      stroke={
                        dark ? "rgba(255,255,255,0.16)" : "rgba(17,17,20,0.10)"
                      }
                      strokeWidth={1}
                      opacity={p.thin_coverage ? 0.65 : 1}
                    />
                  ))}
                </Scatter>
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        )}

        {/* Quadrant legend */}
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-3">
          {(Object.keys(QUAD_COLORS) as RotationQuadrant[]).map((qName) => (
            <div key={qName} className="flex items-center gap-1.5 text-xs text-muted">
              <span
                className="w-2.5 h-2.5 rounded-full shrink-0"
                style={{
                  background: dark
                    ? QUAD_COLORS[qName].dark
                    : QUAD_COLORS[qName].light,
                }}
              />
              <span>{qName}</span>
            </div>
          ))}
          <span className="text-[11px] text-muted ml-auto">
            Leading · top-right · Weakening · Lagging · Improving
          </span>
        </div>
      </div>

      {/* Sortable sector table */}
      <div className="mt-4 overflow-x-auto rounded-xl border border-line">
        <table className="w-full text-xs min-w-[720px] border-collapse">
          <thead className="sticky top-0 z-sticky bg-table-sticky">
            <tr className="border-b border-line text-left">
              <th className="py-2.5 pl-3 pr-2 font-normal">
                <SortHeader
                  label="Sector"
                  active={sortKey === "sector"}
                  dir={sortDir}
                  onClick={() => toggleSort("sector")}
                />
              </th>
              <th className="py-2.5 px-2 text-right font-normal">
                <SortHeader
                  label="5d RS"
                  active={sortKey === "rs5"}
                  dir={sortDir}
                  onClick={() => toggleSort("rs5")}
                  className="w-full text-right"
                />
              </th>
              <th className="py-2.5 px-2 text-right font-normal">
                <SortHeader
                  label="Δrk"
                  active={sortKey === "d5"}
                  dir={sortDir}
                  onClick={() => toggleSort("d5")}
                  className="w-full text-right"
                />
              </th>
              <th className="py-2.5 px-2 text-right font-normal">
                <SortHeader
                  label="10d RS"
                  active={sortKey === "rs10"}
                  dir={sortDir}
                  onClick={() => toggleSort("rs10")}
                  className="w-full text-right"
                />
              </th>
              <th className="py-2.5 px-2 text-right font-normal">
                <SortHeader
                  label="Δrk"
                  active={sortKey === "d10"}
                  dir={sortDir}
                  onClick={() => toggleSort("d10")}
                  className="w-full text-right"
                />
              </th>
              <th className="py-2.5 px-2 text-right font-normal">
                <SortHeader
                  label="20d RS"
                  active={sortKey === "rs20"}
                  dir={sortDir}
                  onClick={() => toggleSort("rs20")}
                  className="w-full text-right"
                />
              </th>
              <th className="py-2.5 px-2 text-right font-normal">
                <SortHeader
                  label="Δrk"
                  active={sortKey === "d20"}
                  dir={sortDir}
                  onClick={() => toggleSort("d20")}
                  className="w-full text-right"
                />
              </th>
              <th className="py-2.5 pl-2 pr-3 font-normal">
                <SortHeader
                  label="Quadrant"
                  active={sortKey === "quadrant"}
                  dir={sortDir}
                  onClick={() => toggleSort("quadrant")}
                />
              </th>
            </tr>
          </thead>
          <tbody>
            {sortedRows.map((row) => {
              const d5 = fmtRankChange(win(row, 5)?.rank_change);
              const d10 = fmtRankChange(win(row, 10)?.rank_change);
              const d20 = fmtRankChange(win(row, 20)?.rank_change);
              return (
                <tr key={row.sector} className="border-b border-line/60 last:border-0 tr-hover">
                  <td className="py-2.5 pl-3 pr-2">
                    <span className="font-medium text-fg">{row.sector}</span>
                    <span className="text-muted ml-1.5 tabular-nums text-[11px]">
                      n={row.member_count}
                      {row.thin_coverage ? " · thin" : ""}
                    </span>
                  </td>
                  <td className="py-2.5 px-2 text-right tabular-nums text-fg">
                    {pct(win(row, 5)?.rs)}
                    <span className="text-muted ml-1 text-[11px]">
                      #{win(row, 5)?.rank ?? "—"}
                    </span>
                  </td>
                  <td className={clsx("py-2.5 px-2 text-right tabular-nums", d5.cls)}>
                    {d5.text}
                  </td>
                  <td className="py-2.5 px-2 text-right tabular-nums text-fg">
                    {pct(win(row, 10)?.rs)}
                    <span className="text-muted ml-1 text-[11px]">
                      #{win(row, 10)?.rank ?? "—"}
                    </span>
                  </td>
                  <td className={clsx("py-2.5 px-2 text-right tabular-nums", d10.cls)}>
                    {d10.text}
                  </td>
                  <td className="py-2.5 px-2 text-right tabular-nums text-fg">
                    {pct(win(row, 20)?.rs)}
                    <span className="text-muted ml-1 text-[11px]">
                      #{win(row, 20)?.rank ?? "—"}
                    </span>
                  </td>
                  <td className={clsx("py-2.5 px-2 text-right tabular-nums", d20.cls)}>
                    {d20.text}
                  </td>
                  <td className="py-2.5 pl-2 pr-3">
                    {row.quadrant ? (
                      <span className={clsx("chip", QUAD_COLORS[row.quadrant].chipClass)}>
                        {row.quadrant}
                      </span>
                    ) : (
                      <span className="text-muted">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {(q.data?.thin_sectors?.length ?? 0) > 0 ? (
        <p className="mt-3 text-[11px] text-muted leading-relaxed">
          Excluded (&lt;3 members):{" "}
          {q.data!.thin_sectors
            .map((t) => `${t.sector} (${t.member_count})`)
            .join(", ")}
        </p>
      ) : null}

      <p className="mt-2 text-[11px] text-muted leading-relaxed">
        RS = sector equal-weight return − NIFTY return. Δrk = rank improvement vs
        prior window end. Deterministic only — no AI narrative.
      </p>
    </div>
  );
}
