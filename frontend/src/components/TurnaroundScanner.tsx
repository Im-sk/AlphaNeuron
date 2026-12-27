/**
 * TurnaroundScanner — Turnaround / Re-rating Detector
 *
 * Rule-based radar over watchlist∪holdings: margin inflection, debt cut,
 * promoter/institutional buying, earnings acceleration, undemanding valuation,
 * price still early vs 52w high. Stages: Early → Confirming → Re-rating → Late.
 */

import { useMemo, useState, type ReactNode } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, Crosshair, RefreshCw, RotateCw } from "lucide-react";
import { InfoButton, InfoDivider, InfoSection } from "@/components/InfoButton";
import { api } from "@/api/client";
import { fmtInr } from "@/lib/format";
import { fetchTurnaroundScan } from "@/api/turnaroundApi";
import type { TurnaroundCandidate, TurnaroundStage } from "@/types/turnaround";
import { RelativeStrengthHeatmap } from "@/components/RelativeStrengthHeatmap";
import { LifecycleScatter } from "@/components/LifecycleScatter";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";
import { Sparkline } from "@/components/scanner/ScannerParts";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

const PRICE_TONE: Record<string, string> = {
  Confirmed: "text-pos-strong dark:text-pos",
  Stabilising: "text-warn-strong dark:text-amber-400",
  Falling: "text-neg-strong dark:text-neg",
};
const PRICE_HINT: Record<string, string> = {
  Confirmed: "Above the 50- and 200-day averages — price agrees with the improving fundamentals",
  Stabilising: "Not falling any more, not yet above both averages",
  Falling: "Under a falling 200-day average, or below the 50-day and down 8%+ this month — fundamentals ahead of price; stage held at Early turnaround",
};

function PriceState({ c }: { c: TurnaroundCandidate }) {
  const s = c.price_state;
  if (!s) return <span className="text-muted">—</span>;
  const moved = c.fundamental_stage && c.fundamental_stage !== c.stage ? ` (fundamentals alone: ${c.fundamental_stage})` : "";
  return (
    <span className={`text-xs font-medium ${PRICE_TONE[s]}`} title={PRICE_HINT[s] + moved}>
      {s}
      {moved ? <span className="text-muted">*</span> : null}
    </span>
  );
}

type SortKey = "symbol" | "score" | "stage" | "confidence" | "pct_below_52w_high" | "pe";

const STAGE_ORDER: Record<TurnaroundStage, number> = {
  "Re-rating underway": 0,
  Confirming: 1,
  "Early turnaround": 2,
  "Late / priced in": 3,
  "No signal": 4,
};

const STAGE_LIST: TurnaroundStage[] = [
  "Re-rating underway",
  "Confirming",
  "Early turnaround",
  "Late / priced in",
  "No signal",
];

const CONF_ORDER: Record<string, number> = { High: 0, Medium: 1, Low: 2 };

function stageDotClass(stage: TurnaroundStage): string {
  switch (stage) {
    case "Re-rating underway":
      return "bg-emerald-500";
    case "Confirming":
      return "bg-brand";
    case "Early turnaround":
      return "bg-amber-500";
    case "Late / priced in":
      return "bg-orange-500";
    case "No signal":
    default:
      return "bg-muted/50";
  }
}

function stageChipClass(stage: TurnaroundStage): string {
  switch (stage) {
    case "Re-rating underway":
      return "chip chip-pos";
    case "Confirming":
      return "chip chip-brand";
    case "Early turnaround":
      return "chip chip-warn";
    case "Late / priced in":
      return "chip bg-orange-500/12 border-orange-500/25 text-orange-700 dark:text-orange-400";
    case "No signal":
    default:
      return "chip chip-neutral";
  }
}

function StageChip({ stage }: { stage: TurnaroundStage }) {
  return <span className={stageChipClass(stage)}>{stage}</span>;
}

function ScoreBar({ score }: { score: number }) {
  const fill = Math.max(0, Math.min(score, 100));
  const barColor =
    score >= 70 ? "#22c55e" : score >= 55 ? "var(--brand)" : score >= 40 ? "#eab308" : "var(--muted)";
  const textClass =
    score >= 70
      ? "text-pos-strong dark:text-pos"
      : score >= 55
        ? "text-brand"
        : score >= 40
          ? "text-warn-strong dark:text-amber-400"
          : "text-muted";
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
      <span className={`text-xs font-semibold tabular-nums min-w-[28px] ${textClass}`}>
        {score}
      </span>
    </div>
  );
}

