import { Fragment, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ADVISORY_NOTE, displayState } from "@/lib/stateLabels";
import clsx from "clsx";
import {
  ArrowRight, ArrowUpRight, ArrowDownRight, ChevronDown, ChevronUp,
  RefreshCw, Zap, Target, AlertTriangle, CheckCircle2,
  Activity, BarChart3, X,
} from "lucide-react";
import { GlassModal } from "@/components/GlassModal";
import { SegmentedControl } from "@/components/SegmentedControl";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";
import { DecisionHistoryTimeline } from "@/components/DecisionHistoryTimeline";
import { ExitWatchCard } from "@/components/ExitWatchCard";
import { PositionRangeCard } from "@/components/PositionRangeCard";
import { ScoreExplainPopover } from "@/components/ScoreExplainPopover";
import { ScoreRing } from "@/components/ui";
import { api } from "@/api/client";
import type {
  PortfolioOptimizerAnalysis,
  PortfolioOptimizerHoldingScore,
  PortfolioOptimizerTransition,
} from "@/types/api";
import { fmtNum } from "@/lib/format";
import {
  InfoButton,
  InfoBands,
  InfoDivider,
  InfoRow,
  InfoSection,
} from "@/components/InfoButton";

// ── Info definitions ──────────────────────────────────────────────────────────

const AUTO_DATA_PREFIX = "Based on automatic data only";

/** Note text (tooltip) when an ACCUMULATE rests on low observed coverage, else null. */
function autoDataNote(h: { recommendation?: string | null; data_notes?: string[] }): string | null {
  if (String(h.recommendation ?? "").toUpperCase() !== "ACCUMULATE") return null;
  return (h.data_notes ?? []).find((n) => n.startsWith(AUTO_DATA_PREFIX)) ?? null;
}

function ConvictionInfo() {
  return (
    <InfoButton width={320}>
      <InfoSection title="Conviction Score (0–100)">
        Business quality composite for one holding. Combines four dimensions weighted by spec §15.
      </InfoSection>
      <InfoDivider />
      <div className="space-y-1">
        <InfoRow label="Business Quality" value="25% — earnings, margins, revenue scalability" />
        <InfoRow label="Growth Visibility" value="25% — how visible future growth is" />
        <InfoRow label="MPS" value="25% — multibagger potential (5–10Y)" />
        <InfoRow label="Valuation" value="10% — PE/PEG bands" />
        <InfoRow label="Execution" value="10% — mgmt track record" />
        <InfoRow label="Market/Phase" value="5% — stub until NMS/Phase wired (D6)" />
      </div>
      <InfoDivider />
      <InfoBands title="Conviction guide" bands={[
        { color: "green",  range: "80–100", label: "High conviction — strong candidate" },
        { color: "brand",  range: "60–79",  label: "Medium conviction — hold and monitor" },
        { color: "amber",  range: "40–59",  label: "Low conviction — review thesis" },
        { color: "red",    range: "0–39",   label: "Very low — consider exit or replace" },
      ]} />
    </InfoButton>
  );
}

function GrowthVisibilityInfo() {
  return (
    <InfoButton width={340}>
      <InfoSection title="Growth Visibility (0–100)">
        How clearly can you see this company's future growth from here? Answers: "Is the revenue 3 years from now predictable?"
      </InfoSection>
      <InfoDivider />
      <div className="space-y-1">
        <InfoRow label="Revenue/Earnings" value="20% — sales + profit growth + margins" />
        <InfoRow label="Industry/TAM" value="15% — sector tailwind (manual input)" />
        <InfoRow label="Capacity" value="15% — capex + expansion plans (manual)" />
        <InfoRow label="Order book" value="15% — demand visibility (manual)" />
        <InfoRow label="New products" value="10% — neutral default" />
        <InfoRow label="Customer/Export" value="10% — export revenue %" />
        <InfoRow label="Mgmt execution" value="10% — track record (manual)" />
        <InfoRow label="Moat" value="5% — competitive advantage (manual)" />
      </div>
      <InfoDivider />
      <InfoBands title="Score guide" bands={[
        { color: "green",  range: "75–100", label: "High visibility — growth well-supported" },
        { color: "brand",  range: "55–74",  label: "Medium — some visibility, monitor" },
        { color: "amber",  range: "35–54",  label: "Low — execution risk, little forward data" },
        { color: "red",    range: "0–34",   label: "Very low — mostly neutral defaults" },
      ]} />
      <InfoDivider />
      <InfoSection title="How to improve">
        Enter manual pillar scores in Multibagger Research CRM (order book, capex, mgmt, moat, industry — all 0–10).
      </InfoSection>
    </InfoButton>
  );
}

function MpsInfo() {
  return (
    <InfoButton width={340}>
      <InfoSection title="MPS — Multibagger Potential Score (0–100)">
        Can this business become 3–5× larger in 5–10 years? NOT a price target. Scores the evidence quality, not a guarantee.
      </InfoSection>
      <InfoDivider />
      <div className="space-y-1">
        <InfoRow label="Growth runway" value="25% — revenue scalability + industry tailwind" />
        <InfoRow label="Earnings scalability" value="20% — earnings visibility + margin expansion" />
        <InfoRow label="Revenue visibility" value="20% — order book + capex pipeline" />
        <InfoRow label="Moat" value="15% — competitive advantage" />
        <InfoRow label="Balance sheet" value="10% — D/E ratio + ROCE" />
        <InfoRow label="Valuation vs growth" value="10% — PE/PEG comfort" />
      </div>
      <InfoDivider />
      <InfoBands title="MPS guide" bands={[
        { color: "green",  range: "80–100", label: "Strong potential — meaningful 5–10Y case" },
        { color: "brand",  range: "60–79",  label: "Moderate — possible but uncertain" },
        { color: "amber",  range: "40–59",  label: "Weak — needs better data or thesis" },
        { color: "red",    range: "0–39",   label: "Very weak — limited scalability evidence" },
      ]} />
      <InfoDivider />
      <InfoSection title="3×/5×/10× bands">
        Shown in deep dive. Calibrated from MPS + growth rates — use as rough scenarios, not forecasts.
      </InfoSection>
    </InfoButton>
  );
}

function ThesisHealthInfo() {
  return (
    <InfoButton width={320}>
      <InfoSection title="Thesis Health (0–100)">
        Is the original investment thesis still intact? Tracks whether the reasons you bought this stock are holding up.
      </InfoSection>
      <InfoDivider />
      <InfoBands title="Labels" bands={[
        { color: "green",  range: "Strong",    label: "≥75 — thesis intact, business performing" },
        { color: "brand",  range: "Stable",    label: "60–74 — holding up, monitor quarterly" },
        { color: "amber",  range: "Weakening", label: "45–59 — 1–2 pillars deteriorating" },
        { color: "red",    range: "Broken",    label: "<45 — multiple signals of thesis break" },
      ]} />
      <InfoDivider />
      <InfoSection title="Formula">
        Conviction 35% + Growth Visibility 30% + MPS 25% + Balance Sheet 10%.
      </InfoSection>
      <InfoSection title="History">
        Each time you refresh analysis, today's score is stored. Check Transitions tab to see when thesis changed.
      </InfoSection>
    </InfoButton>
  );
}

