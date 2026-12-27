/**
 * Quarterly score update modal — auto-suggested + overridable sub-scores + notes.
 *
 * The 5 "manual" pillars are now pre-filled with smart values computed from
 * fundamentals already in the DB (ROE, margins, sector momentum etc.).
 * User just adjusts the slider if the suggestion doesn't match their read.
 */

import { useEffect, useId, useState } from "react";
import clsx from "clsx";
import { X, Sparkles, AlertCircle } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { MultibaggerResearchEntry } from "@/types/api";
import { fmtNum } from "@/lib/format";
import { GlassModal } from "@/components/GlassModal";

interface Props {
  entry: MultibaggerResearchEntry | null;
  open: boolean;
  onClose: () => void;
}

const MANUAL_FIELDS: { sk: string; label: string; hint: string }[] = [
  { sk: "score_mgmt_execution",    label: "Management Execution",   hint: "Track record vs guidance, capital allocation, promoter skin-in-game" },
  { sk: "score_order_book",        label: "Order Book Strength",    hint: "Demand visibility — OB/Revenue ratio, unexecuted orders" },
  { sk: "score_capex",             label: "Capacity Expansion",     hint: "Capex plans & utilisation — future revenue capacity" },
  { sk: "score_moat",              label: "Business Moat",          hint: "Pricing power, switching costs, network effects, brand" },
  { sk: "score_industry_tailwind", label: "Industry Tailwind",      hint: "5–10 year sector runway — TAM growth, policy tailwind" },
];

const AUTO_LABELS: Record<string, string> = {
  revenue_scalability:     "Revenue Scalability",
  earnings_visibility:     "Earnings Visibility",
  margin_expansion:        "Margin Expansion",
  institutional_conviction:"Institutional Conviction",
  valuation_comfort:       "Valuation Comfort",
};

function ScoreBar({ value }: { value: number }) {
  const color = value >= 7 ? "var(--pos)" : value >= 5 ? "var(--brand)" : "var(--neg)";
  return (
    <div className="h-1 rounded-full bg-muted/20 overflow-hidden mt-1">
      <div className="h-full rounded-full transition-all" style={{ width: `${value * 10}%`, background: color }} />
    </div>
  );
}

