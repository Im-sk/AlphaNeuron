/**
 * StockDeepDiveShareholding — Dedicated top-level Shareholding tab inside StockDeepDiveModal.
 *
 * Renders the Zerodha/Tijori-style Quarterly Shareholding table (Promoter, Pledge,
 * FII, DII, Mutual Funds, Retail, Others across recent quarters with color-coded
 * YoY & QoQ changes), an ownership-mix bar, and Official NSE/BSE Filings links.
 */

import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ExternalLink, RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import type {
  OfficialFilingsResponse,
  ShareholdingQuarter,
  ShareholdingResponse,
} from "@/types/api";

function fmtPctVal(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${v.toFixed(2)}%`;
}

function DeltaSpan({
  value,
  invert = false,
}: {
  value: number | null | undefined;
  invert?: boolean;
}) {
  if (value == null || !Number.isFinite(value)) {
    return <span className="text-muted">—</span>;
  }
  const rounded = Math.round(value * 100) / 100;
  if (rounded === 0) return <span className="text-muted">0.00%</span>;
  const good = invert ? rounded < 0 : rounded > 0;
  const bad = invert ? rounded > 0 : rounded < 0;
  const sign = rounded > 0 ? "+" : "";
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
      {rounded.toFixed(2)}%
    </span>
  );
}

type HolderRowDef = {
  key: string;
  label: string;
  get: (q: ShareholdingQuarter) => number | null | undefined;
  invertDelta?: boolean;
};

const HOLDER_ROWS: readonly HolderRowDef[] = [
  { key: "promoter", label: "Promoter", get: (q) => q.promoter_holding },
  { key: "pledge", label: "Pledge", get: (q) => q.pledged_pct, invertDelta: true },
  { key: "fii", label: "FII", get: (q) => q.fii_holding },
  { key: "dii", label: "DII", get: (q) => q.dii_holding },
  { key: "mf", label: "Mutual Funds", get: (q) => q.mutual_fund_holding },
  { key: "retail", label: "Retail", get: (q) => q.retail_holding },
  { key: "others", label: "Others", get: (q) => q.others_holding },
];

export function StockDeepDiveShareholding({ symbol }: { symbol: string }) {
  const qc = useQueryClient();

  const dataQ = useQuery<ShareholdingResponse>({
    queryKey: ["shareholding", symbol],
    queryFn: () => api.shareholding(symbol),
    enabled: Boolean(symbol),
    retry: false,
    staleTime: 60 * 60_000,
  });

  const refreshM = useMutation({
    mutationFn: () => api.shareholdingRefresh(symbol),
    onSuccess: (data) => {
      qc.setQueryData(["shareholding", symbol], data);
    },
  });

  const filingsQ = useQuery<OfficialFilingsResponse>({
    queryKey: ["shareholding-filings", symbol],
    queryFn: () => api.shareholdingFilings(symbol, true),
    enabled: Boolean(symbol),
    retry: false,
    staleTime: 24 * 60 * 60_000,
  });

  const history = dataQ.data?.history ?? [];
  const recentQuarters = useMemo(() => history.slice(-4), [history]);
  const latest = history.length > 0 ? history[history.length - 1]! : null;
  const prevQ = history.length > 1 ? history[history.length - 2]! : null;
  const prevY = history.length > 4 ? history[history.length - 5]! : null;

  const visibleHolderRows = useMemo(() => {
    return HOLDER_ROWS.filter((def) => {
      if (def.key === "promoter" || def.key === "pledge" || def.key === "fii" || def.key === "dii" || def.key === "retail") {
        return true;
      }
      return recentQuarters.some((q) => def.get(q) != null);
    });
  }, [recentQuarters]);

  const mixSegments = useMemo(() => {
    if (!latest) return [];
    const items = [
      { label: "Promoter", pct: latest.promoter_holding ?? 0, color: "#0071e3" },
      { label: "FII", pct: latest.fii_holding ?? 0, color: "#22c55e" },
      { label: "DII", pct: latest.dii_holding ?? 0, color: "#a855f7" },
      {
        label: "Retail & Others",
        pct: (latest.retail_holding ?? 0) + (latest.others_holding ?? 0),
        color: "#f59e0b",
      },
    ].filter((s) => s.pct > 0);
    return items;
  }, [latest]);

  if (dataQ.isLoading) {
    return (
      <div className="card p-5 space-y-3 animate-pulse">
        <div className="h-4 w-44 rounded bg-muted/20" />
        <div className="h-44 w-full rounded-xl bg-hover" />
      </div>
    );
  }

  if (dataQ.isError || !dataQ.data || history.length === 0) {
    return (
      <section className="card p-6 text-center space-y-3">
        <p className="text-sm text-muted">
          No quarterly shareholding history cached for {symbol} yet.
        </p>
        <button
          type="button"
          onClick={() => refreshM.mutate()}
          disabled={refreshM.isPending}
          className="btn-ghost btn-sm rounded-full inline-flex items-center gap-1.5"
        >
          <RefreshCw size={12} className={refreshM.isPending ? "animate-spin" : ""} aria-hidden />
          {refreshM.isPending ? "Fetching…" : "Try fetching now"}
        </button>
      </section>
    );
  }

  const allFilings = [
    ...(filingsQ.data?.nse ?? []),
    ...(filingsQ.data?.bse ?? []),
  ].slice(0, 6);

  return (
    <div className="space-y-4">
      {/* Quarterly Shareholding Table (QoQ & YoY — Zerodha/Tijori style) */}
      <section className="card p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-fg tracking-tight">
              Shareholding Pattern
            </h3>
            <p className="text-[11px] text-muted mt-0.5">
              Quarter-on-quarter &amp; year-on-year ownership changes
              {dataQ.data.confidence_score
                ? ` · ${Math.round(dataQ.data.confidence_score * 100)}% confidence`
                : ""}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {dataQ.data.source ? (
              <span className="chip chip-neutral text-[10px]">
                {dataQ.data.source}
              </span>
            ) : null}
            <button
              type="button"
              onClick={() => refreshM.mutate()}
              disabled={refreshM.isPending}
              className="btn-ghost btn-sm rounded-full text-[11px]"
              title="Refresh shareholding data"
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

        {/* Latest quarter ownership mix bar */}
        {mixSegments.length > 0 ? (
          <div className="space-y-2">
            <div className="h-2.5 w-full rounded-full overflow-hidden flex bg-subtle">
              {mixSegments.map((s) => (
                <div
                  key={s.label}
                  style={{ width: `${Math.min(100, s.pct)}%`, backgroundColor: s.color }}
                  title={`${s.label}: ${s.pct.toFixed(2)}%`}
                />
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted">
              {mixSegments.map((s) => (
                <span key={s.label} className="inline-flex items-center gap-1.5">
                  <span
                    className="w-2 h-2 rounded-full shrink-0"
                    style={{ backgroundColor: s.color }}
                  />
                  <span>{s.label}</span>
                  <span className="font-semibold text-fg tabular-nums">
                    {s.pct.toFixed(1)}%
                  </span>
                </span>
              ))}
            </div>
          </div>
        ) : null}

        <div className="overflow-x-auto rounded-xl border border-line">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-line bg-table-sticky text-[11px] font-medium text-muted">
                <th className="py-2.5 px-3 text-left">Type</th>
                {recentQuarters.map((q) => (
                  <th key={q.quarter} className="py-2.5 px-3 text-right tabular-nums">
                    {q.quarter_label || q.quarter}
                  </th>
                ))}
                <th className="py-2.5 px-3 text-right">YoY Change</th>
                <th className="py-2.5 px-3 text-right">QoQ Change</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line bg-table-body">
              {visibleHolderRows.map((def) => {
                const curV = latest ? def.get(latest) : null;
                const prevQV = prevQ ? def.get(prevQ) : null;
                const prevYV = prevY ? def.get(prevY) : null;
                const qoq =
                  curV != null && prevQV != null ? curV - prevQV : null;
                const yoy =
                  curV != null && prevYV != null ? curV - prevYV : null;
                return (
                  <tr key={def.key} className="hover:bg-hover/40 transition-colors">
                    <td className="py-2.5 px-3 font-medium text-fg whitespace-nowrap">
                      {def.label}
                    </td>
                    {recentQuarters.map((q) => (
                      <td
                        key={`${def.key}-${q.quarter}`}
                        className="py-2.5 px-3 text-right tabular-nums text-fg/90 whitespace-nowrap"
                      >
                        {fmtPctVal(def.get(q))}
                      </td>
                    ))}
                    <td className="py-2.5 px-3 text-right whitespace-nowrap">
                      <DeltaSpan value={yoy} invert={def.invertDelta} />
                    </td>
                    <td className="py-2.5 px-3 text-right whitespace-nowrap">
                      <DeltaSpan value={qoq} invert={def.invertDelta} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Official NSE / BSE Filings Verification */}
      {allFilings.length > 0 ? (
        <section className="card p-4 space-y-2.5">
          <div className="flex items-baseline justify-between gap-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
              Official NSE / BSE Filings
            </h3>
            <span className="text-[11px] text-muted">Direct regulator links</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {allFilings.map((f, i) => (
              <div
                key={`${f.exchange}-${f.quarter ?? f.submission_date ?? i}`}
                className="glass-well px-3 py-2 flex items-center justify-between gap-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="font-medium text-fg truncate">
                    {f.period ?? f.quarter ?? "Filing"}
                  </div>
                  <div className="text-[10px] text-muted">
                    {f.exchange.toUpperCase()} · {f.submission_date ?? "—"}
                  </div>
                </div>
                {f.submission_link ? (
                  <a
                    href={f.submission_link}
                    target="_blank"
                    rel="noreferrer"
                    className="btn-ghost btn-sm rounded-full text-[11px] inline-flex items-center gap-1 shrink-0"
                  >
                    <span>View</span>
                    <ExternalLink size={11} aria-hidden />
                  </a>
                ) : null}
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}
