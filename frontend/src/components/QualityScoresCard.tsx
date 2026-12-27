/**
 * Piotroski F-Score + Altman Z quality card (Lane F5).
 *
 * Mount: StockDeepDiveModal and Stock Research tab —
 *   <QualityScoresCard symbol={symbol} />
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Check, Minus, X } from "lucide-react";
import { fetchQualityScores } from "@/api/qualityScoresApi";
import { ScoreRing } from "@/components/ui";
import type { AltmanZone, PiotroskiTests } from "@/types/qualityScores";

const TEST_ORDER: (keyof PiotroskiTests)[] = [
  "roa_positive",
  "ocf_positive",
  "roa_increasing",
  "accruals_quality",
  "leverage_decreasing",
  "current_ratio_increasing",
  "no_dilution",
  "gross_margin_increasing",
  "asset_turnover_increasing",
];

function zoneChipTone(zone: AltmanZone | null | undefined): string {
  if (zone === "Safe") return "chip chip-pos";
  if (zone === "Distress") return "chip chip-neg";
  if (zone === "Grey") return "chip chip-warn";
  return "chip chip-neutral";
}

function confChipTone(c: string): string {
  if (c === "High") return "chip chip-pos";
  if (c === "Low") return "chip chip-neg";
  return "chip chip-neutral";
}

function Tick({ ok }: { ok: boolean | null }) {
  if (ok === true) {
    return (
      <span
        className="inline-flex items-center justify-center text-pos-strong dark:text-pos shrink-0"
        title="Pass"
        aria-label="Pass"
      >
        <Check size={13} strokeWidth={2.5} />
      </span>
    );
  }
  if (ok === false) {
    return (
      <span
        className="inline-flex items-center justify-center text-neg-strong dark:text-neg shrink-0"
        title="Fail"
        aria-label="Fail"
      >
        <X size={13} strokeWidth={2.5} />
      </span>
    );
  }
  return (
    <span
      className="inline-flex items-center justify-center text-muted shrink-0"
      title="N/A"
      aria-label="N/A"
    >
      <Minus size={13} strokeWidth={2} />
    </span>
  );
}

export function QualityScoresCard({ symbol }: { symbol: string }) {
  const q = useQuery({
    queryKey: ["quality-scores", symbol],
    queryFn: () => fetchQualityScores(symbol),
    enabled: Boolean(symbol?.trim()),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  if (!symbol?.trim()) return null;

  if (q.isLoading) {
    return (
      <section className="card p-4 sm:p-5 h-full flex flex-col gap-3.5">
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Quality Scores</h3>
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
          <h3 className="text-sm font-semibold text-fg tracking-tight">Quality Scores</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol}</span>
        </div>
        <p className="text-xs text-neg-strong dark:text-neg">
          {q.error instanceof Error ? q.error.message : "Unavailable"}
        </p>
      </section>
    );
  }

  const data = q.data;
  const pio = data.piotroski;
  const maxScore = pio.max_score ?? 9;
  const labels = pio.labels ?? {};
  const gaps = data.data_gaps ?? [];
  const excl = data.financial_exclusion;
  const years = (data.fiscal_years_used ?? []).join(" / ") || "—";
  const pioTone =
    pio.score == null
      ? "neutral"
      : pio.score >= 7
      ? "pos"
      : pio.score >= 4
      ? "brand"
      : "neg";

  return (
    <section
      className={
        "card p-4 sm:p-5 h-full flex flex-col gap-3.5 transition-opacity" +
        (q.isPlaceholderData ? " opacity-60" : "")
      }
    >
      <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
        <h3 className="text-sm font-semibold text-fg tracking-tight">Quality Scores</h3>
        <span className="text-[11px] text-muted tabular-nums shrink-0">
          {data.symbol} · FY {years}
        </span>
      </div>

      <div className="glass-well p-3.5 flex flex-wrap items-center gap-4">
        <div className="flex items-center gap-3">
          <ScoreRing
            value={pio.score}
            max={maxScore}
            size={52}
            displayValue={pio.score != null ? `${pio.score}/${maxScore}` : "—"}
            tone={pioTone}
            ariaLabel="Piotroski F-Score"
          />
          <div>
            <div className="text-xs font-semibold text-fg">Piotroski F-Score</div>
            <div className="text-[11px] text-muted tabular-nums">
              {pio.tests_evaluable}/{maxScore} tests evaluable
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 ml-auto text-xs">
          {data.altman?.z != null && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card/70 px-2.5 py-1 text-[11px]">
              <span className="text-muted">Altman Z</span>
              <span className="font-semibold tabular-nums text-fg">
                {data.altman.z.toFixed(2)}
              </span>
              {data.altman.zone && (
                <span className={zoneChipTone(data.altman.zone)}>
                  {data.altman.zone}
                </span>
              )}
            </span>
          )}
          {data.ev_ebitda != null && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card/70 px-2.5 py-1 text-[11px]">
              <span className="text-muted">EV/EBITDA</span>
              <span className="font-semibold tabular-nums text-fg">
                {data.ev_ebitda.toFixed(1)}
              </span>
            </span>
          )}
          <span className={confChipTone(data.confidence)}>
            Confidence · {data.confidence}
          </span>
        </div>
      </div>

      {excl?.excluded && (
        <p className="text-[11px] text-muted leading-snug">
          Financial sector flagged — Altman / liquidity tests not meaningful
          {excl.sector ? ` (${excl.sector})` : ""}.
        </p>
      )}

      <div className="flex-1 grid grid-cols-1 gap-2 sm:grid-cols-2 content-start">
        {TEST_ORDER.map((key) => (
          <div
            key={key}
            className="flex items-center justify-between gap-2 rounded-xl border border-line/70 bg-subtle/50 px-3 py-2 text-xs"
          >
            <span className="text-muted truncate">
              {labels[key] ?? key}
            </span>
            <Tick ok={pio.tests?.[key] ?? null} />
          </div>
        ))}
        {/* 10th summary tile keeps the 2-column checklist balanced */}
        {(() => {
          let pass = 0;
          let fail = 0;
          let na = 0;
          for (const key of TEST_ORDER) {
            const v = pio.tests?.[key];
            if (v === true) pass += 1;
            else if (v === false) fail += 1;
            else na += 1;
          }
          return (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-dashed border-line bg-card/50 px-3 py-2 text-[11px] tabular-nums">
              <span className="text-muted font-medium">Summary</span>
              <span className="flex items-center gap-2">
                <span className="text-pos-strong dark:text-pos font-semibold">{pass} pass</span>
                <span className="text-neg-strong dark:text-neg font-semibold">{fail} fail</span>
                {na > 0 ? <span className="text-muted">{na} n/a</span> : null}
              </span>
            </div>
          );
        })()}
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
