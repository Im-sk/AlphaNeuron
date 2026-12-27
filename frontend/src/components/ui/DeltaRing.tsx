/**
 * DeltaRing & DeltaDumbbell — Paired-arc Before → After visualizers.
 *
 * Inspired by Zyna Delta Ring & Candor Score Ring fintech patterns:
 * - Inner faint dashed arc = `before` baseline (0–max)
 * - Outer solid arc = `after` current score, with the changed segment
 *   highlighted in bright green (gain) or red (drop)
 * - Signed delta (+6.4 / −5.2) centered inside the ring
 */

import clsx from "clsx";

export interface DeltaRingProps {
  before: number | null | undefined;
  after: number | null | undefined;
  delta?: number | null | undefined;
  max?: number;
  size?: number;
  /** What to print in the ring center: "delta" (default, e.g. +6.4) or "after" (e.g. 72). */
  centerMode?: "delta" | "after";
  ariaLabel?: string;
  className?: string;
}

export function DeltaRing({
  before,
  after,
  delta,
  max = 100,
  size = 52,
  centerMode = "delta",
  ariaLabel,
  className,
}: DeltaRingProps) {
  const safeMax = max > 0 ? max : 100;
  const hasBefore = typeof before === "number" && Number.isFinite(before);
  const hasAfter = typeof after === "number" && Number.isFinite(after);
  const computedDelta =
    typeof delta === "number" && Number.isFinite(delta)
      ? delta
      : hasBefore && hasAfter
        ? after - before
        : null;

  const bPct = hasBefore ? Math.max(0, Math.min(100, (before / safeMax) * 100)) : 0;
  const aPct = hasAfter ? Math.max(0, Math.min(100, (after / safeMax) * 100)) : 0;
  const isUp = (computedDelta ?? 0) > 0;
  const isDown = (computedDelta ?? 0) < 0;

  const outerStroke = 4.5;
  const innerStroke = 2;
  const cx = size / 2;
  const cy = size / 2;
  const rOuter = (size - outerStroke) / 2;
  const rInner = Math.max(6, rOuter - 5);
  const circOuter = 2 * Math.PI * rOuter;
  const circInner = 2 * Math.PI * rInner;

  // Base overlap arc (0 → min(before, after)) + highlighted change segment
  const basePct = hasBefore && hasAfter ? Math.min(bPct, aPct) : 0;
  const spanPct = hasBefore && hasAfter ? Math.abs(aPct - bPct) : aPct;
  const baseLen = (basePct / 100) * circOuter;
  const spanLen = (spanPct / 100) * circOuter;
  const spanStartDeg = -90 + (basePct / 100) * 360;
  const innerLen = (bPct / 100) * circInner;

  const deltaStrokeCls = isUp
    ? "stroke-pos"
    : isDown
      ? "stroke-neg"
      : "stroke-brand";
  const textToneCls = isUp
    ? "text-pos-strong dark:text-pos"
    : isDown
      ? "text-neg-strong dark:text-neg"
      : "text-fg";

  const centerText =
    centerMode === "after"
      ? hasAfter
        ? String(Math.round(after))
        : "—"
      : computedDelta != null
        ? `${computedDelta > 0 ? "+" : ""}${Math.abs(computedDelta) >= 10 ? computedDelta.toFixed(0) : computedDelta.toFixed(1)}`
        : hasAfter
          ? String(Math.round(after))
          : "—";

  const fontSize = size <= 44 ? "text-[10px]" : size <= 54 ? "text-[11px]" : "text-xs";

  return (
    <div
      className={clsx("relative inline-flex items-center justify-center shrink-0", className)}
      style={{ width: size, height: size }}
      role="img"
      aria-label={
        ariaLabel ??
        `Score moved from ${hasBefore ? before.toFixed(1) : "unknown"} to ${hasAfter ? after.toFixed(1) : "unknown"}`
      }
      title={
        hasBefore && hasAfter
          ? `${before.toFixed(1)} → ${after.toFixed(1)} (${computedDelta != null && computedDelta > 0 ? "+" : ""}${computedDelta?.toFixed(1) ?? "0"})`
          : undefined
      }
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
        {/* Outer base track */}
        <circle
          cx={cx}
          cy={cy}
          r={rOuter}
          fill="none"
          stroke="var(--track-bg)"
          strokeWidth={outerStroke}
        />

        {/* Inner dashed baseline arc (`before` score) */}
        {hasBefore && bPct > 0 ? (
          <circle
            cx={cx}
            cy={cy}
            r={rInner}
            fill="none"
            className="stroke-muted/45"
            strokeWidth={innerStroke}
            strokeDasharray={`${innerLen} ${circInner}`}
            transform={`rotate(-90 ${cx} ${cy})`}
          />
        ) : null}

        {/* Outer preserved baseline arc (0 → min(before, after)) */}
        {basePct > 0 ? (
          <circle
            cx={cx}
            cy={cy}
            r={rOuter}
            fill="none"
            className="stroke-fg/25 dark:stroke-white/25"
            strokeWidth={outerStroke}
            strokeLinecap="round"
            strokeDasharray={`${baseLen} ${circOuter}`}
            transform={`rotate(-90 ${cx} ${cy})`}
          />
        ) : null}

        {/* Highlighted Delta Arc (min → max in vivid Green for gain or Red for drop) */}
        {spanPct > 0 ? (
          <circle
            cx={cx}
            cy={cy}
            r={rOuter}
            fill="none"
            className={clsx(deltaStrokeCls, "transition-[stroke-dasharray] duration-300")}
            strokeWidth={outerStroke}
            strokeLinecap="round"
            strokeDasharray={`${Math.max(2.5, spanLen)} ${circOuter}`}
            transform={`rotate(${spanStartDeg} ${cx} ${cy})`}
          />
        ) : null}
      </svg>
      <span
        className={clsx(
          "absolute inset-0 flex items-center justify-center font-semibold tabular-nums leading-none",
          fontSize,
          centerMode === "delta" ? textToneCls : "text-fg"
        )}
      >
        {centerText}
      </span>
    </div>
  );
}

