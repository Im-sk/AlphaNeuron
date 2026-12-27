import { useMemo, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import type { HoldingDetail } from "@/types/api";
import { fmtInr, fmtNum, fmtPct, signClass } from "@/lib/format";
import clsx from "clsx";
import { dayMovementFromDelta, dayMovementRowClass } from "@/lib/dayMovement";
import { ConfidenceBadge, sourceTooltip } from "./DataTrust";

export type WatchlistCategory = "portfolio" | "fundamentals" | "technicals";

interface Props {
  holdings: HoldingDetail[];
  category: WatchlistCategory;
  /** Optional heading inside the table card (e.g. sub-view name). */
  tableTitle?: string;
}

type SortKey =
  | "symbol"
  | "sector"
  | "quantity"
  | "avg_price"
  | "last_price"
  | "day_pct"
  | "invested"
  | "current_value"
  | "day_pnl"
  | "total_pnl"
  | "total_pnl_pct"
  | "pe"
  | "peg"
  | "beta"
  | "roe"
  | "roce"
  | "eps"
  | "book_value"
  | "debt_to_equity"
  | "market_cap"
  | "dividend_yield"
  | "sales_growth"
  | "profit_growth"
  | "operating_margin"
  | "net_profit_margin"
  | "fundamentals_confidence";

function dayChangePct(h: HoldingDetail): number | null {
  if (
    h.last_price == null ||
    h.previous_close == null ||
    !(h.previous_close > 0)
  ) {
    return null;
  }
  return ((h.last_price - h.previous_close) / h.previous_close) * 100;
}

function compareNum(
  a: number | null | undefined,
  b: number | null | undefined,
  dir: "asc" | "desc"
): number {
  const aN = a == null || Number.isNaN(a) ? null : a;
  const bN = b == null || Number.isNaN(b) ? null : b;
  if (aN === null && bN === null) return 0;
  if (aN === null) return 1;
  if (bN === null) return -1;
  const cmp = aN - bN;
  return dir === "asc" ? cmp : -cmp;
}

function sortValue(h: HoldingDetail, key: SortKey): number | null | string {
  if (key === "symbol") return h.symbol;
  if (key === "sector") return h.sector ?? "";
  if (key === "quantity") return h.quantity;
  if (key === "avg_price") return h.avg_price;
  if (key === "last_price") return h.last_price;
  if (key === "day_pct") return dayChangePct(h);
  if (key === "invested") return h.invested;
  if (key === "current_value") return h.current_value;
  if (key === "day_pnl") return h.day_pnl;
  if (key === "total_pnl") return h.total_pnl;
  if (key === "total_pnl_pct") return h.total_pnl_pct;
  if (key === "pe") return h.pe;
  if (key === "peg") return h.peg;
  if (key === "beta") return h.beta;
  if (key === "roe") return h.roe;
  if (key === "roce") return h.roce;
  if (key === "eps") return h.eps;
  if (key === "book_value") return h.book_value;
  if (key === "debt_to_equity") return h.debt_to_equity;
  if (key === "market_cap") return h.market_cap;
  if (key === "dividend_yield") return h.dividend_yield;
  if (key === "sales_growth") return h.sales_growth;
  if (key === "profit_growth") return h.profit_growth;
  if (key === "operating_margin") return h.operating_margin;
  if (key === "net_profit_margin") return h.net_profit_margin;
  if (key === "fundamentals_confidence") return h.fundamentals_confidence;
  return null;
}

function compareRows(
  a: HoldingDetail,
  b: HoldingDetail,
  key: SortKey,
  dir: "asc" | "desc"
): number {
  if (key === "symbol") {
    const cmp = a.symbol.localeCompare(b.symbol, undefined, {
      sensitivity: "base",
    });
    return dir === "asc" ? cmp : -cmp;
  }
  if (key === "sector") {
    const cmp = (a.sector ?? "").localeCompare(b.sector ?? "", undefined, {
      sensitivity: "base",
    });
    return dir === "asc" ? cmp : -cmp;
  }
  const va = sortValue(a, key);
  const vb = sortValue(b, key);
  if (typeof va === "string" || typeof vb === "string") {
    return 0;
  }
  return compareNum(va as number | null, vb as number | null, dir);
}

function SortTh({
  label,
  sortKey,
  activeKey,
  dir,
  align,
  onSort,
}: {
  label: ReactNode;
  sortKey: SortKey;
  activeKey: SortKey | null;
  dir: "asc" | "desc";
  align: "left" | "right";
  onSort: (k: SortKey) => void;
}) {
  const active = activeKey === sortKey;
  return (
    <th
      scope="col"
      className={clsx(
        "px-3 py-2.5 font-medium cursor-pointer select-none hover:text-fg transition-colors whitespace-nowrap bg-table-sticky",
        sortKey === "symbol" && "sticky left-0 z-20 border-r border-line/60",
        align === "right" ? "text-right" : "text-left",
        active ? "text-fg" : "text-muted"
      )}
      onClick={() => onSort(sortKey)}
    >
      <span
        className={clsx(
          "inline-flex items-center gap-1",
          align === "right" && "justify-end w-full"
        )}
      >
        {label}
        {!active ? (
          <ArrowUpDown size={13} className="opacity-45 shrink-0" aria-hidden />
        ) : dir === "asc" ? (
          <ArrowUp size={13} className="shrink-0" aria-hidden />
        ) : (
          <ArrowDown size={13} className="shrink-0" aria-hidden />
        )}
      </span>
    </th>
  );
}

function fmtRatioPct(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return `${fmtNum(v, 1)}%`;
}

function fmtCompact(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const abs = Math.abs(v);
  if (abs >= 1e7) return `${(v / 1e7).toFixed(2)}Cr`;
  if (abs >= 1e5) return `${(v / 1e5).toFixed(2)}L`;
  if (abs >= 1e3) return `${(v / 1e3).toFixed(1)}K`;
  return fmtNum(v, 1);
}

function metricTitle(name: string, h: HoldingDetail): string {
  const defs: Record<string, string> = {
    PE: "PE = current price / earnings per share. Negative or invalid PE is hidden.",
    PEG: "PEG = PE / earnings growth. Hidden when growth is invalid.",
    ROE: "ROE = net profit / shareholder equity * 100.",
    ROCE: "ROCE = EBIT / capital employed * 100.",
    "Debt/Eq": "Debt to Equity from latest available fundamentals source.",
    "Op Margin": "Operating margin percentage.",
    "Net Margin": "Net profit margin percentage.",
  };
  return sourceTooltip({
    definition: defs[name] ?? name,
    source: h.fundamentals_source,
    confidence: h.fundamentals_confidence,
    updatedAt: h.fundamentals_updated_at,
  });
}

export function WatchlistHoldingsTable({
  holdings,
  category,
  tableTitle,
}: Props) {
  const [sortKey, setSortKey] = useState<SortKey | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  const rows = useMemo(() => {
    const copy = [...holdings];
    if (sortKey) {
      copy.sort((a, b) => compareRows(a, b, sortKey, sortDir));
    }
    return copy;
  }, [holdings, sortKey, sortDir]);

  function onSort(k: SortKey) {
    if (sortKey === k) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(k);
      setSortDir(k === "symbol" || k === "sector" ? "asc" : "desc");
    }
  }

  if (category === "technicals") {
    return (
      <div className="card w-full min-w-0 p-8 text-center">
        <p className="text-sm text-muted leading-relaxed">
          Technical screens (RSI, moving averages, support / resistance, chart
          patterns) are not wired yet. Use{" "}
          <a
            className="text-brand hover:underline"
            href="https://www.tradingview.com/"
            target="_blank"
            rel="noreferrer"
          >
            TradingView
          </a>{" "}
          or{" "}
          <a
            className="text-brand hover:underline"
            href="https://trendlyne.com/"
            target="_blank"
            rel="noreferrer"
          >
            Trendlyne
          </a>{" "}
          for deep TA — we can embed links per symbol next.
        </p>
      </div>
    );
  }

  if (holdings.length === 0) {
    return (
      <div className="card w-full min-w-0 p-8 text-center text-muted text-sm">
        No holdings for the selected accounts. Sync from Kite on the Summary page
        or switch account scope above.
      </div>
    );
  }

  const fundOnly = category === "fundamentals";

  return (
    <div className="card-data w-full min-w-0 overflow-hidden">
      <div className="px-4 py-3 border-b border-line flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="kpi-label">
            {tableTitle ??
              (fundOnly ? "Fundamentals" : "Holdings detail")}
          </div>
          <div className="text-xs text-muted">
            Scroll horizontally on small screens · {rows.length} positions
          </div>
        </div>
      </div>
      <div className="overflow-x-auto max-h-[600px] overflow-y-auto">
        <table className="theme-table-morph w-full text-sm min-w-[720px]">
          <thead className="bg-table-sticky text-muted sticky top-0 z-10 border-b border-line shadow-sticky">
            <tr>
              <SortTh
                label="Stock"
                sortKey="symbol"
                activeKey={sortKey}
                dir={sortDir}
                align="left"
                onSort={onSort}
              />
              {fundOnly ? (
                <SortTh
                  label="Sector"
                  sortKey="sector"
                  activeKey={sortKey}
                  dir={sortDir}
                  align="left"
                  onSort={onSort}
                />
              ) : (
                <>
                  <SortTh
                    label="Qty"
                    sortKey="quantity"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                  <SortTh
                    label="Avg buy"
                    sortKey="avg_price"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                  <SortTh
                    label="Invested"
                    sortKey="invested"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                  <SortTh
                    label="LTP"
                    sortKey="last_price"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                  <SortTh
                    label="Day %"
                    sortKey="day_pct"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                  <SortTh
                    label="Day P&L"
                    sortKey="day_pnl"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                  <SortTh
                    label="Current"
                    sortKey="current_value"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                  <SortTh
                    label="Unrl P&L"
                    sortKey="total_pnl"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                  <SortTh
                    label="Unrl %"
                    sortKey="total_pnl_pct"
                    activeKey={sortKey}
                    dir={sortDir}
                    align="right"
                    onSort={onSort}
                  />
                </>
              )}
              <SortTh
                label="PE"
                sortKey="pe"
                activeKey={sortKey}
                dir={sortDir}
                align="right"
                onSort={onSort}
              />
              <SortTh
                label="PEG"
                sortKey="peg"
                activeKey={sortKey}
                dir={sortDir}
                align="right"
                onSort={onSort}
              />
              <SortTh
                label="Beta"
                sortKey="beta"
                activeKey={sortKey}
                dir={sortDir}
                align="right"
                onSort={onSort}
              />
              <SortTh
                label="ROE"
                sortKey="roe"
                activeKey={sortKey}
                dir={sortDir}
                align="right"
                onSort={onSort}
              />
              <SortTh
                label="ROCE"
                sortKey="roce"
                activeKey={sortKey}
                dir={sortDir}
                align="right"
                onSort={onSort}
              />
              {fundOnly ? (
                <>
                  <SortTh label="EPS" sortKey="eps" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="Book" sortKey="book_value" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="Debt/Eq" sortKey="debt_to_equity" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="MCap" sortKey="market_cap" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="Div %" sortKey="dividend_yield" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="Sales Gr" sortKey="sales_growth" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="Profit Gr" sortKey="profit_growth" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="Op Margin" sortKey="operating_margin" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="Net Margin" sortKey="net_profit_margin" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                  <SortTh label="Confidence" sortKey="fundamentals_confidence" activeKey={sortKey} dir={sortDir} align="right" onSort={onSort} />
                </>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {rows.map((h) => {
              const dPct = dayChangePct(h);
              const rowTint = dayMovementRowClass(dayMovementFromDelta(h.day_pnl));
              return (
                <tr
                  key={h.symbol}
                  className={clsx("border-t border-line tr-hover", rowTint)}
                >
                  <td className="px-3 py-3 align-top sticky left-0 z-10 bg-table-sticky border-r border-line/60">
                    <div className="font-medium whitespace-nowrap">{h.symbol}</div>
                    {h.long_name ? (
                      <div className="text-[11px] text-muted truncate max-w-[220px]">
                        {h.long_name}
                      </div>
                    ) : null}
                  </td>
                  {fundOnly ? (
                    <td className="px-3 py-3 text-muted text-xs max-w-[140px]">
                      {h.sector ?? "—"}
                    </td>
                  ) : (
                    <>
                      <td className="px-3 py-3 text-right tabular-nums">
                        {fmtNum(h.quantity, 0)}
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums">
                        {fmtInr(h.avg_price, true)}
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums">
                        {fmtInr(h.invested)}
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums">
                        {fmtInr(h.last_price, true)}
                      </td>
                      <td
                        className={`px-3 py-3 text-right tabular-nums ${signClass(
                          dPct
                        )}`}
                      >
                        {dPct != null ? fmtPct(dPct) : "—"}
                      </td>
                      <td
                        className={`px-3 py-3 text-right tabular-nums ${signClass(
                          h.day_pnl
                        )}`}
                      >
                        {fmtInr(h.day_pnl)}
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums">
                        {fmtInr(h.current_value)}
                      </td>
                      <td
                        className={`px-3 py-3 text-right tabular-nums ${signClass(
                          h.total_pnl
                        )}`}
                      >
                        {fmtInr(h.total_pnl)}
                      </td>
                      <td
                        className={`px-3 py-3 text-right tabular-nums ${signClass(
                          h.total_pnl_pct
                        )}`}
                      >
                        {fmtPct(h.total_pnl_pct)}
                      </td>
                    </>
                  )}
                  <td className="px-3 py-3 text-right tabular-nums" title={metricTitle("PE", h)}>
                    {fmtNum(h.pe)}
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums" title={metricTitle("PEG", h)}>
                    {fmtNum(h.peg)}
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums">
                    {fmtNum(h.beta)}
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums" title={metricTitle("ROE", h)}>
                    {fmtRatioPct(h.roe)}
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums" title={metricTitle("ROCE", h)}>
                    {fmtRatioPct(h.roce)}
                  </td>
                  {fundOnly ? (
                    <>
                      <td className="px-3 py-3 text-right tabular-nums">{fmtNum(h.eps)}</td>
                      <td className="px-3 py-3 text-right tabular-nums">{fmtNum(h.book_value)}</td>
                      <td className="px-3 py-3 text-right tabular-nums" title={metricTitle("Debt/Eq", h)}>{fmtNum(h.debt_to_equity)}</td>
                      <td className="px-3 py-3 text-right tabular-nums">{fmtCompact(h.market_cap)}</td>
                      <td className="px-3 py-3 text-right tabular-nums">{fmtRatioPct(h.dividend_yield)}</td>
                      <td className={`px-3 py-3 text-right tabular-nums ${signClass(h.sales_growth)}`}>{fmtRatioPct(h.sales_growth)}</td>
                      <td className={`px-3 py-3 text-right tabular-nums ${signClass(h.profit_growth)}`}>{fmtRatioPct(h.profit_growth)}</td>
                      <td className="px-3 py-3 text-right tabular-nums" title={metricTitle("Op Margin", h)}>{fmtRatioPct(h.operating_margin)}</td>
                      <td className="px-3 py-3 text-right tabular-nums" title={metricTitle("Net Margin", h)}>{fmtRatioPct(h.net_profit_margin)}</td>
                      <td className="px-3 py-3 text-right">
                        <span title={metricTitle("Confidence", h)}>
                          <ConfidenceBadge
                            confidence={h.fundamentals_confidence}
                            updatedAt={h.fundamentals_updated_at}
                          />
                        </span>
                      </td>
                    </>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
