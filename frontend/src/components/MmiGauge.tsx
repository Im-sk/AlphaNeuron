import clsx from "clsx";
import { ChevronRight } from "lucide-react";
import type { Mmi } from "@/types/api";
import { SpotlightCard } from "@/components/SpotlightCard";
import { useChartColors, useTheme } from "@/theme/ThemeProvider";

// Tickertape MMI zones & colours (verified from tickertape.in/market-mood-index)
export interface MmiZone {
  from: number;
  to: number;
  /** Bright gauge arc stroke colour. */
  color: string;
  /** WCAG AA (>= 5:1) label colour over sunlit clear Day glass. */
  textLight: string;
  /** WCAG AA label colour over smoked Dark glass. */
  textDark: string;
  label: string;
  description: string;
}

// Colours follow the contrarian convention used by Tickertape: low MMI values
// are good entry opportunities (green), high values are danger (red). This
// aligns with Warren Buffett's maxim quoted on the Tickertape MMI page —
// "be fearful when others are greedy, and greedy when others are fearful".
export const ZONES: MmiZone[] = [
  {
    from: 0,
    to: 30,
    color: "#22c55e",
    textLight: "#15803d",
    textDark: "#4ade80",
    label: "Extreme Fear",
    description:
      "Others are panicking — historically a prime contrarian BUY zone.",
  },
  {
    from: 30,
    to: 50,
    color: "#a3e635",
    textLight: "#3f6212",
    textDark: "#bef264",
    label: "Fear",
    description:
      "Bearish sentiment building — watch for value buys.",
  },
  {
    from: 50,
    to: 70,
    color: "#f97316",
    textLight: "#c2410c",
    textDark: "#fb923c",
    label: "Greed",
    description:
      "Bullish sentiment elevated — consider trimming or booking profits.",
  },
  {
    from: 70,
    to: 100,
    color: "#ef4444",
    textLight: "#b91c1c",
    textDark: "#f87171",
    label: "Extreme Greed",
    description:
      "Market overbought — caution on fresh longs; others are greedy.",
  },
];

export function getZone(value: number): MmiZone {
  for (const z of ZONES) {
    if (value >= z.from && value < z.to) return z;
  }
  return ZONES[ZONES.length - 1];
}

// Gauge geometry (shared between compact & full-size variants). The SVG
// uses a 120-wide viewBox that the caller can scale with CSS.
const CX = 60;
const CY = 60;
const RADIUS = 50;
const ARC_LEN = Math.PI * RADIUS;
const SEGMENT_GAP = 2.5;

function segmentDashStyle(from: number, to: number) {
  const skip = (from / 100) * ARC_LEN;
  const visible = ((to - from) / 100) * ARC_LEN;
  const rendered = Math.max(0, visible - SEGMENT_GAP);
  return {
    strokeDasharray: `${rendered} ${ARC_LEN}`,
    strokeDashoffset: -skip,
  };
}

function pointerCoords(value: number) {
  const pct = Math.max(0, Math.min(100, value)) / 100;
  const angle = Math.PI - pct * Math.PI;
  const inner = 14;
  const outer = RADIUS - 2;
  return {
    tipX: CX + outer * Math.cos(angle),
    tipY: CY - outer * Math.sin(angle),
    baseX: CX + inner * Math.cos(angle),
    baseY: CY - inner * Math.sin(angle),
  };
}

/**
 * Reusable SVG arc. Callers pass their own width via className.
 * `showValue` places the numeric value inside the arc (useful for the modal).
 */
