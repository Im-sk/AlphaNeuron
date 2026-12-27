import { ADVISORY_NOTE, displayState } from "@/lib/stateLabels";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { Activity, ArrowDownRight, ArrowRight, ArrowUpRight } from "lucide-react";
import { fetchDecisionHistory, fetchThesisLog } from "@/api/decisionHistoryApi";
import type { DecisionHistoryItem, ThesisLogEntry } from "@/types/decisionHistory";

const REC_ORDER = ["EXIT WATCH", "CONSOLIDATE", "HOLD", "CORE HOLD", "ACCUMULATE"];

function transitionDirection(from: string | null, to: string): "up" | "down" | "new" {
  if (!from) return "new";
  const fi = REC_ORDER.indexOf(from);
  const ti = REC_ORDER.indexOf(to);
  if (ti > fi) return "up";
  if (ti < fi) return "down";
  return "new";
}

function ScoreChip({
  label,
  before,
  after,
}: {
  label: string;
  before: number | null | undefined;
  after: number | null | undefined;
}) {
  if (before == null && after == null) return null;
  const up = before != null && after != null && after > before;
  const down = before != null && after != null && after < before;
  const tone = up
    ? "chip chip-pos"
    : down
      ? "chip chip-neg"
      : "chip chip-brand";
  return (
    <span className={clsx(tone, "tabular-nums")}>
      {label} {before != null ? Math.round(before) : "—"}→{after != null ? Math.round(after) : "—"}
    </span>
  );
}

function DecisionRow({ item }: { item: DecisionHistoryItem }) {
  const dir = transitionDirection(item.previous_state, item.new_state);
  const Icon = dir === "up" ? ArrowUpRight : dir === "down" ? ArrowDownRight : ArrowRight;
  const iconTone =
    dir === "up"
      ? "border-pos/35 bg-pos/10 text-pos-strong dark:text-pos"
      : dir === "down"
        ? "border-neg/35 bg-neg/10 text-neg-strong dark:text-neg"
        : "border-brand/35 bg-brand/10 text-brand";

  return (
    <li className="relative">
      <span
        className={clsx(
          "absolute -left-6 top-3 flex h-5 w-5 items-center justify-center rounded-full border",
          iconTone
        )}
      >
        <Icon size={12} aria-hidden />
      </span>

      <div className="glass-well p-3 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          {!item.symbol ? null : (
            <span className="text-sm font-semibold text-fg">{item.symbol}</span>
          )}
          <span className="text-xs sm:text-sm">
            <span className="text-muted" title={item.previous_state ?? undefined}>
              {displayState(item.previous_state)}
            </span>
            <span className="text-muted">{" → "}</span>
            <span className="font-semibold text-fg" title={item.new_state}>
              {displayState(item.new_state)}
            </span>
          </span>
          {item.trigger ? (
            <span className="chip chip-brand">{item.trigger}</span>
          ) : null}
          <span className="ml-auto text-[11px] text-muted tabular-nums">
            {item.decision_date}
          </span>
        </div>

        <div className="flex flex-wrap gap-1.5">
          <ScoreChip label="GV" before={item.gv_before} after={item.gv_after} />
          <ScoreChip label="MPS" before={item.mps_before} after={item.mps_after} />
          <ScoreChip label="Cap" before={item.alloc_before} after={item.alloc_after} />
          {item.recalibrated_on ? <RecalibratedNote on={item.recalibrated_on} /> : null}
          {(item.thesis_changes ?? []).map((line) => (
            <span
              key={line}
              className={line.startsWith("+") ? "chip chip-pos" : "chip chip-neg"}
            >
              {line}
            </span>
          ))}
        </div>

        {item.reason ? (
          <p className="border-t border-line pt-1.5 text-[11px] text-muted leading-relaxed">
            {item.reason}
          </p>
        ) : null}
      </div>
    </li>
  );
}

function RecalibratedNote({ on }: { on: string }) {
  return (
    <span className="chip" title="Growth visibility was scored differently before this date, so the two readings cannot be compared.">
      Scoring changed {on}: GV not comparable
    </span>
  );
}