function CapitalAllocationInfo() {
  return (
    <InfoButton width={340}>
      <InfoSection title="Capital Allocation Score (0–100)">
        The most important score. Answers: "If I have ₹1 of fresh capital, how attractive is THIS stock vs my other holdings?"
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Key insight">
        The highest-quality business does NOT automatically get the highest allocation score. Position sizing vs target matters. A great business that's already at target weight scores lower than a slightly weaker business that's significantly underweight.
      </InfoSection>
      <InfoDivider />
      <div className="space-y-1">
        <InfoRow label="Conviction" value="25%" />
        <InfoRow label="Growth Visibility" value="20%" />
        <InfoRow label="MPS" value="20%" />
        <InfoRow label="Thesis Health" value="15%" />
        <InfoRow label="Weight gap" value="15% — how far below target allocation" />
        <InfoRow label="Valuation boost" value="5% — PE/PEG comfort bonus" />
      </div>
      <InfoDivider />
      <InfoBands title="Recommendation rules (spec §39)" bands={[
        { color: "green",  range: "Add candidate",  label: "MPS >85 + GV >80 + Thesis >80 + underweight" },
        { color: "brand",  range: "Core hold", label: "MPS >80 + Thesis >80 + at or above target weight" },
        { color: "muted",  range: "Hold / review", label: "Adequate conviction, within target range" },
        { color: "amber",  range: "Consolidate review", label: "Weak MPS or overweight vs target (1.5×+)" },
        { color: "red",    range: "Reduce review", label: "Thesis Health <50 — multiple deterioration signals" },
      ]} />
    </InfoButton>
  );
}

function NmsInfo() {
  return (
    <InfoButton width={340}>
      <InfoSection title="NMS-MB — Next Multibagger Score (0–100)">
        Evolved version of the Multibagger Score with rebalanced weights + new Promoter Quality pillar. Identifies companies before they become multibaggers — not by price alone.
      </InfoSection>
      <InfoDivider />
      <div className="space-y-1">
        <InfoRow label="Earnings visibility" value="18% (was 12%)" />
        <InfoRow label="Revenue scalability" value="15% (was 12%)" />
        <InfoRow label="Order book strength" value="12% (was 8%)" />
        <InfoRow label="Mgmt execution" value="10% (was 12%)" />
        <InfoRow label="Industry runway" value="10% (was 8%)" />
        <InfoRow label="Capex expansion" value="10% (was 8%)" />
        <InfoRow label="Margin expansion" value="8% (was 10%)" />
        <InfoRow label="FII/DII accumulation" value="7% (was 8%, now FII+DII blend)" />
        <InfoRow label="Valuation comfort" value="5% (was 10%)" />
        <InfoRow label="Promoter quality" value="5% (NEW)" />
      </div>
      <InfoDivider />
      <InfoBands title="Tier bands" bands={[
        { color: "green",  range: "90–100", label: "Tier A — portfolio candidate" },
        { color: "brand",  range: "80–89",  label: "Tier B — watch closely" },
        { color: "amber",  range: "70–79",  label: "Tier C — monitor" },
        { color: "red",    range: "<70",    label: "Reject — revisit later" },
      ]} />
    </InfoButton>
  );
}

