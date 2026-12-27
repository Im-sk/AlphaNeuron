/**
 * B6 — Lifecycle scatter: exact spec-bounded zones × Rerating Phase map.
 *
 * Institutional presentation:
 *   - Exact 4 measured spec zone regions from `lib/lifecycle.ts` (Gold zone,
 *     Euphoria, Momentum chase, Value trap; unshaded = Neutral / Transition).
 *   - Clean 1-line typographic zone titles (no opaque boxes inside the plot)
 *     automatically tucked into each zone's clearest corner away from dots.
 *   - Unified collision solver reserves both dot footprints and zone titles so
 *     stock labels never collide with zone titles or each other.
 */

import { useCallback, useMemo, useState } from "react";
import clsx from "clsx";
import {
  CartesianGrid,
  Cell,
  Label,
  ReferenceArea,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  type LabelProps,
  type TooltipProps,
} from "recharts";
import type { WatchlistMetric } from "@/types/api";
import { useTheme } from "@/theme/ThemeProvider";
import { glassPopoverTheme } from "@/lib/glassPopoverTheme";
import { GlassPopoverMiniTile } from "@/components/GlassPopover";
import {
  LIFECYCLE_AXIS,
  NEUTRAL_ZONE_META,
  PHASE_ZONE_SHADES,
  ZONE_BY_ID,
  filterLifecyclePoints,
  legendPhases,
  normalizePhase,
  phaseColor,
  type LifecyclePoint,
  type LifecycleZoneDef,
  type LifecycleZoneId,
} from "@/lib/lifecycle";

export interface LifecycleScatterProps {
  metrics: WatchlistMetric[];
  onSelectSymbol?: (symbol: string) => void;
  /** Chart height in px (default 380). */
  height?: number;
  /** Show exact spec zone regions and corner titles. */
  showZones?: boolean;
  /** Custom heading (default "Lifecycle map"). */
  title?: string;
  /** Custom subtitle (e.g. Holdings vs Watchlist scope). */
  subtitle?: string;
  /** Omit outer .card chrome when embedded inside a parent card. */
  embedded?: boolean;
  className?: string;
}

type Box = { x1: number; y1: number; x2: number; y2: number };
type Corner = "tl" | "tr" | "bl" | "br";

type LabelPlacement = {
  dx: number;
  dy: number;
  anchor: "start" | "end" | "middle";
  leader: boolean;
};

const PLOT_W = 780;
const PLOT_H = 330;

const PREFERRED_CORNER: Record<LifecycleZoneDef["id"], Corner> = {
  gold: "tl",
  euphoria: "tr",
  "momentum-chase": "br",
  "value-trap": "bl",
};

/**
 * Pick the clearest corner inside each visible zone rectangle (maximizing
 * distance to the nearest plotted dot) so zone titles NEVER sit on top of stocks.
 */
