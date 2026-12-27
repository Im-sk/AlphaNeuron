import { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useState } from "react";
import clsx from "clsx";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { api } from "@/api/client";
import type {
  DeliveryMetric,
  HoldingDetail,
  WatchlistMetric,
} from "@/types/api";
import { fmtInr, fmtNum, fmtPct, signClass } from "@/lib/format";
import {
  evaluateBreakoutContinuation,
  evaluateNear52WeekHigh,
  evaluateOverextended,
} from "@/lib/decisionSignal";
import { LifecycleScatter } from "@/components/LifecycleScatter";
import { RelativeStrengthHeatmap } from "@/components/RelativeStrengthHeatmap";
import { NoteEditorModal } from "@/components/NoteEditorModal";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";
import { FundScorePopover } from "@/components/FundScorePopover";
import { WatchlistHealthCard } from "@/components/WatchlistHealthCard";
import {
  TrendScorePopover,
  DecisionSignalPopover,
  UpsidePopover,
  MomentumScorePopover,
} from "@/components/KpiPopover";
import {
  InfoButton,
  InfoBands,
  InfoDivider,
  InfoSection,
  InfoRow,
} from "@/components/InfoButton";

// Lazy-loaded — pulls in lightweight-charts (~80kb) only when the user opens
// the detailed chart popup for the first time.
const DetailedStockChartModal = lazy(() =>
  import("@/components/DetailedStockChartModal").then((m) => ({
    default: m.DetailedStockChartModal,
  })),
);
import {
  computeShortScores,
  computeTrendScores,
  computeUpsidePotential,
  SHORT_MODE_DESCRIPTION,
  TREND_SCORE_DESCRIPTION,
  UPSIDE_DESCRIPTION,
  upsideLabelClass,
  type ShortModeBreakdown,
  type TrendScoreBreakdown,
  type UpsidePotentialResult,
} from "@/lib/momentumModes";
import {
  useWatchlistStore,
  type WatchlistSortKey,
} from "@/stores/watchlistStore";
import { dayMovementFromDelta, dayMovementRowClass } from "@/lib/dayMovement";
import { useMediaQuery } from "@/lib/useMediaQuery";
import {
  WatchlistCardList,
  type WatchlistCardRow,
} from "@/components/WatchlistCardList";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

const LEGACY_STORAGE_KEY = "custom_watchlist_v1";
const TABLE_VIEW_KEY = "watchlist-table-view";

function normalizeSymbol(raw: string): string {
  return raw.trim().toUpperCase();
}