function EngineInfo() {
  return (
    <InfoButton width={360}>
      <InfoSection title="Portfolio Intelligence Engine">
        Your personal capital allocation system. Answers one question: "Given the companies I already own, where should my next ₹1 go?"
      </InfoSection>
      <InfoDivider />
      <InfoSection title="What it is NOT">
        Not a screener. Not a price predictor. Not a trade executor. It only analyzes your existing holdings — no automatic buys or sells ever.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Engine layers (spec §14)">
        Fundamental Engine → Growth Engine → Multibagger Engine → Portfolio Engine → Decision Engine. Market Engine (NMS/Phase/EGR) pending D6 integration.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Data sources">
        Fundamentals (Yahoo / Screener when available) + Shareholding (NSE filings) + Portfolio weights (Kite). No OHLC price history required for core scores.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Confidence levels">
        High = auto fundamentals available. Medium = partial data. Low = mostly neutral defaults — improve by entering manual pillar scores in 100X Multibagger Research CRM.
      </InfoSection>
    </InfoButton>
  );
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function recBadge(r: string | null | undefined) {
  const m: Record<string, string> = {
    ACCUMULATE:   "chip chip-pos",
    "CORE HOLD":  "chip chip-brand",
    HOLD:         "chip chip-neutral",
    CONSOLIDATE:  "chip chip-warn",
    "EXIT WATCH": "chip chip-neg",
  };
  return m[r ?? "HOLD"] ?? m.HOLD;
}

function thesisBadge(label: string | null | undefined) {
  const m: Record<string, string> = {
    Strong:    "chip chip-pos",
    Stable:    "chip chip-brand",
    Weakening: "chip chip-warn",
    Broken:    "chip chip-neg",
  };
  return m[label ?? "Stable"] ?? m.Stable;
}

function confClass(c: string | null | undefined) {
  if (c === "High") return "text-pos-strong dark:text-pos font-medium";
  if (c === "Low") return "text-neg-strong dark:text-neg font-medium";
  return "text-warn-strong dark:text-amber-400 font-medium";
}

function ScoreBar({ value, barClass = "bg-brand" }: { value: number | null | undefined; barClass?: string }) {
  if (value == null) return <span className="text-muted">—</span>;
  const pct = Math.min(100, Math.max(0, value));
  return (
    <div className="flex items-center gap-1.5">
      <div
        className="h-1.5 w-14 rounded-full overflow-hidden"
        style={{ background: "var(--track-bg)" }}
      >
        <div className={clsx("h-full rounded-full", barClass)} style={{ width: `${pct}%` }} />
      </div>
      <span className="tabular-nums text-xs text-fg">{fmtNum(value, 0)}</span>
    </div>
  );
}

// ── Holdings table row ────────────────────────────────────────────────────────

function HoldingRow({ h, rank, onSelect }: { h: PortfolioOptimizerHoldingScore; rank: number; onSelect: () => void }) {
  return (
    <tr className="tr-hover cursor-pointer border-b border-line/70" onClick={onSelect} title={h.recommendation_reasons?.join(" · ")}>
      <td className="py-2.5 px-2.5 text-xs text-muted tabular-nums">{rank}</td>
      <td className="py-2.5 px-2.5 sticky left-0 z-10 bg-table-sticky border-r border-line/60">
        <div className="font-semibold text-sm text-fg">{h.symbol}</div>
        <div className="text-[11px] sm:text-[10px] text-muted tabular-nums">{fmtNum(h.weight_pct, 1)}% → {fmtNum(h.target_weight_pct, 1)}%</div>
      </td>
      <td className="py-2.5 px-2">
        <ScoreExplainPopover symbol={h.symbol} scoreType="conviction">
          <ScoreBar value={h.conviction_score} barClass="bg-brand" />
        </ScoreExplainPopover>
      </td>
      <td className="py-2.5 px-2">
        <ScoreExplainPopover symbol={h.symbol} scoreType="growth_visibility">
          <ScoreBar value={h.growth_visibility} barClass="bg-pos" />
        </ScoreExplainPopover>
      </td>
      <td className="py-2.5 px-2">
        <ScoreExplainPopover symbol={h.symbol} scoreType="mps">
          <ScoreBar value={h.mps} barClass="bg-warn" />
        </ScoreExplainPopover>
      </td>
      <td className="py-2.5 px-2 text-xs tabular-nums text-muted">{h.nms_mb_score != null ? fmtNum(h.nms_mb_score, 0) : "—"}</td>
      <td className="py-2.5 px-2">
        {h.thesis_label ? (
          <span className={thesisBadge(h.thesis_label)}>{h.thesis_label}</span>
        ) : <span className="text-muted">—</span>}
      </td>
      <td className="py-2.5 px-2">
        <div className="flex flex-wrap items-center gap-1">
          <span className={recBadge(h.recommendation)} title={h.recommendation ?? undefined}>{displayState(h.recommendation)}</span>
          {autoDataNote(h) && (
            <span className="chip chip-warn text-[10px] px-1.5 py-0.5" title={autoDataNote(h) ?? undefined}>auto data only</span>
          )}
        </div>
      </td>
      <td className={clsx("py-2.5 px-2 pr-6 sm:pr-2.5 text-[11px] sm:text-[10px]", confClass(h.confidence))}>{h.confidence ?? "—"}</td>
    </tr>
  );
}

// ── Deep dive modal ───────────────────────────────────────────────────────────

function HoldingDeepDive({ h, onClose }: { h: PortfolioOptimizerHoldingScore; onClose: () => void }) {
  const scoreTone = (v: number | null | undefined) => {
    if (v == null) return { text: "text-muted", bar: "bg-muted" };
    if (v >= 70) return { text: "text-pos-strong dark:text-pos", bar: "bg-pos" };
    if (v >= 50) return { text: "text-brand", bar: "bg-brand" };
    return { text: "text-neg-strong dark:text-neg", bar: "bg-neg" };
  };

  return (
    <GlassModal open onClose={onClose} panelClassName="max-w-lg p-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="text-lg font-semibold text-fg tracking-tight">{h.symbol}</h2>
            <span className={clsx(recBadge(h.recommendation), "font-semibold")} title={h.recommendation ?? undefined}>
              {displayState(h.recommendation)}
            </span>
            {autoDataNote(h) && (
              <span className="chip chip-warn text-[10px] px-1.5 py-0.5" title={autoDataNote(h) ?? undefined}>auto data only</span>
            )}
            {h.thesis_label && (
              <span className={thesisBadge(h.thesis_label)}>
                {h.thesis_label}
              </span>
            )}
          </div>
          <div className="text-xs text-muted mt-1 tabular-nums">
            Current <strong className="text-fg">{fmtNum(h.weight_pct, 1)}%</strong> → Target <strong className="text-fg">{fmtNum(h.target_weight_pct, 1)}%</strong>
          </div>
        </div>
        <button type="button" className="text-muted hover:text-fg min-w-[44px] min-h-[44px] -m-2 flex items-center justify-center rounded-md shrink-0" onClick={onClose} aria-label="Close">
          <X size={18} />
        </button>
      </div>

      {/* Headline score rings */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 mb-3">
        {([
          { label: "Conviction", value: h.conviction_score },
          { label: "Growth Vis.", value: h.growth_visibility, ariaLabel: "Growth Visibility" },
          { label: "MPS", value: h.mps },
          { label: "Thesis Health", value: h.thesis_health },
        ] as { label: string; value: number | null | undefined; ariaLabel?: string }[]).map(
          ({ label, value, ariaLabel }) => (
            <div key={label} className="glass-well p-3 flex flex-col items-center justify-center text-center gap-1.5">
              <ScoreRing
                value={value}
                size={52}
                strokeWidth={4.5}
                ariaLabel={ariaLabel ?? label}
              />
              <div className="kpi-label leading-tight">{label}</div>
            </div>
          ),
        )}
      </div>

      {/* Secondary metrics */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mb-4">
        {([
          ["NMS-MB", h.nms_mb_score],
          ["Capital Alloc.", h.capital_allocation_score],
          ["3× Potential", h.potential_3x_pct != null ? `${h.potential_3x_pct}%` : null],
          ["5× Potential", h.potential_5x_pct != null ? `${h.potential_5x_pct}%` : null],
        ] as [string, number | string | null | undefined][]).map(([label, val]) => {
          const numVal = typeof val === "number" ? val : null;
          const tone = scoreTone(numVal);
          return (
            <div key={label} className="glass-well px-2.5 py-2">
              <div className="text-[10px] font-medium text-muted truncate">{label}</div>
              <div className={clsx("font-semibold text-sm tabular-nums mt-0.5", numVal != null ? tone.text : "text-fg")}>
                {val != null ? (typeof val === "number" ? fmtNum(val, 0) : val) : "—"}
              </div>
              {numVal != null && (
                <div
                  className="mt-1 h-1 rounded-full overflow-hidden"
                  style={{ background: "var(--track-bg)" }}
                >
                  <div className={clsx("h-full rounded-full", tone.bar)} style={{ width: `${Math.min(100, Math.max(0, numVal))}%` }} />
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Reasons */}
      {(h.recommendation_reasons ?? []).length > 0 && (
        <div className="glass-well p-3.5 mb-3">
          <div className="text-xs font-medium text-muted mb-1.5">Why this recommendation</div>
          <ul className="space-y-1">
            {(h.recommendation_reasons ?? []).map((r, i) => (
              <li key={i} className="text-xs text-fg/85 flex items-start gap-1.5">
                <span className="text-pos-strong dark:text-pos mt-0.5 shrink-0">·</span>
                <span>{r}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Data quality notes */}
      {h.data_notes.length > 0 && (
        <div className="text-xs text-warn-strong dark:text-amber-400 space-y-0.5 rounded-xl border border-warn/25 bg-warn/10 p-3">
          <div className="font-medium mb-1">Data notes</div>
          {h.data_notes.map((n, i) => <div key={i}>· {n}</div>)}
        </div>
      )}
    </GlassModal>
  );
}

// ── Next ₹1 card ─────────────────────────────────────────────────────────────

function NextRupeeCard({ q, rank }: { q: Record<string, unknown>; rank: number }) {
  const rec = String(q.recommendation ?? "HOLD");
  const thesis = String(q.thesis_label ?? "Stable");
  const gv = q.growth_visibility as number | null;
  const mps = q.mps as number | null;
  const alloc = q.capital_allocation_score as number | null;
  const wt = q.weight_pct as number;
  const tgt = q.target_weight_pct as number;
  const gap = Math.max(0, tgt - wt);
  const gapPct = tgt > 0 ? Math.min(100, (gap / tgt) * 100) : 0;
  const reasons = (q.reasons as string[] | null) ?? [];

  return (
    <div
      className={clsx(
        "card p-3.5 flex flex-col gap-2.5 transition-colors",
        rank === 1 && "border-brand/30",
      )}
    >
      {/* Top row */}
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div
            className={clsx(
              "glass-well w-6 h-6 rounded-full flex items-center justify-center text-[11px] font-semibold tabular-nums shrink-0",
              rank === 1 ? "border-brand/40 text-brand" : "text-fg",
            )}
          >
            #{rank}
          </div>
          <div className="min-w-0">
            <div className="flex items-baseline gap-1.5 min-w-0">
              <span className="text-sm font-semibold text-fg tracking-tight truncate">
                {String(q.symbol)}
              </span>
              <span className="text-[11px] text-muted tabular-nums whitespace-nowrap">
                {fmtNum(wt, 1)}% → {fmtNum(tgt, 1)}%
              </span>
            </div>
            <div className="text-[10px] text-muted mt-0.5 flex items-center gap-1">
              <span>Thesis:</span>
              <span className={clsx(thesisBadge(thesis), "text-[10px] px-1.5 py-0 leading-tight")}>
                {thesis}
              </span>
            </div>
          </div>
        </div>

        <span className={clsx(recBadge(rec), "font-semibold shrink-0")} title={rec}>
          {displayState(rec)}
        </span>
      </div>

      {/* Middle row: 3 ScoreRing donuts */}
      <div className="glass-well p-2.5 grid grid-cols-3 gap-1 place-items-center">
        <ScoreRing
          value={alloc}
          size={48}
          strokeWidth={4.5}
          label="Alloc"
          tone={alloc != null && alloc >= 60 ? "brand" : "auto"}
        />
        <ScoreRing value={gv} size={48} strokeWidth={4.5} label="GV" ariaLabel="Growth Visibility" />
        <ScoreRing value={mps} size={48} strokeWidth={4.5} label="MPS" />
      </div>

      {/* Allocation gap progress track */}
      <div>
        <div className="flex items-center justify-between text-[11px] text-muted mb-1">
          <span>Gap to target</span>
          {gap > 0.3 ? (
            <span className="font-medium text-fg tabular-nums">+{fmtNum(gap, 1)}% room</span>
          ) : (
            <span className="text-muted">At / above target</span>
          )}
        </div>
        <div
          className="h-1.5 rounded-full overflow-hidden"
          style={{ background: "var(--track-bg)" }}
        >
          {gap > 0.3 ? (
            <div className="h-full rounded-full bg-pos" style={{ width: `${gapPct}%` }} />
          ) : (
            <div className="h-full rounded-full bg-brand/35" style={{ width: "100%" }} />
          )}
        </div>
      </div>

      {/* Concise 1–2 line rationale */}
      {reasons[0] && (
        <div className="flex items-start gap-1.5 text-[11px] text-muted" title={reasons[0]}>
          <CheckCircle2 size={11} className="mt-0.5 shrink-0 text-pos-strong dark:text-pos" />
          <span className="line-clamp-2 leading-snug">{reasons[0]}</span>
        </div>
      )}
    </div>
  );
}

// ── Transitions timeline ──────────────────────────────────────────────────────

const REC_ORDER = ["EXIT WATCH", "CONSOLIDATE", "HOLD", "CORE HOLD", "ACCUMULATE"];

function transitionDirection(from: string | null, to: string): "up" | "down" | "new" {
  if (!from) return "new";
  const fi = REC_ORDER.indexOf(from);
  const ti = REC_ORDER.indexOf(to);
  if (ti > fi) return "up";
  if (ti < fi) return "down";
  return "new";
}

function TransitionsTimeline({ transitions }: { transitions: PortfolioOptimizerTransition[] }) {
  if (!transitions.length) {
    return (
      <div className="glass-well flex flex-col items-center gap-2.5 py-8 text-center">
        <Activity size={24} className="text-muted/50" />
        <p className="text-sm font-medium text-muted">No transitions yet</p>
        <p className="text-xs text-muted/80">Run Refresh Analysis — every time recommendation changes, it's recorded here.</p>
      </div>
    );
  }

  return (
    <div className="relative pl-6">
      {/* Vertical spine */}
      <div className="absolute left-2 top-1 bottom-1 w-px bg-line" />

      <div className="space-y-3">
        {transitions.map((t, i) => {
          const dir = transitionDirection(t.from_state, t.to_state);
          const tone =
            dir === "up"
              ? {
                  ring: "border-pos bg-pos/15",
                  dot: "bg-pos",
                  icon: "text-pos-strong dark:text-pos",
                }
              : dir === "down"
                ? {
                    ring: "border-neg bg-neg/15",
                    dot: "bg-neg",
                    icon: "text-neg-strong dark:text-neg",
                  }
                : {
                    ring: "border-brand bg-brand/15",
                    dot: "bg-brand",
                    icon: "text-brand",
                  };
          const Icon = dir === "up" ? ArrowUpRight : dir === "down" ? ArrowDownRight : ArrowRight;

          return (
            <div key={i} className="relative">
              {/* Timeline dot */}
              <div
                className={clsx(
                  "absolute -left-6 top-2.5 w-4 h-4 rounded-full border-2 flex items-center justify-center",
                  tone.ring,
                )}
              >
                <div className={clsx("w-1.5 h-1.5 rounded-full", tone.dot)} />
              </div>

              <div className="glass-well p-3.5 space-y-2">
                {/* Top row: symbol + direction */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-sm text-fg">{t.symbol}</span>
                  <Icon size={12} className={tone.icon} />
                  {t.from_state && (
                    <>
                      <span className={recBadge(t.from_state)} title={t.from_state}>{displayState(t.from_state)}</span>
                      <ArrowRight size={10} className="text-muted" />
                    </>
                  )}
                  <span className={clsx(recBadge(t.to_state), "font-semibold")} title={t.to_state}>{displayState(t.to_state)}</span>
                  <span className="ml-auto text-[11px] sm:text-[10px] text-muted tabular-nums">{t.date}</span>
                </div>

                {t.recalibrated_on && (
                  <p className="text-[11px] sm:text-[10px] text-muted">
                    Scoring changed on {t.recalibrated_on}, so the GV readings before and after are not comparable.
                  </p>
                )}

                {/* Metric deltas with ⓘ */}
                {(t.gv_before != null || t.gv_after != null || t.mps_before != null || t.mps_after != null) && (
                  <div className="flex flex-wrap gap-3 text-[11px] sm:text-[10px]">
                    {t.gv_before != null && t.gv_after != null && (
                      <div className="flex items-center gap-1 text-muted">
                        <BarChart3 size={10} />
                        <span>GV</span>
                        <InfoButton width={280}>
                          <InfoSection title="Growth Visibility (GV)">
                            How clearly can you see this company's future revenue and earnings from here? Higher = more predictable growth. Combines sales growth, margins, order book, capex, and management execution.
                          </InfoSection>
                          <InfoDivider />
                          <InfoBands title="Score guide" bands={[
                            { color: "green", range: "75–100", label: "High visibility" },
                            { color: "brand", range: "55–74", label: "Moderate — monitor" },
                            { color: "amber", range: "0–54",  label: "Low — mostly neutral defaults" },
                          ]} />
                        </InfoButton>
                        <span className="tabular-nums">{fmtNum(t.gv_before, 0)}</span>
                        <ArrowRight size={8} />
                        <span
                          className={clsx(
                            "tabular-nums font-medium",
                            t.gv_after > t.gv_before
                              ? "text-pos-strong dark:text-pos"
                              : t.gv_after < t.gv_before
                                ? "text-neg-strong dark:text-neg"
                                : "text-fg",
                          )}
                        >{fmtNum(t.gv_after, 0)}</span>
                      </div>
                    )}
                    {t.mps_before != null && t.mps_after != null && (
                      <div className="flex items-center gap-1 text-muted">
                        <Target size={10} />
                        <span>MPS</span>
                        <InfoButton width={280}>
                          <InfoSection title="MPS — Multibagger Potential Score">
                            Can this business become 3–5× larger in 5–10 years? Scores the evidence quality across growth runway, earnings scalability, moat, balance sheet, and valuation vs growth.
                          </InfoSection>
                          <InfoDivider />
                          <InfoBands title="Score guide" bands={[
                            { color: "green", range: "80–100", label: "Strong 5–10Y case" },
                            { color: "brand", range: "60–79",  label: "Moderate potential" },
                            { color: "amber", range: "0–59",   label: "Weak — needs more data" },
                          ]} />
                        </InfoButton>
                        <span className="tabular-nums">{fmtNum(t.mps_before, 0)}</span>
                        <ArrowRight size={8} />
                        <span
                          className={clsx(
                            "tabular-nums font-medium",
                            t.mps_after > t.mps_before
                              ? "text-pos-strong dark:text-pos"
                              : t.mps_after < t.mps_before
                                ? "text-neg-strong dark:text-neg"
                                : "text-fg",
                          )}
                        >{fmtNum(t.mps_after, 0)}</span>
                      </div>
                    )}
                  </div>
                )}

                {/* Reason */}
                {t.reasons?.[0] && (
                  <div className="text-[11px] sm:text-[10px] text-muted border-t border-line pt-1.5 leading-relaxed">
                    {t.reasons[0]}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── Main panel ────────────────────────────────────────────────────────────────

export function PortfolioOptimizerPanel({ alwaysOpen = false }: { alwaysOpen?: boolean }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(alwaysOpen);
  const [targetInput, setTargetInput] = useState("10");
  const [capInput, setCapInput] = useState("20");
  const [selected, setSelected] = useState<PortfolioOptimizerHoldingScore | null>(null);
  const [activeTab, setActiveTab] = useState<"rankings" | "next-rupee" | "transitions" | "sectors" | "replace">("rankings");

  const analysisQ = useQuery({
    queryKey: ["portfolio-optimizer-analysis"],
    queryFn: () => api.portfolioOptimizerAnalysis("all"),
    enabled: open,
    staleTime: 60_000,
  });

  const settingsQ = useQuery({
    queryKey: ["portfolio-optimizer-settings"],
    queryFn: () => api.portfolioOptimizerSettings("all"),
    enabled: open,
    staleTime: 60_000,
  });

  useEffect(() => {
    if (settingsQ.data?.target_holdings != null) setTargetInput(String(settingsQ.data.target_holdings));
    if (settingsQ.data?.max_position_pct != null) setCapInput(String(settingsQ.data.max_position_pct));
  }, [settingsQ.data?.target_holdings, settingsQ.data?.max_position_pct]);

  const screenerStatusQ = useQuery({
    queryKey: ["screener-status"],
    queryFn: () => api.screenerStatus(),
    enabled: open,
    staleTime: 5 * 60_000,
  });

  const screenerRefreshM = useMutation({
    mutationFn: () => api.screenerRefresh(),
    onSuccess: () => {
      setTimeout(() => {
        qc.invalidateQueries({ queryKey: ["screener-status"] });
        qc.invalidateQueries({ queryKey: ["portfolio-optimizer-analysis"] });
      }, 3000);
    },
  });

  const saveM = useMutation({
    mutationFn: (c: { target_holdings?: number; max_position_pct?: number; reset_max_position_pct?: boolean }) =>
      api.updatePortfolioOptimizerSettings("all", c),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["portfolio-optimizer-settings"] });
      qc.invalidateQueries({ queryKey: ["portfolio-optimizer-analysis"] });
      qc.invalidateQueries({ queryKey: ["pie-position-ranges"] });
    },
  });
  const [deepDiveSymbol, setDeepDiveSymbol] = useState<string | null>(null);

  const data: PortfolioOptimizerAnalysis | undefined = analysisQ.data;

  const tabs = [
    { id: "rankings"    as const, label: "Rankings" },
    { id: "next-rupee"  as const, label: "Next ₹1" },
    { id: "transitions" as const, label: "Transitions" },
    { id: "sectors"     as const, label: "Sectors" },
    { id: "replace"     as const, label: "Replace" },
  ];

  return (
    <>
      {selected && <HoldingDeepDive h={selected} onClose={() => setSelected(null)} />}

      <article className="card flex flex-col gap-0 overflow-hidden min-w-0 sm:col-span-2 lg:col-span-3">
        {alwaysOpen ? (
          /* Tab view — static header, no toggle */
          <div className="flex w-full items-start justify-between gap-3 p-5">
            <div className="flex items-start gap-3 min-w-0">
              <div className="glass-well w-9 h-9 rounded-xl flex items-center justify-center text-fg shrink-0">
                <Zap size={16} aria-hidden />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-fg tracking-tight">Portfolio Intelligence Engine</span>
                  <EngineInfo />
                </div>
                <p className="mt-0.5 text-xs text-muted leading-relaxed">
                  Rankings · Thesis Health · "Next ₹1" · Transitions · Sectors — from fundamentals + shareholding.
                </p>
              </div>
            </div>
          </div>
        ) : (
          /* Standalone view — collapsible button */
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            className="flex w-full items-start justify-between gap-3 p-5 text-left transition-colors hover:bg-hover/30"
          >
            <div className="flex items-start gap-3 min-w-0">
              <div className="glass-well w-9 h-9 rounded-xl flex items-center justify-center text-fg shrink-0">
                <Zap size={16} aria-hidden />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-fg tracking-tight">Portfolio Intelligence Engine</span>
                  <span onClick={(e) => e.stopPropagation()}>
                    <EngineInfo />
                  </span>
                </div>
                <p className="mt-0.5 text-xs text-muted leading-relaxed">
                  Rankings · Thesis Health · "Next ₹1" · Transitions · Sectors — from fundamentals + shareholding.
                </p>
              </div>
            </div>
            {open ? <ChevronUp size={16} className="text-muted shrink-0 mt-1" /> : <ChevronDown size={16} className="text-muted shrink-0 mt-1" />}
          </button>
        )}

        {(open || alwaysOpen) && (
          <div className="flex flex-col gap-5 border-t border-line p-5">

            {/* Settings */}
            <div className="flex flex-wrap items-end gap-2.5">
              <label className="text-xs text-muted">
                Target holdings
                <input type="number" min={1} max={200} value={targetInput} onChange={(e) => setTargetInput(e.target.value)} className="input-base mt-1 block w-20 text-sm" />
              </label>
              <label className="text-xs text-muted" title="Largest share any single stock may take. Your own choice; suggested 10-20%.">
                Max per stock (%)
                <input type="number" min={2} max={100} step={1} value={capInput} onChange={(e) => setCapInput(e.target.value)} className="input-base mt-1 block w-24 text-sm" />
              </label>
              <button
                className="btn-ghost btn-sm min-h-[40px] sm:min-h-[34px]"
                disabled={saveM.isPending}
                onClick={() => {
                  const n = parseInt(targetInput, 10);
                  const c = parseFloat(capInput);
                  const changes: { target_holdings?: number; max_position_pct?: number } = {};
                  if (n >= 1 && n <= 200) changes.target_holdings = n;
                  if (c >= 2 && c <= 100) changes.max_position_pct = c;
                  if (Object.keys(changes).length) saveM.mutate(changes);
                }}
              >Save</button>
              {settingsQ.data?.max_position_pct_is_custom && (
                <button className="btn-ghost btn-sm min-h-[40px] sm:min-h-[34px]" disabled={saveM.isPending} onClick={() => saveM.mutate({ reset_max_position_pct: true })}>Reset cap</button>
              )}
              <button className="btn-ghost btn-sm min-h-[40px] sm:min-h-[34px] flex items-center gap-1.5" onClick={() => analysisQ.refetch()} disabled={analysisQ.isFetching}>
                <RefreshCw size={12} className={analysisQ.isFetching ? "animate-spin" : ""} aria-hidden />
                Refresh scores
              </button>
              {/* Screener data source */}
              <div className="ml-auto flex items-center gap-2.5">
                {screenerStatusQ.data && (
                  <span className="text-[11px] sm:text-xs text-muted tabular-nums">
                    Screener:{" "}
                    <strong className="text-fg">
                      {(screenerStatusQ.data as { screener_cached?: number; screener_enriched?: number }).screener_cached ??
                        screenerStatusQ.data.screener_enriched ??
                        0}
                    </strong>
                    /{screenerStatusQ.data.total_symbols} symbols
                  </span>
                )}
                <button
                  className="btn-ghost btn-sm min-h-[40px] sm:min-h-[34px] flex items-center gap-1.5"
                  onClick={() => screenerRefreshM.mutate()}
                  disabled={screenerRefreshM.isPending}
                  title="Refresh fundamentals from Screener.in — runs in background (~3–5 min)"
                >
                  <RefreshCw size={12} className={screenerRefreshM.isPending ? "animate-spin" : ""} aria-hidden />
                  Screener data
                </button>
              </div>
            </div>

            {analysisQ.isLoading
              ? <p className="text-sm text-muted">Analyzing portfolio…</p>
              : analysisQ.isError
              ? <p className="text-sm text-neg-strong dark:text-neg">Could not load analysis.</p>
              : data && (
              <>
                {/* Overview KPIs */}
                <div className="grid gap-3 grid-cols-2 md:grid-cols-4">
                  <div className="glass-well p-3 flex items-center gap-3">
                    <ScoreRing
                      value={data.holdings_count}
                      max={Math.max(1, data.target_holdings)}
                      size={44}
                      strokeWidth={4}
                      displayValue={`${data.holdings_count}/${data.target_holdings}`}
                      tone="brand"
                      ariaLabel="Holdings / Target"
                    />
                    <div className="min-w-0">
                      <div className="kpi-label truncate">Holdings / Target</div>
                      <div className="text-[11px] text-muted tabular-nums mt-0.5">
                        {Math.round((data.holdings_count / Math.max(1, data.target_holdings)) * 100)}% of target
                      </div>
                    </div>
                  </div>
                  <div className="glass-well p-3 flex items-center gap-3">
                    <ScoreRing
                      value={data.portfolio_conviction}
                      size={44}
                      strokeWidth={4}
                      ariaLabel="Avg Conviction"
                    />
                    <div className="min-w-0">
                      <div className="kpi-label truncate">Avg Conviction</div>
                      <div className="text-[11px] text-muted mt-0.5">out of 100</div>
                    </div>
                  </div>
                  <div className="glass-well p-3 flex items-center gap-3">
                    <ScoreRing
                      value={data.portfolio_growth_visibility}
                      size={44}
                      strokeWidth={4}
                      ariaLabel="Growth Visibility"
                    />
                    <div className="min-w-0">
                      <div className="kpi-label truncate">Growth Visibility</div>
                      <div className="text-[11px] text-muted mt-0.5">out of 100</div>
                    </div>
                  </div>
                  <div className="glass-well p-3 flex items-center gap-3">
                    <ScoreRing
                      value={data.portfolio_thesis_health}
                      size={44}
                      strokeWidth={4}
                      ariaLabel="Thesis Health"
                    />
                    <div className="min-w-0">
                      <div className="kpi-label truncate">Thesis Health</div>
                      <div className="text-[11px] text-muted mt-0.5">out of 100</div>
                    </div>
                  </div>
                </div>

                <ExitWatchCard />

                {/* Warnings */}
                {data.warnings.length > 0 && (
                  <ul className="text-xs text-warn-strong dark:text-amber-400 list-disc pl-4 space-y-0.5">
                    {data.warnings.map((w, i) => <li key={i}>{w}</li>)}
                  </ul>
                )}

                {/* New transitions alert */}
                {data.new_transitions.length > 0 && (
                  <div className="glass-well border-brand/30 p-3.5">
                    <div className="text-xs font-semibold text-brand mb-2">
                      {data.new_transitions.length} new state transition{data.new_transitions.length > 1 ? "s" : ""} detected
                    </div>
                    <TransitionsTimeline transitions={data.new_transitions} />
                  </div>
                )}

                {/* Tabs — Apple iOS 26 Expanding Liquid Glass Droplet */}
                <SegmentedControl
                  value={activeTab}
                  onChange={setActiveTab}
                  options={tabs.map((t) => ({ value: t.id, label: t.label }))}
                  size="sm"
                  aria-label="Portfolio intelligence views"
                />

                {/* Rankings tab */}
                {activeTab === "rankings" && (
                  <div className="space-y-3">
                    <div className="card-data overflow-hidden">
                      <div className="overflow-x-auto overflow-y-auto max-h-[560px]">
                        <table className="w-full text-left min-w-[820px]">
                          <thead className="sticky top-0 z-10 bg-table-sticky shadow-sticky">
                            <tr className="text-[11px] sm:text-[10px] uppercase tracking-wide text-muted border-b border-line">
                              <th className="py-2.5 px-2.5 whitespace-nowrap bg-table-sticky">#</th>
                              <th className="py-2.5 px-2.5 whitespace-nowrap sticky left-0 z-20 bg-table-sticky border-r border-line/60">Symbol · Weight</th>
                              <th className="py-2.5 px-2 whitespace-nowrap bg-table-sticky"><span className="flex items-center gap-1">Conviction <ConvictionInfo /></span></th>
                              <th className="py-2.5 px-2 whitespace-nowrap bg-table-sticky"><span className="flex items-center gap-1">Growth Vis. <GrowthVisibilityInfo /></span></th>
                              <th className="py-2.5 px-2 whitespace-nowrap bg-table-sticky"><span className="flex items-center gap-1">MPS <MpsInfo /></span></th>
                              <th className="py-2.5 px-2 whitespace-nowrap bg-table-sticky"><span className="flex items-center gap-1">NMS-MB <NmsInfo /></span></th>
                              <th className="py-2.5 px-2 whitespace-nowrap bg-table-sticky"><span className="flex items-center gap-1">Thesis <ThesisHealthInfo /></span></th>
                              <th className="py-2.5 px-2 whitespace-nowrap bg-table-sticky"><span className="flex items-center gap-1">Rec <CapitalAllocationInfo /></span></th>
                              <th className="py-2.5 px-2 pr-6 sm:pr-2.5 whitespace-nowrap bg-table-sticky">Conf</th>
                            </tr>
                          </thead>
                          <tbody>
                            {data.holdings.map((h, i) => {
                              const prevTier = i > 0 ? data.holdings[i - 1].allocation_tier : null;
                              const showDivider = h.allocation_tier != null && prevTier != null && h.allocation_tier !== prevTier;
                              const tierLabels: Record<number, { label: string; desc: string; color: string }> = {
                                1: { label: "Tier 1 — Priority", desc: "40% pool · highest conviction", color: "text-pos-strong dark:text-pos" },
                                2: { label: "Tier 2 — Core",     desc: "35% pool",                       color: "text-brand" },
                                3: { label: "Tier 3 — Watch",    desc: "25% pool · monitor or reduce",   color: "text-muted" },
                              };
                              const tierInfo = h.allocation_tier != null ? tierLabels[h.allocation_tier] : null;
                              return (
                                <Fragment key={h.symbol}>
                                  {showDivider && tierInfo && (
                                    <tr className="border-b border-line/70 bg-subtle/40">
                                      <td colSpan={9} className="py-2 px-3">
                                        <div className="flex items-center gap-2">
                                          <span className={clsx("text-[11px] sm:text-[10px] font-semibold uppercase tracking-wide", tierInfo.color)}>{tierInfo.label}</span>
                                          <span className="text-[11px] sm:text-[10px] text-muted">{tierInfo.desc}</span>
                                        </div>
                                      </td>
                                    </tr>
                                  )}
                                  <HoldingRow h={h} rank={i + 1} onSelect={() => setSelected(h)} />
                                </Fragment>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                    <p className="text-[11px] text-muted">Click any row for full score breakdown. Sorted by Capital Allocation score. {ADVISORY_NOTE}</p>
                    <div className="mt-4">
                      <PositionRangeCard
                        accounts="all"
                        onSelectSymbol={(sym) => setDeepDiveSymbol(sym)}
                      />
                    </div>
                  </div>
                )}

                {/* Next ₹1 tab */}
                {activeTab === "next-rupee" && (
                  <div className="space-y-3">
                    {/* Header */}
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <div className="flex items-center gap-2 text-sm font-semibold text-fg">
                          <Zap size={14} className="text-warn-strong dark:text-amber-400" />
                          Where should your next ₹1 go?
                          <CapitalAllocationInfo />
                        </div>
                        <p className="text-[11px] text-muted mt-0.5">
                          Ranked by Capital Allocation Score — conviction × growth × position sizing vs target.
                        </p>
                      </div>
                    </div>

                    {/* Priority cards */}
                    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                      {data.next_rupee_queue.slice(0, 7).map((q) => (
                        <NextRupeeCard key={String(q.symbol)} q={q as Record<string, unknown>} rank={q.rank as number} />
                      ))}
                    </div>

                    {data.next_rupee_queue.length === 0 && (
                      <div className="glass-well flex flex-col items-center gap-2 py-8 text-center">
                        <Target size={24} className="text-muted/50" />
                        <p className="text-sm text-muted">No queue data — refresh analysis.</p>
                      </div>
                    )}
                  </div>
                )}

                {/* Transitions tab */}
                {activeTab === "transitions" && (
                  <div className="space-y-4">
                    {/* Header */}
                    <div>
                      <div className="text-sm font-semibold text-fg flex items-center gap-2">
                        <Activity size={14} className="text-brand" />
                        State Transitions
                      </div>
                      <p className="text-[11px] text-muted mt-0.5">
                        Recorded every time a holding's recommendation changes. Upgrades
                        <span className="inline-flex items-center mx-1 text-pos-strong dark:text-pos"><ArrowUpRight size={10} /></span>
                        green, downgrades
                        <span className="inline-flex items-center mx-1 text-neg-strong dark:text-neg"><ArrowDownRight size={10} /></span>
                        red. Builds automatically with each Analysis refresh.
                      </p>
                    </div>
                    <TransitionsTimeline transitions={data.recent_transitions} />
                    <DecisionHistoryTimeline />
                  </div>
                )}

                {/* Sectors tab */}
                {activeTab === "sectors" && (
                  <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                    {data.sector_overlap.map((s) => (
                      <div key={s.sector} className="glass-well p-3.5 flex flex-col gap-2.5">
                        <div className="flex items-start gap-3">
                          <ScoreRing
                            value={s.avg_capital_allocation}
                            size={46}
                            strokeWidth={4}
                            label="Alloc"
                            ariaLabel={`${s.sector} average allocation score`}
                          />
                          <div className="min-w-0 flex-1 space-y-1.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-semibold text-sm text-fg truncate">{s.sector}</span>
                              {s.flag && <span className="chip chip-warn">{s.flag}</span>}
                            </div>
                            <div className="text-[11px] text-muted tabular-nums">
                              {s.count} holding{s.count > 1 ? "s" : ""} ·{" "}
                              <strong className="text-fg">{fmtNum(s.weight_pct, 1)}%</strong>
                            </div>
                            <div
                              className="h-1.5 rounded-full overflow-hidden"
                              style={{ background: "var(--track-bg)" }}
                            >
                              <div
                                className="h-full rounded-full bg-brand"
                                style={{ width: `${Math.min(100, Math.max(0, s.weight_pct))}%` }}
                              />
                            </div>
                          </div>
                        </div>
                        <div className="flex flex-wrap gap-1.5 pt-1 border-t border-line/60">
                          {s.symbols.map((sym) => <span key={sym} className="chip chip-neutral">{sym}</span>)}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {/* Replace tab */}
                {activeTab === "replace" && (
                  <div className="space-y-3">
                    {/* Header */}
                    <div>
                      <div className="text-sm font-semibold text-fg flex items-center gap-2">
                        <AlertTriangle size={14} className="text-warn-strong dark:text-amber-400" />
                        Review for Replacement
                      </div>
                      <p className="text-[11px] text-muted mt-0.5">
                        Holdings below median conviction — shown only when portfolio is above target size.
                        No automatic action. You decide which to exit and what to replace with.
                      </p>
                    </div>

                    {data.replacement_queue.length === 0 ? (
                      <div className="glass-well flex flex-col items-center gap-2.5 py-8 text-center">
                        <CheckCircle2 size={24} className="text-pos-strong dark:text-pos" />
                        <p className="text-sm font-medium text-muted">Portfolio is at or below target size.</p>
                        <p className="text-xs text-muted/80">
                          No replacement candidates — your {data.holdings_count} holdings
                          {data.holdings_count <= data.target_holdings ? " fit within" : " exceed"} the {data.target_holdings}-holding target.
                        </p>
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        {data.replacement_queue.map((r) => {
                          const isWeak = (r.capital_allocation_score ?? 0) < 40;
                          const gapSeverity = (r.gap_to_median ?? 0) > 20 ? "high" : (r.gap_to_median ?? 0) > 10 ? "medium" : "low";
                          return (
                            <div
                              key={r.symbol}
                              className={clsx(
                                "glass-well p-3.5 flex flex-col gap-3",
                                isWeak ? "border-neg/25" : "border-warn/25",
                              )}
                            >
                              {/* Symbol + badges */}
                              <div className="flex items-center justify-between gap-2">
                                <div className="flex items-center gap-2 min-w-0">
                                  <div className={clsx(
                                    "w-6 h-6 rounded-full flex items-center justify-center shrink-0",
                                    isWeak
                                      ? "bg-neg/12 text-neg-strong dark:text-neg"
                                      : "bg-warn/12 text-warn-strong dark:text-amber-400",
                                  )}>
                                    <AlertTriangle size={12} />
                                  </div>
                                  <span className="font-semibold text-sm text-fg truncate">{r.symbol}</span>
                                </div>
                                {r.thesis_label && (
                                  <span className={clsx(thesisBadge(r.thesis_label), "shrink-0")}>
                                    {r.thesis_label}
                                  </span>
                                )}
                              </div>

                              {/* ScoreRing + gap to median */}
                              <div className="flex items-center gap-3.5">
                                <ScoreRing
                                  value={r.capital_allocation_score}
                                  size={48}
                                  strokeWidth={4.5}
                                  label="Alloc"
                                  tone="neg"
                                  ariaLabel={`${r.symbol} allocation score`}
                                />
                                <div className="min-w-0 flex-1 space-y-1.5">
                                  <div className="flex items-baseline justify-between gap-2">
                                    <span
                                      className={clsx(
                                        "font-semibold text-sm tabular-nums",
                                        gapSeverity === "high"
                                          ? "text-neg-strong dark:text-neg"
                                          : gapSeverity === "medium"
                                            ? "text-warn-strong dark:text-amber-400"
                                            : "text-muted",
                                      )}
                                    >
                                      −{fmtNum(r.gap_to_median, 0)} pts below median
                                    </span>
                                  </div>
                                  <div>
                                    <div className="flex items-center justify-between text-[10px] text-muted mb-1">
                                      <span>Distance from median</span>
                                      <span>
                                        {gapSeverity === "high"
                                          ? "Significant gap"
                                          : gapSeverity === "medium"
                                            ? "Moderate gap"
                                            : "Minor gap"}
                                      </span>
                                    </div>
                                    <div
                                      className="h-1.5 rounded-full overflow-hidden"
                                      style={{ background: "var(--track-bg)" }}
                                    >
                                      <div
                                        className={clsx("h-full rounded-full", gapSeverity === "high" ? "bg-neg" : "bg-warn")}
                                        style={{ width: `${Math.min(100, (r.gap_to_median ?? 0) * 2.5)}%` }}
                                      />
                                    </div>
                                  </div>
                                </div>
                              </div>

                              {/* Weight + note */}
                              <div className="flex items-center justify-between gap-2 text-[11px] text-muted pt-2 border-t border-line">
                                <span className="tabular-nums shrink-0">
                                  Weight: <strong className="text-fg">{fmtNum(r.weight_pct, 1)}%</strong>
                                </span>
                                {r.note && (
                                  <span className="text-right truncate" title={r.note}>
                                    {r.note}
                                  </span>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </article>

      <StockDeepDiveModal
        symbol={deepDiveSymbol ?? ""}
        open={deepDiveSymbol != null}
        onClose={() => setDeepDiveSymbol(null)}
      />
    </>
  );
}