function pickZoneCorners(
  zones: LifecycleZoneDef[],
  points: LifecyclePoint[],
  xDomain: [number, number],
  yDomain: [number, number]
): {
  corners: Map<LifecycleZoneDef["id"], Corner>;
  reservedBoxes: Box[];
} {
  const xSpan = Math.max(0.05, xDomain[1] - xDomain[0]);
  const ySpan = Math.max(0.05, yDomain[1] - yDomain[0]);
  const dotCoords = points.map((p) => ({
    x: ((p.x - xDomain[0]) / xSpan) * PLOT_W,
    y: ((yDomain[1] - p.y) / ySpan) * PLOT_H,
  }));

  const corners = new Map<LifecycleZoneDef["id"], Corner>();
  const reservedBoxes: Box[] = [];

  for (const z of zones) {
    const cx1 = Math.max(z.x1, xDomain[0]);
    const cx2 = Math.min(z.x2, xDomain[1]);
    const cy1 = Math.max(z.y1, yDomain[0]);
    const cy2 = Math.min(z.y2, yDomain[1]);
    if (cx2 <= cx1 || cy2 <= cy1) continue;

    const px1 = ((cx1 - xDomain[0]) / xSpan) * PLOT_W;
    const px2 = ((cx2 - xDomain[0]) / xSpan) * PLOT_W;
    const py1 = ((yDomain[1] - cy2) / ySpan) * PLOT_H;
    const py2 = ((yDomain[1] - cy1) / ySpan) * PLOT_H;
    const labelW = Math.min(px2 - px1 - 12, z.label.length * 6.8 + 12);
    const labelH = 16;
    if (labelW < 40 || py2 - py1 < 24) continue;

    const pref = PREFERRED_CORNER[z.id];
    const order: Corner[] = [
      pref,
      ...(["tl", "tr", "bl", "br"] as Corner[]).filter((c) => c !== pref),
    ];

    const cornerBox = (c: Corner): Box => {
      const right = c === "tr" || c === "br";
      const bottom = c === "bl" || c === "br";
      const x1 = right ? px2 - labelW - 8 : px1 + 8;
      const y1 = bottom ? py2 - labelH - 6 : py1 + 6;
      return { x1, y1, x2: x1 + labelW, y2: y1 + labelH };
    };

    const minDistToBox = (b: Box) => {
      if (dotCoords.length === 0) return 999;
      let best = Infinity;
      for (const d of dotCoords) {
        const dx = Math.max(b.x1 - d.x, 0, d.x - b.x2);
        const dy = Math.max(b.y1 - d.y, 0, d.y - b.y2);
        const dist = Math.hypot(dx, dy);
        if (dist < best) best = dist;
      }
      return best;
    };

    let bestCorner = pref;
    let bestBox = cornerBox(pref);
    let bestScore = -1;

    for (const c of order) {
      const b = cornerBox(c);
      const dist = minDistToBox(b);
      // Slight preference (+6px) for the canonical outer corner if already clear (>22px).
      const score = dist + (c === pref && dist >= 22 ? 6 : 0);
      if (score > bestScore) {
        bestScore = score;
        bestCorner = c;
        bestBox = b;
      }
    }

    corners.set(z.id, bestCorner);
    reservedBoxes.push({
      x1: bestBox.x1 - 4,
      y1: bestBox.y1 - 3,
      x2: bestBox.x2 + 4,
      y2: bestBox.y2 + 3,
    });
  }

  return { corners, reservedBoxes };
}

/**
 * Unified greedy collision avoidance for stock labels — reserves dot circles,
 * zone title boxes, and previously placed labels so nothing overlaps.
 */