/** Compact horizontal Before ○━━● After dumbbell track on a 0–100 scale. */
export function DeltaDumbbell({
  before,
  after,
  max = 100,
  className,
}: {
  before: number | null | undefined;
  after: number | null | undefined;
  max?: number;
  className?: string;
}) {
  const hasB = typeof before === "number" && Number.isFinite(before);
  const hasA = typeof after === "number" && Number.isFinite(after);
  if (!hasB || !hasA) return null;

  const safeMax = max > 0 ? max : 100;
  const bPct = Math.max(0, Math.min(100, (before / safeMax) * 100));
  const aPct = Math.max(0, Math.min(100, (after / safeMax) * 100));
  const lo = Math.min(bPct, aPct);
  const span = Math.abs(aPct - bPct);
  const up = after >= before;

  return (
    <div className={clsx("flex items-center gap-2 text-[11px] tabular-nums", className)}>
      <span className="text-muted shrink-0">{before.toFixed(1)}</span>
      <div className="relative flex-1 h-1.5 rounded-full bg-fg/[0.08] dark:bg-white/[0.10] min-w-[48px]">
        <div
          className={clsx(
            "absolute top-0 bottom-0 rounded-full",
            up ? "bg-pos/80" : "bg-neg/80"
          )}
          style={{ left: `${lo}%`, width: `${Math.max(2, span)}%` }}
        />
        {/* Hollow before dot */}
        <span
          className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-2 h-2 rounded-full bg-card border-[1.5px] border-muted"
          style={{ left: `${bPct}%` }}
        />
        {/* Solid after dot */}
        <span
          className={clsx(
            "absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-2.5 h-2.5 rounded-full shadow-sm",
            up ? "bg-pos" : "bg-neg"
          )}
          style={{ left: `${aPct}%` }}
        />
      </div>
      <span className="font-semibold text-fg shrink-0">{after.toFixed(1)}</span>
    </div>
  );
}