function ThesisEntry({ entry }: { entry: ThesisLogEntry }) {
  return (
    <li className="glass-well p-3.5 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold text-fg tabular-nums">{entry.date}</span>
        <span className="text-xs text-muted">
          {displayState(entry.previous)} →{" "}
          <strong className="font-semibold text-fg">{displayState(entry.state)}</strong>
        </span>
        {entry.trigger ? (
          <span className="chip chip-brand">{entry.trigger}</span>
        ) : null}
        {entry.confidence ? (
          <span className="ml-auto text-[11px] text-muted">conf {entry.confidence}</span>
        ) : null}
      </div>

      {(entry.changes ?? []).length > 0 ? (
        <div className="flex flex-wrap gap-1.5">
          {entry.changes.map((c) => (
            <span
              key={c}
              className={c.startsWith("+") ? "chip chip-pos" : "chip chip-neg"}
            >
              {c}
            </span>
          ))}
        </div>
      ) : null}

      <div className="flex flex-wrap gap-1.5">
        {entry.recalibrated_on ? <RecalibratedNote on={entry.recalibrated_on} /> : null}
        <ScoreChip
          label="GV"
          before={entry.growth_visibility.before}
          after={entry.growth_visibility.after}
        />
        <ScoreChip label="MPS" before={entry.mps.before} after={entry.mps.after} />
        <ScoreChip
          label="Cap"
          before={entry.capital_allocation.before}
          after={entry.capital_allocation.after}
        />
      </div>

      {entry.reason ? (
        <p className="border-t border-line pt-1.5 text-[11px] text-muted leading-relaxed">
          {entry.reason}
        </p>
      ) : null}
    </li>
  );
}

/**
 * §28 Decision History timeline (+ §23 thesis log when `symbol` is set).
 * Mount e.g. in PortfolioOptimizerPanel Transitions tab:
 *   <DecisionHistoryTimeline /> or <DecisionHistoryTimeline symbol={sym} />
 */
export function DecisionHistoryTimeline({ symbol }: { symbol?: string }) {
  const listQ = useQuery({
    queryKey: ["decision-history", symbol ?? "all"],
    queryFn: () =>
      fetchDecisionHistory({
        accounts: "all",
        symbol,
        limit: symbol ? 40 : 30,
      }),
    staleTime: 5 * 60_000,
  });

  const thesisQ = useQuery({
    queryKey: ["thesis-log", symbol],
    queryFn: () => fetchThesisLog(symbol!, { accounts: "all", limit: 40 }),
    enabled: Boolean(symbol),
    staleTime: 5 * 60_000,
  });

  const items = listQ.data?.items ?? [];
  const thesisEntries = thesisQ.data?.entries ?? [];

  if (listQ.isLoading) {
    return (
      <section className="glass-well p-4">
        <p className="text-sm text-muted">Loading decision history…</p>
      </section>
    );
  }

  if (!items.length && !(symbol && thesisEntries.length)) {
    return (
      <section className="glass-well p-4">
        <div className="flex flex-col items-center gap-2.5 py-6 text-center">
          <Activity size={24} className="text-muted/50" />
          <p className="text-sm font-medium text-muted">No decision history yet</p>
          <p className="text-xs text-muted/80">
            State changes from Portfolio Optimizer are recorded here automatically.
          </p>
        </div>
      </section>
    );
  }

  return (
    <section className="space-y-3 border-t border-line pt-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-fg tracking-tight">
          {symbol ? `${symbol} Decision History` : "Decision History"}
        </h3>
        <span className="text-[11px] text-muted">
          {symbol ? "thesis change log" : "state transitions"}
        </span>
      </div>

      {symbol && thesisEntries.length > 0 ? (
        <ul className="space-y-2.5">
          {thesisEntries.map((e, i) => (
            <ThesisEntry key={`${e.date}-${e.state}-${i}`} entry={e} />
          ))}
        </ul>
      ) : (
        <div className="relative pl-6">
          <div className="absolute left-2.5 top-2 bottom-2 w-px bg-line" />
          <ul className="space-y-2.5">
            {items.map((it) => (
              <DecisionRow key={it.id} item={{ ...it, symbol: symbol ? "" : it.symbol }} />
            ))}
          </ul>
        </div>
      )}
      <p className="text-[11px] text-muted">{ADVISORY_NOTE}</p>
    </section>
  );
}