function computeLabelPlacements(
  points: LifecyclePoint[],
  allPoints: LifecyclePoint[],
  reservedBoxes: Box[],
  xDomain: [number, number],
  yDomain: [number, number]
): Map<string, LabelPlacement> {
  const xSpan = Math.max(0.05, xDomain[1] - xDomain[0]);
  const ySpan = Math.max(0.05, yDomain[1] - yDomain[0]);
  const placed: Box[] = [...reservedBoxes];

  // Reserve a tight circle box around every plotted dot so labels never cover another dot.
  for (const pt of allPoints) {
    const px = ((pt.x - xDomain[0]) / xSpan) * PLOT_W;
    const py = ((yDomain[1] - pt.y) / ySpan) * PLOT_H;
    placed.push({ x1: px - 6, y1: py - 6, x2: px + 6, y2: py + 6 });
  }

  const out = new Map<string, LabelPlacement>();
  const sorted = [...points].sort((a, b) => b.y - a.y || a.x - b.x);

  const overlapArea = (b: Box) => {
    let area = 0;
    for (const p of placed) {
      const ox = Math.min(b.x2, p.x2) - Math.max(b.x1, p.x1);
      const oy = Math.min(b.y2, p.y2) - Math.max(b.y1, p.y1);
      if (ox > 0 && oy > 0) area += ox * oy;
    }
    return area;
  };

  for (const pt of sorted) {
    const px = ((pt.x - xDomain[0]) / xSpan) * PLOT_W;
    const py = ((yDomain[1] - pt.y) / ySpan) * PLOT_H;
    const lw = Math.max(36, pt.symbol.length * 6.4 + 6);
    const lh = 13;

    const candidates: LabelPlacement[] = [
      { dx: 9, dy: 0, anchor: "start", leader: false },
      { dx: -9, dy: 0, anchor: "end", leader: false },
      { dx: 0, dy: -14, anchor: "middle", leader: false },
      { dx: 0, dy: 15, anchor: "middle", leader: false },
      { dx: 9, dy: -13, anchor: "start", leader: false },
      { dx: 9, dy: 13, anchor: "start", leader: false },
      { dx: -9, dy: -13, anchor: "end", leader: false },
      { dx: -9, dy: 13, anchor: "end", leader: false },
      { dx: 14, dy: -22, anchor: "start", leader: true },
      { dx: 14, dy: 23, anchor: "start", leader: true },
      { dx: -14, dy: -22, anchor: "end", leader: true },
      { dx: -14, dy: 23, anchor: "end", leader: true },
      { dx: 0, dy: -26, anchor: "middle", leader: true },
      { dx: 0, dy: 27, anchor: "middle", leader: true },
    ];

    const toBox = (c: LabelPlacement): Box =>
      c.anchor === "start"
        ? { x1: px + c.dx, x2: px + c.dx + lw, y1: py + c.dy - lh / 2, y2: py + c.dy + lh / 2 }
        : c.anchor === "end"
          ? { x1: px + c.dx - lw, x2: px + c.dx, y1: py + c.dy - lh / 2, y2: py + c.dy + lh / 2 }
          : { x1: px - lw / 2, x2: px + lw / 2, y1: py + c.dy - lh / 2, y2: py + c.dy + lh / 2 };

    let chosen = candidates[0];
    let chosenBox = toBox(chosen);
    let bestPenalty = Infinity;

    for (const c of candidates) {
      const box = toBox(c);
      const outOfBounds =
        box.x1 < 0 || box.x2 > PLOT_W || box.y1 < 0 || box.y2 > PLOT_H;
      const pen =
        overlapArea(box) + (outOfBounds ? 10_000 : 0) + (c.leader ? 1 : 0);
      if (pen === 0) {
        chosen = c;
        chosenBox = box;
        break;
      }
      if (pen < bestPenalty) {
        bestPenalty = pen;
        chosen = c;
        chosenBox = box;
      }
    }

    placed.push({
      x1: chosenBox.x1 - 2,
      y1: chosenBox.y1 - 1,
      x2: chosenBox.x2 + 2,
      y2: chosenBox.y2 + 1,
    });
    out.set(pt.symbol, chosen);
  }

  return out;
}

function LifecycleTooltip({
  active,
  payload,
  dark,
}: TooltipProps<number, string> & { dark: boolean }) {
  if (!active || !payload?.length) return null;
  const row = payload[0]?.payload as LifecyclePoint | undefined;
  if (!row) return null;

  const T = glassPopoverTheme();
  const zone = ZONE_BY_ID[row.zone];
  const nmsText =
    row.nms != null
      ? `${row.nms.toFixed(1)}${row.nms_band ? ` · ${row.nms_band}` : ""}`
      : "—";

  return (
    <div
      className="glass-popover overflow-hidden pointer-events-none"
      style={{ borderRadius: 18, minWidth: 248 }}
    >
      <div
        className="px-3.5 pt-3 pb-2.5"
        style={{ borderBottom: `1px solid ${T.divider}` }}
      >
        <div className="flex items-center justify-between gap-2">
          <span
            className="text-sm font-semibold tabular-nums"
            style={{ color: T.heading }}
          >
            {row.symbol}
          </span>
          <span
            className="text-[10px] font-semibold uppercase tracking-[0.08em]"
            style={{ color: dark ? zone.inkDark : zone.inkLight }}
          >
            {zone.label}
          </span>
        </div>
        <div
          className="mt-1 flex items-center gap-1.5 text-[11px]"
          style={{ color: T.muted }}
        >
          <span
            className="h-2 w-2 rounded-full shrink-0"
            style={{ background: phaseColor(row.phase, dark) }}
          />
          <span>Phase: {row.phase}</span>
        </div>
      </div>
      <div className="p-3 grid grid-cols-2 gap-2">
        <GlassPopoverMiniTile label="NMS" value={nmsText} theme={T} />
        <GlassPopoverMiniTile label="Risk" value={row.risk_label ?? "—"} theme={T} />
        <GlassPopoverMiniTile
          label="X · Expectations"
          value={row.x.toFixed(2)}
          theme={T}
        />
        <GlassPopoverMiniTile
          label="Y · Acceleration"
          value={row.y.toFixed(2)}
          theme={T}
        />
      </div>
    </div>
  );
}

