import { useMemo, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, Link2, Wallet } from "lucide-react";
import type { HoldingDetail } from "@/types/api";
import { fmtInr, fmtNum, fmtPct, signClass } from "@/lib/format";
import clsx from "clsx";

interface Props {
  holdings: HoldingDetail[];
  limit?: number;
  onKiteClick?: () => void;
  /** Omit outer card when nested inside another panel (e.g. a modal). */
  embedded?: boolean;
}

type SortKey =
  | "symbol"
  | "quantity"
  | "avg_price"
  | "last_price"
  | "invested"
  | "current_value"
  | "total_pnl"
  | "total_pnl_pct";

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
  if (key === "quantity") return compareNum(a.quantity, b.quantity, dir);
  if (key === "avg_price") return compareNum(a.avg_price, b.avg_price, dir);
  if (key === "last_price") return compareNum(a.last_price, b.last_price, dir);
  if (key === "invested") return compareNum(a.invested, b.invested, dir);
  if (key === "current_value")
    return compareNum(a.current_value, b.current_value, dir);
  if (key === "total_pnl") return compareNum(a.total_pnl, b.total_pnl, dir);
  return compareNum(a.total_pnl_pct, b.total_pnl_pct, dir);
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
        "px-4 py-2.5 font-medium whitespace-nowrap cursor-pointer select-none hover:text-fg transition-colors bg-table-sticky",
        sortKey === "symbol" && "sticky left-0 z-20 border-r border-line/60",
        align === "right" ? "text-right" : "text-left",
        active ? "text-fg" : "text-muted"
      )}
      onClick={() => onSort(sortKey)}
    >
      <span
        className={clsx(
          "inline-flex items-center gap-1 w-full",
          align === "right" && "justify-end"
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

export function HoldingsTable({
  holdings,
  limit,
  onKiteClick,
  embedded = false,
}: Props) {
  const [sortKey, setSortKey] = useState<SortKey | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  const rows = useMemo(() => {
    const copy = [...holdings];
    if (sortKey) {
      copy.sort((a, b) => compareRows(a, b, sortKey, sortDir));
    }
    return limit ? copy.slice(0, limit) : copy;
  }, [holdings, limit, sortKey, sortDir]);

  function onSort(k: SortKey) {
    if (sortKey === k) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(k);
      setSortDir(k === "symbol" ? "asc" : "desc");
    }
  }

  if (holdings.length === 0) {
    return (
      <div className="card p-8 flex flex-col items-center text-center">
        <div className="w-10 h-10 rounded-lg bg-brand/15 text-brand flex items-center justify-center">
          <Wallet size={18} />
        </div>
        <h3 className="mt-3 font-semibold">No holdings yet</h3>
        <p className="mt-1 text-sm text-muted max-w-md">
          Connect Kite for at least one account, then run &ldquo;Sync from
          Kite&rdquo; to load your holdings. Summary shows PE / Beta,
          sector split, and P&amp;L. Today&apos;s trades are appended on each
          sync; the performance chart also builds from daily snapshots.
        </p>
        {onKiteClick ? (
          <button onClick={onKiteClick} className="btn-primary mt-4">
            <Link2 size={14} /> Open Kite
          </button>
        ) : null}
      </div>
    );
  }

  return (
    <div
      className={
        embedded
          ? "min-w-0 overflow-hidden rounded-xl border border-line bg-table-body"
          : "card-data overflow-hidden"
      }
    >
      <div className="px-4 py-3 flex items-center justify-between border-b border-line">
        <div>
          <div className="kpi-label">Top Holdings</div>
          <div className="text-sm text-muted">
            Aggregated across selected accounts · {holdings.length} stocks
          </div>
        </div>
      </div>
      <div className="overflow-x-auto -mx-4 px-4 sm:mx-0 sm:px-0">
        <table className="theme-table-morph w-full min-w-[640px] text-sm">
          <thead className="sticky top-0 z-10 bg-table-sticky text-muted border-b border-line shadow-sticky">
            <tr>
              <SortTh
                label="Symbol"
                sortKey="symbol"
                activeKey={sortKey}
                dir={sortDir}
                align="left"
                onSort={onSort}
              />
              <SortTh
                label="Qty"
                sortKey="quantity"
                activeKey={sortKey}
                dir={sortDir}
                align="right"
                onSort={onSort}
              />
              <SortTh
                label="Avg"
                sortKey="avg_price"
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
                label="Invested"
                sortKey="invested"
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
                label="P&L"
                sortKey="total_pnl"
                activeKey={sortKey}
                dir={sortDir}
                align="right"
                onSort={onSort}
              />
              <SortTh
                label="P&L %"
                sortKey="total_pnl_pct"
                activeKey={sortKey}
                dir={sortDir}
                align="right"
                onSort={onSort}
              />
            </tr>
          </thead>
          <tbody>
            {rows.map((h) => (
              <tr key={h.symbol} className="border-t border-line tr-hover">
                <td className="px-4 py-3 sticky left-0 z-10 bg-table-sticky border-r border-line/60">
                  <div className="font-medium">{h.symbol}</div>
                  {h.long_name ? (
                    <div className="text-xs text-muted truncate max-w-[140px] sm:max-w-[200px]">
                      {h.long_name}
                    </div>
                  ) : null}
                </td>
                <td className="px-4 py-3 text-right tabular-nums">
                  {fmtNum(h.quantity, 0)}
                </td>
                <td className="px-4 py-3 text-right tabular-nums">
                  {fmtInr(h.avg_price, true)}
                </td>
                <td className="px-4 py-3 text-right tabular-nums">
                  {fmtInr(h.last_price, true)}
                </td>
                <td className="px-4 py-3 text-right tabular-nums">
                  {fmtInr(h.invested)}
                </td>
                <td className="px-4 py-3 text-right tabular-nums">
                  {fmtInr(h.current_value)}
                </td>
                <td
                  className={`px-4 py-3 text-right tabular-nums ${signClass(
                    h.total_pnl
                  )}`}
                >
                  {fmtInr(h.total_pnl)}
                </td>
                <td
                  className={`px-4 py-3 pr-6 sm:pr-4 text-right tabular-nums ${signClass(
                    h.total_pnl_pct
                  )}`}
                >
                  {fmtPct(h.total_pnl_pct)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {limit && holdings.length > limit ? (
        <div className="px-4 py-3 text-xs text-muted border-t border-line">
          Showing {limit} of {holdings.length}
          {sortKey ? " · sort applies to all rows, then this cap" : ""}
        </div>
      ) : null}
    </div>
  );
}
