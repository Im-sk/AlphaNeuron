/**
 * Shared Apple Clear Fresnel Liquid Glass surfaces for popovers, menus, and tooltips.
 *
 * Uses live CSS custom properties (defined on `:root` and `.dark` in `index.css`)
 * so EVERY popover/tooltip across the app switches Light ↔ Dark instantaneously at
 * 0ms on theme toggle — never holding stale text/border colors between renders.
 */

import type { CSSProperties } from "react";

export function isDarkTheme(): boolean {
  return document.documentElement.classList.contains("dark");
}

export type GlassPopoverTheme = {
  card: CSSProperties;
  divider: string;
  label: string;
  heading: string;
  body: string;
  muted: string;
  miniTile: CSSProperties;
  caretBg: string;
  caretBorder: string;
};

const LIVE_GLASS_POPOVER_THEME: GlassPopoverTheme = {
  card: {
    background: "var(--glass-popover-bg)",
    backdropFilter: "var(--glass-pop-filter)",
    WebkitBackdropFilter: "var(--glass-pop-filter)",
    border: "1px solid var(--glass-popover-border)",
    boxShadow: "var(--glass-popover-shadow)",
  },
  divider: "var(--glass-pop-divider)",
  label: "var(--glass-pop-label)",
  heading: "var(--glass-pop-heading)",
  body: "var(--glass-pop-body)",
  muted: "var(--glass-pop-muted)",
  miniTile: {
    background: "var(--glass-pop-mini-bg)",
    border: "1px solid var(--glass-pop-mini-border)",
    boxShadow: "var(--glass-pop-mini-shine)",
  },
  caretBg: "var(--glass-pop-caret-bg)",
  caretBorder: "var(--glass-pop-caret-border)",
};

export function glassPopoverTheme(_dark?: boolean): GlassPopoverTheme {
  return LIVE_GLASS_POPOVER_THEME;
}

export const GLASS_POPOVER_GAP = 10;
export const GLASS_POPOVER_DEFAULT_W = 288;
