/**
 * Watchlist Health Score card — overall ring + four sub-score bars + drag list.
 *
 * Mount (lead wires later — do not edit pages from this lane):
 *   <WatchlistHealthCard listId={activeListId} scope="watchlist" />
 *   // top of CustomWatchlistPanel or Watchlist page header
 */

import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { ChevronDown, ChevronUp } from "lucide-react";
import { fetchWatchlistHealth } from "@/api/watchlistHealthApi";
import type {
  WatchlistHealthLetterBand,
  WatchlistHealthScope,
  WatchlistHealthSubScore,
} from "@/types/watchlistHealth";

const SUB_KEYS: {
  key: "signal_quality" | "data_freshness" | "conviction_spread" | "data_completeness";
  label: string;
}[] = [
  { key: "signal_quality", label: "Signal quality" },
  { key: "data_freshness", label: "Data freshness" },
  { key: "conviction_spread", label: "Conviction spread" },
  { key: "data_completeness", label: "Completeness" },
];

function bandTone(band: WatchlistHealthLetterBand | string): string {
  if (band === "A" || band === "B") return "text-pos-strong dark:text-pos";
  if (band === "C") return "text-brand";
  if (band === "D") return "text-warn-strong dark:text-warn";
  return "text-neg-strong dark:text-neg";
}

function bandStroke(band: WatchlistHealthLetterBand | string): string {
  if (band === "A" || band === "B") return "stroke-pos";
  if (band === "C") return "stroke-brand";
  if (band === "D") return "stroke-warn";
  return "stroke-neg";
}

function barTone(score: number): string {
  if (score >= 70) return "bg-pos";
  if (score >= 55) return "bg-brand";
  if (score >= 40) return "bg-warn";
  return "bg-neg";
}

function ScoreRing({
  score,
  band,
}: {
  score: number;
  band: string;
}) {
  const R = 21;
  const CIRC = 2 * Math.PI * R;
  const pct = Math.max(0, Math.min(100, score)) / 100;
  const dash = CIRC * pct;

  return (
    <div className="relative flex h-[52px] w-[52px] shrink-0 items-center justify-center">
      <svg width={52} height={52} viewBox="0 0 52 52" aria-hidden="true">
        <circle
          cx={26}
          cy={26}
          r={R}
          fill="none"
          stroke="var(--track-bg)"
          strokeWidth={4.5}
        />
        <circle
          cx={26}
          cy={26}
          r={R}
          fill="none"
          className={bandStroke(band)}
          strokeWidth={4.5}
          strokeLinecap="round"
          strokeDasharray={`${dash} ${CIRC}`}
          transform="rotate(-90 26 26)"
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className={clsx("text-sm font-semibold tabular-nums leading-none", bandTone(band))}>
          {Number.isFinite(score) ? score.toFixed(0) : "—"}
        </span>
        <span className={clsx("mt-0.5 text-[10px] font-semibold leading-none", bandTone(band))}>
          {band}
        </span>
      </div>
    </div>
  );
}

function SubBar({
  label,
  sub,
}: {
  label: string;
  sub: WatchlistHealthSubScore | undefined;
}) {
  const score = typeof sub?.score === "number" ? sub.score : 0;
  const reason = sub?.reasons?.length ? sub.reasons.join(" · ") : undefined;
  return (
    <div className="min-w-0" title={reason}>
      <div className="mb-1 flex items-baseline justify-between gap-2 text-[11px]">
        <span className="truncate text-muted">{label}</span>
        <span className="shrink-0 font-semibold tabular-nums text-fg">{score.toFixed(0)}</span>
      </div>
      <div
        className="h-1.5 overflow-hidden rounded-full"
        style={{ backgroundColor: "var(--track-bg)" }}
      >
        <div
          className={clsx("h-full rounded-full transition-[width]", barTone(score))}
          style={{ width: `${Math.max(0, Math.min(100, score))}%` }}
        />
      </div>
    </div>
  );
}

