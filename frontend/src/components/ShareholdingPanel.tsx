/**
 * Institutional shareholding analytics panel.
 *
 * Replaces the Shareholding section placeholder.  Lets the user search any
 * NSE symbol, fetches the reconciled quarterly history from the backend,
 * and renders:
 *   - quarterly table with QoQ deltas (green/red arrows)
 *   - mini sparkline per bucket
 *   - source + confidence badge, stale-data warning
 *   - sum-to-100 / anomaly indicators per quarter
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  RefreshCw,
  Search,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { api } from "@/api/client";
import type {
  FilingMetaRead,
  OfficialFilingsResponse,
  ShareholdingQuarter,
  ShareholdingResponse,
} from "@/types/api";
import { fmtNum } from "@/lib/format";

const BUCKETS: Array<{ key: keyof ShareholdingQuarter; deltaKey: keyof ShareholdingQuarter; label: string }> = [
  { key: "promoter_holding", deltaKey: "promoter_change", label: "Promoter" },
  { key: "fii_holding", deltaKey: "fii_change", label: "FII / FPI" },
  { key: "dii_holding", deltaKey: "dii_change", label: "DII" },
  { key: "mutual_fund_holding", deltaKey: "mutual_fund_change", label: "Mutual Funds" },
  { key: "insurance_holding", deltaKey: "insurance_change", label: "Insurance" },
  { key: "retail_holding", deltaKey: "retail_change", label: "Retail / Public" },
];

function fmtPctOrDash(v: number | null | undefined, digits = 2): string {
  if (v == null || Number.isNaN(v)) return "—";
  return `${fmtNum(v, digits)}%`;
}

function fmtChangePp(v: number | null | undefined): { text: string; tone: string } {
  if (v == null || Number.isNaN(v)) return { text: "—", tone: "text-muted" };
  const sign = v > 0 ? "+" : "";
  const tone =
    Math.abs(v) < 0.05
      ? "text-muted"
      : v > 0
      ? "text-pos"
      : "text-neg";
  return { text: `${sign}${fmtNum(v, 2)} pp`, tone };
}

function ConfidencePill({ source, conf, stale }: { source: string; conf: number; stale: boolean }) {
  const pct = Math.round(conf * 100);
  const color =
    conf >= 0.75
      ? "text-emerald-600 dark:text-emerald-300 border-emerald-500/30 bg-emerald-500/10"
      : conf >= 0.5
      ? "text-yellow-700 dark:text-yellow-300 border-yellow-500/30 bg-yellow-500/10"
      : "text-orange-700 dark:text-orange-300 border-orange-500/30 bg-orange-500/10";
  return (
    <div className="flex items-center gap-2 text-[11px]">
      <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-medium ${color}`}>
        <CheckCircle2 size={11} /> {source} · {pct}% confidence
      </span>
      {stale ? (
        <span className="inline-flex items-center gap-1 rounded-full border border-orange-500/40 bg-orange-500/10 px-2 py-0.5 font-medium text-orange-700 dark:text-orange-300">
          <AlertTriangle size={11} /> Stale data
        </span>
      ) : null}
    </div>
  );
}

function Sparkline({ values }: { values: Array<number | null | undefined> }) {
  const numeric = values.filter((v): v is number => typeof v === "number" && !Number.isNaN(v));
  if (numeric.length < 2) {
    return <span className="text-muted text-xs">—</span>;
  }
  const min = Math.min(...numeric);
  const max = Math.max(...numeric);
  const span = max - min || 1;
  const w = 80;
  const h = 24;
  const path = values
    .map((v, i) => {
      const x = (i / Math.max(1, values.length - 1)) * w;
      const y = v == null ? h / 2 : h - ((v - min) / span) * h;
      return `${i === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  const last = numeric[numeric.length - 1];
  const first = numeric[0];
  const up = last >= first;
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="block">
      <path
        d={path}
        fill="none"
        stroke={up ? "var(--pos)" : "var(--neg)"}
        strokeWidth={1.5}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function ShareholdingErrorBox({ symbol, error }: { symbol: string; error: unknown }) {
  const msg = error instanceof Error ? error.message : String(error ?? "Unknown error");

  // Categorise the failure so the user knows what to do
  const isNoData =
    /no shareholding data found/i.test(msg) ||
    /404/i.test(msg);
  const isUnreachable =
    /cannot reach|unreachable|failed to fetch|network request failed|load failed|timed out/i.test(msg);
  const isCorporateNetwork =
    /upstream.*unreachable|sources are unreachable/i.test(msg);

  if (isNoData) {
    return (
      <div className="rounded-xl border border-amber-500/30 bg-amber-500/8 p-4 flex gap-3">
        <AlertTriangle size={16} className="text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
        <div>
          <p className="text-sm font-medium text-amber-800 dark:text-amber-300">
            No data found for <span className="font-bold">{symbol}</span>
          </p>
          <p className="text-xs text-amber-700/80 dark:text-amber-400/80 mt-1">
            This symbol either isn't covered by our data sources yet, is too recently listed,
            or the upstream providers don't have quarterly filings for it.
            Add it to a watchlist — the nightly refresh will attempt to fetch it.
          </p>
        </div>
      </div>
    );
  }

  if (isUnreachable || isCorporateNetwork) {
    return (
      <div className="rounded-xl border border-orange-500/30 bg-orange-500/8 p-4 flex gap-3">
        <AlertTriangle size={16} className="text-orange-600 dark:text-orange-400 shrink-0 mt-0.5" />
        <div>
          <p className="text-sm font-medium text-orange-800 dark:text-orange-300">
            Data sources temporarily unreachable
          </p>
          <p className="text-xs text-orange-700/80 dark:text-orange-400/80 mt-1 leading-relaxed">
            Live shareholding fetch failed — this usually happens on corporate networks where
            outbound HTTPS to scraper targets is filtered.
            Pre-cached data (for stocks in your watchlists) is unaffected.{" "}
            <strong>Add {symbol} to a watchlist</strong> to pre-fetch it during the next
            nightly refresh, or try again from a personal network.
          </p>
        </div>
      </div>
    );
  }

  // Generic fallback
  return (
    <div className="rounded-xl border border-red-500/30 bg-red-500/8 p-4 flex gap-3">
      <AlertTriangle size={16} className="text-red-500 shrink-0 mt-0.5" />
      <div>
        <p className="text-sm font-medium text-red-700 dark:text-red-400">
          Failed to load shareholding for {symbol}
        </p>
        <p className="text-xs text-red-600/70 dark:text-red-400/70 mt-1">{msg}</p>
        <p className="text-xs text-muted mt-1.5">
          Try hitting <strong>Refresh</strong> or check back later.
          If the problem persists, the upstream data source may be temporarily down.
        </p>
      </div>
    </div>
  );
}

export function ShareholdingPanel({ quickSymbols = [] }: { quickSymbols?: string[] }) {
  const qc = useQueryClient();
  const [searchInput, setSearchInput] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);

  // ── Symbol autocomplete (reuses /api/symbols/search) ───────────────
  const suggestionsQ = useQuery({
    queryKey: ["shareholding-search", searchInput],
    queryFn: () => api.symbolSearch(searchInput, 8),
    enabled: searchInput.trim().length >= 2,
    staleTime: 30_000,
  });

  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (wrapRef.current?.contains(e.target as Node)) return;
      setSearchOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, []);

  // ── Shareholding data fetch ────────────────────────────────────────
  const dataQ = useQuery<ShareholdingResponse>({
    queryKey: ["shareholding", selectedSymbol],
    queryFn: () => api.shareholding(selectedSymbol as string),
    enabled: !!selectedSymbol,
    retry: false,
    staleTime: 60 * 60 * 1000, // 1 hour — quarterly data anyway
  });

  const refreshM = useMutation({
    mutationFn: (symbol: string) => api.shareholdingRefresh(symbol),
    onSuccess: (data) => {
      qc.setQueryData(["shareholding", data.symbol], data);
    },
  });

  // ── Stage-2 official-filings pipeline (NSE/BSE direct).  Same symbol as
  //    the reconciled view; runs lazily so the primary table renders fast.
  const filingsQ = useQuery<OfficialFilingsResponse>({
    queryKey: ["shareholding-filings", selectedSymbol],
    queryFn: () => api.shareholdingFilings(selectedSymbol as string, true),
    enabled: !!selectedSymbol,
    retry: false,
    staleTime: 24 * 60 * 60 * 1000, // 24h — filings change quarterly
  });

  // Show last 8 quarters in the table to keep it readable.
  const displayQuarters = useMemo<ShareholdingQuarter[]>(() => {
    const all = dataQ.data?.history ?? [];
    return all.slice(-8);
  }, [dataQ.data]);

  function selectSymbol(symbol: string) {
    const s = symbol.trim().toUpperCase();
    if (!s) return;
    setSelectedSymbol(s);
    setSearchInput(s);
    setSearchOpen(false);
  }

  return (
    <div className="card p-4 sm:p-6 flex flex-col gap-4">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end gap-3 sm:gap-6">
        <div className="flex-1 min-w-0">
          <h2 className="text-lg font-semibold tracking-tight">
            Institutional Shareholding
          </h2>
          <p className="text-xs text-muted mt-0.5">
            Quarterly Promoter / FII / DII / MF / Retail breakdown with QoQ
            deltas and accumulation trend.  Data is reconciled across NSE,
            Tickertape, and Screener with anomaly detection.
          </p>
        </div>
        <div ref={wrapRef} className="relative w-full sm:w-[360px]">
          <div className="relative">
            <Search
              size={14}
              className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted"
            />
            <input
              value={searchInput}
              onChange={(e) => {
                setSearchInput(e.target.value);
                setSearchOpen(true);
              }}
              onFocus={() => setSearchOpen(true)}
              onKeyDown={(e) => {
                if (e.key === "Enter") selectSymbol(searchInput);
              }}
              className="input-base h-9 w-full pl-8 py-0"
              placeholder="Search NSE symbol (e.g. INFY, RELIANCE)"
              aria-label="Search NSE symbol"
            />
          </div>
          {searchOpen && searchInput.trim().length >= 2 ? (
            <div className="glass-popover dropdown-open absolute z-30 mt-1 w-full max-h-72 overflow-auto">
              {suggestionsQ.isLoading ? (
                <div className="p-3 text-xs text-muted">Searching…</div>
              ) : (suggestionsQ.data?.length ?? 0) === 0 ? (
                <div className="p-3 text-xs text-muted">No matches.</div>
              ) : (
                (suggestionsQ.data ?? []).map((r) => (
                  <button
                    key={r.symbol}
                    type="button"
                    onClick={() => selectSymbol(r.symbol)}
                    className="block w-full text-left px-3 py-2 text-sm hover:bg-hover"
                  >
                    <span className="font-medium">{r.symbol}</span>{" "}
                    <span className="text-muted text-xs">{r.name}</span>
                  </button>
                ))
              )}
            </div>
          ) : null}
        </div>
      </div>

      {/* Empty state */}
      {!selectedSymbol ? (
        <div className="rounded-xl border border-dashed border-line bg-subtle/40 p-6 text-sm text-muted text-center flex flex-col items-center gap-3">
          <span>
            {quickSymbols.length > 0
              ? "Pick a holding below or search any NSE symbol to inspect its quarterly shareholding pattern."
              : "Search any NSE symbol above to view its quarterly shareholding pattern."}
          </span>
          {quickSymbols.length > 0 ? (
            <div className="flex flex-wrap items-center justify-center gap-1.5">
              {quickSymbols.slice(0, 12).map((sym) => (
                <button
                  key={sym}
                  type="button"
                  onClick={() => selectSymbol(sym)}
                  className="rounded-full border border-line bg-card px-3 py-1 text-xs font-medium text-fg hover:border-brand hover:text-brand transition-colors"
                >
                  {sym}
                </button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Loading / error */}
      {selectedSymbol && dataQ.isLoading ? (
        <div className="flex items-center gap-2 text-sm text-muted py-2">
          <RefreshCw size={14} className="animate-spin" />
          Loading shareholding for {selectedSymbol}…
        </div>
      ) : null}
      {selectedSymbol && dataQ.isError ? (
        <ShareholdingErrorBox symbol={selectedSymbol} error={dataQ.error} />
      ) : null}

      {/* Main view */}
      {selectedSymbol && dataQ.data ? (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3">
            <div className="flex items-center gap-3">
              <div className="text-base font-semibold">{dataQ.data.symbol}</div>
              <ConfidencePill
                source={dataQ.data.source}
                conf={dataQ.data.confidence_score}
                stale={dataQ.data.is_stale}
              />
              {dataQ.data.fetched_at ? (
                <span className="text-[11px] text-muted">
                  Fetched {new Date(dataQ.data.fetched_at).toLocaleString()}
                </span>
              ) : null}
            </div>
            <button
              type="button"
              onClick={() => refreshM.mutate(dataQ.data!.symbol)}
              disabled={refreshM.isPending}
              className="btn-ghost"
            >
              <RefreshCw
                size={14}
                className={refreshM.isPending ? "animate-spin" : undefined}
              />
              Refresh
            </button>
          </div>

          {/* Quarterly table */}
          <div className="card-data overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] border-separate border-spacing-0 text-xs">
                <thead className="text-[10px] uppercase tracking-wider text-muted">
                  <tr>
                    <th className="sticky left-0 z-10 border-b border-r border-line py-2.5 px-3 text-left bg-table-sticky">
                      Bucket
                    </th>
                    <th className="border-b border-line py-2.5 px-3 text-center bg-table-sticky">
                      Trend
                    </th>
                    {displayQuarters.map((q) => (
                      <th
                        key={q.quarter}
                        className="border-b border-line py-2.5 px-3 text-right bg-table-sticky whitespace-nowrap"
                      >
                        {q.quarter_label ?? q.quarter}
                      </th>
                    ))}
                    <th className="border-b border-line py-2.5 px-3 text-right bg-table-sticky">
                      Δ Latest
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {BUCKETS.map(({ key, deltaKey, label }) => {
                    const series = displayQuarters.map(
                      (q) => q[key] as number | null
                    );
                    const latest = displayQuarters[displayQuarters.length - 1];
                    const delta = latest
                      ? (latest[deltaKey] as number | null)
                      : null;
                    const change = fmtChangePp(delta);
                    return (
                      <tr key={String(key)} className="tr-hover">
                        <td className="sticky left-0 z-10 border-b border-r border-line/60 bg-table-sticky py-2 px-3 font-medium whitespace-nowrap">
                          {label}
                        </td>
                      <td className="border-b border-line/60 py-2 px-3">
                        <div className="flex justify-center">
                          <Sparkline values={series} />
                        </div>
                      </td>
                      {displayQuarters.map((q, i) => {
                        const v = q[key] as number | null;
                        const prev = i > 0 ? (displayQuarters[i - 1][key] as number | null) : null;
                        const trend =
                          v != null && prev != null
                            ? v > prev
                              ? "up"
                              : v < prev
                              ? "down"
                              : null
                            : null;
                        return (
                          <td
                            key={q.quarter}
                            className="border-b border-line/60 py-2 px-3 text-right tabular-nums whitespace-nowrap"
                          >
                            <span className="inline-flex items-center justify-end gap-1">
                              {fmtPctOrDash(v)}
                              {trend === "up" ? (
                                <TrendingUp size={11} className="text-pos" />
                              ) : trend === "down" ? (
                                <TrendingDown size={11} className="text-neg" />
                              ) : null}
                            </span>
                          </td>
                        );
                      })}
                      <td
                        className={`border-b border-line/60 py-2 px-3 text-right font-medium tabular-nums whitespace-nowrap ${change.tone}`}
                      >
                        <span className="inline-flex items-center justify-end gap-1">
                          {delta != null && Math.abs(delta) >= 0.05 ? (
                            delta > 0 ? (
                              <ArrowUp size={11} />
                            ) : (
                              <ArrowDown size={11} />
                            )
                          ) : null}
                          {change.text}
                        </span>
                      </td>
                    </tr>
                  );
                })}

                {/* Pledged row — only shown if any quarter has data */}
                {displayQuarters.some((q) => q.pledged_pct != null) ? (
                  <tr className="tr-hover">
                    <td className="sticky left-0 z-10 border-b border-r border-line/60 bg-table-sticky py-2 px-3 font-medium whitespace-nowrap">
                      Pledged %{" "}
                      <span
                        className="text-[10px] text-muted"
                        title="High pledge often signals promoter financial stress"
                      >
                        (promoter pledge)
                      </span>
                    </td>
                    <td className="border-b border-line/60 py-2 px-3">
                      <div className="flex justify-center">
                        <Sparkline values={displayQuarters.map((q) => q.pledged_pct)} />
                      </div>
                    </td>
                    {displayQuarters.map((q) => (
                      <td
                        key={q.quarter}
                        className="border-b border-line/60 py-2 px-3 text-right tabular-nums whitespace-nowrap"
                      >
                        {fmtPctOrDash(q.pledged_pct)}
                      </td>
                    ))}
                    <td
                      className={`border-b border-line/60 py-2 px-3 text-right font-medium tabular-nums whitespace-nowrap ${
                        fmtChangePp(displayQuarters[displayQuarters.length - 1]?.pledged_change ?? null).tone
                      }`}
                    >
                      {fmtChangePp(displayQuarters[displayQuarters.length - 1]?.pledged_change ?? null).text}
                    </td>
                  </tr>
                ) : null}

                {/* Sum-to-100 sanity row */}
                <tr className="text-muted">
                  <td className="sticky left-0 z-10 border-r border-line/60 bg-table-sticky py-2 px-3 text-[10px] uppercase tracking-wider">
                    Sum check
                  </td>
                  <td />
                  {displayQuarters.map((q) => {
                    const v = q.sum_check_pct;
                    const off = v != null && (v < 97 || v > 103);
                    return (
                      <td
                        key={q.quarter}
                        className={`py-2 px-3 text-right tabular-nums text-[10px] ${
                          off ? "text-orange-600 dark:text-orange-300" : ""
                        }`}
                        title={
                          q.anomalies?.length
                            ? `Anomalies: ${q.anomalies.join(", ")}`
                            : "Bucket totals add up to ~100% as expected"
                        }
                      >
                        {v != null ? `${fmtNum(v, 1)}%` : "—"}
                        {off ? " ⚠" : ""}
                      </td>
                    );
                  })}
                  <td />
                </tr>
              </tbody>
            </table>
            </div>
          </div>

          {/* Per-quarter source attribution + anomaly list */}
          <div className="text-[11px] text-muted flex flex-wrap gap-x-4 gap-y-1">
            {displayQuarters.map((q) => (
              <span key={q.quarter}>
                <strong className="text-fg/80">{q.quarter_label ?? q.quarter}</strong>{" "}
                · src: {q.source}
                {q.anomalies?.length ? (
                  <span className="ml-1 text-orange-600 dark:text-orange-300" title={q.anomalies.join(", ")}>
                    ⚠ {q.anomalies.length}
                  </span>
                ) : null}
              </span>
            ))}
          </div>

          {/* ────────────────────────────────────────────────────────────
              Stage-2 panel: Official Filings (NSE / BSE)
              Parallel pipeline — direct from the regulator.  Numeric extraction
              is best-effort; metadata + filing links work for verification.
              ──────────────────────────────────────────────────────────── */}
          <OfficialFilingsBox q={filingsQ} />
        </>
      ) : null}
    </div>
  );
}


// ─────────────────────────────────────────────────────────────────────
// Stage-2 sub-component: Official Filings (NSE / BSE)
// ─────────────────────────────────────────────────────────────────────


function FilingsList({ filings, exchange }: { filings: FilingMetaRead[]; exchange: string }) {
  if (!filings.length) {
    return (
      <div className="text-xs text-muted italic">
        No {exchange.toUpperCase()} filings on record.
      </div>
    );
  }
  return (
    <ul className="flex flex-col gap-1.5 text-xs">
      {filings.slice(0, 6).map((f, i) => (
        <li key={`${f.exchange}-${f.quarter ?? f.submission_date ?? i}`} className="flex items-center justify-between gap-2 rounded border border-line/60 bg-subtle/30 px-2.5 py-1.5">
          <div className="flex flex-col min-w-0">
            <span className="font-medium truncate">
              {f.period ?? f.quarter ?? "Unknown period"}
            </span>
            <span className="text-[10px] text-muted">
              Filed: {f.submission_date ?? "—"}
              {f.file_type ? ` · ${f.file_type.toUpperCase()}` : ""}
            </span>
          </div>
          {f.submission_link ? (
            <a
              href={f.submission_link}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-1 text-[11px] hover:bg-hover hover:text-fg shrink-0"
              title="Open the original filing in a new tab"
            >
              View
            </a>
          ) : null}
        </li>
      ))}
    </ul>
  );
}


function OfficialFilingsBox({ q }: { q: ReturnType<typeof useQuery<OfficialFilingsResponse>> }) {
  const data = q.data;
  return (
    <div className="rounded-xl border border-line bg-subtle/20 p-4 mt-2">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div>
          <h3 className="text-sm font-semibold tracking-tight">
            Official Filings (NSE / BSE)
            <span
              className="ml-2 rounded-full border border-line bg-card px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-muted"
              title="Stage-2 pipeline — pulls directly from the regulator. Numeric extraction is best-effort; use the View links to cross-check the reconciled table above."
            >
              Stage 2 · Best-effort
            </span>
          </h3>
          <p className="text-[11px] text-muted mt-0.5">
            Direct from NSE corporate-shareholdings master and BSE corporate
            filings.  Click <strong>View</strong> to open the original filing
            for verification.  Use this alongside the reconciled view above —
            we'll consolidate to whichever pipeline proves more reliable.
          </p>
        </div>
      </div>

      {q.isLoading ? (
        <div className="text-xs text-muted">Loading official filings…</div>
      ) : q.isError || !data ? (
        <div className="text-xs text-orange-700 dark:text-orange-300">
          Couldn't reach NSE / BSE right now (anti-bot or network error).
          The reconciled view above is unaffected.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <div className="text-[10px] uppercase tracking-wider text-muted mb-1.5">
              NSE — corporate-shareholdings master
            </div>
            <FilingsList filings={data.nse} exchange="nse" />
          </div>
          <div>
            <div className="text-[10px] uppercase tracking-wider text-muted mb-1.5">
              BSE — corporate filings (Shareholding)
            </div>
            <FilingsList filings={data.bse} exchange="bse" />
          </div>

          {/* Parsed numeric rows from filings (best-effort) */}
          {data.parsed_rows.length > 0 ? (
            <div className="md:col-span-2 mt-2 rounded-lg border border-line/60 bg-card p-3">
              <div className="text-[10px] uppercase tracking-wider text-muted mb-2">
                Numeric extraction (latest filing per exchange)
              </div>
              <table className="w-full text-xs">
                <thead className="text-[10px] uppercase tracking-wider text-muted">
                  <tr>
                    <th className="text-left py-1 pr-3">Source</th>
                    <th className="text-left py-1 pr-3">Quarter</th>
                    <th className="text-right py-1 pr-3">Promoter</th>
                    <th className="text-right py-1 pr-3">FII</th>
                    <th className="text-right py-1 pr-3">DII</th>
                    <th className="text-right py-1 pr-3">MF</th>
                    <th className="text-right py-1 pr-3">Retail</th>
                    <th className="text-right py-1">Pledged</th>
                  </tr>
                </thead>
                <tbody>
                  {data.parsed_rows.map((r, i) => (
                    <tr key={i} className="border-t border-line/40">
                      <td className="py-1 pr-3">{r.source}</td>
                      <td className="py-1 pr-3">{r.quarter_label ?? r.quarter}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{fmtPctOrDash(r.promoter_holding)}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{fmtPctOrDash(r.fii_holding)}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{fmtPctOrDash(r.dii_holding)}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{fmtPctOrDash(r.mutual_fund_holding)}</td>
                      <td className="py-1 pr-3 text-right tabular-nums">{fmtPctOrDash(r.retail_holding)}</td>
                      <td className="py-1 text-right tabular-nums">{fmtPctOrDash(r.pledged_pct)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {/* Parser notes / honest disclaimers */}
          {data.notes.length > 0 ? (
            <div className="md:col-span-2 mt-1 text-[11px] text-muted">
              {data.notes.map((n, i) => (
                <div key={i}>· {n}</div>
              ))}
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}