/** Clean, minimal 1-line corner watermark title inside each spec zone (no opaque card box). */
function renderZoneTitle(zone: LifecycleZoneDef, corner: Corner, dark: boolean) {
  const ink = dark ? zone.inkDark : zone.inkLight;
  const isRight = corner === "tr" || corner === "br";
  const isBottom = corner === "bl" || corner === "br";

  return (props: LabelProps) => {
    const vb = props.viewBox;
    if (
      !vb ||
      !("x" in vb) ||
      vb.x == null ||
      vb.y == null ||
      vb.width == null ||
      vb.height == null
    ) {
      return null;
    }
    if (vb.width < 68 || vb.height < 22) return null;

    const tx = isRight ? vb.x + vb.width - 9 : vb.x + 9;
    const ty = isBottom ? vb.y + vb.height - 9 : vb.y + 15;

    return (
      <text
        x={tx}
        y={ty}
        textAnchor={isRight ? "end" : "start"}
        fill={ink}
        fillOpacity={dark ? 0.82 : 0.78}
        fontSize={9.5}
        fontWeight={700}
        letterSpacing="0.09em"
        style={{ pointerEvents: "none", userSelect: "none" }}
      >
        {zone.label.toUpperCase()}
      </text>
    );
  };
}

type ScatterDotShapeProps = {
  cx?: number;
  cy?: number;
  fill?: string;
  stroke?: string;
  strokeWidth?: number;
  payload?: LifecyclePoint;
};

