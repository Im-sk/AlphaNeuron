/**
 * DISPLAY-ONLY mapping for engine state strings.
 * Backend values (stored in DB and compared in logic) must stay raw; only
 * rendered text goes through displayState(). Keep the raw value in a title.
 */

export const ADVISORY_NOTE = "Research signals for review, not investment advice.";

const LABELS: Record<string, string> = {
  ACCUMULATE: "Add candidate",
  "CORE HOLD": "Core hold",
  HOLD: "Hold / review",
  CONSOLIDATE: "Consolidate review",
  "EXIT WATCH": "Exit watch",
  TRIM: "Trim review",
  REDUCE: "Reduce review",
  // exit_logic states
  HEALTHY: "Healthy",
  WATCH: "Watch",
  "APPROACHING EXIT": "Exit review",
};

/** Semantic tone of a state; maps 1:1 onto the `.chip-*` variants in index.css. */
export type StateTone = "pos" | "neg" | "warn" | "brand" | "neutral";

const TONE_KEYS: Record<string, StateTone> = {
  ACCUMULATE: "pos",
  "CORE HOLD": "brand",
  HOLD: "neutral",
  CONSOLIDATE: "warn",
  "EXIT WATCH": "neg",
  TRIM: "warn",
  REDUCE: "neg",
  // exit_logic states
  HEALTHY: "pos",
  WATCH: "warn",
  "APPROACHING EXIT": "neg",
};

const TONE_CLASSES: Record<StateTone, string> = {
  pos: "chip-pos",
  neg: "chip-neg",
  warn: "chip-warn",
  brand: "chip-brand",
  neutral: "chip-neutral",
};

const key = (raw: string | null | undefined) => String(raw ?? "").trim().toUpperCase();

export function displayState(raw: string | null | undefined): string {
  if (raw == null || raw === "") return "—";
  return LABELS[key(raw)] ?? String(raw);
}

/** Semantic tone for a raw state (unknown states are neutral). */
export function stateToneKey(raw: string | null | undefined): StateTone {
  return TONE_KEYS[key(raw)] ?? "neutral";
}

/**
 * Colour classes for a state badge (background + border + text). Callers add
 * their own shape/size classes, or use `chip` for the standard pill.
 */
export function stateTone(raw: string | null | undefined): string {
  return TONE_CLASSES[stateToneKey(raw)];
}
