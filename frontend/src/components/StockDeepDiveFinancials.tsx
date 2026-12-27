/**
 * StockDeepDiveFinancials — Dedicated Financials (Results) tab.
 *
 * Directly renders Yearly & Quarterly Revenue / Profit / Debt grouped bar chart
 * (matching Zerodha/Tijori Results) + clean Results table with YoY % & QoQ %
 * deltas, followed by Piotroski / Altman Quality Scores.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";
import clsx from "clsx";
import { RefreshCw } from "lucide-react";
import { fetchStockFinancials } from "@/api/stockDeepDiveApi";
import type { FinancialPeriodRow } from "@/types/stockDeepDive";
import { QualityScoresCard } from "@/components/QualityScoresCard";
import { useChartColors } from "@/theme/ThemeProvider";
import { glassPopoverTheme } from "@/lib/glassPopoverTheme";

type PeriodMode = "yearly" | "quarterly";

const BAR_COLORS = {
  revenue: "#22c55e",
  profit: "#0071e3",
  debt: "#eab308",
};

function fmtCr(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (Math.abs(v) >= 100) return Math.round(v).toLocaleString("en-IN");
  return v.toFixed(v % 1 === 0 ? 0 : 2);
}

function fmtBarLabel(v: unknown): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "";
  if (Math.abs(v) >= 100) return Math.round(v).toLocaleString("en-IN");
  if (Math.abs(v) >= 10) return v.toFixed(1);
  return v.toFixed(2);
}

function DeltaCell({
  value,
  invert = false,
}: {
  value: number | null | undefined;
  invert?: boolean;
}) {
  if (value == null || !Number.isFinite(value)) {
    return <span className="text-muted">—</span>;
  }
  const good = invert ? value < 0 : value > 0;
  const bad = invert ? value > 0 : value < 0;
  const sign = value > 0 ? "+" : "";
  return (
    <span
      className={clsx(
        "font-medium tabular-nums",
        good
          ? "text-pos-strong dark:text-pos"
          : bad
            ? "text-neg-strong dark:text-neg"
            : "text-muted"
      )}
    >
      {sign}
      {value.toFixed(1)}%
    </span>
  );
}

function FinancialsTooltip({ active, payload, label }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const T = glassPopoverTheme();
  return (
    <div
      className="glass-popover px-3 py-2 text-xs tabular-nums space-y-1"
      style={{ borderRadius: 12 }}
    >
      <div className="font-semibold" style={{ color: T.heading }}>
        {label}
      </div>
      {payload.map((entry) => (
        <div
          key={String(entry.dataKey)}
          className="flex items-center justify-between gap-4"
        >
          <span className="inline-flex items-center gap-1.5" style={{ color: T.body }}>
            <span
              className="w-2 h-2 rounded-sm shrink-0"
              style={{ backgroundColor: entry.color }}
            />
            {entry.name}
          </span>
          <span className="font-semibold" style={{ color: T.heading }}>
            ₹{fmtCr(entry.value)} Cr
          </span>
        </div>
      ))}
    </div>
  );
}

export function StockDeepDiveFinancials({ symbol }: { symbol: string }) {
  const [mode, setMode] = useState<PeriodMode>("yearly");
  const qc = useQueryClient();
  const colors = useChartColors();

  const q = useQuery({
    queryKey: ["stock-deep-dive", "financials", symbol],
    queryFn: () => fetchStockFinancials(symbol, false),
    enabled: Boolean(symbol),
    staleTime: 30 * 60_000,
  });

  const refreshM = useMutation({
    mutationFn: () => fetchStockFinancials(symbol, true),
    onSuccess: (data) => {
      qc.setQueryData(["stock-deep-dive", "financials", symbol], data);
    },
  });

  const rows: FinancialPeriodRow[] = useMemo(() => {
    const src = mode === "yearly" ? q.data?.yearly ?? [] : q.data?.quarterly ?? [];
    const withPnl = src.filter((r) => r.revenue_cr != null || r.net_profit_cr != null);
    return (withPnl.length > 0 ? withPnl : src).slice(-5);
  }, [mode, q.data]);

  // Latest row drives the YoY & QoQ columns on the Results table
  const latestRow = rows.length > 0 ? rows[rows.length - 1]! : null;
  const tablePeriods = useMemo(() => rows.slice(-4), [rows]);
  const hasDebt = useMemo(() => rows.some((r) => r.debt_cr != null), [rows]);

  const metricRows: Array<{
    key: string;
    label: string;
    format: (r: FinancialPeriodRow) => string;
    yoy: number | null | undefined;
    qoq: number | null | undefined;
    invertDelta?: boolean;
  }> = useMemo(() => {
    const base = [
      {
        key: "revenue",
        label: "Revenue (₹ Cr)",
        format: (r: FinancialPeriodRow) => fmtCr(r.revenue_cr),
        yoy: latestRow?.yoy?.revenue_pct,
        qoq: latestRow?.qoq?.revenue_pct,
      },
      {
        key: "ebit",
        label: "Operating Profit (₹ Cr)",
        format: (r: FinancialPeriodRow) => fmtCr(r.operating_profit_cr),
        yoy: latestRow?.yoy?.operating_profit_pct,
        qoq: latestRow?.qoq?.operating_profit_pct,
      },
      {
        key: "profit",
        label: "Net Profit (₹ Cr)",
        format: (r: FinancialPeriodRow) => fmtCr(r.net_profit_cr),
        yoy: latestRow?.yoy?.net_profit_pct,
        qoq: latestRow?.qoq?.net_profit_pct,
      },
      {
        key: "opm",
        label: "OPM (%)",
        format: (r: FinancialPeriodRow) =>
          r.opm_pct != null ? `${r.opm_pct.toFixed(1)}%` : "—",
        yoy: null,
        qoq: null,
      },
      {
        key: "npm",
        label: "NPM (%)",
        format: (r: FinancialPeriodRow) =>
          r.npm_pct != null ? `${r.npm_pct.toFixed(1)}%` : "—",
        yoy: null,
        qoq: null,
      },
      {
        key: "debt",
        label: "Total Debt (₹ Cr)",
        format: (r: FinancialPeriodRow) => fmtCr(r.debt_cr),
        yoy: latestRow?.yoy?.debt_pct,
        qoq: latestRow?.qoq?.debt_pct,
        invertDelta: true,
      },
    ];
    if (mode === "quarterly" && tablePeriods.some((r) => r.eps != null)) {
      base.push({
        key: "eps",
        label: "EPS (₹)",
        format: (r: FinancialPeriodRow) =>
          r.eps != null ? r.eps.toFixed(2) : "—",
        yoy: null,
        qoq: null,
      });
    }
    return base;
  }, [latestRow, mode, tablePeriods]);

  return (
    <div className="space-y-4">
      {/* Financial Summary Grouped Bar Chart (Yearly | Quarterly) */}
      <section className="card p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <h3 className="text-sm font-semibold text-fg tracking-tight">
              Financial Summary
            </h3>
            <div
              role="tablist"
              aria-label="Results frequency"
              className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
            >
              {(["yearly", "quarterly"] as const).map((m) => {
                const active = mode === m;
                return (
                  <button
                    key={m}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setMode(m)}
                    className={clsx(
                      "px-3 py-1 rounded-full text-xs capitalize transition-colors",
                      active
                        ? "bg-brand text-on-brand font-semibold shadow-sm"
                        : "text-muted hover:text-fg font-medium"
                    )}
                  >
                    {m}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3 text-[11px] text-muted">
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: BAR_COLORS.revenue }} />
              Revenue (Cr)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: BAR_COLORS.profit }} />
              Profit (Cr)
            </span>
            {hasDebt ? (
              <span className="inline-flex items-center gap-1.5">
                <span className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: BAR_COLORS.debt }} />
                Debt (Cr)
              </span>
            ) : null}
            <button
              type="button"
              onClick={() => refreshM.mutate()}
              disabled={refreshM.isPending}
              className="btn-ghost btn-sm rounded-full text-[11px]"
              title="Refresh financial statements from Yahoo Finance"
            >
              <RefreshCw
                size={12}
                className={refreshM.isPending ? "animate-spin" : ""}
                aria-hidden
              />
              Refresh
            </button>
          </div>
        </div>

        <div className="h-[240px] w-full">
          {q.isLoading ? (
            <div className="h-full rounded-xl bg-hover animate-pulse" />
          ) : q.isError ? (
            <div className="h-full rounded-xl border border-dashed border-line flex items-center justify-center text-xs text-neg">
              Could not load financial results for {symbol}.
            </div>
          ) : rows.length === 0 ? (
            <div className="h-full rounded-xl border border-dashed border-line flex items-center justify-center text-xs text-muted">
              No {mode} financial results available for {symbol} yet.
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={rows}
                margin={{ top: 22, right: 12, left: 0, bottom: 4 }}
                barGap={6}
                barCategoryGap="24%"
              >
                <CartesianGrid stroke={colors.grid} vertical={false} />
                <XAxis
                  dataKey="label"
                  tick={{ fill: colors.axis, fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                />
                <YAxis
                  tickFormatter={(v) => fmtBarLabel(v)}
                  tick={{ fill: colors.axis, fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                  width={48}
                />
                <Tooltip content={<FinancialsTooltip />} cursor={{ fill: "rgba(128,128,128,0.06)" }} />
                <Bar
                  dataKey="revenue_cr"
                  name="Revenue"
                  fill={BAR_COLORS.revenue}
                  radius={[5, 5, 0, 0]}
                  maxBarSize={36}
                  isAnimationActive={false}
                >
                  <LabelList
                    dataKey="revenue_cr"
                    position="top"
                    formatter={fmtBarLabel}
                    fill={colors.axis}
                    fontSize={10}
                  />
                </Bar>
                <Bar
                  dataKey="net_profit_cr"
                  name="Net Profit"
                  fill={BAR_COLORS.profit}
                  radius={[5, 5, 0, 0]}
                  maxBarSize={36}
                  isAnimationActive={false}
                >
                  <LabelList
                    dataKey="net_profit_cr"
                    position="top"
                    formatter={fmtBarLabel}
                    fill={colors.axis}
                    fontSize={10}
                  />
                </Bar>
                {hasDebt ? (
                  <Bar
                    dataKey="debt_cr"
                    name="Debt"
                    fill={BAR_COLORS.debt}
                    radius={[5, 5, 0, 0]}
                    maxBarSize={36}
                    isAnimationActive={false}
                  >
                    <LabelList
                      dataKey="debt_cr"
                      position="top"
                      formatter={fmtBarLabel}
                      fill={colors.axis}
                      fontSize={10}
                    />
                  </Bar>
                ) : null}
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </section>

      {/* Results Table with YoY & QoQ Change */}
      {tablePeriods.length > 0 ? (
        <section className="card p-4 sm:p-5 space-y-3">
          <div className="flex items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold text-fg tracking-tight">
              {mode === "yearly" ? "Yearly Results" : "Quarterly Results"}
            </h3>
            <span className="text-[11px] text-muted">
              Values in ₹ Cr · YoY{mode === "quarterly" ? " & QoQ" : ""} on latest period ({latestRow?.label})
            </span>
          </div>

          <div className="overflow-x-auto rounded-xl border border-line">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-line bg-table-sticky text-[11px] font-medium text-muted">
                  <th className="py-2.5 px-3 text-left">Metric</th>
                  {tablePeriods.map((p) => (
                    <th key={p.period_key} className="py-2.5 px-3 text-right tabular-nums">
                      {p.label}
                    </th>
                  ))}
                  <th className="py-2.5 px-3 text-right">YoY Change</th>
                  {mode === "quarterly" ? (
                    <th className="py-2.5 px-3 text-right">QoQ Change</th>
                  ) : null}
                </tr>
              </thead>
              <tbody className="divide-y divide-line bg-table-body">
                {metricRows.map((m) => (
                  <tr key={m.key} className="hover:bg-hover/40 transition-colors">
                    <td className="py-2.5 px-3 font-medium text-fg whitespace-nowrap">
                      {m.label}
                    </td>
                    {tablePeriods.map((p) => (
                      <td
                        key={`${m.key}-${p.period_key}`}
                        className="py-2.5 px-3 text-right tabular-nums text-fg/90 whitespace-nowrap"
                      >
                        {m.format(p)}
                      </td>
                    ))}
                    <td className="py-2.5 px-3 text-right whitespace-nowrap">
                      <DeltaCell value={m.yoy} invert={m.invertDelta} />
                    </td>
                    {mode === "quarterly" ? (
                      <td className="py-2.5 px-3 text-right whitespace-nowrap">
                        <DeltaCell value={m.qoq} invert={m.invertDelta} />
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {/* Quality Scores (Piotroski F-Score & Altman Z) */}
      <QualityScoresCard symbol={symbol} />
    </div>
  );
}
