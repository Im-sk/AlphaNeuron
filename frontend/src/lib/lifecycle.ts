/**
 * Lifecycle scatter helpers (B6).
 *
 * Backend axes (`rerating_service._lifecycle_coords`):
 *   X = expectations priced in = (valuation_stretch×0.6 + crowding×0.4) / 100  → 0–1
 *   Y = business acceleration  = (earnings_acc×0.6 + frgs×0.4) / 100           → 0–1
 *
 * Spec zones (`wiki/KPI_CALCULATIONS.md` §Feature 2 — exact coordinate regions;
 * areas outside these four regions are unshaded Neutral / Transition):
 *   - Gold zone      (top-middle):         X 0.35–0.65, Y 0.55–1.00
 *   - Euphoria       (top-right):          X 0.70–1.00, Y 0.55–1.00
 *   - Momentum chase (bottom-mid-right):   X 0.55–0.85, Y 0.25–0.55
 *   - Value trap     (bottom-left):        X 0.00–0.40, Y 0.00–0.40
 */

import type { WatchlistMetric } from "@/types/api";

export const LIFECYCLE_PHASES = [
  "Accumulation",
  "Momentum",
  "Recognition",
  "Euphoric",
  "Post-Mania",
  "Dormant",
] as const;

export type LifecyclePhase = (typeof LIFECYCLE_PHASES)[number];

export type LifecycleZoneId =
  | "gold"
  | "euphoria"
  | "momentum-chase"
  | "value-trap"
  | "neutral";

export const LIFECYCLE_AXIS = {
  x: {
    key: "lifecycle_x" as const,
    label: "Expectations priced in",
    shortLabel: "Expectations",
    unit: "0–1",
    meaning:
      "Valuation stretch (60%) + narrative crowding (40%), scaled to 0–1",
  },
  y: {
    key: "lifecycle_y" as const,
    label: "Business acceleration",
    shortLabel: "Acceleration",
    unit: "0–1",
    meaning:
      "Earnings acceleration (60%) + FRGS (40%), scaled to 0–1",
  },
  domain: [0, 1] as [number, number],
} as const;

/** Hex fills for recharts (dark / light). Matches phase badge intent. */
export const PHASE_COLORS: Record<
  LifecyclePhase | "Unknown",
  { dark: string; light: string }
> = {
  Recognition: { dark: "#30d158", light: "#15803d" },
  Momentum: { dark: "#4da3ff", light: "#0071e3" },
  Accumulation: { dark: "#34d399", light: "#059669" },
  Euphoric: { dark: "#fb923c", light: "#c2410c" },
  "Post-Mania": { dark: "#ff453a", light: "#dc2626" },
  Dormant: { dark: "#94a3b8", light: "#64748b" },
  Unknown: { dark: "#71717a", light: "#71717a" },
};

export interface LifecycleZoneDef {
  id: Exclude<LifecycleZoneId, "neutral">;
  label: string;
  hint: string;
  x1: number;
  x2: number;
  y1: number;
  y2: number;
  /** Clearly visible fills in BOTH Light and Dark mode. */
  light: string;
  dark: string;
  /** Crisp dashed perimeter stroke so exact zone bounds are unmistakable. */
  strokeLight: string;
  strokeDark: string;
  /** High-contrast semantic ink for zone badges. */
  inkLight: string;
  inkDark: string;
  /** Dot swatch for the top zone filter pills. */
  dotClass: string;
}

/**
 * Exact formula/spec zone boxes (preserved verbatim from original B6 spec).
 * Coordinates outside these 4 regions remain unshaded Neutral / Transition.
 */
