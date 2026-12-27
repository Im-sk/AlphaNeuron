/**
 * IpoUturnScanner — IPO U-Turn Strategy Scanner
 *
 * Backend-driven scan of recently-listed IPOs that corrected 5–15% from
 * post-listing ATH and are Correcting / Turning / U-turn confirmed / Broken.
 *
 * Complements IpoStrategyScanner (client-side watchlist + EMA50 filter).
 */

import { useMemo, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, ChevronDown, ChevronUp, Minus, RefreshCw, RotateCcw } from "lucide-react";
import { InfoButton, InfoDivider, InfoSection } from "@/components/InfoButton";
import { fmtInr, fmtShortDate } from "@/lib/format";
import { fetchIpoUturnScan } from "@/api/ipoUturnApi";
import type { IpoUturnCandidate, IpoUturnStage } from "@/types/ipoUturn";

type SortKey =
  | "symbol"
  | "days_since_listing"
  | "max_drawdown_from_ath_pct"
  | "current_drawdown_pct"
  | "stage"
  | "confidence"
  | "last_close";

const STAGE_ORDER: Record<IpoUturnStage, number> = {
  "U-turn confirmed": 0,
  Turning: 1,
  Correcting: 2,
  "Broken (>15%)": 3,
};

const STAGE_LIST: IpoUturnStage[] = [
  "U-turn confirmed",
  "Turning",
  "Correcting",
  "Broken (>15%)",
];

function stageDotClass(stage: IpoUturnStage): string {
  switch (stage) {
    case "U-turn confirmed":
      return "bg-emerald-500";
    case "Turning":
      return "bg-amber-500";
    case "Correcting":
      return "bg-orange-500";
    case "Broken (>15%)":
      return "bg-red-500";
  }
}

function stageChipClass(stage: IpoUturnStage): string {
  switch (stage) {
    case "U-turn confirmed":
      return "chip chip-pos";
    case "Turning":
      return "chip chip-warn";
    case "Correcting":
      return "chip bg-orange-500/12 border-orange-500/25 text-orange-700 dark:text-orange-400";
    case "Broken (>15%)":
      return "chip chip-neg";
  }
}

function StageChip({ stage }: { stage: IpoUturnStage }) {
  return <span className={stageChipClass(stage)}>{stage}</span>;
}

function DrawdownBar({
  pct,
  max = 20,
}: {
  pct: number | null;
  max?: number;
}) {
  if (pct == null) return <span className="text-muted text-xs">—</span>;
  const fill = Math.max(0, Math.min((pct / max) * 100, 100));
  const barColor =
    pct <= 7 ? "#22c55e" : pct <= 11 ? "#eab308" : pct <= 15 ? "#f97316" : "#ef4444";
  const textClass =
    pct <= 7
      ? "text-pos-strong dark:text-pos"
      : pct <= 11
        ? "text-warn-strong dark:text-amber-400"
        : pct <= 15
          ? "text-orange-700 dark:text-orange-400"
          : "text-neg-strong dark:text-neg";
  return (
    <div className="flex items-center gap-2">
      <div
        style={{
          width: 60,
          height: 4,
          borderRadius: 999,
          background: "var(--track-bg)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            height: "100%",
            width: `${fill}%`,
            borderRadius: 999,
            background: barColor,
            transition: "width 0.4s",
          }}
        />
      </div>
      <span className={`text-xs font-semibold tabular-nums min-w-[40px] ${textClass}`}>
        −{pct.toFixed(1)}%
      </span>
    </div>
  );
}

function ConfirmDot({ ok, label }: { ok: boolean | null; label: string }) {
  if (ok == null) {
    return (
      <span className="inline-flex items-center text-muted/60" title={label}>
        <Minus size={12} aria-hidden />
      </span>
    );
  }
  return (
    <span
      title={label}
      className={`inline-flex items-center ${ok ? "text-pos-strong dark:text-pos" : "text-muted/60"}`}
    >
      {ok ? <Check size={12} strokeWidth={2.5} aria-hidden /> : <Minus size={12} aria-hidden />}
    </span>
  );
}