function Sparkline({
  points,
  className,
}: {
  points: number[];
  className?: string;
}) {
  if (points.length < 2) {
    return <div className={className}>—</div>;
  }
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const width = 180;
  const height = 44;
  const path = points
    .map((p, i) => {
      const x = (i / (points.length - 1)) * width;
      const y = height - ((p - min) / span) * height;
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  const up = points[points.length - 1] >= points[0];
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      className={className}
      role="img"
      aria-label="3 month trend"
    >
      <polyline
        points={path}
        fill="none"
        stroke={up ? "var(--pos)" : "var(--neg)"}
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function valForSort(
  itemSymbol: string,
  metric: WatchlistMetric | null,
  delivery: DeliveryMetric | null,
  key: WatchlistSortKey
): number | string {
  if (key === "symbol") return itemSymbol;
  if (key === "avg_delivery_1w" || key === "avg_delivery_1m") {
    const v = delivery?.[key];
    return typeof v === "number" ? v : Number.NEGATIVE_INFINITY;
  }
  // Frontend-computed sort keys — the caller routes these before this helper.
  if (key === "trend_score" || key === "upside_potential") return Number.NEGATIVE_INFINITY;
  if (key === "nms" || key === "egr_norm" || key === "frgs") {
    const v = metric?.[key];
    return typeof v === "number" ? v : Number.NEGATIVE_INFINITY;
  }
  const v = metric?.[key];
  return typeof v === "number" ? v : Number.NEGATIVE_INFINITY;
}

function fmtReturnPct(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "N/A";
  return fmtPct(v);
}

function classificationClass(label: string | null | undefined): string {
  if (label === "Strong Bullish") return "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300 border-emerald-500/30";
  if (label === "Bullish") return "bg-lime-500/15 text-lime-700 dark:text-lime-300 border-lime-500/30";
  if (label === "Neutral") return "bg-yellow-500/15 text-yellow-700 dark:text-yellow-300 border-yellow-500/30";
  if (label === "Weak") return "bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/30";
  if (label === "Bearish") return "bg-red-500/15 text-red-700 dark:text-red-300 border-red-500/30";
  return "bg-muted/10 text-muted border-line";
}

function deliveryStrengthClass(label: string | null | undefined): string {
  if (label === "Strong Accumulation") return "bg-emerald-700/20 text-emerald-700 dark:text-emerald-300 border-emerald-700/35";
  if (label === "Healthy Buying") return "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300 border-emerald-500/30";
  if (label === "Neutral") return "bg-yellow-500/15 text-yellow-700 dark:text-yellow-300 border-yellow-500/30";
  if (label === "Weak Participation") return "bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/30";
  if (label === "Speculative Activity") return "bg-red-500/15 text-red-700 dark:text-red-300 border-red-500/30";
  return "bg-muted/10 text-muted border-line";
}

function decisionSignal(
  m: WatchlistMetric | null,
  d: DeliveryMetric | null
): { label: string; tone: string; reason: string } {
  const momentum = m?.classification ?? "Unknown";
  const delivery = d?.ai_delivery_signal ?? "Neutral";
  const avgDelivery = d?.avg_delivery_1m ?? d?.avg_delivery_1w ?? null;
  const highDelivery = avgDelivery != null && avgDelivery >= 55;

  const br = evaluateBreakoutContinuation(m, momentum);
  if (br.kind === "buy") {
    return { label: br.label, tone: br.tone, reason: br.reason };
  }

  const nr = evaluateNear52WeekHigh(m, momentum);
  if (nr.kind === "buy") {
    return { label: nr.label, tone: nr.tone, reason: nr.reason };
  }

  const ox = evaluateOverextended(m, momentum);
  if (ox.kind === "over") {
    const tone =
      ox.severity === "extreme"
        ? "bg-amber-600/20 text-amber-800 dark:text-amber-200 border-amber-500/40"
        : "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30";
    return {
      label: "Over-Extended",
      tone,
      reason: ox.reason,
    };
  }

  // ── Distribution before bullish (delivery confirming weakness)
  if (delivery === "Distribution") {
    return {
      label: "Distribution Risk",
      tone: "bg-red-500/15 text-red-700 dark:text-red-300 border-red-500/30",
      reason: "Delivery is rising while price is weak, often a distribution warning.",
    };
  }

  // ── Bullish signals (only reached if NOT over-extended, NOT distributing)
  if (
    (momentum === "Strong Bullish" || momentum === "Bullish") &&
    (delivery === "Strong Breakout" || delivery === "Accumulation" || highDelivery)
  ) {
    return {
      label: "High Conviction",
      tone:
        "bg-emerald-600/15 text-emerald-700 dark:text-emerald-300 border-emerald-600/35",
      reason: "Momentum is positive and delivery supports accumulation.",
    };
  }
  if (momentum === "Strong Bullish" || momentum === "Bullish") {
    return {
      label: "Momentum Watch",
      tone: "bg-lime-500/15 text-lime-700 dark:text-lime-300 border-lime-500/30",
      reason: "Price momentum is positive, but delivery confirmation is limited.",
    };
  }
  if (delivery === "Accumulation" || highDelivery) {
    return {
      label: "Accumulation Watch",
      tone: "bg-brand/15 text-brand border-brand/25",
      reason: "Delivery suggests accumulation, but price momentum is not confirmed yet.",
    };
  }

  // ── Bearish / Weak momentum
  if (momentum === "Bearish" || momentum === "Weak") {
    return {
      label: "Avoid / Weak",
      tone: "bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/30",
      reason: "Momentum is weak; wait for a better structure.",
    };
  }
  return {
    label: "Neutral",
    tone: "bg-muted/10 text-muted border-line",
    reason: "No strong combined momentum-delivery edge.",
  };
}

/**
 * B5 — Enrich the base decision signal with the market-engine Phase and NMS band
 * ("Recognition · Accumulate"). Falls back to the base signal when Phase is unknown.
 */
function enrichSignalWithRerating(
  base: { label: string; tone: string; reason: string },
  m: WatchlistMetric | null
): { label: string; tone: string; reason: string } {
  const phase = m?.phase_label;
  if (!phase) return base;

  const l = base.label;
  let action: string;
  if (l === "High Conviction" || l === "Accumulation Watch" || /52|Breakout|Continuation/i.test(l)) {
    action = "Accumulate";
  } else if (l === "Momentum Watch") action = "Hold";
  else if (l === "Over-Extended") action = "Trim";
  else if (l === "Distribution Risk" || l === "Avoid / Weak") action = "Avoid";
  else action = "Watch";

  // Late-cycle phases cap the action: never "Accumulate" into Euphoric / Post-Mania.
  if ((phase === "Euphoric" || phase === "Post-Mania") && action === "Accumulate") action = "Hold";

  const extra = [`Phase: ${phase}`, m?.nms_band ? `NMS: ${m.nms_band}` : null]
    .filter(Boolean)
    .join(" · ");
  return { label: `${phase} · ${action}`, tone: base.tone, reason: `${base.reason} (${extra}; base signal: ${l})` };
}

function trendArrow(trend: string | null | undefined): string {
  if (trend === "increasing") return "↑";
  if (trend === "decreasing") return "↓";
  return "→";
}

function deliveryTooltip(d: DeliveryMetric | null): string {
  if (!d) return "Delivery data unavailable. It is fetched from NSE delivery archives when available.";
  return [
    `1W Delivery Avg: ${fmtPct(d.avg_delivery_1w)}`,
    `1M Delivery Avg: ${fmtPct(d.avg_delivery_1m)}`,
    `Trend: ${d.delivery_trend ?? "—"}`,
    `Strength: ${d.delivery_strength ?? "—"}`,
    `Signal: ${d.ai_delivery_signal ?? "—"}`,
  ].join("\n");
}

function fmtChangePp(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  const sign = value > 0 ? "+" : "";
  return `${sign}${fmtNum(value, 2)} pp`;
}

function fmtHoldingPct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return `${fmtNum(value, 2)}%`;
}

function momentumTooltip(m: WatchlistMetric | null): string {
  if (!m) return "Momentum data unavailable.";
  const promoterHint =
    m.promoter_change == null
      ? ""
      : Math.abs(m.promoter_change) <= 0.5
      ? " (stable)"
      : m.promoter_change > 0
      ? " (increasing)"
      : " (decreasing)";
  const quarterLine =
    m.institutional_quarter && m.institutional_previous_quarter
      ? `Quarter: ${m.institutional_quarter} vs ${m.institutional_previous_quarter}`
      : m.institutional_quarter
      ? `Quarter: ${m.institutional_quarter}`
      : "Quarter: —";
  return [
    `Final Score: ${m.momentum_score != null ? fmtNum(m.momentum_score, 1) : "—"}`,
    `Raw Composite: ${m.raw_momentum_score != null ? fmtNum(m.raw_momentum_score, 1) : "—"}`,
    `Previous Score: ${m.previous_momentum_score != null ? fmtNum(m.previous_momentum_score, 1) : "—"}`,
    `Confidence: ${m.momentum_confidence != null ? fmtPct(m.momentum_confidence * 100, 0) : "—"}`,
    "",
    "Composite weights: Price 35% · Institutional 40% · Delivery 15% · Trend/Volume 10%",
    "",
    "Institutional Accumulation",
    quarterLine,
    `Signal: ${m.institutional_signal ?? "—"}`,
    m.institutional_signal_tags && m.institutional_signal_tags.length
      ? `Tags: ${m.institutional_signal_tags.join(", ")}`
      : "Tags: —",
    `Institutional Score: ${m.institutional_score != null ? fmtNum(m.institutional_score, 1) : "—"}`,
    `Smoothed: ${m.institutional_smoothed_score != null ? fmtNum(m.institutional_smoothed_score, 1) : "—"}`,
    "",
    "Holdings — latest QoQ Δ + trailing 4Q",
    `FII: ${fmtHoldingPct(m.fii_holding)}  Δ ${fmtChangePp(m.fii_change)}  · 4Q ${fmtChangePp(
      m.fii_cumulative_4q,
    )}${m.fii_pos_streak ? ` · streak ${m.fii_pos_streak}Q` : ""}${
      m.fii_trend_direction ? ` · ${m.fii_trend_direction}` : ""
    }`,
    `DII: ${fmtHoldingPct(m.dii_holding)}  Δ ${fmtChangePp(m.dii_change)}  · 4Q ${fmtChangePp(
      m.dii_cumulative_4q,
    )}${m.dii_pos_streak ? ` · streak ${m.dii_pos_streak}Q` : ""}${
      m.dii_trend_direction ? ` · ${m.dii_trend_direction}` : ""
    }`,
    `Promoter: ${fmtHoldingPct(m.promoter_holding)}  Δ ${fmtChangePp(m.promoter_change)}  · 4Q ${fmtChangePp(
      m.promoter_cumulative_4q,
    )}${promoterHint}${m.promoter_trend_direction ? ` · ${m.promoter_trend_direction}` : ""}`,
    `Mutual Funds: ${fmtHoldingPct(m.mutual_fund_holding)}  Δ ${fmtChangePp(m.mutual_fund_change)}`,
    `Retail/Public: ${fmtHoldingPct(m.retail_holding)}  Δ ${fmtChangePp(m.retail_change)}  · 4Q ${fmtChangePp(
      m.retail_cumulative_4q,
    )}${m.retail_neg_streak ? ` · exit streak ${m.retail_neg_streak}Q` : ""}${
      m.retail_trend_direction ? ` · ${m.retail_trend_direction}` : ""
    }`,
    `Source: ${m.institutional_source ?? "—"}${
      m.institutional_confidence != null ? ` (${fmtPct(m.institutional_confidence * 100, 0)})` : ""
    }`,
    "",
    "Percentile Ranks",
    `1M Rank: ${m.rank_1m != null ? fmtNum(m.rank_1m, 1) : "—"}`,
    `3M Rank: ${m.rank_3m != null ? fmtNum(m.rank_3m, 1) : "—"}`,
    `6M Rank: ${m.rank_6m != null ? fmtNum(m.rank_6m, 1) : "—"}`,
    `1Y Rank: ${m.rank_1y != null ? fmtNum(m.rank_1y, 1) : "—"}`,
    `RVOL Rank: ${m.rank_rvol != null ? fmtNum(m.rank_rvol, 1) : "—"}`,
    `52W High Rank: ${m.rank_52w != null ? fmtNum(m.rank_52w, 1) : "—"}`,
    `EMA Rank: ${m.rank_ema != null ? fmtNum(m.rank_ema, 1) : "—"}`,
    "",
    "Raw Factors",
    `1M Return: ${fmtReturnPct(m.return_1m_pct)}`,
    `3M Return: ${fmtReturnPct(m.return_3m_pct)}`,
    `6M Return: ${fmtReturnPct(m.return_6m_pct)}`,
    `Relative Volume: ${m.relative_volume != null ? `${fmtNum(m.relative_volume, 2)}x` : "—"}`,
    `Distance from 52W High: ${m.distance_from_52w_high != null ? fmtPct(m.distance_from_52w_high * 100) : "—"}`,
    `EMA Alignment: ${m.ema_alignment != null ? fmtNum(m.ema_alignment, 1) : "—"}`,
    `Breakout Strength: ${m.breakout_strength != null ? fmtNum(m.breakout_strength, 1) : "—"}`,
    "",
    `Penalty Total: ${m.penalty_total != null ? fmtNum(m.penalty_total, 1) : "0"}`,
    `Penalties: ${m.penalties.length ? m.penalties.join(", ") : "None"}`,
    "",
    "Smoothing: previous score * 70% + new score * 30%",
  ].join("\n");
}

function trendScoreTooltip(
  m: WatchlistMetric | null,
  ts: TrendScoreBreakdown | null
): string {
  if (!ts || ts.score == null) return TREND_SCORE_DESCRIPTION;
  return [
    "Trend Score (pure-price 9-factor — no institutional, no delivery)",
    `Score: ${fmtNum(ts.score, 1)}  ·  ${ts.classification}`,
    "",
    "Percentile Ranks (universe-wide)",
    `1M: ${ts.factors.rank_1m != null ? fmtNum(ts.factors.rank_1m, 1) : "—"}`,
    `3M: ${ts.factors.rank_3m != null ? fmtNum(ts.factors.rank_3m, 1) : "—"}`,
    `6M: ${ts.factors.rank_6m != null ? fmtNum(ts.factors.rank_6m, 1) : "—"}`,
    `1Y: ${ts.factors.rank_1y != null ? fmtNum(ts.factors.rank_1y, 1) : "—"}`,
    `RVOL: ${ts.factors.rank_rvol != null ? fmtNum(ts.factors.rank_rvol, 1) : "—"}`,
    `52W High: ${ts.factors.rank_52w != null ? fmtNum(ts.factors.rank_52w, 1) : "—"}`,
    `EMA: ${ts.factors.rank_ema != null ? fmtNum(ts.factors.rank_ema, 1) : "—"}`,
    `Benchmark Rel.: ${ts.factors.rank_benchmark != null ? fmtNum(ts.factors.rank_benchmark, 1) : "—"}`,
    `Sector Rel.: ${ts.factors.rank_sector != null ? fmtNum(ts.factors.rank_sector, 1) : "—"}`,
    "",
    "Raw Returns",
    `1M: ${fmtReturnPct(m?.return_1m_pct)}  ·  3M: ${fmtReturnPct(m?.return_3m_pct)}`,
    `6M: ${fmtReturnPct(m?.return_6m_pct)}  ·  1Y: ${fmtReturnPct(m?.return_1y_pct)}`,
    `Distance from 52W High: ${m?.distance_from_52w_high != null ? fmtPct(m.distance_from_52w_high * 100) : "—"}`,
    "",
    "Weights: 1M·12% · 3M·22% · 6M·22% · 1Y·16% · RVOL·5% · 52W·5% · EMA·5% · Bench·8% · Sector·5%",
    "",
    "This is the original pure-price formula — no institutional or delivery channels.",
    "Compare against the composite Momentum score on this same row.",
  ].join("\n");
}

const FUND_SCORE_DESCRIPTION =
  "Fundamental Score (0–100): price-free business health. Quality 35% (ROE/ROCE/OPM/D·E) · Governance 22% (promoter trend + pledge level + pledge change) · Growth 18% · Valuation 15% · Business Delivery 10% (1Y sector-relative return — penalises value traps). Sector-relative percentile ranks; universe fallback when fewer than 5 sector peers. See wiki §12.12.";

function fmtPillar0to100(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return fmtNum(v, 0);
}

function stockScoreBandLabel(score: number | null | undefined): string {
  if (score === null || score === undefined || Number.isNaN(score)) return "No Data";
  if (score >= 72) return "Strong";
  if (score >= 56) return "Good";
  if (score >= 40) return "Fair";
  return "Weak";
}

function stockScorePillClass(label: string): string {
  if (label === "Strong")
    return "bg-emerald-600/15 text-emerald-700 dark:text-emerald-300 border-emerald-600/35";
  if (label === "Good")
    return "bg-lime-500/15 text-lime-700 dark:text-lime-300 border-lime-500/30";
  if (label === "Fair")
    return "bg-yellow-500/15 text-yellow-700 dark:text-yellow-300 border-yellow-500/30";
  if (label === "Weak")
    return "bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/30";
  return "bg-muted/10 text-muted border-line";
}

function stockScoreNumClass(score: number | null | undefined): string {
  if (score === null || score === undefined || Number.isNaN(score)) return "text-fg/80";
  if (score >= 60) return "num-pos";
  if (score >= 42) return "text-fg/80";
  return "text-warn";
}

function fundamentalScoreTooltip(m: WatchlistMetric | null): string {
  if (!m) return FUND_SCORE_DESCRIPTION;
  const s = m.fundamental_score;
  if (s == null || Number.isNaN(s)) {
    return [
      FUND_SCORE_DESCRIPTION,
      "",
      "No composite score — missing fundamentals and/or momentum rows needed for the ranking pool.",
    ].join("\n");
  }
  return [
    "Fundamental Score (0–100) — price-free business health",
    `Composite: ${fmtNum(s, 1)}  ·  ${stockScoreBandLabel(s)}`,
    "",
    "Pillar channels (each 0–100 before weighting)",
    `Quality (35%): ${fmtPillar0to100(m.quality_score)}`,
    `Governance+pledge (22%): ${fmtPillar0to100(m.governance_score)}`,
    `Growth (18%): ${fmtPillar0to100(m.growth_score)}`,
    `Valuation (15%): ${fmtPillar0to100(m.valuation_score)}`,
    `Business Delivery (10%): ${fmtPillar0to100(m.delivery_score)}`,
    "",
    "Governance = promoter 4Q trend (50%) + pledge level inverted (30%) + pledge change penalty (20%).",
    "Business Delivery = 1Y actual return sector-relative rank (penalises value traps).",
    "Channels with missing data are dropped when forming the composite.",
  ].join("\n");
}

function shortModeTooltip(
  m: WatchlistMetric | null,
  sb: ShortModeBreakdown | null
): string {
  if (!sb || sb.score == null) {
    return SHORT_MODE_DESCRIPTION;
  }
  return [
    "Short Mode (breakout-tilted, frontend-only re-weighting)",
    `Final Score: ${fmtNum(sb.score, 1)}  ·  ${sb.classification}`,
    "",
    "Channels (composite Price 45% / Inst 25% / Delivery 15% / Trend 15%)",
    `Price (1W 20% · 1M 35% · 3M 25% · RVOL 10% · Breakout 5% · 52W 5%): ${
      sb.channels.price != null ? fmtNum(sb.channels.price, 1) : "—"
    }`,
    `Institutional (smoothed): ${
      sb.channels.institutional != null ? fmtNum(sb.channels.institutional, 1) : "—"
    }`,
    `Delivery: ${sb.channels.delivery != null ? fmtNum(sb.channels.delivery, 1) : "—"}`,
    `Trend / Volume: ${sb.channels.trendVolume != null ? fmtNum(sb.channels.trendVolume, 1) : "—"}`,
    "",
    "Raw Inputs",
    `1W Return: ${fmtReturnPct(m?.return_1w_pct)}`,
    `1M Return: ${fmtReturnPct(m?.return_1m_pct)}`,
    `3M Return: ${fmtReturnPct(m?.return_3m_pct)}`,
    `RVOL: ${m?.relative_volume != null ? `${fmtNum(m.relative_volume, 2)}x` : "—"}`,
    `Breakout Strength: ${m?.breakout_strength != null ? fmtNum(m.breakout_strength, 2) : "—"}`,
    "",
    `Balanced score (canonical, persisted): ${
      m?.momentum_score != null ? fmtNum(m.momentum_score, 1) : "—"
    }`,
    "",
    "Note: re-ranks within the visible filtered universe.",
  ].join("\n");
}

export function CustomWatchlistPanel({ holdings }: { holdings: HoldingDetail[] }) {
  const {
    items,
    activeListId,
    setActiveListId,
    sortKey,
    sortDir,
    filter,
    addItem: addWatchlistItem,
    removeItem,
    setItems,
    updateNote,
    moveItem,
    setSort,
    setFilter,
    momentumMode,
    setMomentumMode,
  } = useWatchlistStore();
  const qc = useQueryClient();
  // <768px → card list; md+ keeps the wide table. Conditional mount (not CSS
  // hide) so only one heavy tree / set of popovers exists at a time.
  const isMdUp = useMediaQuery("(min-width: 768px)", true);
  const [symbolInput, setSymbolInput] = useState("");
  const [noteInput, setNoteInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [editingNote, setEditingNote] = useState<string | null>(null);
  const [editingNoteValue, setEditingNoteValue] = useState("");
  const [noteAnchor, setNoteAnchor] = useState<HTMLElement | null>(null);
  const [deepDiveSymbol, setDeepDiveSymbol] = useState<string | null>(null);
  const [chartSymbol, setChartSymbol] = useState<string | null>(null);
  const [chartAnchor, setChartAnchor] = useState<HTMLElement | null>(null);
  const [suggestionsOpen, setSuggestionsOpen] = useState(false);
  const [legacyHydrated, setLegacyHydrated] = useState(false);
  const [editingListId, setEditingListId] = useState<number | null>(null);
  const [editListNameDraft, setEditListNameDraft] = useState("");
  // Compact view (default) shows the core tracking columns; Full shows every column.
  const [full, setFull] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(TABLE_VIEW_KEY) === "full";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    try {
      window.localStorage.setItem(TABLE_VIEW_KEY, full ? "full" : "compact");
    } catch {
      // ignore storage failures
    }
  }, [full]);

  const listsQ = useQuery({
    queryKey: ["watchlist-lists"],
    queryFn: api.watchlistLists,
    staleTime: 60_000,
  });

  useEffect(() => {
    const lists = listsQ.data;
    if (!lists?.length) return;
    if (activeListId == null || !lists.some((l) => l.id === activeListId)) {
      setActiveListId(lists[0].id);
    }
  }, [listsQ.data, activeListId, setActiveListId]);

  useLayoutEffect(() => {
    if (activeListId == null) return;
    setItems([], "local");
  }, [activeListId, setItems]);

  useEffect(() => {
    if (activeListId == null) return;
    void qc.invalidateQueries({ queryKey: ["watchlist-metrics"] });
    void qc.invalidateQueries({ queryKey: ["watchlist-delivery"] });
  }, [activeListId, qc]);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(LEGACY_STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw) as { symbol?: string; note?: string }[];
      if (!Array.isArray(parsed)) return;
      for (const x of parsed) {
        addWatchlistItem({
          symbol: normalizeSymbol(x?.symbol ?? ""),
          note: typeof x?.note === "string" ? x.note : "",
        });
      }
    } catch {
      // ignore localStorage parse failures
    } finally {
      setLegacyHydrated(true);
    }
  }, [addWatchlistItem]);

  useEffect(() => {
    if (!legacyHydrated) return;
    try {
      // Keep a simple array backup as well as Zustand's persisted store so the
      // watchlist survives future store-shape migrations.
      window.localStorage.setItem(LEGACY_STORAGE_KEY, JSON.stringify(items));
    } catch {
      // ignore quota / private mode
    }
  }, [items, legacyHydrated]);

  const watchlistQ = useQuery({
    queryKey: ["watchlist-items", activeListId],
    queryFn: () => api.watchlist(activeListId!),
    enabled: activeListId != null,
    staleTime: 30_000,
  });

  useEffect(() => {
    if (activeListId == null) return;
    // Until this list's fetch settles, keep UI cleared (useLayoutEffect) — do not
    // treat "empty server" as a signal to upload local items (that would clone
    // the previous list into a new empty list).
    if (watchlistQ.data === undefined) return;
    setItems(
      watchlistQ.data.map((x) => ({
        symbol: x.symbol,
        companyName: x.company_name,
        note: x.note ?? undefined,
      })),
      "backend"
    );
  }, [watchlistQ.data, setItems, activeListId]);

  const addM = useMutation({
    mutationFn: api.addWatchlistItem,
    onSuccess: (_data, variables) => {
      void qc.invalidateQueries({
        queryKey: ["watchlist-items", variables.listId ?? activeListId],
      });
    },
  });
  const removeM = useMutation({
    mutationFn: ({
      symbol,
      listId,
    }: {
      symbol: string;
      listId: number | null | undefined;
    }) => api.removeWatchlistItem(symbol, listId ?? undefined),
    onSuccess: (_data, variables) => {
      void qc.invalidateQueries({
        queryKey: ["watchlist-items", variables.listId ?? activeListId],
      });
    },
  });
  const noteM = useMutation({
    mutationFn: ({
      symbol,
      note,
      listId,
    }: {
      symbol: string;
      note: string | null;
      listId: number;
    }) => api.updateWatchlistNote(symbol, note, listId),
    onSuccess: (_data, variables) => {
      void qc.invalidateQueries({
        queryKey: ["watchlist-items", variables.listId],
      });
    },
  });
  const reorderM = useMutation({
    mutationFn: ({
      listId,
      symbols,
    }: {
      listId: number;
      symbols: string[];
    }) => api.reorderWatchlist(listId, symbols),
    onSuccess: (_data, variables) => {
      void qc.invalidateQueries({
        queryKey: ["watchlist-items", variables.listId],
      });
    },
  });

  const createListM = useMutation({
    mutationFn: (name: string) => api.createWatchlistList(name),
    onSuccess: (row) => {
      void qc.invalidateQueries({ queryKey: ["watchlist-lists"] });
      setActiveListId(row.id);
      void qc.invalidateQueries({ queryKey: ["watchlist-items", row.id] });
    },
  });

  const renameListM = useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      api.renameWatchlistList(id, name),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["watchlist-lists"] });
    },
  });

  const deleteListM = useMutation({
    mutationFn: (id: number) => api.deleteWatchlistList(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["watchlist-lists"] });
      void qc.invalidateQueries({ queryKey: ["watchlist-items"] });
    },
  });

  const quickAddCandidates = useMemo(() => {
    const existing = new Set(items.map((x) => x.symbol));
    return holdings
      .map((h) => h.symbol.toUpperCase())
      .filter((sym) => !existing.has(sym))
      .slice(0, 10);
  }, [holdings, items]);

  const symbols = useMemo(() => items.map((x) => x.symbol), [items]);
  const symbolsKey = symbols.join(",");
  const searchQuery = symbolInput.trim();

  const metricsQ = useWatchlistMetrics(["watchlist-metrics", activeListId ?? 0, symbolsKey], symbols, {
    enabled: symbols.length > 0 && activeListId != null,
    refetchInterval: 60_000,
    // Keep the previous result visible while a new batch-fetch runs (e.g. after
    // adding a symbol). Without this, every existing row would blank out while
    // the API re-fetches ALL symbols, causing the visible "whole table goes N/A"
    // lag on each add.  The new symbol shows N/A until its first fetch completes;
    // all existing rows continue to display their last-known values.
    placeholderData: keepPreviousData,
  });

  const deliveryQ = useQuery({
    queryKey: ["watchlist-delivery", activeListId ?? 0, symbolsKey],
    queryFn: () => api.deliveryMetrics(symbols),
    enabled: symbols.length > 0 && activeListId != null,
    refetchInterval: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  const suggestionsQ = useQuery({
    queryKey: ["symbol-search", searchQuery],
    queryFn: () => api.symbolSearch(searchQuery, 8),
    enabled: suggestionsOpen && searchQuery.length >= 2,
    staleTime: 5 * 60 * 1000,
  });

  const metricsBySymbol = useMemo(() => {
    const map = new Map<string, WatchlistMetric>();
    for (const m of metricsQ.data ?? []) {
      map.set(m.symbol.toUpperCase(), m);
    }
    return map;
  }, [metricsQ.data]);

  /** Sector map from holdings for RS heatmap grouping (WatchlistMetric has no sector). */
  const sectorBySymbol = useMemo(() => {
    const map: Record<string, string> = {};
    for (const h of holdings) {
      if (h.sector) map[h.symbol.toUpperCase()] = h.sector;
    }
    return map;
  }, [holdings]);

  const deliveryBySymbol = useMemo(() => {
    const map = new Map<string, DeliveryMetric>();
    for (const d of deliveryQ.data ?? []) {
      map.set(d.symbol.toUpperCase(), d);
    }
    return map;
  }, [deliveryQ.data]);

  const rows = useMemo(() => {
    const q = filter.trim().toUpperCase();
    const merged = items
      .map((item) => ({
        ...item,
        metric: metricsBySymbol.get(item.symbol) ?? null,
        delivery: deliveryBySymbol.get(item.symbol) ?? null,
      }))
      .filter((row) => {
        if (!q) return true;
        return (
          row.symbol.includes(q) ||
          (row.metric?.display_name ?? "").toUpperCase().includes(q) ||
          (row.note ?? "").toUpperCase().includes(q)
        );
      });
    // Short-mode scores are computed against the *visible* universe (after the
    // text filter) so percentile ranks reflect the user's actual table view.
    const shortScores: Map<string, ShortModeBreakdown> =
      momentumMode === "short" ? computeShortScores(merged) : new Map();
    // Trend Scores — pure-price 9-factor; always computed.
    const trendScores: Map<string, TrendScoreBreakdown> = computeTrendScores(merged);
    // Upside Potential — research-informed remaining-opportunity score.
    const upsideScores: Map<string, UpsidePotentialResult> = computeUpsidePotential(merged);
    merged.sort((a, b) => {
      let av: number | string;
      let bv: number | string;
      if (sortKey === "momentum_score" && momentumMode === "short") {
        av = shortScores.get(a.symbol)?.score ?? Number.NEGATIVE_INFINITY;
        bv = shortScores.get(b.symbol)?.score ?? Number.NEGATIVE_INFINITY;
      } else if (sortKey === "trend_score") {
        av = trendScores.get(a.symbol)?.score ?? Number.NEGATIVE_INFINITY;
        bv = trendScores.get(b.symbol)?.score ?? Number.NEGATIVE_INFINITY;
      } else if (sortKey === "upside_potential") {
        av = upsideScores.get(a.symbol)?.score ?? Number.NEGATIVE_INFINITY;
        bv = upsideScores.get(b.symbol)?.score ?? Number.NEGATIVE_INFINITY;
      } else {
        av = valForSort(a.symbol, a.metric, a.delivery, sortKey);
        bv = valForSort(b.symbol, b.metric, b.delivery, sortKey);
      }
      let cmp = 0;
      if (typeof av === "string" && typeof bv === "string") {
        cmp = av.localeCompare(bv);
      } else {
        cmp = Number(av) - Number(bv);
      }
      return sortDir === "asc" ? cmp : -cmp;
    });
    return merged.map((row) => ({
      ...row,
      shortScore: shortScores.get(row.symbol) ?? null,
      trendScore: trendScores.get(row.symbol) ?? null,
      upside: upsideScores.get(row.symbol) ?? null,
    }));
  }, [items, metricsBySymbol, deliveryBySymbol, sortKey, sortDir, filter, momentumMode]);

  function toggleSort(key: WatchlistSortKey) {
    setSort(key);
  }

  function addItem(symbolRaw: string, noteRaw = "") {
    if (activeListId == null) {
      setError("Loading watchlists…");
      return;
    }
    const symbol = normalizeSymbol(symbolRaw);
    const note = noteRaw.trim();
    if (!symbol) {
      setError("Enter a symbol (for example: INFY, TCS, HDFCBANK).");
      return;
    }
    if (!/^[A-Z0-9._&-]+$/.test(symbol)) {
      setError(
        "Symbol can only include letters, numbers, ., _, &, and - (e.g. GVT&D, HDFCBANK)."
      );
      return;
    }
    if (items.some((x) => x.symbol === symbol)) {
      setError(`${symbol} is already in this watchlist.`);
      return;
    }
    const companyName = suggestionsQ.data?.find((x) => x.symbol === symbol)?.name ?? null;
    addWatchlistItem({ symbol, companyName, note: note || undefined });
    addM.mutate({
      symbol,
      companyName,
      note: note || null,
      listId: activeListId,
    });
    setSymbolInput("");
    setNoteInput("");
    setError(null);
  }

  function removePersisted(symbol: string) {
    if (activeListId == null) return;
    removeItem(symbol);
    removeM.mutate({ symbol, listId: activeListId });
  }

  function movePersisted(symbol: string, dir: -1 | 1) {
    if (activeListId == null) return;
    const current = items.map((x) => x.symbol);
    const idx = current.indexOf(symbol);
    const nextIdx = idx + dir;
    if (idx < 0 || nextIdx < 0 || nextIdx >= current.length) return;
    const next = [...current];
    const [moved] = next.splice(idx, 1);
    next.splice(nextIdx, 0, moved);
    moveItem(symbol, dir);
    reorderM.mutate({ listId: activeListId, symbols: next });
  }

  function startEditNote(symbol: string, note: string | undefined, anchor?: HTMLElement | null) {
    setEditingNote(symbol);
    setEditingNoteValue(note ?? "");
    setNoteAnchor(anchor ?? null);
  }

  function closeNoteEditor() {
    setEditingNote(null);
    setEditingNoteValue("");
    setNoteAnchor(null);
  }

  function saveNote(symbol: string, valueOverride?: string) {
    if (activeListId == null) return;
    const value = (valueOverride ?? editingNoteValue).trim();
    updateNote(symbol, value || null);
    noteM.mutate({ symbol, note: value || null, listId: activeListId });
    closeNoteEditor();
  }

  return (
    <div className="card-data w-full min-w-0 overflow-hidden">
      <div className="px-4 py-3 border-b border-line">
        <div className="kpi-label">My watchlist</div>
        <p className="text-xs text-muted mt-1">
          Track symbols independent of holdings. Includes momentum ranking and
          3M trend sparkline. Lists and symbols are saved in your database.
        </p>
      </div>

      <div className="px-4 py-3 border-b border-line">
        <WatchlistHealthCard listId={activeListId} scope="watchlist" embedded />
      </div>

      <div className="p-4 border-b border-line space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          {editingListId != null ? (
            <div className="inline-flex items-center gap-1.5 glass-island rounded-full px-3 py-1">
              <span className="text-[11px] text-muted">Rename:</span>
              <input
                autoFocus
                value={editListNameDraft}
                onChange={(e) => setEditListNameDraft(e.target.value)}
                onBlur={() => {
                  const list = (listsQ.data ?? []).find((l) => l.id === editingListId);
                  const name = editListNameDraft.trim();
                  if (list && name.length > 0 && name !== list.name) {
                    renameListM.mutate({ id: list.id, name });
                  }
                  setEditingListId(null);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    (e.target as HTMLInputElement).blur();
                  }
                  if (e.key === "Escape") {
                    setEditingListId(null);
                  }
                }}
                className="min-w-[8rem] max-w-[14rem] rounded-full border border-line bg-card px-2.5 py-0.5 text-xs text-fg focus:outline-none focus:border-brand"
                aria-label="Rename watchlist"
              />
            </div>
          ) : (listsQ.data ?? []).length > 0 ? (
            <SegmentedControl<string>
              value={activeListId != null ? String(activeListId) : null}
              onChange={(val) => setActiveListId(Number(val))}
              size="sm"
              aria-label="Watchlist lists"
              options={(listsQ.data ?? []).map(
                (list): SegmentedOption<string> => ({
                  value: String(list.id),
                  label: list.name,
                  title: "Double-click to rename",
                  onDoubleClick: () => {
                    setEditingListId(list.id);
                    setEditListNameDraft(list.name);
                  },
                })
              )}
            />
          ) : null}
          <button
            type="button"
            disabled={createListM.isPending || listsQ.isLoading}
            onClick={() => {
              const n = (listsQ.data?.length ?? 0) + 1;
              createListM.mutate(`List ${n}`);
            }}
            className="inline-flex items-center gap-1 rounded-full border border-line px-3 py-1.5 sm:py-1 text-xs font-medium text-muted hover:bg-hover hover:text-fg disabled:opacity-50 transition-colors"
          >
            <Plus size={12} aria-hidden />
            Add list
          </button>
          {(listsQ.data?.length ?? 0) > 1 && activeListId != null ? (
            <button
              type="button"
              disabled={deleteListM.isPending}
              onClick={() => {
                if (
                  !window.confirm(
                    "Delete this watchlist and all symbols in it? This cannot be undone."
                  )
                ) {
                  return;
                }
                deleteListM.mutate(activeListId);
              }}
              className="inline-flex items-center gap-1 rounded-full border border-line px-3 py-1.5 sm:py-1 text-xs font-medium text-neg-strong dark:text-neg hover:bg-hover disabled:opacity-50 transition-colors"
            >
              <Trash2 size={12} aria-hidden />
              Delete list
            </button>
          ) : null}
        </div>

        <form
          className="grid grid-cols-1 gap-2 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_auto_minmax(180px,0.7fr)]"
          onSubmit={(e) => {
            e.preventDefault();
            addItem(symbolInput, noteInput);
          }}
        >
          <div className="relative">
            <div className="relative">
              <Search
                size={14}
                className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted"
              />
              <input
                value={symbolInput}
                onChange={(e) => {
                  setSymbolInput(e.target.value);
                  setSuggestionsOpen(true);
                  if (error) setError(null);
                }}
                onFocus={() => setSuggestionsOpen(true)}
                onBlur={() => window.setTimeout(() => setSuggestionsOpen(false), 150)}
                className="input-base w-full pl-8"
                placeholder="Search stock (e.g., INFY, Reliance)"
                aria-label="Watchlist symbol"
                autoComplete="off"
              />
            </div>

            {suggestionsOpen && searchQuery.length >= 2 ? (
              <div className="glass-popover dropdown-open absolute left-0 right-0 top-[calc(100%+6px)] z-40 max-h-72 overflow-y-auto">
                {suggestionsQ.isLoading ? (
                  <div className="px-3 py-2.5 text-xs text-muted">
                    Searching symbols…
                  </div>
                ) : suggestionsQ.data && suggestionsQ.data.length > 0 ? (
                  <div className="p-1">
                    {suggestionsQ.data.map((s) => {
                    const alreadyAdded = items.some((x) => x.symbol === s.symbol);
                    return (
                      <button
                        key={`${s.yahoo_symbol}-${s.symbol}`}
                        type="button"
                        className="flex w-full items-start justify-between gap-3 px-3 py-2 text-left text-sm rounded-lg transition-colors disabled:cursor-not-allowed disabled:opacity-40"
                        style={{
                          background: alreadyAdded ? "rgba(var(--brand-rgb)/0.07)" : "transparent",
                        }}
                        onMouseEnter={(e) => {
                          if (!alreadyAdded) (e.currentTarget as HTMLButtonElement).style.background = "rgba(var(--brand-rgb)/0.10)";
                        }}
                        onMouseLeave={(e) => {
                          if (!alreadyAdded) (e.currentTarget as HTMLButtonElement).style.background = "transparent";
                        }}
                        disabled={alreadyAdded}
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => {
                          setSymbolInput(s.symbol);
                          setSuggestionsOpen(false);
                          setError(alreadyAdded ? `${s.symbol} is already in your watchlist.` : null);
                        }}
                      >
                        <span className="min-w-0">
                          <span className="block font-semibold text-fg">
                            {s.symbol}
                          </span>
                          <span className="block truncate text-xs text-muted">
                            {s.name}
                          </span>
                        </span>
                        <span
                          className="shrink-0 self-start mt-0.5 rounded-md px-1.5 py-0.5 text-[11px] sm:text-[10px] uppercase tracking-wider"
                          style={{
                            background: "var(--glass-bg)",
                            border: "1px solid var(--glass-border)",
                            color: "var(--muted)",
                          }}
                        >
                          {s.exchange ?? s.quote_type ?? "NSE"}
                        </span>
                      </button>
                    );
                  })}
                  </div>
                ) : (
                  <div className="px-3 py-2.5 text-xs text-muted">
                    No suggestions. You can still add the exact NSE symbol.
                  </div>
                )}
              </div>
            ) : null}
          </div>
          <input
            value={noteInput}
            onChange={(e) => setNoteInput(e.target.value)}
            className="input-base w-full"
            placeholder="Optional note (e.g., buy near 1500)"
            aria-label="Watchlist note"
          />
          <button type="submit" className="btn-primary">
            <Plus size={14} /> Add
          </button>
          <input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="input-base w-full"
            placeholder="Filter watchlist"
            aria-label="Filter watchlist"
          />
        </form>

        {quickAddCandidates.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted">Quick add from holdings:</span>
            {quickAddCandidates.map((sym) => (
              <button
                key={sym}
                type="button"
                onClick={() => addItem(sym)}
                className="rounded-md border border-line px-2 py-2 sm:py-1 text-xs hover:bg-hover"
              >
                {sym}
              </button>
            ))}
          </div>
        ) : null}

        {error ? <p className="text-xs text-neg">{error}</p> : null}
      </div>

      <div className="border-b border-line bg-subtle/35 px-4 py-2.5 flex items-center justify-end gap-2">
        {isMdUp && items.length > 0 ? (
          <div
            role="group"
            aria-label="Table columns"
            className="inline-flex shrink-0 items-center rounded-lg border border-line p-0.5"
            title="Compact shows Price, Day %, 1M/3M, RSI, Fund. score, Momentum and Decision signal. Full shows every column."
            data-section="watchlist-view-toggle"
          >
            {([false, true] as const).map((v) => (
              <button
                key={String(v)}
                type="button"
                onClick={() => setFull(v)}
                className={clsx(
                  "px-2.5 py-2 sm:py-1 rounded-md text-[11px] font-medium transition-colors",
                  full === v ? "bg-brand text-on-brand" : "text-muted hover:text-fg"
                )}
                aria-pressed={full === v}
              >
                {v ? "Full" : "Compact"}
              </button>
            ))}
          </div>
        ) : null}
        <div
          role="group"
          aria-label="Momentum scoring mode"
          className="inline-flex shrink-0 items-center rounded-lg border border-line p-0.5"
          title={SHORT_MODE_DESCRIPTION}
          data-section="momentum-mode-toggle"
        >
          <button
            type="button"
            onClick={() => setMomentumMode("balanced")}
            className={clsx(
              "px-2.5 py-2 sm:py-1 rounded-md text-[11px] font-medium transition-colors",
              momentumMode === "balanced" ? "bg-brand text-on-brand" : "text-muted hover:text-fg"
            )}
            aria-pressed={momentumMode === "balanced"}
          >
            Balanced
          </button>
          <button
            type="button"
            onClick={() => setMomentumMode("short")}
            className={clsx(
              "px-2.5 py-2 sm:py-1 rounded-md text-[11px] font-medium transition-colors",
              momentumMode === "short" ? "bg-brand text-on-brand" : "text-muted hover:text-fg"
            )}
            aria-pressed={momentumMode === "short"}
          >
            Short
          </button>
        </div>
      </div>

      {items.length === 0 ? (
        <div className="p-6 text-sm text-muted text-center">
          No symbols yet. Add your first symbol to start tracking.
        </div>
      ) : !isMdUp ? (
        <WatchlistCardList
          rows={rows.map<WatchlistCardRow>((item) => {
            const m = item.metric;
            const isShort = momentumMode === "short";
            return {
              symbol: item.symbol,
              note: item.note,
              metric: m,
              delivery: item.delivery,
              trendScore: item.trendScore,
              upside: item.upside,
              signal: enrichSignalWithRerating(decisionSignal(m, item.delivery), m),
              displayScore: isShort ? item.shortScore?.score ?? null : m?.momentum_score ?? null,
              displayClassification: isShort
                ? item.shortScore?.classification ?? "No Data"
                : m?.classification ?? "No Data",
            };
          })}
          helpers={{
            classificationClass,
            deliveryStrengthClass,
            stockScorePillClass,
            stockScoreBandLabel,
            stockScoreNumClass,
            fmtReturnPct,
            trendArrow,
          }}
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={toggleSort}
          firstSymbol={items[0]?.symbol}
          lastSymbol={items[items.length - 1]?.symbol}
          onOpenChart={(symbol, anchor) => {
            setChartSymbol(symbol);
            setChartAnchor(anchor);
          }}
          onEditNote={startEditNote}
          onDeepDive={setDeepDiveSymbol}
          onRemove={removePersisted}
          onMove={movePersisted}
        />
      ) : (
        <div
          key={activeListId ?? "default"}
          className="glass-tab-enter relative isolate max-h-[min(72vh,760px)] overflow-auto scroll-smooth [scrollbar-gutter:stable]"
        >
          <table
            className={clsx(
              "w-full border-separate border-spacing-0 text-xs",
              full ? "min-w-[2400px]" : "min-w-[1400px]"
            )}
            data-view={full ? "full" : "compact"}
          >
            <thead className="bg-table-sticky text-[11px] uppercase tracking-wider text-muted shadow-sticky">
              <tr>
                <th
                  className="sticky top-0 left-0 z-[60] w-[320px] min-w-[320px] max-w-[320px] border-b border-r border-line bg-table-sticky py-2.5 px-4 text-left shadow-[14px_0_24px_-18px_rgb(0_0_0_/_0.75)]"
                >
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("symbol")}
                  >
                    Stock name <ArrowUpDown size={12} />
                  </button>
                </th>
                {full && (
                <th
                  className="sticky top-0 left-[320px] z-[60] w-[220px] min-w-[220px] max-w-[220px] overflow-hidden border-b border-r border-line bg-table-sticky py-2.5 px-4 text-left shadow-[14px_0_24px_-18px_rgb(0_0_0_/_0.6)]"
                >
                  Price Chart
                </th>
                )}
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[88px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("last_price")}
                  >
                    LTP <ArrowUpDown size={12} />
                  </button>
                </th>
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[100px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("day_change_pct")}
                  >
                    Day chg % <ArrowUpDown size={12} />
                  </button>
                </th>
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[90px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("return_1w_pct")}
                  >
                    Week % <ArrowUpDown size={12} />
                  </button>
                </th>
                )}
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[90px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("return_1m_pct")}
                  >
                    Month % <ArrowUpDown size={12} />
                  </button>
                </th>
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[100px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("return_3m_pct")}
                  >
                    Quarter % <ArrowUpDown size={12} />
                  </button>
                </th>
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[90px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("return_1y_pct")}
                  >
                    Year % <ArrowUpDown size={12} />
                  </button>
                </th>
                )}
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[100px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("delivery_pct")}
                  >
                    Delivery % <ArrowUpDown size={12} />
                  </button>
                </th>
                )}
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[120px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("avg_delivery_1w")}
                  >
                    1W Delivery % <ArrowUpDown size={12} />
                  </button>
                </th>
                )}
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[120px] whitespace-nowrap">
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("avg_delivery_1m")}
                  >
                    1M Delivery % <ArrowUpDown size={12} />
                  </button>
                </th>
                )}
                {full && (
                <th
                  className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[100px] whitespace-nowrap"
                  title="FII / FPI quarterly holding change (latest filed quarter, percentage points)"
                >
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("fii_change")}
                  >
                    FII Δ <ArrowUpDown size={12} />
                  </button>
                </th>
                )}
                {full && (
                <th
                  className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[100px] whitespace-nowrap"
                  title="DII (Mutual Funds + Insurance + Banks etc.) quarterly holding change (latest filed quarter, percentage points)"
                >
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 hover:text-fg"
                    onClick={() => toggleSort("dii_change")}
                  >
                    DII Δ <ArrowUpDown size={12} />
                  </button>
                </th>
                )}
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right min-w-[80px] whitespace-nowrap">
                  <span className="inline-flex items-center gap-1.5">
                    <button type="button" className="inline-flex items-center gap-1 hover:text-fg" onClick={() => toggleSort("rsi")}>
                      RSI <ArrowUpDown size={12} />
                    </button>
                    <InfoButton width={300}>
                      <InfoSection title="RSI — Relative Strength Index">
                        14-day price momentum oscillator. Measures speed and magnitude of recent price changes on a 0–100 scale.
                      </InfoSection>
                      <InfoDivider />
                      <InfoBands title="Guide" bands={[
                        { color: "red",    range: ">70",   label: "Overbought — stock may be hot, watch for reversal" },
                        { color: "muted",  range: "35–70", label: "Neutral zone — no strong signal" },
                        { color: "green",  range: "<35",   label: "Oversold — potential recovery setup" },
                      ]} />
                      <InfoDivider />
                      <InfoSection title="Note">
                        RSI alone is not a buy/sell signal. Use alongside Decision Signal and Trend Score for context.
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[200px] min-w-[200px] whitespace-nowrap">
                  <span className="inline-flex items-center gap-1.5">
                    <button type="button" className="inline-flex items-center gap-1 hover:text-fg" onClick={() => toggleSort("fundamental_score")}>
                      Fund. Score
                      {sortKey === "fundamental_score" ? (sortDir === "desc" ? <ArrowDown size={12} /> : <ArrowUp size={12} />) : <ArrowUpDown size={12} />}
                    </button>
                    <InfoButton width={360}>
                      <InfoSection title="Fundamental Score (0–100)">
                        Price-free business health composite. Scores the quality of the business independent of stock price — so a cheap bad business scores low, and an expensive great business scores high.
                      </InfoSection>
                      <InfoDivider />
                      <div className="space-y-1">
                        <InfoRow label="Quality" value="35% — ROE, ROCE, operating margin, D/E (inverted)" />
                        <InfoRow label="Governance" value="22% — promoter 4Q trend + pledge level + pledge change" />
                        <InfoRow label="Growth" value="18% — sales growth, profit growth" />
                        <InfoRow label="Valuation" value="15% — P/E, PEG, P/B (all inverted — lower = better)" />
                        <InfoRow label="Delivery" value="10% — 1Y actual return sector-relative rank (penalises value traps)" />
                      </div>
                      <InfoDivider />
                      <InfoBands title="Bands" bands={[
                        { color: "green",  range: "72–100", label: "Strong — high quality business" },
                        { color: "brand",  range: "56–71",  label: "Good — solid fundamentals" },
                        { color: "amber",  range: "40–55",  label: "Fair — mixed signals" },
                        { color: "red",    range: "0–39",   label: "Weak — poor quality or missing data" },
                      ]} />
                      <InfoDivider />
                      <InfoSection title="How it works">
                        All pillars use sector-relative percentile ranks. Universe fallback when fewer than 5 sector peers. Spec: wiki §12.12.
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[200px] min-w-[200px] whitespace-nowrap">
                  <span className="inline-flex items-center gap-1.5">
                    <button type="button" className="inline-flex items-center gap-1 hover:text-fg" onClick={() => toggleSort("momentum_score")}>
                      Momentum score
                      {momentumMode === "short" ? (
                        <span className="rounded-full border border-brand/40 bg-brand/10 px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-brand">Short</span>
                      ) : (
                        <span className="rounded-full border border-line bg-subtle/60 px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-muted">~3-6M</span>
                      )}
                      {sortKey === "momentum_score" ? (sortDir === "desc" ? <ArrowDown size={12} /> : <ArrowUp size={12} />) : <ArrowUpDown size={12} />}
                    </button>
                    <InfoButton width={360}>
                      <InfoSection title="Momentum Score (0–100)">
                        Composite price + institutional + delivery signal for a ~3–6 month forward view. The primary ranking score on this table.
                      </InfoSection>
                      <InfoDivider />
                      <div className="space-y-1">
                        <InfoRow label="Institutional" value="40% — FII/DII/promoter quarterly accumulation signals" />
                        <InfoRow label="Price" value="35% — return ranks (1M/3M/6M/1Y) vs universe" />
                        <InfoRow label="Delivery" value="15% — NSE delivery % (high delivery = positional buying)" />
                        <InfoRow label="Trend" value="10% — 9-factor pure price trend score" />
                      </div>
                      <InfoDivider />
                      <InfoSection title="Short mode">
                        Balanced / Short toggle above. Short mode re-weights toward 1W/1M price returns — better for catching fast breakouts. Balanced is the canonical long-term signal.
                      </InfoSection>
                      <InfoDivider />
                      <InfoSection title="Smoothing">
                        Previous score × 70% + new score × 30% — prevents whipsawing on one-day moves.
                      </InfoSection>
                      <InfoBands title="Classification bands" bands={[
                        { color: "green",  range: "Elite",    label: "≥80 — strong bullish momentum" },
                        { color: "brand",  range: "Strong",   label: "65–79 — bullish" },
                        { color: "muted",  range: "Neutral",  label: "40–64 — no strong signal" },
                        { color: "amber",  range: "Weak",     label: "25–39 — bearish" },
                        { color: "red",    range: "Very Weak", label: "<25 — strong bearish" },
                      ]} />
                    </InfoButton>
                  </span>
                </th>
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[200px] min-w-[200px] whitespace-nowrap">
                  <span className="inline-flex items-center gap-1.5">
                    <button type="button" className="inline-flex items-center gap-1 hover:text-fg" onClick={() => toggleSort("trend_score")}>
                      Trend Score
                      <span className="rounded-full border border-line bg-subtle/60 px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
                        Pure Price · ~3-6M
                      </span>
                      {sortKey === "trend_score" ? (sortDir === "desc" ? <ArrowDown size={12} /> : <ArrowUp size={12} />) : <ArrowUpDown size={12} />}
                    </button>
                    <InfoButton width={360}>
                      <InfoSection title="Trend Score (0–100) — Pure Price">
                        9-factor percentile composite using only price data — no institutional, no delivery. Compare this against Momentum Score to separate price trend from institutional conviction.
                      </InfoSection>
                      <InfoDivider />
                      <div className="space-y-1">
                        <InfoRow label="Return 3M" value="22% — 3-month return rank vs universe" />
                        <InfoRow label="Return 6M" value="22% — 6-month return rank" />
                        <InfoRow label="Return 1Y" value="16% — 1-year return rank" />
                        <InfoRow label="Return 1M" value="12% — 1-month return rank" />
                        <InfoRow label="vs Benchmark" value="8% — return vs NIFTY 50" />
                        <InfoRow label="52W proximity" value="5% — closeness to 52-week high" />
                        <InfoRow label="EMA alignment" value="5% — 20/50/220 EMA stacking" />
                        <InfoRow label="Rel. volume" value="5% — volume vs avg" />
                        <InfoRow label="Sector rank" value="5% — return rank within sector" />
                      </div>
                      <InfoDivider />
                      <InfoSection title="Use case">
                        High Trend + Low Momentum = strong price action but weak institutional interest (beware). High Momentum + Low Trend = institutions accumulating quietly (potential breakout ahead).
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                )}
                {/* B2/B3 — Rerating KPI columns (spec §12.13) */}
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[90px] min-w-[80px]">
                  <span className="inline-flex items-center gap-1.5">
                    <button type="button" className="inline-flex items-center gap-1 hover:text-fg" onClick={() => toggleSort("nms")}>
                      NMS {sortKey === "nms" ? (sortDir === "desc" ? <ArrowDown size={12} /> : <ArrowUp size={12} />) : <ArrowUpDown size={12} />}
                    </button>
                    <InfoButton width={340}>
                      <InfoSection title="NMS — Narrative Momentum Score (0–100)">
                        How far along the recognition cycle is this stock? Measures price narrative + earnings acceleration + market crowding. Higher is NOT always better.
                      </InfoSection>
                      <InfoDivider />
                      <InfoBands title="Color guide" bands={[
                        { color: "red",    range: "0–40",   label: "Weak — price ignored, below radar" },
                        { color: "amber",  range: "40–60",  label: "Emerging — narrative beginning to build" },
                        { color: "green",  range: "60–75",  label: "Recognition — BEST ZONE. Story forming, not yet crowded" },
                        { color: "orange", range: "75–85",  label: "Late momentum — getting crowded, still okay" },
                        { color: "red",    range: "85–100", label: "Euphoric risk — crowded + expensive, be cautious" },
                      ]} />
                      <InfoDivider />
                      <InfoSection title="Formula">
                        0.25 × PriceRegime + 0.20 × EarningsAcceleration + 0.15 × MCS (stub) + 0.15 × FRGS + 0.10 × EGR + 0.10 × Crowding + 0.05 × Similarity (stub)
                      </InfoSection>
                      <InfoSection title="Confidence">
                        Medium when both price ranks + fundamentals available. Low if either missing. MCS is always stub (no transcript data) — prevents High confidence.
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                )}
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[110px] min-w-[100px]">
                  <span className="inline-flex items-center gap-1.5">
                    Phase
                    <InfoButton width={340}>
                      <InfoSection title="Phase — Stock Lifecycle Stage">
                        Where is this stock in its price story? Six deterministic stages based on NMS, EGR, FRGS, crowding, and valuation stretch.
                      </InfoSection>
                      <InfoDivider />
                      <InfoBands title="Stages (best → worst)" bands={[
                        { color: "green",  range: "Recognition", label: "Best zone — story building, EGR healthy, not crowded. NMS 50–75 + FRGS >50 + EGR >55" },
                        { color: "brand",  range: "Accumulation", label: "Early stage — low NMS but FRGS improving. Patient entry zone." },
                        { color: "muted",  range: "Dormant",      label: "No story, no price action. Monitor." },
                        { color: "amber",  range: "Momentum",     label: "Strong trend + healthy EGR. Still good but watch crowding." },
                        { color: "orange", range: "Euphoric",     label: "High NMS + high crowding + expensive. Risk rising." },
                        { color: "red",    range: "Post-Mania",   label: "NMS >80 + Crowding >80 + EGR <35 — avoid new positions." },
                      ]} />
                      <InfoDivider />
                      <InfoSection title="Confidence">
                        High when NMS + EGR both computed. Low when either is stub/missing. Phase does NOT replace Decision Signal (different question: lifecycle vs action).
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                )}
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[90px] min-w-[80px]">
                  <span className="inline-flex items-center gap-1.5">
                    <button type="button" className="inline-flex items-center gap-1 hover:text-fg" onClick={() => toggleSort("egr_norm")}>
                      EGR {sortKey === "egr_norm" ? (sortDir === "desc" ? <ArrowDown size={12} /> : <ArrowUp size={12} />) : <ArrowUpDown size={12} />}
                    </button>
                    <InfoButton width={340}>
                      <InfoSection title="EGR — Expected Growth vs Price Rerating">
                        Ratio of how fast the business is growing vs how much the price has already moved to price in that growth. High EGR = growth not fully priced in (opportunity). Low EGR = price has already run far ahead.
                      </InfoSection>
                      <InfoDivider />
                      <InfoSection title="Formula">
                        EGR = ExpectedGrowth index ÷ PriceRerating index. No PEG inside this ratio (spec rule). ExpectedGrowth from profit/sales growth + ROE. PriceRerating from 3M/6M ranks + PE stretch.
                      </InfoSection>
                      <InfoDivider />
                      <InfoBands title="Labels" bands={[
                        { color: "green",  range: "strong",    label: "EGR >1.8 — growth well ahead of price" },
                        { color: "brand",  range: "healthy",   label: "1.2–1.8 — good balance" },
                        { color: "muted",  range: "fair",      label: "0.9–1.2 — priced about right" },
                        { color: "amber",  range: "expensive", label: "0.7–0.9 — price running ahead of growth" },
                        { color: "red",    range: "dangerous", label: "<0.7 — significantly overpriced vs growth" },
                      ]} />
                    </InfoButton>
                  </span>
                </th>
                )}
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[90px] min-w-[80px]">
                  <span className="inline-flex items-center gap-1.5">
                    <button type="button" className="inline-flex items-center gap-1 hover:text-fg" onClick={() => toggleSort("frgs")}>
                      FRGS {sortKey === "frgs" ? (sortDir === "desc" ? <ArrowDown size={12} /> : <ArrowUp size={12} />) : <ArrowUpDown size={12} />}
                    </button>
                    <InfoButton width={320}>
                      <InfoSection title="FRGS — Forward Rerating Growth Score (0–100)">
                        Will this stock re-rate (price rise to reflect better fundamentals) in the next 1–2 years? Scores forward-looking signals.
                      </InfoSection>
                      <InfoDivider />
                      <div className="space-y-1">
                        <InfoRow label="Guidance upgrade" value="25% — stub (no transcript data)" />
                        <InfoRow label="Order book growth" value="20% — from Multibagger CRM" />
                        <InfoRow label="EPS revision" value="20% — stub" />
                        <InfoRow label="Margin expansion" value="10% — auto from fundamentals" />
                        <InfoRow label="Capex expansion" value="10% — from Multibagger CRM" />
                        <InfoRow label="Mgmt commentary" value="10% — stub" />
                        <InfoRow label="Sector tailwind" value="5% — from Multibagger CRM" />
                      </div>
                      <InfoDivider />
                      <InfoSection title="Confidence">
                        Currently Low for most stocks — guidance, EPS revision, mgmt channels are stubbed. Enter order book + capex in Multibagger Research CRM to improve.
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                )}
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[80px] min-w-[72px]">
                  <span className="inline-flex items-center gap-1.5">
                    Risk
                    <InfoButton width={320}>
                      <InfoSection title="Risk Label">
                        Ordinal risk severity for a position — NOT just volatility. Combines valuation stretch, narrative crowding, EGR deterioration, and overheating signals.
                      </InfoSection>
                      <InfoDivider />
                      <InfoBands title="Levels" bands={[
                        { color: "green",  range: "Low",    label: "Reasonable valuation + EGR healthy + not crowded" },
                        { color: "amber",  range: "Medium", label: "Some stretch in valuation or crowding (1–2 risk signals)" },
                        { color: "orange", range: "High",   label: "Multiple risk signals — valuation stretched + crowded + EGR weak" },
                        { color: "red",    range: "Severe", label: "5+ risk signals — euphoric pricing, EGR dangerous, extreme crowding" },
                      ]} />
                      <InfoDivider />
                      <InfoSection title="Note">
                        High Risk does not mean sell immediately. A stock can be High Risk and still HOLD if conviction is strong. Use as one input alongside EGR and Phase.
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                )}
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[160px] min-w-[160px]">
                  <span className="inline-flex items-center gap-1.5">
                    Decision Signal
                    <InfoButton width={340}>
                      <InfoSection title="Decision Signal">
                        Combined read of momentum + delivery to give a single actionable label. Designed to avoid conflicting signals — a stock can't be "BUY" if delivery is weak, even if momentum is high.
                      </InfoSection>
                      <InfoDivider />
                      <InfoBands title="Signal labels" bands={[
                        { color: "green",  range: "Strong Buy",   label: "Elite momentum + strong delivery + healthy trend" },
                        { color: "green",  range: "Buy",          label: "Good momentum + delivery confirming" },
                        { color: "brand",  range: "Accumulate",   label: "Momentum building, not yet confirmed" },
                        { color: "muted",  range: "Hold",         label: "Neutral — no clear edge either way" },
                        { color: "amber",  range: "Watch",        label: "Weakening signals — monitor closely" },
                        { color: "red",    range: "Avoid",        label: "Poor momentum + weak delivery" },
                      ]} />
                      <InfoDivider />
                      <InfoSection title="Arrows (↑ ↓ →)">
                        Show whether momentum score is increasing, decreasing, or stable vs the previous reading. A rising score in a mediocre name is often more interesting than a falling score in a strong name.
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                {full && (
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-center w-[120px] min-w-[120px] whitespace-nowrap">
                  <span className="inline-flex items-center gap-1.5">
                    <button type="button" className="inline-flex items-center gap-1 hover:text-fg" onClick={() => toggleSort("upside_potential")}>
                      Upside {sortKey === "upside_potential" ? (sortDir === "desc" ? <ArrowDown size={12} /> : <ArrowUp size={12} />) : <ArrowUpDown size={12} />}
                    </button>
                    <InfoButton width={340}>
                      <InfoSection title="Upside Potential (0–100)">
                        Research-informed score estimating forward 3-month return potential. Uses acceleration interaction — when a stock is accelerating, magnitude penalties are halved so early movers score better.
                      </InfoSection>
                      <InfoDivider />
                      <div className="space-y-1">
                        <InfoRow label="Deceleration" value="35% — how far from 52W peak trajectory" />
                        <InfoRow label="3M return" value="20% — recent momentum" />
                        <InfoRow label="52W proximity" value="15% — distance below 52W high" />
                        <InfoRow label="Trend age" value="15% — how long the trend has run" />
                        <InfoRow label="1Y return" value="10% — longer-term momentum" />
                        <InfoRow label="Accel bonus" value="5% — accelerating vs decelerating" />
                      </div>
                      <InfoDivider />
                      <InfoSection title="Backtest">
                        240 stocks (large+mid+small): fwd-3M spread +1.21%, hit rate 70.3%. 48 mid/small-caps: fwd-3M spread +4.40%, hit rate 70.3%, IR 1.08.
                      </InfoSection>
                    </InfoButton>
                  </span>
                </th>
                )}
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-left">Note</th>
                <th className="sticky top-0 z-30 border-b border-line bg-table-sticky py-2.5 px-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => {
                const m = item.metric;
                const d = item.delivery;
                const isShort = momentumMode === "short";
                const sb = item.shortScore;
                const displayScore = isShort
                  ? sb?.score ?? null
                  : m?.momentum_score ?? null;
                const displayClassification = isShort
                  ? sb?.classification ?? "No Data"
                  : m?.classification ?? "No Data";
                // Decision signal still consults the canonical balanced view —
                // it's a "would I touch this stock" read, which we don't want
                // flipping with the toggle.  Short mode only re-grades the
                // momentum score column itself.
                const signal = enrichSignalWithRerating(decisionSignal(m, d), m);
                const rowTint = dayMovementRowClass(
                  dayMovementFromDelta(m?.day_change_pct)
                );
                return (
                  <tr
                    key={item.symbol}
                    className={clsx("group tr-hover", rowTint || "bg-table-body")}
                  >
                    <td
                      className="sticky left-0 z-20 w-[320px] min-w-[320px] max-w-[320px] border-b border-r border-line bg-table-body py-2.5 px-4 shadow-[14px_0_24px_-18px_rgb(0_0_0_/_0.85)]"
                    >
                      <div className="font-medium">{item.symbol}</div>
                      <div className="text-xs text-muted truncate max-w-[286px]">
                        {m?.display_name && m.display_name !== item.symbol
                          ? m.display_name
                          : "—"}
                      </div>
                    </td>
                    {full && (
                    <td
                      className="sticky left-[320px] z-20 w-[220px] min-w-[220px] max-w-[220px] overflow-hidden border-b border-r border-line bg-table-body py-2.5 px-4 shadow-[14px_0_24px_-18px_rgb(0_0_0_/_0.75)]"
                    >
                      <button
                        type="button"
                        onClick={(e) => {
                          setChartSymbol(item.symbol);
                          setChartAnchor(e.currentTarget);
                        }}
                        aria-label={`Open detailed chart for ${item.symbol}`}
                        className="group relative block h-12 w-[184px] overflow-hidden rounded-md transition-all hover:ring-1 hover:ring-brand/25 hover:shadow-[0_0_14px_rgba(var(--brand-rgb)/0.14)]"
                      >
                        <Sparkline
                          points={m?.trend_3m ?? []}
                          className="block h-12 w-[184px] transition-transform group-hover:scale-[1.02]"
                        />
                      </button>
                    </td>
                    )}
                    <td className="py-2.5 px-3 text-right tabular-nums">
                      {m?.last_price != null ? fmtInr(m.last_price) : "—"}
                    </td>
                    <td
                      className={`py-2.5 px-3 text-right tabular-nums ${signClass(
                        m?.day_change_pct
                      )}`}
                    >
                      {m?.day_change_pct != null ? fmtPct(m.day_change_pct) : "—"}
                    </td>
                    {[
                      m?.return_1w_pct,
                      m?.return_1m_pct,
                      m?.return_3m_pct,
                      m?.return_1y_pct,
                    ].map((v, i) => (full || i === 1 || i === 2) && (
                      <td
                        key={i}
                        className={`py-2.5 px-3 text-right tabular-nums ${signClass(v)}`}
                      >
                        {fmtReturnPct(v)}
                      </td>
                    ))}
                    {full && (
                    <td
                      className="py-2.5 px-3 text-right tabular-nums text-muted"
                      title="Delivery percentage requires exchange deliverable-volume data (NSE/BSE bhavcopy). Yahoo/yfinance does not provide this, so it is not filled yet."
                    >
                      {m?.delivery_pct != null ? fmtPct(m.delivery_pct) : "—"}
                    </td>
                    )}
                    {full && (
                    <td
                      className="py-2.5 px-3 text-right tabular-nums"
                      title={deliveryTooltip(d)}
                    >
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${deliveryStrengthClass(
                          d?.delivery_strength
                        )}`}
                      >
                        {d?.avg_delivery_1w != null
                          ? fmtPct(d.avg_delivery_1w)
                          : "—"}{" "}
                        {trendArrow(d?.delivery_trend)}
                      </span>
                    </td>
                    )}
                    {full && (
                    <td
                      className="py-2.5 px-3 text-right tabular-nums"
                      title={deliveryTooltip(d)}
                    >
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${deliveryStrengthClass(
                          d?.delivery_strength
                        )}`}
                      >
                        {d?.avg_delivery_1m != null
                          ? fmtPct(d.avg_delivery_1m)
                          : "—"}{" "}
                        {trendArrow(d?.delivery_trend)}
                      </span>
                    </td>
                    )}
                    {full && (
                    <td
                      className={`py-2.5 px-3 text-right tabular-nums ${signClass(
                        m?.fii_change
                      )}`}
                      title={
                        m?.institutional_quarter
                          ? `FII change ${m.institutional_quarter} vs ${m.institutional_previous_quarter ?? "prior"} (percentage points)`
                          : "FII change for the latest filed quarter"
                      }
                    >
                      {m?.fii_change != null
                        ? `${m.fii_change > 0 ? "+" : ""}${fmtNum(m.fii_change, 2)} pp`
                        : "—"}
                    </td>
                    )}
                    {full && (
                    <td
                      className={`py-2.5 px-3 text-right tabular-nums ${signClass(
                        m?.dii_change
                      )}`}
                      title={
                        m?.institutional_quarter
                          ? `DII change ${m.institutional_quarter} vs ${m.institutional_previous_quarter ?? "prior"} (percentage points)`
                          : "DII change for the latest filed quarter"
                      }
                    >
                      {m?.dii_change != null
                        ? `${m.dii_change > 0 ? "+" : ""}${fmtNum(m.dii_change, 2)} pp`
                        : "—"}
                    </td>
                    )}
                    <td
                      className={`py-2.5 px-3 text-right tabular-nums ${
                        m?.rsi != null && m.rsi >= 70
                          ? "text-warn"
                          : m?.rsi != null && m.rsi <= 35
                          ? "text-neg"
                          : ""
                      }`}
                    >
                      {m?.rsi != null ? fmtNum(m.rsi, 1) : "—"}
                    </td>
                    <td
                      className={`py-2 px-0 tabular-nums w-[200px] min-w-[200px] whitespace-nowrap ${stockScoreNumClass(
                        m?.fundamental_score
                      )}`}
                    >
                      <FundScorePopover m={m}>
                        <div className="flex items-center justify-center gap-2.5 px-3 py-2 w-full h-full cursor-default">
                          <span className="font-semibold tracking-tight w-[52px] text-right">
                            {m?.fundamental_score != null
                              ? fmtNum(m.fundamental_score, 1)
                              : "—"}
                          </span>
                          <span
                            className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[10px] font-medium whitespace-nowrap ${stockScorePillClass(
                              stockScoreBandLabel(m?.fundamental_score)
                            )}`}
                          >
                            {stockScoreBandLabel(m?.fundamental_score)}
                          </span>
                        </div>
                      </FundScorePopover>
                    </td>
                    <td
                      className={`py-2 px-3 tabular-nums w-[200px] min-w-[200px] whitespace-nowrap ${signClass(
                        displayScore
                      )}`}
                    >
                      <MomentumScorePopover m={m}>
                      {/* Fixed-width number slot + left-aligned pill = perfect
                          column alignment regardless of pill text length. */}
                      <div className="flex items-center gap-2.5 w-full h-full px-0 cursor-default">
                        <span className="font-semibold tracking-tight w-[52px] text-right">
                          {displayScore != null ? fmtNum(displayScore, 1) : "—"}
                        </span>
                        <span
                          className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[10px] font-medium whitespace-nowrap ${classificationClass(
                            displayClassification
                          )}`}
                        >
                          {displayClassification}
                        </span>
                      </div>
                      </MomentumScorePopover>
                    </td>
                    {full && (
                    <td
                      className={`py-2 px-3 tabular-nums w-[200px] min-w-[200px] whitespace-nowrap ${signClass(
                        item.trendScore?.score
                      )}`}
                    >
                      <TrendScorePopover m={m} ts={item.trendScore}>
                        <div className="flex items-center gap-2.5">
                          <span className="font-semibold tracking-tight w-[52px] text-right">
                            {item.trendScore?.score != null
                              ? fmtNum(item.trendScore.score, 1)
                              : "—"}
                          </span>
                          <span
                            className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[10px] font-medium whitespace-nowrap ${classificationClass(
                              item.trendScore?.classification ?? "No Data"
                            )}`}
                          >
                            {item.trendScore?.classification ?? "No Data"}
                          </span>
                        </div>
                      </TrendScorePopover>
                    </td>
                    )}
                    {/* B2/B3 — Rerating KPI cells */}
                    {full && (
                    <td className="py-2 px-3 text-center w-[80px] min-w-[72px]">
                      {m?.nms != null ? (
                        <span
                          className={clsx(
                            "text-xs font-semibold tabular-nums",
                            m.nms >= 85 ? "text-red-500" :
                            m.nms >= 75 ? "text-orange-400" :
                            m.nms >= 60 ? "text-pos" :
                            m.nms >= 40 ? "text-amber-400" :
                            "text-muted"
                          )}
                          title={`NMS band: ${m.nms_band ?? "—"} · confidence: ${m.rerating_confidence ?? "—"}`}
                        >
                          {fmtNum(m.nms, 0)}
                        </span>
                      ) : <span className="text-muted">—</span>}
                    </td>
                    )}
                    {full && (
                    <td className="py-2 px-3 text-center w-[90px] min-w-[80px]">
                      {m?.phase_label ? (
                        <span
                          className={clsx(
                            "text-[10px] px-1.5 py-0.5 rounded-full font-medium",
                            m.phase_label === "Recognition" ? "bg-pos/15 text-pos" :
                            m.phase_label === "Momentum" ? "bg-brand/15 text-brand" :
                            m.phase_label === "Accumulation" ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-300" :
                            m.phase_label === "Euphoric" ? "bg-orange-500/15 text-orange-600 dark:text-orange-300" :
                            m.phase_label === "Post-Mania" ? "bg-neg/15 text-neg" :
                            "bg-muted/15 text-muted"
                          )}
                          title={`Phase confidence: ${m.phase_confidence ?? "—"}`}
                        >
                          {m.phase_label}
                        </span>
                      ) : <span className="text-muted text-xs">—</span>}
                    </td>
                    )}
                    {full && (
                    <td className="py-2 px-3 text-center w-[80px] min-w-[72px]">
                      {m?.egr_label ? (
                        <span
                          className={clsx(
                            "text-[10px] px-1.5 py-0.5 rounded-full font-medium",
                            m.egr_label === "strong" ? "bg-pos/15 text-pos" :
                            m.egr_label === "healthy" ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-300" :
                            m.egr_label === "fair" ? "bg-muted/20 text-muted" :
                            m.egr_label === "expensive" ? "bg-amber-500/15 text-amber-700 dark:text-amber-300" :
                            "bg-neg/15 text-neg"
                          )}
                          title={`EGR ratio: ${m.egr_ratio?.toFixed(2) ?? "—"} · norm: ${m.egr_norm?.toFixed(0) ?? "—"}`}
                        >
                          {m.egr_label}
                        </span>
                      ) : <span className="text-muted text-xs">—</span>}
                    </td>
                    )}
                    {full && (
                    <td className="py-2 px-3 text-center w-[80px] min-w-[72px]">
                      {m?.frgs != null ? (
                        <span
                          className="text-xs tabular-nums text-muted"
                          title={`FRGS confidence: ${m.frgs_confidence ?? "—"}`}
                        >
                          {fmtNum(m.frgs, 0)}
                        </span>
                      ) : <span className="text-muted">—</span>}
                    </td>
                    )}
                    {full && (
                    <td className="py-2 px-3 text-center w-[72px] min-w-[64px]">
                      {m?.risk_label ? (
                        <span className={clsx(
                          "text-[10px] px-1.5 py-0.5 rounded-full font-medium",
                          m.risk_label === "Low" ? "bg-pos/15 text-pos" :
                          m.risk_label === "Medium" ? "bg-amber-500/15 text-amber-700 dark:text-amber-300" :
                          m.risk_label === "High" ? "bg-orange-500/15 text-orange-600 dark:text-orange-300" :
                          "bg-neg/15 text-neg"
                        )}>
                          {m.risk_label}
                        </span>
                      ) : <span className="text-muted text-xs">—</span>}
                    </td>
                    )}
                    <td className="py-2 px-3 w-[160px] min-w-[160px] text-center">
                      <DecisionSignalPopover m={m} d={d} signal={signal}>
                        <span
                          className={`inline-flex items-center whitespace-nowrap rounded-full border px-3 py-1 text-[11px] font-medium ${signal.tone}`}
                        >
                          {signal.label}
                        </span>
                      </DecisionSignalPopover>
                    </td>
                    {full && (
                    <td
                      className="py-2 px-3 text-center tabular-nums w-[120px] min-w-[120px] whitespace-nowrap"
                    >
                      <UpsidePopover upside={item.upside} m={m}>
                        {item.upside?.score != null ? (
                          <div className="flex items-center justify-center gap-2">
                            <span className="font-semibold w-[36px] text-right">
                              {fmtNum(item.upside.score, 0)}
                            </span>
                            <span
                              className={`text-[10px] font-medium ${upsideLabelClass(
                                item.upside.label
                              )}`}
                            >
                              {item.upside.label}
                            </span>
                          </div>
                        ) : (
                          <span className="text-muted">—</span>
                        )}
                      </UpsidePopover>
                    </td>
                    )}
                    <td className="py-2 px-3 text-muted max-w-[220px]">
                      <button
                        type="button"
                        className={`max-w-[210px] truncate text-left rounded-md px-1.5 py-0.5 -ml-1.5 transition-colors hover:bg-hover hover:text-fg ${
                          item.note?.length ? "" : "italic"
                        }`}
                        onClick={(e) => startEditNote(item.symbol, item.note, e.currentTarget)}
                        title={item.note?.length ? `Click to edit · ${item.note}` : "Click to add a note"}
                      >
                        {item.note?.length ? item.note : "Add note"}
                      </button>
                    </td>
                    <td className="py-2 px-3">
                      <div className="flex items-center justify-end gap-2">
                        <button
                          type="button"
                          className="text-muted hover:text-fg disabled:opacity-30"
                          onClick={() => movePersisted(item.symbol, -1)}
                          disabled={items[0]?.symbol === item.symbol}
                          title="Move up"
                        >
                          <ChevronUp size={14} />
                        </button>
                        <button
                          type="button"
                          className="text-muted hover:text-fg disabled:opacity-30"
                          onClick={() => movePersisted(item.symbol, 1)}
                          disabled={items[items.length - 1]?.symbol === item.symbol}
                          title="Move down"
                        >
                          <ChevronDown size={14} />
                        </button>
                        <button
                          type="button"
                          className="text-muted hover:text-brand"
                          onClick={() => setDeepDiveSymbol(item.symbol)}
                          title="Deep dive"
                        >
                          <Search size={14} />
                        </button>
                        <a
                          href={`https://www.tradingview.com/chart/?symbol=NSE%3A${encodeURIComponent(
                            item.symbol
                          )}`}
                          target="_blank"
                          rel="noreferrer"
                          className="text-brand hover:underline inline-flex items-center gap-1"
                          title="Open TradingView chart"
                        >
                          <ExternalLink size={13} />
                        </a>
                        <button
                          type="button"
                          className="text-muted hover:text-neg"
                          onClick={() => removePersisted(item.symbol)}
                          title="Remove from watchlist"
                        >
                          <Trash2 size={15} />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {metricsQ.isLoading ? (
        <div className="px-4 py-3 text-xs text-muted border-t border-line">
          Fetching momentum and chart data...
        </div>
      ) : null}
      {metricsQ.error ? (
        <div className="px-4 py-3 text-xs text-neg border-t border-line">
          {metricsQ.error instanceof Error
            ? metricsQ.error.message
            : "Could not load watchlist metrics."}
        </div>
      ) : null}

      {(metricsQ.data?.length ?? 0) > 0 ? (
        <div className="border-t border-line p-4 space-y-5">
          <RelativeStrengthHeatmap
            metrics={metricsQ.data ?? []}
            sectorBySymbol={
              Object.keys(sectorBySymbol).length > 0
                ? sectorBySymbol
                : undefined
            }
            groupBySector={false}
            onSelectSymbol={setDeepDiveSymbol}
            embedded
          />
          <div className="border-t border-line pt-5">
            <LifecycleScatter
              metrics={metricsQ.data ?? []}
              onSelectSymbol={setDeepDiveSymbol}
              embedded
            />
          </div>
        </div>
      ) : null}

      <NoteEditorModal
        open={editingNote !== null}
        symbol={editingNote ?? ""}
        initialValue={editingNoteValue}
        anchorEl={noteAnchor}
        onSave={(value) => {
          if (editingNote) saveNote(editingNote, value);
        }}
        onClose={closeNoteEditor}
      />

      <StockDeepDiveModal
        symbol={deepDiveSymbol ?? ""}
        open={deepDiveSymbol !== null}
        onClose={() => setDeepDiveSymbol(null)}
      />

      <Suspense fallback={null}>
        <DetailedStockChartModal
          open={chartSymbol !== null}
          symbol={chartSymbol}
          metric={
            chartSymbol ? metricsBySymbol.get(chartSymbol) ?? null : null
          }
          trendScore={
            chartSymbol
              ? rows.find((r) => r.symbol === chartSymbol)?.trendScore?.score ?? null
              : null
          }
          trendClassification={
            chartSymbol
              ? rows.find((r) => r.symbol === chartSymbol)?.trendScore?.classification ?? null
              : null
          }
          anchorEl={chartAnchor}
          onClose={() => {
            setChartSymbol(null);
            setChartAnchor(null);
          }}
        />
      </Suspense>
    </div>
  );
}