export function WatchlistHealthCard({
  listId,
  scope = "watchlist",
  embedded = false,
  className,
}: {
  listId?: number | null;
  scope?: WatchlistHealthScope;
  embedded?: boolean;
  className?: string;
}) {
  const [expanded, setExpanded] = useState(false);

  const q = useQuery({
    queryKey: ["watchlist-health", scope, listId ?? null],
    queryFn: () => fetchWatchlistHealth({ listId, scope }),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  const shellClass = embedded
    ? "rounded-xl bg-subtle/40 border border-line px-3.5 py-2.5"
    : "card px-4 py-3";

  if (q.isLoading && !q.data) {
    return (
      <section className={clsx(shellClass, "flex min-h-[76px] items-center justify-between gap-3", className)}>
        <div>
          <h3 className="text-xs font-semibold text-fg">Watchlist health</h3>
          <p className="mt-0.5 text-[11px] text-muted">Loading health metrics…</p>
        </div>
        <div className="skeleton h-4 w-36 rounded-full" aria-hidden="true" />
      </section>
    );
  }

  if (q.isError && !q.data) {
    return (
      <section className={clsx(shellClass, "flex min-h-[76px] items-center justify-between gap-3", className)}>
        <div className="min-w-0">
          <h3 className="text-xs font-semibold text-fg">Watchlist health</h3>
          <p className="mt-0.5 truncate text-[11px] text-neg-strong dark:text-neg">
            {q.error instanceof Error ? q.error.message : "Unavailable"}
          </p>
        </div>
      </section>
    );
  }

  const data = q.data;
  if (!data) return null;

  const gaps = data.data_gaps ?? [];
  const drags = data.drag_symbols ?? [];
  const hasDetails = drags.length > 0 || gaps.length > 0;
  const metaText = `${data.n_symbols} symbols${data.list?.list_name ? ` · ${data.list.list_name}` : ""}`;
  const toggleLabel =
    drags.length > 0 && gaps.length > 0
      ? `Issues (${drags.length + gaps.length})`
      : drags.length > 0
        ? `Top drag (${drags.length})`
        : `Gaps (${gaps.length})`;

  return (
    <section
      className={clsx(
        shellClass,
        "transition-opacity",
        q.isPlaceholderData && "opacity-60",
        className
      )}
    >
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:gap-5">
        {/* Left cluster: compact 52x52 score ring + title/meta */}
        <div className="flex shrink-0 items-center gap-3">
          <ScoreRing score={data.overall_score} band={data.letter_band} />
          <div className="min-w-0">
            <h3 className="text-xs font-semibold leading-4 text-fg">Watchlist health</h3>
            <p
              className="mt-0.5 max-w-[200px] truncate text-[11px] leading-4 tabular-nums text-muted"
              title={metaText}
            >
              {metaText}
            </p>
          </div>
        </div>

        {/* Center cluster: 4 inline sub-score bars */}
        <div className="grid min-w-0 flex-1 grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
          {SUB_KEYS.map(({ key, label }) => (
            <SubBar key={key} label={label} sub={data.sub_scores?.[key]} />
          ))}
        </div>

        {/* Right cluster: expandable issues/drag toggle or healthy chip */}
        <div className="flex shrink-0 items-center gap-2">
          {hasDetails ? (
            <button
              type="button"
              onClick={() => setExpanded((prev) => !prev)}
              aria-expanded={expanded}
              className="btn-ghost btn-sm rounded-full text-[11px]"
            >
              <span>{toggleLabel}</span>
              {expanded ? (
                <ChevronUp size={13} className="shrink-0 opacity-75" aria-hidden />
              ) : (
                <ChevronDown size={13} className="shrink-0 opacity-75" aria-hidden />
              )}
            </button>
          ) : (
            <span className="chip chip-pos">All healthy</span>
          )}
        </div>
      </div>

      {/* Expandable details drawer */}
      {expanded && hasDetails ? (
        <div className="mt-2.5 border-t border-line pt-2.5">
          {drags.length > 0 ? (
            <ul className="grid grid-cols-1 gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
              {drags.slice(0, 5).map((d) => (
                <li
                  key={d.symbol}
                  className="flex min-w-0 items-center gap-2 rounded-lg border border-line bg-subtle/50 px-2.5 py-1.5 text-[11px] dark:bg-white/[0.04]"
                >
                  <span className="shrink-0 font-semibold text-fg">{d.symbol}</span>
                  <span className="chip chip-neg shrink-0 tabular-nums">
                    −{d.drag_penalty.toFixed(0)}
                  </span>
                  <span
                    className="min-w-0 flex-1 truncate text-muted"
                    title={d.why.join("; ")}
                  >
                    {d.why.slice(0, 2).join(" · ")}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}

          {gaps.length > 0 ? (
            <p
              className={clsx("text-[11px] text-muted", drags.length > 0 && "mt-2")}
              title={gaps.join(", ")}
            >
              <span className="font-medium text-fg">Data gaps:</span>{" "}
              {gaps.slice(0, 6).join(", ")}
              {gaps.length > 6 ? ` +${gaps.length - 6} more` : ""}
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
