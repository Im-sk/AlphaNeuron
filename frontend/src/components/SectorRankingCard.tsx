/**
 * A3 — Sector relative ranking card for one symbol.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchSectorRankingForSymbol } from "@/api/scenariosApi";
import type { SectorMetricRank } from "@/types/scenarios";

const METRIC_LABELS: Record<string, string> = {
  growth: "Growth",
  quality: "Quality",
  momentum_score: "Momentum",
};

const BAND: Record<string, { label: string; className: string }> = {
  top: { label: "Top third", className: "text-pos-strong dark:text-pos" },
  middle: { label: "Middle third", className: "text-fg" },
  bottom: { label: "Bottom third", className: "text-neg-strong dark:text-neg" },
};

const VALUATION: Record<string, { label: string; className: string }> = {
  expensive: { label: "Expensive", className: "text-neg-strong dark:text-neg" },
  in_line: { label: "In line", className: "text-fg" },
  cheap: { label: "Cheap", className: "text-pos-strong dark:text-pos" },
};

function fmt(n: number | null | undefined, d = 0): string {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toFixed(d);
}

/** 1 → "1st", 22 → "22nd". */
function ordinal(n: number): string {
  const teen = n % 100 >= 11 && n % 100 <= 13;
  return `${n}${teen ? "th" : (["th", "st", "nd", "rd"][n % 10] ?? "th")}`;
}

function MetricRow({ name, m, tooFew }: { name: string; m: SectorMetricRank; tooFew: boolean }) {
  const pct = tooFew ? null : m.percentile;
  const bar = pct == null ? 0 : Math.max(0, Math.min(100, pct));
  const tone =
    pct == null
      ? "text-muted"
      : pct >= 60
      ? "text-pos-strong dark:text-pos"
      : pct <= 40
      ? "text-neg-strong dark:text-neg"
      : "text-fg";
  const barFill =
    pct == null
      ? "bg-muted/40"
      : pct >= 60
      ? "bg-pos"
      : pct <= 40
      ? "bg-neg"
      : "bg-brand";
  return (
    <li className="glass-well px-3 py-2 flex flex-col gap-1">
      <div className="flex items-center gap-3">
      <span className="w-24 shrink-0 text-xs font-medium text-fg">
        {METRIC_LABELS[name] ?? name}
      </span>
      <div
        className="flex-1 h-1.5 rounded-full overflow-hidden"
        style={{ background: "var(--track-bg)" }}
      >
        <div
          className={`h-full rounded-full transition-[width] ${barFill}`}
          style={{ width: `${bar}%` }}
        />
      </div>
      <span className={`w-20 text-right text-xs font-semibold tabular-nums ${tone}`}>
        {!tooFew && m.rank != null && m.n ? `${ordinal(m.rank)} of ${m.n}` : "—"}
      </span>
      </div>
      {m.detail && <p className="text-[11px] text-muted tabular-nums">{m.detail}</p>}
    </li>
  );
}