function CriteriaTooltip({ c }: { c: TurnaroundCandidate }) {
  const lines = c.triggered_criteria.slice(0, 8).map((t) => {
    const bits = Object.entries(t.evidence || {})
      .filter(([, v]) => v != null && v !== false)
      .slice(0, 3)
      .map(([k, v]) => `${k}=${typeof v === "number" ? (Number.isInteger(v) ? v : (v as number).toFixed(1)) : v}`)
      .join(", ");
    return `+ ${t.label}${bits ? ` (${bits})` : ""}`;
  });
  const miss = c.missing_criteria.slice(0, 4);
  if (miss.length) lines.push(`gaps: ${miss.join(", ")}`);
  const title = lines.length ? lines.join("\n") : "No criteria triggered";
  return (
    <span
      title={title}
      className="text-[11px] sm:text-[10px] text-muted tabular-nums cursor-help underline decoration-dotted underline-offset-2"
    >
      {c.triggered_criteria.length} hit
      {c.risk_flags.length ? ` · ${c.risk_flags.length} risk` : ""}
    </span>
  );
}

export default function TurnaroundScanner({
  alwaysOpen = false,
  onPlanTrade,
}: {
  alwaysOpen?: boolean;
  onPlanTrade?: (symbol: string) => void;
}) {
  const [expanded, setExpanded] = useState(alwaysOpen);
  const [minScore, setMinScore] = useState(60);
  const [sortKey, setSortKey] = useState<SortKey>("score");
  const [sortAsc, setSortAsc] = useState(false);
  const [deepDiveSymbol, setDeepDiveSymbol] = useState<string | null>(null);

  const { data, isLoading, isFetching, refetch, error } = useQuery({
    queryKey: ["turnaround-scan", minScore],
    queryFn: () => fetchTurnaroundScan({ min_score: minScore, limit: 50 }),
    staleTime: 1000 * 60 * 5,
  });

  const candidates = useMemo(() => data?.candidates ?? [], [data?.candidates]);
  const filteredSymbols = useMemo(() => candidates.map((c) => c.symbol), [candidates]);
  const filteredKey = filteredSymbols.join(",");
  const filteredSet = useMemo(
    () => new Set(filteredSymbols.map((s) => s.toUpperCase())),
    [filteredSymbols]
  );

  const metricsQ = useWatchlistMetrics(["scanner-metrics", "turnaround", filteredKey], filteredSymbols, {
    enabled: expanded && filteredSymbols.length > 0,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });

  const chartMetrics = useMemo(
    () => (metricsQ.data ?? []).filter((m) => filteredSet.has(m.symbol.toUpperCase())),
    [metricsQ.data, filteredSet]
  );

  const sorted = useMemo(() => {
    const rows = [...candidates];
    rows.sort((a, b) => {
      let cmp = 0;
      switch (sortKey) {
        case "symbol":
          cmp = a.symbol.localeCompare(b.symbol);
          break;
        case "score":
          cmp = a.score - b.score;
          break;
        case "stage":
          cmp =
            (STAGE_ORDER[a.stage] ?? 9) - (STAGE_ORDER[b.stage] ?? 9) ||
            b.score - a.score;
          break;
        case "confidence":
          cmp =
            (CONF_ORDER[a.confidence] ?? 9) - (CONF_ORDER[b.confidence] ?? 9) ||
            b.score - a.score;
          break;
        case "pct_below_52w_high":
          cmp = (a.pct_below_52w_high ?? -1) - (b.pct_below_52w_high ?? -1);
          break;
        case "pe":
          cmp = (a.pe ?? 999) - (b.pe ?? 999);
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
      setSortAsc(key === "symbol" || key === "stage" || key === "confidence");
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
  const subtitle = `Watchlist ∪ holdings · min score ${minScore} · advisory only`;

  const infoPopover = (
    <InfoButton width={340}>
      <InfoSection title="Rule-based turnaround radar">
        Detects margin inflection, debt reduction, promoter/institutional buying,
        earnings acceleration, and undemanding valuation while price is still early
        vs the 52-week high. No AI — deterministic weights from the turnaround thesis.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Stages">
        Early turnaround → Confirming → Re-rating underway. Late / priced in flags
        euphoric phase or near-high expensive names. Score blends governance 25%,
        financial 20%, special 15%, valuation 15%, business 10%, momentum 5%, risk 10%.
      </InfoSection>
    </InfoButton>
  );

  return (
    <div
      className={
        alwaysOpen
          ? "card-data flex flex-col gap-0 min-w-0 overflow-hidden"
          : "card flex flex-col gap-0 overflow-hidden"
      }
    >
      {alwaysOpen ? (
        <div className="px-4 sm:px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 border-b border-line">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
              <RotateCw size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-sm sm:text-base font-semibold text-fg leading-tight">
                  Turnaround / Re-rating
                </h2>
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
                <RotateCw size={16} aria-hidden />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-fg text-sm">Turnaround / Re-rating</span>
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
              {expanded ? (
                <ChevronUp size={15} className="text-muted" />
              ) : (
                <ChevronDown size={15} className="text-muted" />
              )}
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
              <span>Min score</span>
              <div
                role="radiogroup"
                aria-label="Minimum turnaround score"
                className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
              >
                {[40, 50, 60, 70].map((n) => {
                  const active = minScore === n;
                  return (
                    <button
                      key={n}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      onClick={() => setMinScore(n)}
                      className={`px-2.5 py-0.5 rounded-full text-xs tabular-nums transition-colors ${
                        active
                          ? "bg-brand text-on-brand font-semibold shadow-sm"
                          : "text-muted hover:text-fg"
                      }`}
                    >
                      {n}
                    </button>
                  );
                })}
              </div>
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
              <span className="tabular-nums">{data?.universe_count ?? 0} universe</span>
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
              <div
                className="flex items-center justify-center py-12 text-muted text-sm gap-2"
                style={{ minHeight: 280 }}
              >
                <RefreshCw size={14} className="animate-spin" />
                Scanning turnaround signals…
              </div>
            ) : error ? (
              <div
                className="flex flex-col items-center justify-center py-12 text-muted text-sm gap-2"
                style={{ minHeight: 280 }}
              >
                <span className="text-neg-strong dark:text-neg">{(error as Error).message || "Scan failed"}</span>
                <span className="text-xs text-muted">
                  Wire the router: app.include_router(turnaround.router) — or check auth.
                </span>
              </div>
            ) : (data?.universe_count ?? 0) === 0 ? (
              <div
                className="flex flex-col items-center justify-center py-12 text-muted text-sm gap-3"
                style={{ minHeight: 280 }}
              >
                <RotateCw size={28} className="text-muted/40" aria-hidden />
                <div className="text-center">
                  <div className="font-medium text-fg">Empty universe</div>
                  <div className="text-xs mt-1 text-muted max-w-md">
                    Add symbols to a watchlist or sync holdings, then refresh the unified snapshot.
                  </div>
                </div>
              </div>
            ) : sorted.length === 0 ? (
              <div
                className="flex flex-col items-center justify-center py-10 text-muted text-sm gap-2"
                style={{ minHeight: 280 }}
              >
                <RotateCw size={24} className="text-muted/40" aria-hidden />
                <span>No candidates at min score {minScore}</span>
                <span className="text-xs text-muted">
                  Try lowering the threshold — stage counts above include the full universe.
                </span>
              </div>
            ) : (
              <table className="w-full min-w-[1000px] text-sm border-collapse">
                <thead className="sticky top-0 z-10 bg-table-sticky">
                  <tr className="border-b border-line text-xs font-medium text-muted">
                    <th className="py-2.5 px-3 text-left font-medium w-8 whitespace-nowrap">#</th>
                    <SortTh k="symbol">Stock</SortTh>
                    <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">CMP</th>
                    <th className="py-2.5 px-3 text-center font-medium w-[130px] whitespace-nowrap">3M chart</th>
                    <SortTh k="score">Score</SortTh>
                    <SortTh k="stage">Stage</SortTh>
                    <th
                      className="py-2.5 px-3 text-left font-medium whitespace-nowrap"
                      title="Price confirmation: Confirmed / Stabilising / Falling. * = stage changed by the price gate"
                    >
                      Price
                    </th>
                    <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">3M</th>
                    <SortTh k="pct_below_52w_high">Below 52w</SortTh>
                    <SortTh k="pe">PE</SortTh>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">Criteria</th>
                    <SortTh k="confidence">Conf</SortTh>
                    {onPlanTrade ? <th className="py-2.5 px-3 text-right font-medium bg-table-sticky" aria-label="Plan" /> : null}
                  </tr>
                </thead>
                <tbody>
                  {sorted.map((c: TurnaroundCandidate, i: number) => (
                    <tr key={c.symbol} className="border-b border-line/50 tr-hover group">
                      <td className="py-2.5 px-3 text-muted text-xs tabular-nums w-8">{i + 1}</td>
                      <td className="sticky left-0 z-[5] bg-table-sticky group-hover:bg-subtle transition-colors py-2.5 px-3 min-w-[140px]">
                        <div className="font-semibold text-sm text-fg leading-tight">{c.symbol}</div>
                        {c.sector && (
                          <div className="text-xs text-muted truncate max-w-[160px]" title={c.sector}>
                            {c.sector}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 px-3 tabular-nums text-sm font-semibold text-fg text-right whitespace-nowrap">
                        {c.last_price != null ? fmtInr(c.last_price) : "—"}
                      </td>
                      <td className="py-2.5 px-3 text-center">
                        <div className="flex justify-center">
                          <Sparkline points={c.trend_3m ?? []} />
                        </div>
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <ScoreBar score={c.score} />
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <StageChip stage={c.stage} />
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <PriceState c={c} />
                      </td>
                      <td className="py-2.5 px-3 tabular-nums text-xs whitespace-nowrap text-right">
                        {c.return_3m_pct != null ? `${c.return_3m_pct > 0 ? "+" : ""}${c.return_3m_pct.toFixed(1)}%` : "—"}
                      </td>
                      <td className="py-2.5 px-3 tabular-nums text-xs text-muted whitespace-nowrap">
                        {c.pct_below_52w_high != null ? `−${c.pct_below_52w_high.toFixed(1)}%` : "—"}
                      </td>
                      <td className="py-2.5 px-3 tabular-nums text-xs text-muted whitespace-nowrap">
                        {c.pe != null ? c.pe.toFixed(1) : "—"}
                      </td>
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        <CriteriaTooltip c={c} />
                      </td>
                      <td className="py-2.5 px-3 text-xs text-muted">{c.confidence}</td>
                      {onPlanTrade ? (
                        <td className="py-2.5 px-3 text-right whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => onPlanTrade(c.symbol)}
                            className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2 py-0.5 text-[11px] font-medium text-muted hover:text-brand hover:border-brand/40 transition-colors"
                            title={`Plan ${c.symbol} trade in Exit Planner`}
                          >
                            <Crosshair size={11} aria-hidden />
                            Plan
                          </button>
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {!isLoading &&
            !error &&
            sorted.length > 0 &&
            (chartMetrics.length > 0 || metricsQ.isLoading || metricsQ.isFetching) && (
              <div className="border-t border-line p-4 sm:p-5 space-y-5">
                {chartMetrics.length === 0 ? (
                  <p className="text-xs text-muted animate-pulse">
                    Loading relative strength &amp; lifecycle map for filtered matches…
                  </p>
                ) : (
                  <>
                    <RelativeStrengthHeatmap
                      metrics={chartMetrics}
                      groupBySector={false}
                      allowSectorToggle={false}
                      embedded
                      title="Turnaround relative strength"
                      subtitle={`Ranked strongest to weakest across the ${chartMetrics.length} filtered match${chartMetrics.length !== 1 ? "es" : ""} · click any stock for deep dive`}
                      onSelectSymbol={setDeepDiveSymbol}
                    />
                    <div className="border-t border-line pt-5">
                      <LifecycleScatter
                        metrics={chartMetrics}
                        embedded
                        height={340}
                        title="Turnaround lifecycle map"
                        subtitle="Expectations vs acceleration — each dot is a filtered match from this scanner"
                        onSelectSymbol={setDeepDiveSymbol}
                      />
                    </div>
                  </>
                )}
              </div>
            )}
        </div>
      )}

      <StockDeepDiveModal
        symbol={deepDiveSymbol ?? ""}
        open={deepDiveSymbol !== null}
        onClose={() => setDeepDiveSymbol(null)}
      />
    </div>
  );
}
