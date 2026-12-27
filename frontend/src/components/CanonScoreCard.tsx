/**
 * Canon library score card — Phase 1 deterministic composite (§12.9).
 *
 * Mount: StockDeepDiveModal and Stock Research tab —
 *   <CanonScoreCard symbol={symbol} />
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchCanonScore } from "@/api/canonScoreApi";
import { ScoreRing } from "@/components/ui";
import type { CanonBand, CanonSubScore } from "@/types/canonScore";

const SUB_ORDER = [
  "value_quality",
  "piotroski",
  "stage_trend",
  "breakout_base",
  "growth_momentum",
] as const;

function bandTone(band: CanonBand | string | undefined): string {
  if (band === "Strong") return "chip chip-pos";
  if (band === "Good") return "chip chip-brand";
  if (band === "Mixed") return "chip chip-warn";
  if (band === "Weak" || band === "Insufficient") return "chip chip-neg";
  return "chip chip-neutral";
}

function confChipTone(c: string): string {
  if (c === "High") return "chip chip-pos";
  if (c === "Low") return "chip chip-neg";
  return "chip chip-neutral";
}

function ringTone(score: number | null | undefined) {
  if (score == null) return "neutral" as const;
  if (score >= 75) return "pos" as const;
  if (score >= 60) return "brand" as const;
  if (score >= 45) return "warn" as const;
  return "neg" as const;
}

function barTone(score: number | null | undefined): string {
  if (score == null) return "bg-muted/40";
  if (score >= 75) return "bg-pos";
  if (score >= 60) return "bg-brand";
  if (score >= 45) return "bg-warn";
  return "bg-neg";
}

function scoreTone(score: number | null | undefined): string {
  if (score == null) return "text-muted";
  if (score >= 75) return "text-pos-strong dark:text-pos";
  if (score < 45) return "text-neg-strong dark:text-neg";
  return "text-fg";
}

function evidenceTitle(sub: CanonSubScore): string {
  const bits: string[] = [`${sub.framework}`];
  const ev = sub.evidence ?? {};
  const keys = Object.keys(ev).slice(0, 8);
  for (const k of keys) {
    const v = ev[k];
    if (v == null) continue;
    if (typeof v === "object") continue;
    bits.push(`${k}=${String(v)}`);
  }
  return bits.join(" · ");
}

function FrameworkBar({ sub }: { sub: CanonSubScore }) {
  const pct = sub.score == null ? 0 : Math.max(0, Math.min(100, sub.score));
  return (
    <div className="glass-well px-3 py-2 space-y-1.5" title={evidenceTitle(sub)}>
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="truncate text-fg font-medium">
          {sub.label}
          <span className="ml-1.5 text-[11px] font-normal text-muted">
            ({sub.framework})
          </span>
        </span>
        <span className={`shrink-0 tabular-nums font-semibold ${scoreTone(sub.score)}`}>
          {sub.score == null ? "—" : sub.score.toFixed(0)}
        </span>
      </div>
      <div
        className="h-1.5 w-full overflow-hidden rounded-full"
        style={{ background: "var(--track-bg)" }}
      >
        <div
          className={`h-full rounded-full transition-[width] ${barTone(sub.score)}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

export function CanonScoreCard({ symbol }: { symbol: string }) {
  const q = useQuery({
    queryKey: ["canon-score", symbol],
    queryFn: () => fetchCanonScore(symbol),
    enabled: Boolean(symbol?.trim()),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  if (!symbol?.trim()) return null;

  const shell =
    "card p-4 sm:p-5 h-full flex flex-col gap-3.5 transition-opacity" +
    (q.isPlaceholderData ? " opacity-60" : "");

  if (q.isLoading) {
    return (
      <section className={shell}>
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Canon Library</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol}</span>
        </div>
        <p className="text-xs text-muted">Loading…</p>
      </section>
    );
  }

  if (q.isError || !q.data) {
    return (
      <section className={shell}>
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Canon Library</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol}</span>
        </div>
        <p className="text-xs text-neg-strong dark:text-neg">
          {q.error instanceof Error ? q.error.message : "Unavailable"}
        </p>
      </section>
    );
  }

  const data = q.data;
  const byKey = Object.fromEntries(
    (data.sub_scores ?? []).map((s) => [s.key, s])
  );
  const ordered = SUB_ORDER.map((k) => byKey[k]).filter(Boolean) as CanonSubScore[];
  const gaps = data.data_gaps ?? [];

  return (
    <section className={shell}>
      <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
        <h3 className="text-sm font-semibold text-fg tracking-tight">Canon Library</h3>
        <span className="text-[11px] text-muted tabular-nums shrink-0">
          {data.symbol} · {ordered.length} frameworks
        </span>
      </div>

      <div className="glass-well p-3.5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <ScoreRing
            value={data.overall}
            size={52}
            displayValue={data.overall == null ? "—" : data.overall.toFixed(0)}
            tone={ringTone(data.overall)}
            ariaLabel="Canon library overall score"
          />
          <div className="min-w-0 flex flex-col items-start gap-1">
            <span className="text-xs font-semibold text-fg">Overall composite</span>
            <span className={bandTone(data.band)}>{data.band}</span>
          </div>
        </div>
        <span className={`${confChipTone(data.confidence)} shrink-0`}>
          Confidence · {data.confidence}
        </span>
      </div>

      {(data.presets ?? []).length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {data.presets.map((p) => (
            <span key={p} className="chip chip-neutral">
              {p}
            </span>
          ))}
        </div>
      )}

      <div className="flex-1 flex flex-col justify-evenly gap-2">
        {ordered.map((sub) => (
          <FrameworkBar key={sub.key} sub={sub} />
        ))}
      </div>

      {gaps.length > 0 && (
        <p className="pt-2.5 border-t border-line text-[11px] text-muted">
          Data gaps: {gaps.slice(0, 4).join(", ")}
          {gaps.length > 4 ? ` +${gaps.length - 4}` : ""}
        </p>
      )}
    </section>
  );
}