export function LifecycleScatter({
  metrics,
  onSelectSymbol,
  height = 380,
  showZones = true,
  title,
  subtitle,
  embedded = false,
  className,
}: LifecycleScatterProps) {
  const { theme } = useTheme();
  const dark = theme === "dark";

  const [labelsOverride, setLabelsOverride] = useState<boolean | null>(null);
  const [zoomed, setZoomed] = useState(false);
  const [activeZone, setActiveZone] = useState<LifecycleZoneId | null>(null);
  const [activePhase, setActivePhase] = useState<string | null>(null);

  const { points, omitted } = useMemo(
    () => filterLifecyclePoints(metrics),
    [metrics]
  );

  const showLabels = labelsOverride ?? points.length <= 35;

  const phases = useMemo(() => legendPhases(points), [points]);

  const phaseCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const p of points) {
      const key = normalizePhase(p.phase);
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return counts;
  }, [points]);

  const zoneCounts = useMemo(() => {
    const counts: Record<LifecycleZoneId, number> = {
      gold: 0,
      euphoria: 0,
      "momentum-chase": 0,
      "value-trap": 0,
      neutral: 0,
    };
    for (const p of points) counts[p.zone] += 1;
    return counts;
  }, [points]);

  const effectivePhase =
    activePhase && phaseCounts.has(activePhase) ? activePhase : null;
  const effectiveZone =
    activeZone && zoneCounts[activeZone] > 0 ? activeZone : null;
  const hasFilter = effectivePhase !== null || effectiveZone !== null;

  const matchesFilter = useCallback(
    (p: LifecyclePoint) => {
      if (effectiveZone !== null && p.zone !== effectiveZone) return false;
      if (effectivePhase !== null && normalizePhase(p.phase) !== effectivePhase)
        return false;
      return true;
    },
    [effectiveZone, effectivePhase]
  );

  const orderedPoints = useMemo(() => {
    if (!hasFilter) return points;
    const dimmed: LifecyclePoint[] = [];
    const focused: LifecyclePoint[] = [];
    for (const p of points) {
      if (matchesFilter(p)) focused.push(p);
      else dimmed.push(p);
    }
    return [...dimmed, ...focused];
  }, [points, hasFilter, matchesFilter]);

  const { xDomain, yDomain } = useMemo<{
    xDomain: [number, number];
    yDomain: [number, number];
  }>(() => {
    if (!zoomed || points.length === 0) {
      return { xDomain: LIFECYCLE_AXIS.domain, yDomain: LIFECYCLE_AXIS.domain };
    }
    const target = hasFilter ? points.filter(matchesFilter) : points;
    const list = target.length > 0 ? target : points;
    let minX = 1;
    let maxX = 0;
    let minY = 1;
    let maxY = 0;
    for (const p of list) {
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    }
    const padX = Math.max(0.08, (maxX - minX) * 0.18);
    const padY = Math.max(0.08, (maxY - minY) * 0.18);
    const snap = (v: number, fn: (n: number) => number) =>
      Math.max(0, Math.min(1, fn(v * 20) / 20));
    const x1 = snap(minX - padX, Math.floor);
    const x2 = snap(maxX + padX, Math.ceil);
    const y1 = snap(minY - padY, Math.floor);
    const y2 = snap(maxY + padY, Math.ceil);
    return {
      xDomain: x2 - x1 >= 0.15 ? [x1, x2] : LIFECYCLE_AXIS.domain,
      yDomain: y2 - y1 >= 0.15 ? [y1, y2] : LIFECYCLE_AXIS.domain,
    };
  }, [zoomed, points, hasFilter, matchesFilter]);

  const { corners: zoneCorners, reservedBoxes } = useMemo(
    () =>
      showZones
        ? pickZoneCorners(PHASE_ZONE_SHADES, points, xDomain, yDomain)
        : { corners: new Map<LifecycleZoneDef["id"], Corner>(), reservedBoxes: [] },
    [showZones, points, xDomain, yDomain]
  );

  const labelPlacements = useMemo(() => {
    const labeled = hasFilter
      ? points.filter(matchesFilter)
      : showLabels
        ? points
        : [];
    return computeLabelPlacements(
      labeled,
      points,
      reservedBoxes,
      xDomain,
      yDomain
    );
  }, [points, hasFilter, matchesFilter, showLabels, reservedBoxes, xDomain, yDomain]);

  const gridStroke = dark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.07)";
  const axisInk = dark ? "#a1a1aa" : "#52525b";
  const dotStroke = dark ? "rgba(9, 9, 11, 0.90)" : "rgba(255, 255, 255, 0.96)";
  const labelFill = dark ? "#f4f4f6" : "#111114";
  const labelHalo = dark ? "#131316" : "#ffffff";

  const renderScatterDot = useCallback(
    (props: unknown) => {
      const { cx, cy, fill, stroke, strokeWidth, payload } = (props ??
        {}) as ScatterDotShapeProps;
      if (typeof cx !== "number" || typeof cy !== "number" || !payload) {
        return <g />;
      }

      const isFocused = hasFilter && matchesFilter(payload);
      const isDimmed = hasFilter && !isFocused;
      const shouldShowLabel = isFocused || (!hasFilter && showLabels);
      const placement = labelPlacements.get(payload.symbol) ?? {
        dx: 9,
        dy: 0,
        anchor: "start" as const,
        leader: false,
      };
      const radius = isFocused ? 7 : 5.5;

      return (
        <g opacity={isDimmed ? 0.18 : 1}>
          {shouldShowLabel && placement.leader ? (
            <line
              x1={cx}
              y1={cy}
              x2={cx + placement.dx * 0.78}
              y2={cy + placement.dy * 0.78}
              stroke={dark ? "rgba(255,255,255,0.34)" : "rgba(0,0,0,0.26)"}
              strokeWidth={1}
              style={{ pointerEvents: "none" }}
            />
          ) : null}
          {isFocused ? (
            <circle
              cx={cx}
              cy={cy}
              r={10.5}
              fill="none"
              stroke={fill}
              strokeOpacity={0.35}
              strokeWidth={1.5}
            />
          ) : null}
          <circle
            cx={cx}
            cy={cy}
            r={radius}
            fill={fill}
            stroke={stroke ?? dotStroke}
            strokeWidth={isFocused ? 2 : (strokeWidth ?? 1.5)}
          />
          {shouldShowLabel ? (
            <text
              x={cx + placement.dx}
              y={cy + placement.dy}
              dy="0.32em"
              textAnchor={placement.anchor}
              fill={labelFill}
              stroke={labelHalo}
              strokeWidth={3.2}
              strokeLinejoin="round"
              paintOrder="stroke"
              fontSize={isFocused ? 11 : 10}
              fontWeight={isFocused ? 600 : 500}
              style={{ pointerEvents: "none", userSelect: "none" }}
            >
              {payload.symbol}
            </text>
          ) : null}
        </g>
      );
    },
    [
      hasFilter,
      matchesFilter,
      showLabels,
      labelPlacements,
      dark,
      dotStroke,
      labelFill,
      labelHalo,
    ]
  );

  const zoneFilterItems: Array<{
    id: LifecycleZoneId;
    label: string;
    hint: string;
    dotClass: string;
  }> = [
    ...PHASE_ZONE_SHADES.map((z) => ({
      id: z.id as LifecycleZoneId,
      label: z.label,
      hint: z.hint,
      dotClass: z.dotClass,
    })),
    {
      id: "neutral",
      label: "Neutral",
      hint: NEUTRAL_ZONE_META.hint,
      dotClass: NEUTRAL_ZONE_META.dotClass,
    },
  ];

  return (
    <div
      className={clsx(
        embedded
          ? "w-full min-w-0"
          : "card w-full p-4 sm:p-5 min-w-0 overflow-hidden",
        className
      )}
    >
      {/* Header + View & Label controls */}
      <div className="flex flex-wrap items-start justify-between gap-2.5">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-fg leading-5">
            {title ?? "Lifecycle map"}
          </h3>
          <p className="text-xs text-muted mt-0.5 max-w-2xl">
            {subtitle ??
              "Shaded regions mark exact formula zones (unshaded = Neutral / Transition); dot color shows Rerating Phase."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {omitted > 0 ? (
            <span className="text-[11px] text-muted tabular-nums">
              {omitted} omitted
            </span>
          ) : null}
          {points.length > 0 ? (
            <>
              <div
                className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
                role="group"
                aria-label="Chart zoom"
              >
                <button
                  type="button"
                  onClick={() => setZoomed(false)}
                  aria-pressed={!zoomed}
                  className={clsx(
                    "rounded-full px-2.5 py-1 text-[11px] leading-none transition-colors",
                    !zoomed
                      ? "bg-brand text-on-brand font-semibold"
                      : "text-muted hover:text-fg font-medium"
                  )}
                >
                  Full
                </button>
                <button
                  type="button"
                  onClick={() => setZoomed(true)}
                  aria-pressed={zoomed}
                  className={clsx(
                    "rounded-full px-2.5 py-1 text-[11px] leading-none transition-colors",
                    zoomed
                      ? "bg-brand text-on-brand font-semibold"
                      : "text-muted hover:text-fg font-medium"
                  )}
                >
                  Zoom
                </button>
              </div>
              <div
                className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
                role="group"
                aria-label="Symbol labels"
              >
                <button
                  type="button"
                  onClick={() => setLabelsOverride(true)}
                  aria-pressed={showLabels}
                  className={clsx(
                    "rounded-full px-2.5 py-1 text-[11px] leading-none transition-colors",
                    showLabels
                      ? "bg-brand text-on-brand font-semibold"
                      : "text-muted hover:text-fg font-medium"
                  )}
                >
                  Labels
                </button>
                <button
                  type="button"
                  onClick={() => setLabelsOverride(false)}
                  aria-pressed={!showLabels}
                  className={clsx(
                    "rounded-full px-2.5 py-1 text-[11px] leading-none transition-colors",
                    !showLabels
                      ? "bg-brand text-on-brand font-semibold"
                      : "text-muted hover:text-fg font-medium"
                  )}
                >
                  Dots
                </button>
              </div>
            </>
          ) : null}
        </div>
      </div>

      {/* Clickable exact-spec Zone filter pills (hover any pill for its meaning) */}
      {points.length > 0 ? (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-muted mr-1">
            Zone
          </span>
          {zoneFilterItems.map((z) => {
            const count = zoneCounts[z.id];
            const selected = effectiveZone === z.id;
            return (
              <button
                key={z.id}
                type="button"
                disabled={count === 0}
                aria-pressed={selected}
                onClick={() =>
                  setActiveZone((cur) => (cur === z.id ? null : z.id))
                }
                title={z.hint}
                className={clsx(
                  "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors border",
                  selected
                    ? "bg-brand text-on-brand border-brand font-semibold"
                    : count > 0
                      ? "glass-well text-fg/90 hover:border-line-strong cursor-pointer"
                      : "glass-well text-muted/60 opacity-60 cursor-default"
                )}
              >
                <span
                  className={clsx(
                    "h-2 w-2 rounded-full shrink-0",
                    selected ? "bg-on-brand" : z.dotClass
                  )}
                />
                <span>{z.label}</span>
                <span
                  className={clsx(
                    "tabular-nums",
                    selected ? "opacity-90" : "text-muted"
                  )}
                >
                  ({count})
                </span>
              </button>
            );
          })}
          {hasFilter ? (
            <button
              type="button"
              onClick={() => {
                setActiveZone(null);
                setActivePhase(null);
              }}
              className="ml-1 text-[11px] font-medium text-brand hover:underline"
            >
              Reset filter
            </button>
          ) : null}
        </div>
      ) : null}

      {points.length === 0 ? (
        <div
          className="glass-well mt-3 flex items-center justify-center text-sm text-muted"
          style={{ height }}
        >
          No lifecycle coordinates available yet.
        </div>
      ) : (
        <>
          <div className="glass-well mt-3 p-3 w-full" style={{ height }}>
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 10, right: 16, bottom: 28, left: 8 }}>
                <CartesianGrid stroke={gridStroke} strokeDasharray="3 3" />
                {showZones
                  ? PHASE_ZONE_SHADES.map((z) => {
                      const cx1 = Math.max(z.x1, xDomain[0]);
                      const cx2 = Math.min(z.x2, xDomain[1]);
                      const cy1 = Math.max(z.y1, yDomain[0]);
                      const cy2 = Math.min(z.y2, yDomain[1]);
                      if (cx2 <= cx1 || cy2 <= cy1) return null;
                      const isDimmedZone =
                        effectiveZone !== null && effectiveZone !== z.id;
                      const corner = zoneCorners.get(z.id) ?? PREFERRED_CORNER[z.id];
                      return (
                        <ReferenceArea
                          key={z.id}
                          x1={cx1}
                          x2={cx2}
                          y1={cy1}
                          y2={cy2}
                          fill={dark ? z.dark : z.light}
                          fillOpacity={isDimmedZone ? 0.22 : 1}
                          stroke={dark ? z.strokeDark : z.strokeLight}
                          strokeOpacity={isDimmedZone ? 0.2 : 1}
                          strokeWidth={1.25}
                          strokeDasharray="4 3"
                          ifOverflow="hidden"
                        >
                          <Label content={renderZoneTitle(z, corner, dark)} />
                        </ReferenceArea>
                      );
                    })
                  : null}
                <XAxis
                  type="number"
                  dataKey="x"
                  name={LIFECYCLE_AXIS.x.label}
                  domain={xDomain}
                  allowDataOverflow
                  tickCount={6}
                  tick={{ fill: axisInk, fontSize: 11 }}
                  tickLine={false}
                  axisLine={{ stroke: gridStroke }}
                  label={{
                    value: `${LIFECYCLE_AXIS.x.label} (${LIFECYCLE_AXIS.x.unit})`,
                    position: "insideBottom",
                    offset: -16,
                    fill: axisInk,
                    fontSize: 11,
                    fontWeight: 500,
                  }}
                />
                <YAxis
                  type="number"
                  dataKey="y"
                  name={LIFECYCLE_AXIS.y.label}
                  domain={yDomain}
                  allowDataOverflow
                  tickCount={6}
                  tick={{ fill: axisInk, fontSize: 11 }}
                  tickLine={false}
                  axisLine={{ stroke: gridStroke }}
                  width={48}
                  label={{
                    value: `${LIFECYCLE_AXIS.y.shortLabel} (${LIFECYCLE_AXIS.y.unit})`,
                    angle: -90,
                    position: "insideLeft",
                    offset: 4,
                    fill: axisInk,
                    fontSize: 11,
                    fontWeight: 500,
                    style: { textAnchor: "middle" },
                  }}
                />
                <Tooltip
                  cursor={{ strokeDasharray: "4 4", stroke: axisInk }}
                  content={<LifecycleTooltip dark={dark} />}
                />
                <Scatter
                  name="Lifecycle"
                  data={orderedPoints}
                  isAnimationActive={false}
                  shape={renderScatterDot}
                  cursor={onSelectSymbol ? "pointer" : "default"}
                  onClick={(data) => {
                    if (!onSelectSymbol) return;
                    const raw = data as LifecyclePoint & {
                      payload?: LifecyclePoint;
                    };
                    const sym = raw?.symbol ?? raw?.payload?.symbol;
                    if (sym) onSelectSymbol(sym);
                  }}
                >
                  {orderedPoints.map((p) => (
                    <Cell
                      key={p.symbol}
                      fill={phaseColor(p.phase, dark)}
                      stroke={dotStroke}
                      strokeWidth={1.5}
                    />
                  ))}
                </Scatter>
              </ScatterChart>
            </ResponsiveContainer>
          </div>

          {/* Clickable Phase (dot color) filter legend */}
          <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-line pt-3">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-muted mr-1">
              Phase (dot color)
            </span>
            {phases.map((phase) => {
              const count = phaseCounts.get(phase) ?? 0;
              const selected = effectivePhase === phase;
              return (
                <button
                  key={phase}
                  type="button"
                  onClick={() =>
                    setActivePhase((cur) => (cur === phase ? null : phase))
                  }
                  aria-pressed={selected}
                  className={clsx(
                    "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors cursor-pointer border",
                    selected
                      ? "bg-brand text-on-brand border-brand font-semibold"
                      : "glass-well text-fg/85 hover:border-line-strong"
                  )}
                >
                  <span
                    className="h-2.5 w-2.5 rounded-full shrink-0"
                    style={{
                      background: selected ? "currentColor" : phaseColor(phase, dark),
                    }}
                  />
                  <span>{phase}</span>
                  <span
                    className={clsx(
                      "tabular-nums",
                      selected ? "opacity-90" : "text-muted"
                    )}
                  >
                    ({count})
                  </span>
                </button>
              );
            })}
          </div>

          <p className="mt-2 text-[11px] text-muted leading-relaxed">
            X: {LIFECYCLE_AXIS.x.meaning}. Y: {LIFECYCLE_AXIS.y.meaning}. Unshaded area = Neutral / Transition. Click any zone or phase pill to focus, or click a dot for deep dive.
          </p>
        </>
      )}
    </div>
  );
}
