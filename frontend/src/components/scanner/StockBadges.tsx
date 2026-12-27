/**
 * StockBadges — condition tags on the stock name (Extended / Buy zone / Consolidating, and for good
 * stocks in a downtrend: Multiple bottoms / At 200-DMA).
 * Rules: lib/scannerRank.ts stockBadges() (mirror of backend scanner_rank.stock_badges).
 */

import type { WatchlistMetric } from "@/types/api";
import { extensionKind, pctAboveEma220, pctAboveEma50, stockBadges, type StockBadge } from "@/lib/scannerRank";

const TONE: Record<StockBadge, string> = {
  Extended: "bg-amber-500/15 text-warn-strong dark:text-amber-400",
  "At 200-DMA": "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  "Buy zone": "bg-pos/15 text-pos-strong dark:text-pos",
  Consolidating: "bg-violet-500/15 text-violet-700 dark:text-violet-300",
  "Multiple bottoms": "bg-teal-500/15 text-teal-700 dark:text-teal-300",
};

function hint(b: StockBadge, m: WatchlistMetric): string {
  switch (b) {
    case "Extended":
      return extensionKind(m) === "long"
        ? `${pctAboveEma220(m)?.toFixed(0)}% above the 200-day average — rallied too sharply; these usually consolidate for weeks or revert toward the 200-DMA. Wait.`
        : `${pctAboveEma50(m)?.toFixed(0)}% above EMA 50 — stretched, wait for a pullback`;
    case "At 200-DMA":
      return "Good stock in a downtrend, steadying at its 200-day average — long-term buying zone";
    case "Multiple bottoms":
      return `Bounced ${m.support_touches} times from ~₹${m.support_level?.toFixed(0)} — buyers keep defending this level (now ${m.pct_above_support?.toFixed(1)}% above it)`;
    case "Buy zone":
      return "3–10% off the high and back near the 20-day EMA — pullback entry in a trend";
    case "Consolidating":
      return `Tight ${m.range_25d_pct?.toFixed(0)}% range over 25 sessions after a strong run — base forming`;
  }
}

export function StockBadges({ m, className = "" }: { m: WatchlistMetric | null | undefined; className?: string }) {
  if (!m) return null;
  const badges = stockBadges(m);
  if (!badges.length) return null;
  return (
    <span className={`inline-flex flex-wrap gap-1 align-middle ${className}`}>
      {badges.map((b) => (
        <span key={b} className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${TONE[b]}`} title={hint(b, m)}>
          {b}
        </span>
      ))}
    </span>
  );
}
