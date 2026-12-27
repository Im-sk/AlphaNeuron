/**
 * D13 — Stock deep dive section bodies (header, what's changed, score history, lifecycle).
 * GrowthScenariosCard / SectorRankingCard / SignalTimeline / QualityScores are composed
 * from the modal shell (or thin wrappers below).
 */

import { useMemo } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";
import clsx from "clsx";
import type { MetricChangeDetail, StockMetricChangeItem, WatchlistMetric } from "@/types/api";
import type { ScoreHistoryPoint, StockUnifiedSnapshot } from "@/types/stockDeepDive";
import { LifecycleScatter } from "@/components/LifecycleScatter";
import { QualityScoresCard } from "@/components/QualityScoresCard";
import { SignalTimelineChart } from "@/components/SignalTimelineChart";
import { ScoreExplainPopover } from "@/components/ScoreExplainPopover";
import { useChartColors } from "@/theme/ThemeProvider";
import { glassPopoverTheme, isDarkTheme } from "@/lib/glassPopoverTheme";
import { GlassPopoverMiniTile } from "@/components/GlassPopover";
import { fmtNum, fmtPct, signClass } from "@/lib/format";

const CHANGE_LABELS: Record<string, string> = {
  growth_visibility: "GV",
  mps: "MPS",
  nms: "NMS",
  frgs: "FRGS",
  phase_label: "Phase",
  nms_band: "NMS band",
  egr_label: "EGR",
  risk_label: "Risk",
};

export function SectionSkeleton({ height = 120 }: { height?: number }) {
  return (
    <div
      className="card p-4 animate-pulse"
      style={{ minHeight: height }}
      aria-hidden
    >
      <div className="h-3 w-28 rounded bg-muted/20" />
      <div className="mt-3 h-2 w-full rounded bg-muted/15" />
      <div className="mt-2 h-2 w-4/5 rounded bg-muted/10" />
    </div>
  );
}

export function SectionError({ title, message }: { title: string; message: string }) {
  return (
    <section className="card p-4" style={{ minHeight: 72 }}>
      <h3 className="text-sm font-semibold">{title}</h3>
      <p className="mt-2 text-[11px] text-neg">{message}</p>
    </section>
  );
}

function phaseBadgeClass(phase: string | null | undefined): string {
  switch (phase) {
    case "Recognition":
      return "bg-pos/15 text-pos";
    case "Momentum":
      return "bg-brand/15 text-brand";
    case "Accumulation":
      return "bg-emerald-500/10 text-emerald-600 dark:text-emerald-300";
    case "Euphoric":
      return "bg-orange-500/15 text-orange-600 dark:text-orange-300";
    case "Post-Mania":
      return "bg-neg/15 text-neg";
    default:
      return "bg-muted/20 text-muted";
  }
}

function riskBadgeClass(risk: string | null | undefined): string {
  const r = (risk ?? "").toLowerCase();
  if (r.includes("high") || r.includes("elevated")) return "bg-neg/15 text-neg";
  if (r.includes("low")) return "bg-pos/15 text-pos";
  if (r.includes("med")) return "bg-amber-500/15 text-amber-600 dark:text-amber-300";
  return "bg-muted/20 text-muted";
}

/** Short decision-style blurb from unified snapshot columns only. */
export function buildDecisionSummary(snap: StockUnifiedSnapshot): string {
  const bits: string[] = [];
  if (snap.phase_label) bits.push(`${snap.phase_label} phase`);
  if (snap.nms_band) bits.push(`${snap.nms_band.replace(/_/g, " ")} NMS`);
  if (snap.risk_label) bits.push(`${snap.risk_label} risk`);

  const scores: string[] = [];
  if (snap.growth_visibility != null) scores.push(`GV ${fmtNum(snap.growth_visibility, 0)}`);
  if (snap.mps != null) scores.push(`MPS ${fmtNum(snap.mps, 0)}`);
  if (snap.nms != null) scores.push(`NMS ${fmtNum(snap.nms, 0)}`);
  if (scores.length) bits.push(scores.join(" · "));

  const fund: string[] = [];
  if (snap.fundamental_score != null) fund.push(`FS ${fmtNum(snap.fundamental_score, 0)}`);
  if (snap.momentum_score != null) fund.push(`MS ${fmtNum(snap.momentum_score, 0)}`);
  if (snap.pe != null) fund.push(`PE ${fmtNum(snap.pe, 1)}`);
  if (snap.roe != null) fund.push(`ROE ${fmtNum(snap.roe, 0)}%`);
  if (fund.length) bits.push(fund.join(" · "));

  if (bits.length === 0) return "Unified snapshot available — limited score coverage.";
  return bits.join(" — ");
}

