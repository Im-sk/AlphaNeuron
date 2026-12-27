/** First date portfolio EOD NAV is trusted; chart clips all series from here. */
export const DEFAULT_TRUSTED_NAV_FROM = "2026-06-18";

/** Format ISO date for "Portfolio tracked since …" labels. */
export function fmtTrustedNavFrom(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return iso;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${d} ${months[m - 1]} ${y}`;
}

export function resolveTrustedNavFrom(perf?: { trusted_nav_from?: string | null } | null): string {
  return perf?.trusted_nav_from ?? DEFAULT_TRUSTED_NAV_FROM;
}
