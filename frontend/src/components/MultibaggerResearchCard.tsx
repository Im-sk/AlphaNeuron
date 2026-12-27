/**
 * Research list card for one multibagger candidate.
 */

import clsx from "clsx";
import { History, Pencil, Trash2 } from "lucide-react";
import type { MultibaggerResearchEntry, MultibaggerSnapshot } from "@/types/api";
import { fmtNum, fmtPct } from "@/lib/format";
import { MultibaggerHistoryChart } from "@/components/MultibaggerHistoryChart";

function tierMeta(tier: string): { label: string; className: string } {
  switch (tier) {
    case "A":
      return { label: "Tier A · Portfolio", className: "chip chip-pos" };
    case "B":
      return { label: "Tier B · Watch", className: "chip chip-brand" };
    case "C":
      return { label: "Tier C · Monitor", className: "chip chip-warn" };
    default:
      return { label: "Below 70", className: "chip chip-neutral" };
  }
}

function ScoreBar({ score }: { score: number }) {
  const pct = Math.min(100, Math.max(0, score));
  const tone =
    score >= 90
      ? "bg-pos"
      : score >= 80
      ? "bg-brand"
      : score >= 70
      ? "bg-warn"
      : "bg-muted/60";
  return (
    <div
      className="h-1.5 rounded-full overflow-hidden"
      style={{ background: "var(--track-bg)" }}
    >
      <div
        className={clsx("h-full rounded-full transition-all", tone)}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}

interface Props {
  entry: MultibaggerResearchEntry;
  history?: MultibaggerSnapshot[];
  onUpdateQuarter: () => void;
  onEdit: () => void;
  onDelete: () => void;
  showHistory?: boolean;
}

export function MultibaggerResearchCard({
  entry,
  history = [],
  onUpdateQuarter,
  onEdit,
  onDelete,
  showHistory = false,
}: Props) {
  const tier = tierMeta(entry.tier);
  const delta =
    history.length >= 2
      ? history[history.length - 1]!.score_delta
      : null;

  const fiiTone =
    entry.fii_change == null
      ? "text-fg"
      : entry.fii_change > 0.2
      ? "text-pos-strong dark:text-pos"
      : entry.fii_change < -0.2
      ? "text-neg-strong dark:text-neg"
      : "text-fg";

  return (
    <div
      className="card card-hover p-4 flex flex-col gap-3 min-w-0 cursor-pointer"
      onClick={onUpdateQuarter}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onUpdateQuarter();
        }
      }}
      role="button"
      tabIndex={0}
      title="Open quarterly score update"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-semibold text-fg">{entry.symbol}</span>
            <span className={tier.className}>{tier.label}</span>
          </div>
          <p className="text-xs text-muted truncate mt-1" title={entry.name}>
            {entry.name}
          </p>
          {entry.sector ? (
            <p className="text-[11px] text-muted mt-0.5">
              {entry.sector}
              {entry.theme ? ` · ${entry.theme}` : ""}
            </p>
          ) : null}
        </div>
        <div className="text-right shrink-0">
          <div className="text-2xl font-bold tabular-nums text-fg">
            {fmtNum(entry.multibagger_score, 0)}
          </div>
          {delta != null ? (
            <div
              className={clsx(
                "text-xs font-medium tabular-nums",
                delta >= 0
                  ? "text-pos-strong dark:text-pos"
                  : "text-neg-strong dark:text-neg"
              )}
            >
              {delta >= 0 ? "+" : ""}
              {fmtNum(delta, 1)} vs last Q
            </div>
          ) : null}
        </div>
      </div>

      <ScoreBar score={entry.multibagger_score} />

      <div className="glass-well p-2.5 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px]">
        <div className="flex items-baseline justify-between gap-1">
          <span className="text-muted">Mcap</span>
          <span className="font-medium text-fg tabular-nums">
            {entry.market_cap_crore != null
              ? `${fmtNum(entry.market_cap_crore, 0)} Cr`
              : "—"}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-1">
          <span className="text-muted">Sales CAGR</span>
          <span className="font-medium text-fg tabular-nums">
            {entry.sales_growth != null ? fmtPct(entry.sales_growth) : "—"}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-1">
          <span className="text-muted">ROCE</span>
          <span className="font-medium text-fg tabular-nums">
            {entry.roce != null ? fmtPct(entry.roce) : "—"}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-1">
          <span className="text-muted">FII Δ</span>
          <span className={clsx("font-medium tabular-nums", fiiTone)}>
            {entry.fii_change != null ? fmtPct(entry.fii_change) : "—"}
          </span>
        </div>
      </div>

      {showHistory && history.length > 0 ? (
        <MultibaggerHistoryChart snapshots={history} height={160} />
      ) : null}

      <div
        className="flex flex-wrap items-center gap-2 pt-2.5 border-t border-line"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          onClick={onUpdateQuarter}
          className="btn-primary btn-sm rounded-full"
        >
          <History size={12} aria-hidden />
          Update Q score
        </button>
        <button
          type="button"
          onClick={onEdit}
          className="btn-ghost btn-sm rounded-full text-muted hover:text-fg"
        >
          <Pencil size={12} aria-hidden />
          Notes
        </button>
        <button
          type="button"
          onClick={onDelete}
          className="btn-ghost btn-sm rounded-full text-neg-strong dark:text-neg hover:text-neg-strong dark:hover:text-neg ml-auto"
        >
          <Trash2 size={12} aria-hidden />
          Remove
        </button>
      </div>
    </div>
  );
}