export function MmiArc({
  value,
  className,
  showValue = false,
}: {
  value: number | null;
  className?: string;
  showValue?: boolean;
}) {
  const colors = useChartColors();
  const ptr = value !== null ? pointerCoords(value) : null;
  const displayValue =
    value === null
      ? "—"
      : Number.isInteger(value)
      ? value.toFixed(0)
      : value.toFixed(1);

  return (
    <svg viewBox="0 0 120 80" className={className}>
      <path
        d={`M ${CX - RADIUS} ${CY} A ${RADIUS} ${RADIUS} 0 0 1 ${CX + RADIUS} ${CY}`}
        fill="none"
        stroke={colors.trackMuted}
        strokeWidth={10}
        strokeLinecap="butt"
      />
      {ZONES.map((z) => (
        <path
          key={z.from}
          d={`M ${CX - RADIUS} ${CY} A ${RADIUS} ${RADIUS} 0 0 1 ${CX + RADIUS} ${CY}`}
          fill="none"
          stroke={z.color}
          strokeWidth={10}
          strokeLinecap="butt"
          {...segmentDashStyle(z.from, z.to)}
        />
      ))}
      {ptr ? (
        <>
          <line
            x1={ptr.baseX}
            y1={ptr.baseY}
            x2={ptr.tipX}
            y2={ptr.tipY}
            stroke="currentColor"
            strokeWidth={2.5}
            strokeLinecap="round"
            style={{ transition: "all 500ms ease" }}
          />
          <circle cx={CX} cy={CY} r={4} fill="currentColor" />
          <circle cx={CX} cy={CY} r={2} fill={colors.surface} />
        </>
      ) : null}
      {showValue ? (
        <text
          x={CX}
          y={76}
          textAnchor="middle"
          fill="currentColor"
          className="font-semibold"
          style={{ fontSize: 14 }}
        >
          {displayValue}
        </text>
      ) : null}
    </svg>
  );
}

interface Props {
  mmi?: Mmi;
  loading?: boolean;
  onClick?: () => void;
  /** Larger presentation for dashboard hero rows. */
  size?: "default" | "hero";
  /**
   * With `size="hero"`, render a bright card for sitting on dark gradient heroes
   * (Tickertape-style blue band).
   */
  onHeroDark?: boolean;
}

/**
 * Compact MMI tile designed to sit alongside KPI cards in the Home header row.
 * Clickable when `onClick` is provided — typically opens the detail modal.
 */
export function MmiGauge({
  mmi,
  loading,
  onClick,
  size = "default",
  onHeroDark = false,
}: Props) {
  const { theme } = useTheme();
  const isDark = theme === "dark";
  const value = mmi?.value ?? null;
  const zone = value !== null ? getZone(value) : null;
  const zoneLabel = mmi?.zone ?? zone?.label ?? (value !== null ? "—" : "Unknown");
  const zoneTextHex = zone
    ? isDark
      ? zone.textDark
      : zone.textLight
    : isDark
      ? "#94a3b8"
      : "#334155";
  const displayValue = loading
    ? "…"
    : value === null
    ? "—"
    : Number.isInteger(value)
    ? value.toFixed(0)
    : value.toFixed(1);

  const Wrapper: React.ElementType = onClick ? "button" : "div";
  const hero = size === "hero";
  const heroSurfaceDark = hero && onHeroDark;

  return (
    <SpotlightCard className="w-full h-full rounded-[14px]">
      <Wrapper
        {...(onClick ? ({ type: "button" as const } as const) : {})}
        onClick={onClick}
        className={clsx(
          "relative z-[1] h-full flex flex-col justify-between overflow-hidden text-left w-full rounded-[14px] transition-all duration-150",
          hero ? "glass-card p-5 sm:p-6" : "glass-well p-3.5",
          heroSurfaceDark && "ring-1 ring-white/25 dark:ring-white/10",
          onClick &&
            "card-hover cursor-pointer hover:bg-white/35 dark:hover:bg-white/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/60"
        )}
      >
        <div className="flex items-center justify-between gap-2">
          <div className="kpi-label">Market Mood</div>
          {onClick ? (
            <ChevronRight
              size={hero ? 16 : 14}
              className="shrink-0 text-muted"
            />
          ) : null}
        </div>
        <div
          className={clsx(
            "flex items-center gap-3",
            hero ? "mt-3" : "mt-1 gap-2"
          )}
        >
          <MmiArc
            value={value}
            className={clsx(
              "shrink-0 text-fg",
              hero ? "h-[4.75rem] w-[7.25rem]" : "h-14 w-20"
            )}
          />
          <div className="min-w-0">
            <div
              className={clsx(
                "font-semibold tabular-nums leading-tight text-fg",
                hero ? "text-3xl sm:text-[2rem]" : "text-2xl"
              )}
            >
              {displayValue}
            </div>
            <div
              className={clsx(
                "font-semibold truncate",
                hero ? "text-base mt-0.5" : "text-sm"
              )}
              style={{ color: zoneTextHex }}
            >
              {zoneLabel}
            </div>
            {hero ? (
              <p className="mt-2 text-xs leading-snug max-w-[14rem] text-muted">
                Tickertape-style contrarian zones · tap for detail
              </p>
            ) : null}
          </div>
        </div>
      </Wrapper>
    </SpotlightCard>
  );
}
