/**
 * Realized P&L Report panel (§12.11) — KPI strip, cumulative chart, monthly bars,
 * winners/losers, paginated closed-trades table.
 *
 * Mount (lead wires later — do not edit PortfolioReportPanels from this lane):
 *   case "realized-pnl":
 *     return <RealizedPnlReport accounts={selection} />;
 *
 * Nav (WatchlistSectionNav SECTION_DROPDOWNS.report):
 *   { id: "realized-pnl", label: "Realized P&L" }
 */

import { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import clsx from "clsx";
import {
  fetchRealizedPnlLedger,
  fetchRealizedPnlSeries,
  fetchRealizedPnlSummary,
} from "@/api/realizedPnlApi";
import type { ClosedTradeRow } from "@/types/realizedPnl";
import { fmtCompactInr, fmtInr, fmtPct } from "@/lib/format";
import { useChartColors } from "@/theme/ThemeProvider";
import { glassPopoverTheme, isDarkTheme } from "@/lib/glassPopoverTheme";

interface Props {
  /** Same account selection string as Summary filter ("all" or comma ids). */
  accounts?: string;
}

type SortKey =
  | "sell_date"
  | "buy_date"
  | "symbol"
  | "qty"
  | "buy_price"
  | "sell_price"
  | "holding_days"
  | "realized_pnl"
  | "return_pct"
  | "term";

const PAGE_SIZE = 25;

function pnlTone(v?: number | null): string {
  if (v == null) return "";
  return v >= 0 ? "text-pos" : "text-neg";
}

function Metric({
  label,
  value,
  tone,
  sub,
}: {
  label: string;
  value: string;
  tone?: string;
  sub?: string;
}) {
  return (
    <div className="rounded-lg border border-line bg-subtle/40 px-3 py-2">
      <div className="kpi-label">{label}</div>
      <div className={clsx("text-lg font-semibold tabular-nums", tone)}>{value}</div>
      {sub ? <div className="text-[11px] text-muted mt-0.5">{sub}</div> : null}
    </div>
  );
}

function SimpleTooltip({
  active,
  payload,
  label,
  valueKey,
}: {
  active?: boolean;
  payload?: Array<{ value?: number; payload?: Record<string, unknown> }>;
  label?: string;
  valueKey: string;
}) {
  if (!active || !payload?.length) return null;
  const dark = isDarkTheme();
  const T = glassPopoverTheme(dark);
  const v = payload[0]?.value;
  return (
    <div
      className="dropdown-open overflow-hidden pointer-events-none px-3 py-2"
      style={{ borderRadius: 14, minWidth: 160, ...T.card }}
    >
      <div
        className="text-[11px] sm:text-[10px] font-semibold uppercase tracking-[0.12em]"
        style={{ color: T.label }}
      >
        {String(label ?? "")}
      </div>
      <div className="text-sm font-semibold tabular-nums mt-1" style={{ color: T.heading }}>
        {fmtInr(typeof v === "number" ? v : Number(payload[0]?.payload?.[valueKey] ?? 0))}
      </div>
    </div>
  );
}

export function RealizedPnlReport({ accounts = "all" }: Props) {
  const colors = useChartColors();
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState<SortKey>("sell_date");
  const [order, setOrder] = useState<"asc" | "desc">("desc");
  const [symbolFilter, setSymbolFilter] = useState("");

  const summaryQ = useQuery({
    queryKey: ["realized-pnl", "summary", accounts],
    queryFn: () => fetchRealizedPnlSummary(accounts),
    staleTime: 60_000,
  });

  const seriesQ = useQuery({
    queryKey: ["realized-pnl", "series", accounts],
    queryFn: () => fetchRealizedPnlSeries(accounts),
    staleTime: 60_000,
  });

  const ledgerQ = useQuery({
    queryKey: [
      "realized-pnl",
      "ledger",
      accounts,
      page,
      sort,
      order,
      symbolFilter,
    ],
    queryFn: () =>
      fetchRealizedPnlLedger({
        accounts,
        symbol: symbolFilter.trim() || undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
        sort,
        order,
      }),
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });

  const s = summaryQ.data;
  const series = seriesQ.data?.series ?? [];
  const monthly = seriesQ.data?.monthly ?? [];
  const lifetime = s?.lifetime;
  const stats = s?.stats;

  const chartSeries = useMemo(() => {
    if (series.length >= 2) return series;
    if (series.length === 1) {
      const p = series[0];
      return [{ ...p, date: p.date, cumulative_realized: 0 }, p];
    }
    return [];
  }, [series]);

  function toggleSort(key: SortKey) {
    if (sort === key) {
      setOrder((o) => (o === "asc" ? "desc" : "asc"));
    } else {
      setSort(key);
      setOrder(key === "symbol" || key === "term" ? "asc" : "desc");
    }
    setPage(0);
  }

  const loading = summaryQ.isLoading || seriesQ.isLoading;
  const totalPages = Math.max(1, Math.ceil((ledgerQ.data?.total ?? 0) / PAGE_SIZE));

  if (!loading && s && !s.has_trades) {
    return (
      <section className="card p-4 min-h-[320px]">
        <h3 className="text-sm font-semibold">Realized P&amp;L</h3>
        <p className="text-sm text-muted mt-2">
          No tradebook data yet. Upload a Kite tradebook CSV to unlock closed-lot
          FIFO, cumulative realized, and lifetime return.
        </p>
      </section>
    );
  }

  return (
    <section className="flex flex-col gap-4 min-h-[640px]">
      {/* KPI strip */}
      <div className="card p-4">
        <div className="flex flex-wrap items-start justify-between gap-2 mb-3">
          <div>
            <h3 className="text-sm font-semibold">Realized P&amp;L &amp; Lifetime Return</h3>
            <p className="text-[11px] text-muted">
              FIFO closed lots · long-term = held &gt; 12 months (same rule as Tax Report) · unmatched sells excluded from stats
            </p>
          </div>
          {s?.unmatched_note ? (
            <p className="text-[11px] text-amber-800 dark:text-amber-200/90 max-w-md text-right">
              {s.unmatched_note}
            </p>
          ) : null}
        </div>
        {s?.incomplete_ledger_warning ? (
          <p className="mb-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-900 dark:text-amber-100" role="alert">
            {s.incomplete_ledger_warning}.
          </p>
        ) : null}
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
          <Metric
            label="Realized P&L"
            value={fmtInr(lifetime?.realized_pnl ?? 0)}
            tone={pnlTone(lifetime?.realized_pnl)}
          />
          <Metric
            label="Unrealized (open lots)"
            value={fmtInr(lifetime?.unrealized_pnl_on_open_lots ?? 0)}
            tone={pnlTone(lifetime?.unrealized_pnl_on_open_lots)}
          />
          <Metric
            label="Total return"
            value={fmtInr(lifetime?.total_pnl ?? 0)}
            tone={pnlTone(lifetime?.total_pnl)}
          />
          <Metric
            label={`Period return${lifetime?.span_days != null ? ` (${lifetime.span_days}d)` : ""}`}
            value={
              lifetime?.period_return_pct != null
                ? `${lifetime.period_return_pct.toFixed(1)}%`
                : "—"
            }
            tone={pnlTone(lifetime?.period_return_pct ?? undefined)}
            sub={
              lifetime?.xirr_reliable && lifetime.xirr_pct != null
                ? `XIRR ${lifetime.xirr_pct.toFixed(1)}% (annualised${
                    lifetime.xirr_short_period ? ", short history" : ""
                  })`
                : "XIRR n/a (history < 90 days)"
            }
          />
          <Metric
            label="Win rate"
            value={
              stats?.win_rate_pct != null ? `${stats.win_rate_pct.toFixed(1)}%` : "—"
            }
            sub={
              stats
                ? `${stats.closed_trade_count} closed · PF ${
                    stats.profit_factor != null ? stats.profit_factor.toFixed(2) : "—"
                  }`
                : undefined
            }
          />
          <Metric
            label="Avg holding"
            value={
              stats?.avg_holding_days != null
                ? `${stats.avg_holding_days.toFixed(0)}d`
                : "—"
            }
            sub={
              stats
                ? `ST ${stats.short_term_count} / LT ${stats.long_term_count}`
                : undefined
            }
          />
        </div>
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="card p-4 flex flex-col min-h-[240px] h-[240px] sm:min-h-[300px] sm:h-[320px]">
          <div className="kpi-label">Cumulative realized P&amp;L</div>
          <div className="text-[11px] text-muted mb-2">By sell date (matched lots only)</div>
          <div className="flex-1 min-h-0 w-full">
            {loading ? (
              <div className="h-full flex items-center justify-center text-muted text-sm">
                Loading…
              </div>
            ) : chartSeries.length === 0 ? (
              <div className="h-full flex items-center justify-center text-muted text-sm">
                No closed trades yet
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartSeries} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--color-line)" opacity={0.5} />
                  <XAxis
                    dataKey="date"
                    tick={{ fontSize: 10, fill: "var(--color-muted)" }}
                    tickFormatter={(d: string) => d.slice(5)}
                    label={{ value: "Sell date", position: "insideBottom", offset: -2, fontSize: 10 }}
                  />
                  <YAxis
                    tick={{ fontSize: 10, fill: "var(--color-muted)" }}
                    tickFormatter={(v: number) => fmtCompactInr(v)}
                    width={56}
                    label={{
                      value: "₹ realized",
                      angle: -90,
                      position: "insideLeft",
                      fontSize: 10,
                    }}
                  />
                  <Tooltip
                    content={
                      <SimpleTooltip valueKey="cumulative_realized" />
                    }
                  />
                  <Line
                    type="monotone"
                    dataKey="cumulative_realized"
                    stroke={colors.brand}
                    strokeWidth={2}
                    dot={false}
                    name="Cumulative"
                  />
                </LineChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div className="card p-4 flex flex-col min-h-[240px] h-[240px] sm:min-h-[300px] sm:h-[320px]">
          <div className="kpi-label">Monthly realized P&amp;L</div>
          <div className="text-[11px] text-muted mb-2">Sum of closed-lot P&amp;L by month</div>
          <div className="flex-1 min-h-0 w-full">
            {loading ? (
              <div className="h-full flex items-center justify-center text-muted text-sm">
                Loading…
              </div>
            ) : monthly.length === 0 ? (
              <div className="h-full flex items-center justify-center text-muted text-sm">
                No monthly data
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={monthly} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--color-line)" opacity={0.5} />
                  <XAxis
                    dataKey="month"
                    tick={{ fontSize: 10, fill: "var(--color-muted)" }}
                    label={{ value: "Month", position: "insideBottom", offset: -2, fontSize: 10 }}
                  />
                  <YAxis
                    tick={{ fontSize: 10, fill: "var(--color-muted)" }}
                    tickFormatter={(v: number) => fmtCompactInr(v)}
                    width={56}
                    label={{
                      value: "₹ / month",
                      angle: -90,
                      position: "insideLeft",
                      fontSize: 10,
                    }}
                  />
                  <Tooltip content={<SimpleTooltip valueKey="realized_pnl" />} />
                  <Bar dataKey="realized_pnl" fill={colors.brand} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>
      </div>

      {/* Winners / losers */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <SymbolList title="Top winners" rows={s?.top_winners ?? []} />
        <SymbolList title="Top losers" rows={s?.top_losers ?? []} invert />
      </div>

      {/* Closed trades table */}
      <div className="card p-4 flex flex-col min-h-[280px]">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div>
            <h3 className="text-sm font-semibold">Closed trades (FIFO lots)</h3>
            <p className="text-[11px] text-muted">
              {ledgerQ.data?.total ?? 0} matched lots
              {ledgerQ.data?.unmatched_sells?.length
                ? ` · ${ledgerQ.data.unmatched_sells.length} unmatched sell(s) excluded`
                : ""}
            </p>
          </div>
          <input
            type="text"
            placeholder="Filter symbol…"
            className="rounded-md border border-line bg-transparent px-2 py-1 text-xs w-36 min-h-[40px] sm:min-h-0"
            value={symbolFilter}
            onChange={(e) => {
              setSymbolFilter(e.target.value.toUpperCase());
              setPage(0);
            }}
          />
        </div>

        <div className="overflow-x-auto -mx-4 px-4 sm:mx-0 sm:px-0">
          <table className="w-full min-w-[640px] text-xs">
            <thead>
              <tr className="text-left text-muted border-b border-line">
                {(
                  [
                    ["symbol", "Symbol"],
                    ["buy_date", "Buy"],
                    ["sell_date", "Sell"],
                    ["qty", "Qty"],
                    ["buy_price", "Buy ₹"],
                    ["sell_price", "Sell ₹"],
                    ["holding_days", "Days"],
                    ["realized_pnl", "P&L"],
                    ["return_pct", "Ret %"],
                    ["term", "Term"],
                  ] as [SortKey, string][]
                ).map(([key, label]) => (
                  <th key={key} className={clsx("py-1.5 pr-2 font-medium whitespace-nowrap", key === "symbol" && "sticky left-0 z-10 bg-[var(--card)]")}>
                    <button
                      type="button"
                      className="hover:text-fg"
                      onClick={() => toggleSort(key)}
                    >
                      {label}
                      {sort === key ? (order === "asc" ? " ↑" : " ↓") : ""}
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(ledgerQ.data?.items ?? []).map((r: ClosedTradeRow, i: number) => (
                <tr key={`${r.symbol}-${r.buy_date}-${r.sell_date}-${i}`} className="border-b border-line/50">
                  <td className="py-1.5 pr-2 font-medium sticky left-0 z-10 bg-[var(--card)]">{r.symbol}</td>
                  <td className="py-1.5 pr-2 tabular-nums">{r.buy_date}</td>
                  <td className="py-1.5 pr-2 tabular-nums">{r.sell_date}</td>
                  <td className="py-1.5 pr-2 tabular-nums">{r.qty}</td>
                  <td className="py-1.5 pr-2 tabular-nums">{fmtInr(r.buy_price, true)}</td>
                  <td className="py-1.5 pr-2 tabular-nums">{fmtInr(r.sell_price, true)}</td>
                  <td className="py-1.5 pr-2 tabular-nums">{r.holding_days}</td>
                  <td className={clsx("py-1.5 pr-2 tabular-nums", pnlTone(r.realized_pnl))}>
                    {fmtInr(r.realized_pnl)}
                  </td>
                  <td className={clsx("py-1.5 pr-2 tabular-nums", pnlTone(r.return_pct))}>
                    {fmtPct(r.return_pct)}
                  </td>
                  <td className="py-1.5 pr-6 sm:pr-2 uppercase text-[11px] sm:text-[10px] text-muted">{r.term}</td>
                </tr>
              ))}
              {!ledgerQ.isLoading && (ledgerQ.data?.items?.length ?? 0) === 0 ? (
                <tr>
                  <td colSpan={10} className="py-6 text-center text-muted">
                    No closed trades
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>

        <div className="mt-3 flex items-center justify-between text-xs text-muted">
          <button
            type="button"
            className="rounded-md border border-line px-3 py-1 min-h-[40px] sm:min-h-0 disabled:opacity-40"
            disabled={page <= 0}
            onClick={() => setPage((p) => Math.max(0, p - 1))}
          >
            Prev
          </button>
          <span>
            Page {page + 1} / {totalPages}
          </span>
          <button
            type="button"
            className="rounded-md border border-line px-3 py-1 min-h-[40px] sm:min-h-0 disabled:opacity-40"
            disabled={page + 1 >= totalPages}
            onClick={() => setPage((p) => p + 1)}
          >
            Next
          </button>
        </div>
      </div>
    </section>
  );
}

function SymbolList({
  title,
  rows,
  invert,
}: {
  title: string;
  rows: Array<{ symbol: string; realized_pnl: number; closed_trades: number }>;
  invert?: boolean;
}) {
  const shown = invert
    ? [...rows].sort((a, b) => a.realized_pnl - b.realized_pnl).slice(0, 8)
    : rows.slice(0, 8);
  return (
    <div className="card p-4 min-h-[200px]">
      <div className="kpi-label mb-2">{title}</div>
      <ul className="space-y-1.5">
        {shown.length === 0 ? (
          <li className="text-xs text-muted">—</li>
        ) : (
          shown.map((r) => (
            <li
              key={`${title}-${r.symbol}`}
              className="flex items-center justify-between text-sm gap-2"
            >
              <span className="font-medium">{r.symbol}</span>
              <span className="text-[11px] text-muted">{r.closed_trades} lots</span>
              <span className={clsx("tabular-nums font-medium", pnlTone(r.realized_pnl))}>
                {fmtInr(r.realized_pnl)}
              </span>
            </li>
          ))
        )}
      </ul>
    </div>
  );
}

export default RealizedPnlReport;