export default function IpoUturnScanner({ alwaysOpen = false }: { alwaysOpen?: boolean }) {
  const [expanded, setExpanded] = useState(alwaysOpen);
  const [minCorr, setMinCorr] = useState(5);
  const [maxCorr, setMaxCorr] = useState(15);
  const [sortKey, setSortKey] = useState<SortKey>("stage");
  const [sortAsc, setSortAsc] = useState(true);

  const { data, isLoading, isFetching, refetch, error } = useQuery({
    queryKey: ["ipo-uturn-scan", minCorr, maxCorr],
    queryFn: () => fetchIpoUturnScan({ min_corr: minCorr, max_corr: maxCorr, limit: 50 }),
    staleTime: 1000 * 60 * 5,
  });

  const candidates = data?.candidates ?? [];

  const sorted = useMemo(() => {
    const rows = [...candidates];
    rows.sort((a, b) => {
      let cmp = 0;
      switch (sortKey) {
        case "symbol":
          cmp = a.symbol.localeCompare(b.symbol);
          break;
        case "days_since_listing":
          cmp = a.days_since_listing - b.days_since_listing;
          break;
        case "max_drawdown_from_ath_pct":
          cmp = (a.max_drawdown_from_ath_pct ?? 0) - (b.max_drawdown_from_ath_pct ?? 0);
          break;
        case "current_drawdown_pct":
          cmp = (a.current_drawdown_pct ?? 0) - (b.current_drawdown_pct ?? 0);
          break;
        case "stage":
          cmp =
            (STAGE_ORDER[a.stage] ?? 9) - (STAGE_ORDER[b.stage] ?? 9) ||
            a.symbol.localeCompare(b.symbol);
          break;
        case "confidence":
          cmp = a.confidence - b.confidence;
          break;
        case "last_close":
          cmp = (a.last_close ?? 0) - (b.last_close ?? 0);
          break;
      }
      return sortAsc ? cmp : -cmp;
    });
    return rows;
  }, [candidates, sortKey, sortAsc]);

  function toggleSort(key: SortKey) {
    if (sortKey === key) setSortAsc((v) => !v);
    else {
      setSortKey(key);
      setSortAsc(key === "stage" || key === "symbol");
    }
  }

  function SortTh({
    k,
    children,
    align = "left",
  }: {
    k: SortKey;
    children: ReactNode;
    align?: "left" | "right";
  }) {
    const active = sortKey === k;
    return (
      <th
        className={`${k === "symbol" ? "sticky left-0 z-20 bg-table-sticky " : ""}py-2.5 px-3 text-xs font-medium text-muted whitespace-nowrap cursor-pointer select-none hover:text-fg ${
          align === "right" ? "text-right" : "text-left"
        }`}
        onClick={() => toggleSort(k)}
      >
        <span className="inline-flex items-center gap-1">
          {children}
          {active &&
            (sortAsc ? (
              <ChevronUp size={12} aria-hidden className="text-brand" />
            ) : (
              <ChevronDown size={12} aria-hidden className="text-brand" />
            ))}
        </span>
      </th>
    );
  }

  const byStage = data?.by_stage ?? {};
  const matchCount = data?.candidate_count ?? 0;
  const subtitle = `ATH-since-listing correction ${minCorr}–${maxCorr}% with U-turn reclaim trigger.`;

  const infoPopover = (
    <InfoButton width={320}>
      <InfoSection title="IPO U-Turn — post-listing reclaim">
        Finds recently listed stocks that corrected 5–15% from their ATH since listing,
        then turned up toward a reclaim (≥98% of ATH after a ≤95% dip, rising EMA5).
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Stages">
        Correcting → Turning → U-turn confirmed. Broken (&gt;15%) marks deep drawdowns
        past the band. Complements the IPO Trading scanner (EMA50 filter).
      </InfoSection>
    </InfoButton>
  );

  return (
    <div className={alwaysOpen ? "card-data flex flex-col gap-0 min-w-0 overflow-hidden" : "card flex flex-col gap-0 overflow-hidden"}>
      {alwaysOpen ? (
        <div className="px-4 sm:px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 border-b border-line">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
              <RotateCcw size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-sm sm:text-base font-semibold text-fg leading-tight">IPO U-Turn</h2>
                {isLoading ? (
                  <span className="chip chip-neutral animate-pulse">scanning…</span>
                ) : (
                  <span className="chip chip-neutral tabular-nums">
                    {matchCount} match{matchCount !== 1 ? "es" : ""}
                  </span>
                )}
                {infoPopover}
              </div>
              <p className="mt-0.5 text-xs text-muted leading-relaxed truncate">
                {subtitle}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="btn-ghost btn-sm rounded-full shrink-0"
            title="Re-run scan"
          >
            <RefreshCw size={12} className={isFetching ? "animate-spin" : ""} aria-hidden />
            Refresh
          </button>
        </div>
      ) : (
        <button
          type="button"
          className="p-3 sm:p-5 text-left w-full hover:bg-hover/30 transition-colors"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3 min-w-0">
              <div className="mt-0.5 w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
                <RotateCcw size={16} aria-hidden />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-fg text-sm">IPO U-Turn</span>
                  {infoPopover}
                </div>
                <p className="mt-1 text-xs text-muted leading-relaxed truncate">
                  {subtitle}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0 mt-1">
              {isLoading ? (
                <span className="text-xs text-muted animate-pulse">scanning…</span>
              ) : (
                <span className="chip chip-neutral tabular-nums">
                  {matchCount} match{matchCount !== 1 ? "es" : ""}
                </span>
              )}
              {expanded ? <ChevronUp size={15} className="text-muted" /> : <ChevronDown size={15} className="text-muted" />}
            </div>
          </div>
        </button>
      )}

      {expanded && (
        <div>
          <div
            className={`flex flex-wrap items-center gap-3 px-4 sm:px-5 py-3 border-b border-line bg-subtle/60 ${alwaysOpen ? "" : "border-t"}`}
            style={{ minHeight: 48 }}
          >
            <div className="flex items-center gap-2 text-xs text-muted">
              <span>% correction:</span>
              <input
                type="number"
                min={0}
                max={maxCorr - 1}
                value={minCorr}
                onChange={(e) => setMinCorr(Math.max(0, Math.min(Number(e.target.value), maxCorr - 1)))}
                className="w-14 sm:w-12 px-1 py-0.5 min-h-[40px] sm:min-h-0 rounded-md text-xs bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand text-center"
              />
              <span>–</span>
              <input
                type="number"
                min={minCorr + 1}
                max={50}
                value={maxCorr}
                onChange={(e) => setMaxCorr(Math.max(minCorr + 1, Math.min(Number(e.target.value), 50)))}
                className="w-14 sm:w-12 px-1 py-0.5 min-h-[40px] sm:min-h-0 rounded-md text-xs bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand text-center"
              />
              <span>%</span>
            </div>

            {/* Calm horizontal stage summary */}
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
              {STAGE_LIST.map((s) => (
                <span key={s} className="inline-flex items-center gap-1.5 whitespace-nowrap">
                  <span className={`w-2 h-2 rounded-full shrink-0 ${stageDotClass(s)}`} aria-hidden />
                  <span>{s}</span>
                  <span className="tabular-nums font-medium text-fg">{byStage[s] ?? 0}</span>
                </span>
              ))}
            </div>

            <div className="ml-auto flex flex-wrap items-center gap-2 text-xs text-muted">
              <span className="tabular-nums">{data?.universe_count ?? 0} IPO universe</span>
              {!alwaysOpen && (
                <button
                  type="button"
                  onClick={() => refetch()}
                  disabled={isFetching}
                  className="btn-ghost btn-sm rounded-full"
                  title="Re-run scan"
                >
                  <RefreshCw size={11} className={isFetching ? "animate-spin" : ""} aria-hidden />
                  Refresh
                </button>
              )}
            </div>
          </div>

          {/* Stable height while loading */}
          <div className="overflow-x-auto max-h-[520px] overflow-y-auto" style={{ minHeight: 280 }}>
            {isLoading ? (
              <div className="flex items-center justify-center py-12 text-muted text-sm gap-2" style={{ minHeight: 280 }}>
                <RefreshCw size={14} className="animate-spin" />
                Scanning IPO U-turns…
              </div>
            ) : error ? (
              <div className="flex flex-col items-center justify-center py-12 text-muted text-sm gap-2" style={{ minHeight: 280 }}>
                <span className="text-neg-strong dark:text-neg">{(error as Error).message || "Scan failed"}</span>
                <span className="text-xs text-muted">
                  Wire the router: app.include_router(ipo_uturn.router) — or check auth.
                </span>
              </div>
            ) : (data?.universe_count ?? 0) === 0 ? (
              <div className="flex flex-col items-center justify-center py-12 text-muted text-sm gap-3" style={{ minHeight: 280 }}>
                <RotateCcw size={28} className="text-muted/40" aria-hidden />
                <div className="text-center">
                  <div className="font-medium text-fg">No IPO listings in universe</div>
                  <div className="text-xs mt-1 text-muted max-w-md">
                    Populate via IPO Trading → Refresh NSE (POST /api/ipo/refresh), then ensure
                    ohlcv_daily has bars since listing for those symbols.
                  </div>
                </div>
              </div>
            ) : sorted.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 text-muted text-sm gap-2" style={{ minHeight: 280 }}>
                <RotateCcw size={24} className="text-muted/40" aria-hidden />
                <span>No candidates in the {minCorr}–{maxCorr}% band</span>
                <span className="text-xs text-muted">
                  skipped no-history: {data?.skipped_no_history ?? 0} · no-stage:{" "}
                  {data?.skipped_no_stage ?? 0}
                </span>
              </div>
            ) : (
              <table className="w-full text-sm border-collapse min-w-[900px]">
                <thead className="sticky top-0 z-10 bg-table-sticky">
                  <tr className="border-b border-line text-xs font-medium text-muted">
                    <th className="py-2.5 px-3 text-left font-medium w-8">#</th>
                    <SortTh k="symbol">Stock</SortTh>
                    <SortTh k="last_close" align="right">
                      CMP
                    </SortTh>
                    <SortTh k="days_since_listing">Listed</SortTh>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">ATH</th>
                    <SortTh k="max_drawdown_from_ath_pct">Max DD</SortTh>
                    <SortTh k="current_drawdown_pct">Now DD</SortTh>
                    <SortTh k="stage">Stage</SortTh>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">Vol / Del</th>
                    <SortTh k="confidence">Conf</SortTh>
                  </tr>
                </thead>
                <tbody>
                  {sorted.map((c: IpoUturnCandidate, i: number) => (
                    <tr key={c.symbol} className="border-b border-line/50 tr-hover group">
                      <td className="py-2.5 px-3 text-muted text-xs tabular-nums w-8">{i + 1}</td>
                      <td className="sticky left-0 z-[5] bg-table-sticky group-hover:bg-subtle transition-colors py-2.5 px-3 min-w-[140px]">
                        <div className="font-semibold text-sm text-fg leading-tight">{c.symbol}</div>
                        {c.company_name && (
                          <div className="text-xs text-muted truncate max-w-[160px]" title={c.company_name}>
                            {c.company_name}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 px-3 tabular-nums text-sm font-semibold text-fg text-right whitespace-nowrap">
                        {c.last_close != null ? fmtInr(c.last_close) : "—"}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <div className="text-xs font-medium text-fg">{fmtShortDate(c.listing_date)}</div>
                        <div className="text-[11px] sm:text-[10px] text-muted">{c.days_since_listing}d</div>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <div className="text-sm tabular-nums font-medium text-fg">
                          {c.ath != null ? fmtInr(c.ath) : "—"}
                        </div>
                        <div className="text-[11px] sm:text-[10px] text-muted">{fmtShortDate(c.ath_date)}</div>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <DrawdownBar pct={c.max_drawdown_from_ath_pct} />
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <DrawdownBar pct={c.current_drawdown_pct} />
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <StageChip stage={c.stage} />
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <div className="flex items-center gap-2">
                          <ConfirmDot ok={c.volume_confirmed} label={`Vol ratio ${c.volume_ratio ?? "—"}`} />
                          <ConfirmDot
                            ok={c.delivery_confirmed}
                            label={`Delivery ratio ${c.delivery_ratio ?? "—"}`}
                          />
                        </div>
                      </td>
                      <td className="py-2.5 px-3 tabular-nums text-xs text-muted">
                        {(c.confidence * 100).toFixed(0)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