export function SectorRankingCard({ symbol }: { symbol: string }) {
  const q = useQuery({
    queryKey: ["sector-ranking", symbol],
    queryFn: () => fetchSectorRankingForSymbol(symbol),
    enabled: Boolean(symbol?.trim()),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  if (!symbol?.trim()) return null;

  if (q.isLoading) {
    return (
      <section className="card p-4 sm:p-5 h-full flex flex-col gap-3.5">
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Sector Ranking</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol}</span>
        </div>
        <p className="text-xs text-muted">Loading…</p>
      </section>
    );
  }

  if (q.isError || !q.data) {
    return (
      <section className="card p-4 sm:p-5 h-full flex flex-col gap-3.5">
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Sector Ranking</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol}</span>
        </div>
        <p className="text-xs text-neg-strong dark:text-neg">
          {q.error instanceof Error ? q.error.message : "Unavailable"}
        </p>
      </section>
    );
  }

  const data = q.data;
  const r = data.ranking;
  const gaps = data.data_gaps ?? [];

  if (!r) {
    return (
      <section className="card p-4 sm:p-5 h-full flex flex-col gap-3.5">
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Sector Ranking</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{data.symbol}</span>
        </div>
        <p className="text-xs text-muted">No ranking for {data.symbol}</p>
        {gaps.length > 0 && (
          <p className="text-[11px] text-muted">Gaps: {gaps.join(", ")}</p>
        )}
      </section>
    );
  }

  const comp = r.composite;
  const tooFew = Boolean(comp.too_few);
  const band = comp.band ? BAND[comp.band] : null;
  const metrics = r.metrics ?? {};
  const valuation = r.valuation;
  const price = valuation?.label ? VALUATION[valuation.label] : null;
  const forward = r.forward;
  return (
    <section
      className={
        "card p-4 sm:p-5 h-full flex flex-col gap-3.5 transition-opacity" +
        (q.isPlaceholderData ? " opacity-60" : "")
      }
    >
      <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
        <h3 className="text-sm font-semibold text-fg tracking-tight shrink-0">Sector Ranking</h3>
        <span className="text-[11px] text-muted tabular-nums truncate">
          {r.symbol}
          {r.sector ? ` · ${r.sector}` : ""} · {r.peer_count} peers
        </span>
      </div>

      <div className="glass-well p-3.5 flex items-center justify-between gap-3">
        <div className="min-w-0">
          <div className={`text-lg font-semibold ${band?.className ?? "text-muted"}`}>
            {band?.label ?? (tooFew ? "Too few to compare" : "—")}
          </div>
          <div className="text-[11px] text-muted truncate">{r.sector ?? "Sector peers"}</div>
        </div>
        {!tooFew && comp.rank != null && (
          <div className="text-right text-[11px] text-muted tabular-nums shrink-0">
            <div>
              {ordinal(comp.rank)} of {comp.n}
            </div>
            <div>1st is best</div>
          </div>
        )}
      </div>

      <ul className="flex-1 flex flex-col gap-2.5">
        {Object.entries(metrics).map(([name, m]) => (
          <MetricRow key={name} name={name} m={m} tooFew={tooFew} />
        ))}
      </ul>

      <div className="glass-well px-3 py-2 flex items-center justify-between gap-3 text-xs">
        <span className="font-medium text-fg">Price tag</span>
        <span className="text-right tabular-nums">
          <span className={`font-semibold ${price?.className ?? "text-muted"}`}>{price?.label ?? "No P/E"}</span>
          {valuation?.pe != null && valuation.pe > 0 && (
            <span className="text-muted">
              {" "}
              · P/E {fmt(valuation.pe)}
              {valuation.sector_pe != null ? ` vs sector ${fmt(valuation.sector_pe)}` : ""}
            </span>
          )}
        </span>
      </div>

      {forward?.growth_visibility != null && (
        <p className="text-[11px] text-muted leading-relaxed">
          Growth visibility {fmt(forward.growth_visibility)} · MPS {fmt(forward.mps)}. Only {forward.inputs_pct}% of the
          inputs have data{forward.research_entered ? "." : "; add order book and other research under Multibagger to fill them."}
        </p>
      )}
      <p className="text-[11px] text-muted leading-relaxed">
        The overall rank is growth, quality and momentum (which includes institutional buying). Debt-free companies doing very well get extra quality
        points; pledged promoter shares take a few away. Price tag is shown beside the rank, not inside it.
      </p>

      {(r.data_gaps?.length || gaps.length) > 0 && (
        <p className="pt-2.5 border-t border-line text-[11px] text-muted">
          Data gaps:{" "}
          {[
            ...(r.data_gaps ?? []),
            ...gaps.filter((g) => !(r.data_gaps ?? []).includes(g)),
          ]
            .slice(0, 4)
            .join(", ")}
        </p>
      )}
    </section>
  );
}