export function MultibaggerScoreModal({ entry, open, onClose }: Props) {
  const titleId = useId();
  const qc = useQueryClient();
  const [quarterLabel, setQuarterLabel] = useState("");
  const [notes, setNotes] = useState("");
  const [scores, setScores] = useState<Record<string, number>>({});
  // Track which scores the user has manually overridden (vs still using suggestion)
  const [overridden, setOverridden] = useState<Set<string>>(new Set());

  // Fetch auto-suggestions for this symbol when modal opens
  const suggestQ = useQuery({
    queryKey: ["multibagger-suggest", entry?.id],
    queryFn: () => api.multibaggerSuggestScores(entry!.id),
    enabled: open && entry != null,
    staleTime: 5 * 60_000,
  });

  // Initialise scores: prefer auto-suggestion, fall back to saved manual values
  useEffect(() => {
    if (!open || !entry) return;
    setQuarterLabel("");
    setNotes("");
    setOverridden(new Set());

    const saved = {
      score_mgmt_execution:    entry.sub_scores.mgmt_execution,
      score_order_book:        entry.sub_scores.order_book,
      score_capex:             entry.sub_scores.capex,
      score_moat:              entry.sub_scores.moat,
      score_industry_tailwind: entry.sub_scores.industry_tailwind,
    };

    // If suggestion already loaded (query was cached), use it
    const pillars = suggestQ.data?.pillars;
    if (pillars) {
      const suggested: Record<string, number> = {};
      for (const sk of Object.keys(saved)) {
        suggested[sk] = pillars[sk]?.score ?? saved[sk as keyof typeof saved];
      }
      setScores(suggested);
    } else {
      // Suggestion still loading — use saved values for now, update when loaded
      setScores(saved);
    }
  }, [open, entry]);

  // When suggestions arrive (async), update unoveridden fields
  useEffect(() => {
    const pillars = suggestQ.data?.pillars;
    if (!pillars || !open) return;
    setScores((prev) => {
      const next = { ...prev };
      for (const sk of Object.keys(next)) {
        if (!overridden.has(sk) && pillars[sk]) {
          next[sk] = pillars[sk].score;
        }
      }
      return next;
    });
  }, [suggestQ.data, open]);

  const saveMut = useMutation({
    mutationFn: async () => {
      if (!entry) return;
      await api.multibaggerResearchUpdate(entry.id, {
        score_mgmt_execution:    scores.score_mgmt_execution,
        score_order_book:        scores.score_order_book,
        score_capex:             scores.score_capex,
        score_moat:              scores.score_moat,
        score_industry_tailwind: scores.score_industry_tailwind,
        notes_mgmt: entry.notes_mgmt ?? undefined,
      });
      return api.multibaggerSnapshot(entry.id, {
        quarter_label: quarterLabel || undefined,
        notes: notes || undefined,
        score_mgmt_execution:    scores.score_mgmt_execution,
        score_order_book:        scores.score_order_book,
        score_capex:             scores.score_capex,
        score_moat:              scores.score_moat,
        score_industry_tailwind: scores.score_industry_tailwind,
      });
    },
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["multibagger-research"] });
      if (entry) {
        await qc.invalidateQueries({ queryKey: ["multibagger-history", entry.id] });
      }
      onClose();
    },
  });

  if (!open || !entry) return null;

  const pillars = suggestQ.data?.pillars;
  const dataAvailable = suggestQ.data?.data_available ?? false;

  return (
    <GlassModal open={open} onClose={onClose} panelClassName="max-w-2xl p-6" labelledBy={titleId}>
      {/* Header */}
      <div className="flex items-start justify-between gap-3 mb-5">
        <div>
          <div className="text-[10px] uppercase tracking-wider text-muted">Quarterly update</div>
          <h2 id={titleId} className="text-lg font-semibold mt-0.5">{entry.symbol}</h2>
          <p className="text-sm text-muted">{entry.name}</p>
        </div>
        <button type="button" onClick={onClose} className="text-muted hover:text-fg p-1 rounded-md" aria-label="Close">
          <X size={18} />
        </button>
      </div>

      {/* Auto scores (computed from fundamentals) */}
      <div className="mb-5">
        <div className="text-[10px] uppercase tracking-wide text-muted font-medium mb-2">
          Auto-computed from fundamentals
        </div>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {Object.entries(AUTO_LABELS).map(([k, label]) => {
            const val = entry.sub_scores[k as keyof typeof entry.sub_scores] as number | undefined;
            return (
              <div key={k} className="rounded-lg border border-border p-2.5 bg-muted/5">
                <div className="text-[10px] text-muted">{label}</div>
                <div className="text-base font-semibold tabular-nums mt-0.5">
                  {val != null ? fmtNum(val, 1) : "—"}
                  <span className="text-[10px] text-muted font-normal"> /10</span>
                </div>
                {val != null && <ScoreBar value={val} />}
              </div>
            );
          })}
        </div>
      </div>

      {/* Manual pillar sliders — auto-suggested, user can adjust */}
      <div className="mb-5">
        <div className="flex items-center gap-2 mb-2">
          <div className="text-[10px] uppercase tracking-wide text-muted font-medium">
            Qualitative scores
          </div>
          {suggestQ.isLoading ? (
            <span className="text-[10px] text-muted animate-pulse">computing suggestions…</span>
          ) : dataAvailable ? (
            <span className="inline-flex items-center gap-1 text-[10px] text-pos bg-pos/10 px-1.5 py-0.5 rounded-full">
              <Sparkles size={9} />
              Auto-suggested · adjust if needed
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 text-[10px] text-amber-500 bg-amber-500/10 px-1.5 py-0.5 rounded-full">
              <AlertCircle size={9} />
              No fundamentals data — manually set
            </span>
          )}
        </div>

        <div className="space-y-4">
          {MANUAL_FIELDS.map(({ sk, label, hint }) => {
            const val = scores[sk] ?? 5;
            const suggestion = pillars?.[sk];
            const isOverridden = overridden.has(sk);
            const diffFromSuggestion = suggestion && !isOverridden ? 0 : suggestion ? Math.abs(val - suggestion.score) : 0;

            return (
              <div key={sk} className="rounded-lg border border-border/60 p-3 bg-muted/5">
                {/* Label row */}
                <div className="flex items-center justify-between gap-2 mb-1.5">
                  <div className="flex items-center gap-1.5">
                    <span className="text-sm font-medium">{label}</span>
                    {isOverridden && suggestion && diffFromSuggestion > 0.5 && (
                      <span className="text-[10px] text-amber-500 bg-amber-500/10 px-1.5 py-0.5 rounded-full">
                        overridden (suggested {suggestion.score.toFixed(1)})
                      </span>
                    )}
                  </div>
                  <span className="tabular-nums font-semibold text-sm">{val.toFixed(1)}</span>
                </div>

                {/* Slider */}
                <input
                  type="range"
                  min={0}
                  max={10}
                  step={0.5}
                  value={val}
                  onChange={(e) => {
                    const newVal = parseFloat(e.target.value);
                    setScores((s) => ({ ...s, [sk]: newVal }));
                    setOverridden((o) => new Set(o).add(sk));
                  }}
                  className="w-full accent-brand"
                />

                {/* Hint + reason */}
                <div className="mt-1 space-y-0.5">
                  <p className="text-[10px] text-muted/60">{hint}</p>
                  {suggestion?.reason && (
                    <p className="text-[10px] text-brand/80 flex items-start gap-1">
                      <Sparkles size={8} className="mt-0.5 shrink-0" />
                      <span>{suggestion.reason}</span>
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Quarter label + notes */}
      <div className="grid gap-3 sm:grid-cols-2 mb-4">
        <label className="block text-sm">
          <span className="text-muted text-xs">Quarter label (optional)</span>
          <input
            type="text"
            className="mt-1 w-full rounded-lg border border-border bg-bg/80 px-3 py-2 text-sm"
            placeholder="e.g. Q1 FY27"
            value={quarterLabel}
            onChange={(e) => setQuarterLabel(e.target.value)}
          />
        </label>
      </div>

      <label className="block text-sm mb-5">
        <span className="text-muted text-xs">What changed this quarter? (optional)</span>
        <textarea
          className="mt-1 w-full rounded-lg border border-border bg-bg/80 px-3 py-2 text-sm min-h-[72px]"
          placeholder="Results, order wins, capex, promoter/FII moves, management changes…"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />
      </label>

      {saveMut.isError && (
        <p className="text-sm text-neg mb-3">Save failed — please try again.</p>
      )}

      <div className="flex justify-end gap-2">
        <button
          type="button"
          onClick={onClose}
          className="px-4 py-2 text-sm rounded-lg border border-border text-muted hover:text-fg"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={saveMut.isPending}
          onClick={() => saveMut.mutate()}
          className={clsx(
            "px-4 py-2 text-sm rounded-lg bg-brand text-white font-medium",
            saveMut.isPending && "opacity-60"
          )}
        >
          {saveMut.isPending ? "Saving…" : "Save quarterly snapshot"}
        </button>
      </div>
    </GlassModal>
  );
}