function fmtMcapCr(raw: number | null | undefined): string | null {
  if (raw == null || !Number.isFinite(raw) || raw <= 0) return null;
  const cr = raw >= 1e7 ? raw / 1e7 : raw;
  return `₹${Math.round(cr).toLocaleString("en-IN")} Cr`;
}

function capBucket(raw: number | null | undefined): string | null {
  if (raw == null || !Number.isFinite(raw) || raw <= 0) return null;
  const cr = raw >= 1e7 ? raw / 1e7 : raw;
  if (cr >= 50_000) return "Large Cap";
  if (cr >= 15_000) return "Mid Cap";
  return "Small Cap";
}

export function DeepDiveHeader({
  symbol,
  snap,
  isLoading,
  isPlaceholder,
  errorMessage,
}: {
  symbol: string;
  snap: StockUnifiedSnapshot | null;
  isLoading: boolean;
  isPlaceholder?: boolean;
  errorMessage?: string | null;
}) {
  const dayPct = snap?.day_change_pct ?? null;
  // stock_unified_snapshot stores return_1y as decimal ratio (e.g. 1.726 = +172.6%)
  const ret1y = snap?.return_1y != null ? snap.return_1y * 100 : null;
  const mcapText = fmtMcapCr(snap?.market_cap);
  const mcapCap = capBucket(snap?.market_cap);
  const summary = snap ? buildDecisionSummary(snap) : null;

  return (
    <header
      className={clsx(
        "pb-3.5 border-b border-line transition-opacity",
        isPlaceholder && "opacity-60"
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-2.5">
            <h2 id="stock-deep-dive-title" className="text-xl font-semibold tracking-tight tabular-nums text-fg">
              {symbol}
            </h2>
            <span className="text-lg sm:text-xl font-semibold tabular-nums text-fg">
              {snap?.last_price != null ? `₹${fmtNum(snap.last_price, 2)}` : isLoading ? "…" : "—"}
            </span>
            {dayPct != null ? (
              <span className={clsx("text-xs font-medium tabular-nums", signClass(dayPct))}>
                {fmtPct(dayPct)} <span className="text-muted font-normal">day</span>
              </span>
            ) : null}
            {ret1y != null ? (
              <span className={clsx("text-xs font-medium tabular-nums", signClass(ret1y))}>
                {fmtPct(ret1y)} <span className="text-muted font-normal">(1Y)</span>
              </span>
            ) : null}
          </div>
          {snap?.sector ? (
            <p className="text-xs text-muted mt-0.5">{snap.sector}</p>
          ) : isLoading ? (
            <p className="text-xs text-muted mt-0.5">Loading…</p>
          ) : null}
        </div>
        {mcapText ? (
          <div className="text-right shrink-0">
            <div className="text-sm sm:text-base font-semibold tabular-nums text-fg">
              {mcapText}
            </div>
            {mcapCap ? (
              <div className="text-[11px] text-muted">{mcapCap}</div>
            ) : null}
          </div>
        ) : null}
      </div>

      {errorMessage ? (
        <p className="mt-2.5 text-[11px] text-neg">{errorMessage}</p>
      ) : null}

      {snap ? (
        <>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {snap.phase_label ? (
              <span
                className={clsx(
                  "text-[10px] px-2 py-0.5 rounded-full font-medium",
                  phaseBadgeClass(snap.phase_label)
                )}
              >
                {snap.phase_label}
              </span>
            ) : null}
            {snap.nms != null || snap.nms_band ? (
              <ScoreExplainPopover symbol={symbol} scoreType="nms">
                <span className="text-[10px] px-2 py-0.5 rounded-full font-medium bg-brand/15 text-brand">
                  NMS{" "}
                  {snap.nms != null ? fmtNum(snap.nms, 0) : "—"}
                  {snap.nms_band ? ` · ${snap.nms_band}` : ""}
                </span>
              </ScoreExplainPopover>
            ) : null}
            {snap.risk_label ? (
              <span
                className={clsx(
                  "text-[10px] px-2 py-0.5 rounded-full font-medium",
                  riskBadgeClass(snap.risk_label)
                )}
              >
                Risk {snap.risk_label}
              </span>
            ) : null}
            {snap.growth_visibility != null ? (
              <ScoreExplainPopover symbol={symbol} scoreType="growth_visibility">
                <span className="text-[10px] px-2 py-0.5 rounded-full font-medium bg-muted/20 text-muted">
                  GV {fmtNum(snap.growth_visibility, 0)}
                </span>
              </ScoreExplainPopover>
            ) : null}
            {snap.mps != null ? (
              <ScoreExplainPopover symbol={symbol} scoreType="mps">
                <span className="text-[10px] px-2 py-0.5 rounded-full font-medium bg-muted/20 text-muted">
                  MPS {fmtNum(snap.mps, 0)}
                </span>
              </ScoreExplainPopover>
            ) : null}
          </div>
          {summary ? (
            <p className="mt-2 text-[12px] text-muted leading-relaxed">{summary}</p>
          ) : null}
        </>
      ) : null}
    </header>
  );
}

function ChangeChip({ k, c }: { k: string; c: MetricChangeDetail }) {
  const numeric = c.delta != null;
  const up = numeric && (c.delta as number) > 0;
  const tone = !numeric
    ? "bg-brand/10 text-brand"
    : up
      ? "bg-pos/15 text-pos"
      : "bg-neg/15 text-neg";
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${tone}`}
    >
      {CHANGE_LABELS[k] ?? k} {String(c.before)}→{String(c.after)}
      {numeric ? ` (${up ? "+" : ""}${c.delta})` : ""}
    </span>
  );
}

export function WhatsChangedSection({
  items,
  days,
  isLoading,
  isError,
  errorMessage,
  isPlaceholder,
}: {
  items: StockMetricChangeItem[];
  days: number;
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
  isPlaceholder?: boolean;
}) {
  if (isLoading && items.length === 0) {
    return <SectionSkeleton height={100} />;
  }
  if (isError) {
    return (
      <SectionError
        title="What's Changed"
        message={errorMessage ?? "Unavailable"}
      />
    );
  }
  if (items.length === 0) return null;

  return (
    <section
      className={clsx("card p-4 transition-opacity", isPlaceholder && "opacity-60")}
      style={{ minHeight: 100 }}
    >
      <div className="mb-2 flex items-baseline justify-between">
        <h3 className="text-sm font-semibold">What&apos;s Changed</h3>
        <span className="text-[11px] text-muted">last {days} days</span>
      </div>
      <ul className="divide-y divide-line max-h-48 overflow-y-auto">
        {items.map((it) => (
          <li
            key={`${it.symbol}-${it.change_date}-${it.headline ?? ""}`}
            className="flex flex-wrap items-center gap-2 py-2"
          >
            <span className="text-[11px] text-muted w-36 shrink-0">
              {it.quarter_label ? `${it.quarter_label} · ` : ""}
              {it.change_date}
            </span>
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(it.changes).map(([k, c]) => (
                <ChangeChip key={k} k={k} c={c} />
              ))}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

type HistoryRow = {
  date: string;
  label: string;
  growth_visibility: number | null;
  mps: number | null;
};

function ScoreHistoryTooltip({ active, payload, label }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const dark = isDarkTheme();
  const T = glassPopoverTheme(dark);
  const row = payload[0]?.payload as HistoryRow | undefined;
  if (!row) return null;

  return (
    <div
      className="dropdown-open overflow-hidden pointer-events-none"
      style={{ borderRadius: 18, minWidth: 200, ...T.card }}
    >
      <div className="px-3.5 pt-3 pb-2" style={{ borderBottom: `1px solid ${T.divider}` }}>
        <div
          className="text-[10px] font-semibold uppercase tracking-[0.12em]"
          style={{ color: T.label }}
        >
          {String(label ?? row.label)}
        </div>
      </div>
      <div className="p-3 grid grid-cols-1 gap-2">
        <GlassPopoverMiniTile
          label="Growth visibility"
          value={row.growth_visibility != null ? fmtNum(row.growth_visibility, 1) : "—"}
          theme={T}
        />
        <GlassPopoverMiniTile
          label="MPS"
          value={row.mps != null ? fmtNum(row.mps, 1) : "—"}
          theme={T}
        />
      </div>
    </div>
  );
}

export function ScoreHistorySection({
  points,
  isLoading,
  isError,
  errorMessage,
  isPlaceholder,
}: {
  points: ScoreHistoryPoint[];
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
  isPlaceholder?: boolean;
}) {
  const colors = useChartColors();

  const chartData = useMemo((): HistoryRow[] => {
    const rows = [...points].reverse();
    return rows.map((p) => ({
      date: p.date,
      label: p.date.length >= 10 ? p.date.slice(5) : p.date,
      growth_visibility: p.growth_visibility ?? null,
      mps: p.mps ?? null,
    }));
  }, [points]);

  const hasSeries = chartData.some(
    (r) => r.growth_visibility != null || r.mps != null
  );

  if (isLoading && points.length === 0) {
    return <SectionSkeleton height={220} />;
  }
  if (isError) {
    return (
      <SectionError
        title="Score history"
        message={errorMessage ?? "Unavailable"}
      />
    );
  }
  if (!hasSeries || chartData.length === 0) return null;

  return (
    <section
      className={clsx("card p-4 transition-opacity", isPlaceholder && "opacity-60")}
      style={{ minHeight: 220 }}
    >
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold">Score history</h3>
        <span className="text-[11px] text-muted">GV · MPS</span>
      </div>
      <div className="w-full" style={{ height: 180 }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
            <CartesianGrid stroke={colors.grid} vertical={false} />
            <XAxis
              dataKey="label"
              tick={{ fill: colors.axis, fontSize: 10 }}
              tickLine={false}
              axisLine={false}
              label={{
                value: "Date",
                position: "insideBottom",
                offset: -2,
                fill: colors.axis,
                fontSize: 10,
              }}
            />
            <YAxis
              domain={[0, 100]}
              tick={{ fill: colors.axis, fontSize: 10 }}
              tickLine={false}
              axisLine={false}
              width={36}
              label={{
                value: "Score",
                angle: -90,
                position: "insideLeft",
                fill: colors.axis,
                fontSize: 10,
              }}
            />
            <Tooltip content={<ScoreHistoryTooltip />} />
            <Legend
              wrapperStyle={{ fontSize: 11, color: colors.axis }}
              iconType="line"
            />
            <Line
              type="monotone"
              dataKey="growth_visibility"
              name="GV"
              stroke="#22c55e"
              strokeWidth={2}
              dot={false}
              connectNulls
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="mps"
              name="MPS"
              stroke="#6366f1"
              strokeWidth={2}
              dot={false}
              connectNulls
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

export function LifecycleSection({
  metric,
  isLoading,
  isError,
  errorMessage,
  isPlaceholder,
}: {
  metric: WatchlistMetric | null;
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
  isPlaceholder?: boolean;
}) {
  const hasCoords =
    metric != null &&
    metric.lifecycle_x != null &&
    metric.lifecycle_y != null &&
    !Number.isNaN(metric.lifecycle_x) &&
    !Number.isNaN(metric.lifecycle_y);

  if (isLoading && !hasCoords) {
    return <SectionSkeleton height={280} />;
  }
  if (isError) {
    return (
      <SectionError
        title="Lifecycle"
        message={errorMessage ?? "Unavailable"}
      />
    );
  }
  if (!hasCoords || !metric) return null;

  return (
    <div className={clsx("transition-opacity", isPlaceholder && "opacity-60")}>
      <LifecycleScatter metrics={[metric]} height={260} showZones />
    </div>
  );
}

/** Independent signal timeline — own loading/empty; minHeight keeps modal layout stable. */
export function SignalTimelineSection({
  symbol,
  days = 180,
}: {
  symbol: string;
  days?: number;
}) {
  if (!symbol?.trim()) return null;
  return (
    <div style={{ minHeight: 276 }}>
      <SignalTimelineChart symbol={symbol} days={days} />
    </div>
  );
}

/** Independent quality scores — own loading/error; minHeight keeps modal layout stable. */
export function QualityScoresSection({ symbol }: { symbol: string }) {
  if (!symbol?.trim()) return null;
  return (
    <div style={{ minHeight: 160 }}>
      <QualityScoresCard symbol={symbol} />
    </div>
  );
}
