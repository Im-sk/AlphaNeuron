import type { PerformancePoint } from "@/types/api";

/** Monday 00:00 local of the calendar week containing `d` (week starts Monday). */
function mondayOfWeekContaining(d: Date): Date {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const dow = x.getDay();
  const offset = dow === 0 ? -6 : 1 - dow;
  x.setDate(x.getDate() + offset);
  return x;
}

function toYmd(d: Date): string {
  const y = d.getFullYear();
  const mo = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${mo}-${day}`;
}

/** Max plausible WTD % before we treat the calc as corrupt (index/₹ mix-up, etc.). */
export const MAX_SANE_WTD_PCT = 50;

/**
 * Week-to-date % from portfolio **return index only** (never ₹ current_value).
 * When today's EOD index is missing, chains live day_pnl_pct on the last index.
 */
export function portfolioWtdFromPerfPoints(
  perfPoints: PerformancePoint[],
  dayPnlPct: number | null | undefined
): number | null {
  const todayDow = new Date().getDay();
  if (todayDow === 0 || todayDow === 6) return 0;

  const indexed = perfPoints
    .map((p) =>
      p.portfolio_index != null && !Number.isNaN(p.portfolio_index)
        ? { date: p.date, v: p.portfolio_index }
        : null
    )
    .filter((x): x is { date: string; v: number } => x !== null)
    .sort((a, b) => a.date.localeCompare(b.date));

  if (indexed.length < 1) return null;

  const todayStr = toYmd(new Date());
  const mondayStr = toYmd(mondayOfWeekContaining(new Date()));

  let anchor: { date: string; v: number } | undefined;
  for (let i = indexed.length - 1; i >= 0; i--) {
    if (indexed[i]!.date < mondayStr) {
      anchor = indexed[i];
      break;
    }
  }
  if (!anchor || anchor.v <= 0) return null;

  const lastIndexed = indexed[indexed.length - 1]!;
  let latestV = lastIndexed.v;

  if (lastIndexed.date < todayStr && dayPnlPct != null && !Number.isNaN(dayPnlPct)) {
    latestV = lastIndexed.v * (1 + dayPnlPct / 100);
  } else if (lastIndexed.date === todayStr) {
    latestV = lastIndexed.v;
  }

  const wtd = (latestV / anchor.v - 1) * 100;
  if (!Number.isFinite(wtd) || Math.abs(wtd) > MAX_SANE_WTD_PCT) return null;
  return wtd;
}
