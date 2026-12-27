import clsx from "clsx";

export type ScoreRingTone = "auto" | "brand" | "pos" | "warn" | "neg" | "neutral";

export interface ScoreRingProps {
  /** Numeric score (e.g. 0–100). When null/undefined, renders an empty ring with "—". */
  value: number | null | undefined;
  /** Denominator for fill percentage (default 100). */
  max?: number;
  /** Outer SVG diameter in px (default 48). */
  size?: number;
  /** Ring stroke thickness in px (default 4.5). */
  strokeWidth?: number;
  /** Optional custom center text (defaults to rounded numeric value or "—"). */
  displayValue?: string;
  /** Optional short label rendered below the ring. */
  label?: string;
  /** Stroke & semantic color mode (default "auto": ≥65 pos, ≥45 brand/warn, <45 neg). */
  tone?: ScoreRingTone;
  /** Optional accessible label. */
  ariaLabel?: string;
  className?: string;
}

function resolveStroke(tone: ScoreRingTone, pct: number, hasVal: boolean): string {
  if (!hasVal) return "stroke-muted/30";
  if (tone === "brand") return "stroke-brand";
  if (tone === "pos") return "stroke-pos";
  if (tone === "warn") return "stroke-warn";
  if (tone === "neg") return "stroke-neg";
  if (tone === "neutral") return "stroke-muted";
  if (pct >= 65) return "stroke-pos";
  if (pct >= 50) return "stroke-brand";
  if (pct >= 35) return "stroke-warn";
  return "stroke-neg";
}

export function ScoreRing({
  value,
  max = 100,
  size = 48,
  strokeWidth = 4.5,
  displayValue,
  label,
  tone = "auto",
  ariaLabel,
  className,
}: ScoreRingProps) {
  const hasVal = typeof value === "number" && Number.isFinite(value);
  const safeMax = max > 0 ? max : 100;
  const pct = hasVal ? Math.max(0, Math.min(100, (value / safeMax) * 100)) : 0;
  const r = (size - strokeWidth) / 2;
  const circ = 2 * Math.PI * r;
  const dash = (pct / 100) * circ;
  const strokeCls = resolveStroke(tone, pct, hasVal);
  const text =
    displayValue ??
    (hasVal ? String(Math.round(value)) : "—");
  const fontSize =
    size <= 38
      ? "text-[10px]"
      : size <= 46
        ? "text-[11px]"
        : size <= 56
          ? "text-xs"
          : "text-sm";

  return (
    <div
      className={clsx("inline-flex flex-col items-center gap-1 shrink-0", className)}
      role="meter"
      aria-label={ariaLabel ?? label ?? "Score"}
      aria-valuemin={0}
      aria-valuemax={safeMax}
      aria-valuenow={hasVal ? Math.round(value * 10) / 10 : undefined}
    >
      <div
        className="relative inline-flex items-center justify-center shrink-0"
        style={{ width: size, height: size }}
      >
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={r}
            fill="none"
            stroke="var(--track-bg)"
            strokeWidth={strokeWidth}
          />
          {hasVal && pct > 0 ? (
            <circle
              cx={size / 2}
              cy={size / 2}
              r={r}
              fill="none"
              className={clsx(strokeCls, "transition-[stroke-dasharray] duration-300")}
              strokeWidth={strokeWidth}
              strokeLinecap="round"
              strokeDasharray={`${dash} ${circ}`}
              transform={`rotate(-90 ${size / 2} ${size / 2})`}
            />
          ) : null}
        </svg>
        <span
          className={clsx(
            "absolute inset-0 flex items-center justify-center font-semibold tabular-nums leading-none text-fg",
            fontSize
          )}
        >
          {text}
        </span>
      </div>
      {label ? (
        <span className="text-[10px] font-medium text-muted leading-none truncate max-w-[72px]">
          {label}
        </span>
      ) : null}
    </div>
  );
}