export const PHASE_ZONE_SHADES: LifecycleZoneDef[] = [
  {
    id: "gold",
    label: "Gold zone",
    hint: "Fast business · reasonable price",
    x1: 0.35,
    x2: 0.65,
    y1: 0.55,
    y2: 1.0,
    light: "rgba(22, 163, 74, 0.14)",
    dark: "rgba(48, 209, 88, 0.15)",
    strokeLight: "rgba(22, 163, 74, 0.55)",
    strokeDark: "rgba(74, 222, 128, 0.50)",
    inkLight: "#166534",
    inkDark: "#4ade80",
    dotClass: "bg-emerald-600 dark:bg-emerald-400",
  },
  {
    id: "euphoria",
    label: "Euphoria",
    hint: "Strong business · stretched price",
    x1: 0.7,
    x2: 1.0,
    y1: 0.55,
    y2: 1.0,
    light: "rgba(234, 88, 12, 0.13)",
    dark: "rgba(251, 146, 60, 0.15)",
    strokeLight: "rgba(234, 88, 12, 0.52)",
    strokeDark: "rgba(251, 146, 60, 0.50)",
    inkLight: "#9a3412",
    inkDark: "#fb923c",
    dotClass: "bg-orange-600 dark:bg-orange-400",
  },
  {
    id: "momentum-chase",
    label: "Momentum chase",
    hint: "Slowing business · rich price",
    x1: 0.55,
    x2: 0.85,
    y1: 0.25,
    y2: 0.55,
    light: "rgba(79, 107, 237, 0.12)",
    dark: "rgba(104, 126, 255, 0.15)",
    strokeLight: "rgba(79, 107, 237, 0.50)",
    strokeDark: "rgba(129, 150, 255, 0.50)",
    inkLight: "#1e40af",
    inkDark: "#93c5fd",
    dotClass: "bg-blue-600 dark:bg-blue-400",
  },
  {
    id: "value-trap",
    label: "Value trap",
    hint: "Slow business · low expectations",
    x1: 0,
    x2: 0.4,
    y1: 0,
    y2: 0.4,
    light: "rgba(100, 116, 139, 0.14)",
    dark: "rgba(148, 163, 184, 0.14)",
    strokeLight: "rgba(100, 116, 139, 0.52)",
    strokeDark: "rgba(148, 163, 184, 0.45)",
    inkLight: "#334155",
    inkDark: "#cbd5e1",
    dotClass: "bg-slate-500 dark:bg-slate-400",
  },
];

export const NEUTRAL_ZONE_META = {
  id: "neutral" as const,
  label: "Neutral / Transition",
  hint: "Outside the four defined zones",
  inkLight: "#52525b",
  inkDark: "#a1a1aa",
  dotClass: "bg-zinc-400 dark:bg-zinc-500",
};

export const ZONE_BY_ID: Record<
  LifecycleZoneId,
  { id: LifecycleZoneId; label: string; hint: string; inkLight: string; inkDark: string; dotClass: string }
> = {
  ...Object.fromEntries(PHASE_ZONE_SHADES.map((z) => [z.id, z])),
  neutral: NEUTRAL_ZONE_META,
} as Record<
  LifecycleZoneId,
  { id: LifecycleZoneId; label: string; hint: string; inkLight: string; inkDark: string; dotClass: string }
>;

/** Match a point against the exact 4 spec zone rectangles; otherwise "neutral". */
export function zoneForPoint(x: number, y: number): LifecycleZoneId {
  for (const z of PHASE_ZONE_SHADES) {
    if (x >= z.x1 && x <= z.x2 && y >= z.y1 && y <= z.y2) {
      return z.id;
    }
  }
  return "neutral";
}

export type LifecyclePoint = {
  symbol: string;
  x: number;
  y: number;
  zone: LifecycleZoneId;
  phase: string;
  nms: number | null;
  nms_band: string | null;
  risk_label: string | null;
};

export function normalizePhase(label: string | null | undefined): LifecyclePhase | "Unknown" {
  if (!label) return "Unknown";
  if ((LIFECYCLE_PHASES as readonly string[]).includes(label)) {
    return label as LifecyclePhase;
  }
  return "Unknown";
}

export function phaseColor(phase: string | null | undefined, dark: boolean): string {
  const key = normalizePhase(phase);
  const c = PHASE_COLORS[key];
  return dark ? c.dark : c.light;
}

/** Keep only metrics with both lifecycle coordinates. */
export function filterLifecyclePoints(metrics: WatchlistMetric[]): {
  points: LifecyclePoint[];
  omitted: number;
} {
  const points: LifecyclePoint[] = [];
  let omitted = 0;
  for (const m of metrics) {
    const x = m.lifecycle_x;
    const y = m.lifecycle_y;
    if (x == null || y == null || Number.isNaN(x) || Number.isNaN(y)) {
      omitted += 1;
      continue;
    }
    points.push({
      symbol: m.symbol,
      x,
      y,
      zone: zoneForPoint(x, y),
      phase: m.phase_label ?? "Unknown",
      nms: m.nms ?? null,
      nms_band: m.nms_band ?? null,
      risk_label: m.risk_label ?? null,
    });
  }
  return { points, omitted };
}

export function groupPointsByPhase(
  points: LifecyclePoint[]
): Map<string, LifecyclePoint[]> {
  const map = new Map<string, LifecyclePoint[]>();
  for (const p of points) {
    const key = normalizePhase(p.phase);
    const list = map.get(key) ?? [];
    list.push(p);
    map.set(key, list);
  }
  return map;
}

/** Legend order: known phases first (even if empty), then any extras. */
export function legendPhases(points: LifecyclePoint[]): string[] {
  const present = new Set(points.map((p) => normalizePhase(p.phase)));
  const ordered = LIFECYCLE_PHASES.filter((p) => present.has(p));
  if (present.has("Unknown")) ordered.push("Unknown" as LifecyclePhase);
  return ordered;
}
