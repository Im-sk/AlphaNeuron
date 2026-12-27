/** Intraday / signed delta direction for subtle accent indicators on tiles. */
export type DayMovement = "up" | "down" | "flat";

/** Surface tone where the tile is rendered (`light` page card vs `dark` hero). */
export type DayMovementSurfaceTone = "light" | "dark";

/**
 * Map a numeric delta to a movement tier. `null` / `undefined` / NaN → no bar.
 * Exact zero → `flat` (neutral gray bar).
 */
export function dayMovementFromDelta(
  n: number | null | undefined
): DayMovement | undefined {
  if (n == null || Number.isNaN(n)) return undefined;
  if (n > 0) return "up";
  if (n < 0) return "down";
  return "flat";
}

/**
 * Very thin left edge on the card itself (1.5px). Not a padded overlay strip.
 */
export function dayMovementBorderClass(
  movement: DayMovement | undefined,
  surface: DayMovementSurfaceTone
): string {
  if (!movement) return "";
  if (surface === "dark") {
    if (movement === "up") return "border-l-[1.5px] border-l-emerald-400";
    if (movement === "down") return "border-l-[1.5px] border-l-rose-400";
    return "border-l-[1.5px] border-l-zinc-400/70";
  }
  if (movement === "up") return "border-l-[1.5px] border-l-pos";
  if (movement === "down") return "border-l-[1.5px] border-l-neg";
  return "border-l-[1.5px] border-l-line-strong";
}

/**
 * Clean neutral tile surface (Apple HIG Layer A — no whole-tile green/red wash).
 * Gain/loss color stays strictly on numbers, arrows, and subtle accent indicators.
 * `interactive` adds hover elevation and cursor feedback.
 */
export function dayMovementTileSurfaceClass(
  _movement: DayMovement | undefined,
  surface: DayMovementSurfaceTone,
  interactive: boolean
): string {
  const join = (...parts: (string | false | undefined)[]) =>
    parts.filter(Boolean).join(" ");

  if (surface === "dark") {
    return join(
      "bg-white/[0.06] ring-1 ring-white/12 shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]",
      interactive &&
        "hover:bg-white/[0.10] hover:ring-white/20 cursor-pointer transition-colors"
    );
  }

  return join("glass-card", interactive && "card-hover cursor-pointer");
}

/**
 * Subtle table-row movement indicator for a `<tr>` on a data table.
 * Keeps row surfaces crisp and neutral without flooding full rows in tint.
 */
export function dayMovementRowClass(
  movement: DayMovement | undefined
): string {
  if (movement === "up") {
    return "border-l-2 border-l-pos/60";
  }
  if (movement === "down") {
    return "border-l-2 border-l-neg/60";
  }
  return "";
}
