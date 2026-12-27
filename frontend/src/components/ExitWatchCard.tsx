/**
 * Exit Watch card — thesis-break framing (§21).
 * Always shows why_text + signal chips (never bare SELL).
 */

import { useState } from "react";
import { ADVISORY_NOTE, displayState } from "@/lib/stateLabels";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronUp } from "lucide-react";
import { fetchExitLogicPortfolio, fetchExitLogicSymbol } from "@/api/exitLogicApi";
import type { ExitLogicHolding, ExitSignal } from "@/types/exitLogic";

const STATE_TONE: Record<string, string> = {
  Healthy: "chip chip-pos",
  Watch: "chip chip-warn",
  "Approaching Exit": "chip chip-neg",
};

const SEV_TONE: Record<string, string> = {
  high: "chip chip-neg",
  medium: "chip chip-warn",
  low: "chip chip-neutral",
};

function SignalChip({ s }: { s: ExitSignal }) {
  const tone = SEV_TONE[s.severity] ?? "chip chip-neutral";
  const label = s.name.replace(/_/g, " ");
  return (
    <span className={tone} title={s.why}>
      {label}
      {s.structural ? " · structural" : ""}
      {s.severity ? ` · ${s.severity}` : ""}
    </span>
  );
}

function StateBadge({ state }: { state: string }) {
  const tone = STATE_TONE[state] ?? "chip chip-neutral";
  return (
    <span className={`${tone} font-semibold`} title={state}>
      {displayState(state)}
    </span>
  );
}

function HoldingTile({ it }: { it: ExitLogicHolding }) {
  return (
    <li className="card p-3 flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-sm font-semibold text-fg truncate">{it.symbol}</span>
          <StateBadge state={it.exit_state} />
        </div>
        <span className="text-[11px] text-muted tabular-nums shrink-0">
          conf {(it.confidence * 100).toFixed(0)}% · {it.signals_triggered.length}{" "}
          {it.signals_triggered.length === 1 ? "signal" : "signals"}
        </span>
      </div>
      <p className="text-xs leading-relaxed text-fg/85">{it.why_text}</p>
      {it.signals_triggered.length > 0 ? (
        <div className="flex flex-wrap gap-1.5 pt-0.5">
          {it.signals_triggered.map((s) => (
            <SignalChip key={`${it.symbol}-${s.name}`} s={s} />
          ))}
        </div>
      ) : null}
    </li>
  );
}

export function ExitWatchCard({ symbol }: { symbol?: string }) {
  const sym = symbol?.trim().toUpperCase() ?? "";
  const single = Boolean(sym);
  const [userExpanded, setUserExpanded] = useState<boolean | null>(null);

  const oneQ = useQuery({
    queryKey: ["exit-logic", "symbol", sym],
    queryFn: () => fetchExitLogicSymbol(sym),
    enabled: single,
    staleTime: 5 * 60_000,
  });

  const allQ = useQuery({
    queryKey: ["exit-logic", "portfolio", "all"],
    queryFn: () => fetchExitLogicPortfolio("all"),
    enabled: !single,
    staleTime: 5 * 60_000,
  });

  const q = single ? oneQ : allQ;

  if (q.isLoading) {
    return (
      <section className="glass-well px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Exit Watch</h3>
          <span className="text-xs text-muted">Loading…</span>
        </div>
      </section>
    );
  }

  if (q.isError) {
    return (
      <section className="glass-well px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Exit Watch</h3>
          <span className="text-xs text-neg-strong dark:text-neg">
            {q.error instanceof Error ? q.error.message : "Unavailable"}
          </span>
        </div>
      </section>
    );
  }

  const items: ExitLogicHolding[] = single
    ? oneQ.data
      ? [oneQ.data]
      : []
    : (allQ.data?.items ?? []);

  // Portfolio view: prefer non-Healthy; keep a short Healthy sample if nothing else
  const visible = single
    ? items
    : (() => {
        const watched = items.filter((it) => it.exit_state !== "Healthy");
        return watched.length > 0 ? watched : items.slice(0, 5);
      })();

  if (visible.length === 0) return null;

  if (single) {
    return (
      <section className="glass-well p-4">
        <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Exit Watch</h3>
          <span className="text-[11px] text-muted">{sym}</span>
        </div>
        <p className="mb-2.5 text-[11px] leading-relaxed text-muted">
          Never EXIT on one bad quarter — requires multiple signals (structural for Approaching Exit). {ADVISORY_NOTE}
        </p>
        <ul className="space-y-2">
          {visible.map((it) => (
            <HoldingTile key={it.symbol} it={it} />
          ))}
        </ul>
      </section>
    );
  }

  const healthyCount = items.filter((it) => it.exit_state === "Healthy").length;
  const watchCount = items.filter((it) => it.exit_state === "Watch").length;
  const exitCount = items.filter(
    (it) => it.exit_state !== "Healthy" && it.exit_state !== "Watch",
  ).length;
  const expanded = userExpanded ?? (exitCount > 0 || watchCount > 0);

  return (
    <section className="glass-well px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Exit Watch</h3>
          <span className="chip chip-pos tabular-nums">{healthyCount} Healthy</span>
          {watchCount > 0 && (
            <span className="chip chip-warn tabular-nums">{watchCount} Watch</span>
          )}
          {exitCount > 0 && (
            <span className="chip chip-neg tabular-nums">{exitCount} Exit review</span>
          )}
        </div>
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setUserExpanded(!expanded)}
          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-muted hover:text-fg hover:bg-hover/60 transition-colors shrink-0"
        >
          {expanded ? (
            <>
              Hide <ChevronUp size={13} aria-hidden />
            </>
          ) : (
            <>
              Details <ChevronDown size={13} aria-hidden />
            </>
          )}
        </button>
      </div>

      {expanded && (
        <div className="mt-3 pt-3 border-t border-line space-y-2.5">
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {visible.map((it) => (
              <HoldingTile key={it.symbol} it={it} />
            ))}
          </ul>
          <p className="text-[11px] leading-relaxed text-muted">
            Never EXIT on one bad quarter — requires multiple signals (structural for Approaching Exit). {ADVISORY_NOTE}
          </p>
        </div>
      )}
    </section>
  );
}
