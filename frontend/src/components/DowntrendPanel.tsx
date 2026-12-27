/**
 * DowntrendPanel — "Downtrend" sub-tab of the Trend scanner (2026-12-21).
 *
 * Good-quality watchlist stocks (fundamental score ≥ 50) that are FALLING (≥ 15 % off the 52W high,
 * below the 50-day EMA or EMA50 < EMA220). Flags the ones that reached a buying zone:
 *   Multiple bottoms — bounced ≥ 2 times from the same price level (e.g. CGPOWER around ₹785)
 *   At 200-DMA       — steadying at the 200-day average
 *   Basing           — tight range, selling dried up
 *   Still falling    — no support yet (or Weinstein stage 4 / 1M ≤ −10 %): don't catch the knife
 * "Bounce" = back above the 20-day EMA (entry confirmation, O'Neil / Wyckoff style).
 * Rules: lib/scannerRank.ts (isDowntrendWatch, downtrendZone, downtrendSignals), mirrored in
 * backend scanner_rank.py → same list in Telegram.
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Crosshair, ExternalLink } from "lucide-react";
import { api } from "@/api/client";
import { fmtInr } from "@/lib/format";
import type { WatchlistMetric } from "@/types/api";
import { Sparkline } from "@/components/scanner/ScannerParts";
import { StockBadges } from "@/components/scanner/StockBadges";
import { RelativeStrengthHeatmap } from "@/components/RelativeStrengthHeatmap";
import { LifecycleScatter } from "@/components/LifecycleScatter";
import {
  DOWN_ZONE_ORDER,
  downtrendSignals,
  downtrendZone,
  downtrendZoneRank,
  isBouncing,
  isDowntrendWatch,
  isStillGrowing,
  isStage4,
  pctAboveEma220,
  pctBelowHigh,
  type DowntrendZone,
} from "@/lib/scannerRank";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

const ZONE_TONE: Record<DowntrendZone, string> = {
  "Multiple bottoms": "bg-teal-500/15 text-teal-700 dark:text-teal-300",
  "At 200-DMA": "bg-sky-500/15 text-sky-700 dark:text-sky-300",
  Basing: "bg-violet-500/15 text-violet-700 dark:text-violet-300",
  "Still falling": "bg-neg/10 text-neg",
};

const ZONE_HINT: Record<DowntrendZone, string> = {
  "Multiple bottoms":
    "Bounced 2+ times from the same price level (±3%), the level still holds and the latest bounce has started — buyers keep defending it. Buy near the level, stop just below it.",
  "At 200-DMA": "Within 4% of the 200-day average and steadying (tight 25-session range, no sharp monthly fall) — long-term buying zone",
  Basing: "Tight sideways range (≤10% over 25 sessions) and the monthly fall has stopped — selling has dried up",
  "Still falling":
    "No support yet — still making lower prices, down 10%+ this month, or under a falling 200-day average (stage 4). Don't catch the falling knife; wait.",
};

const pct = (v: number | null | undefined, sign = true) =>
  v == null ? "—" : `${sign && v > 0 ? "+" : ""}${v.toFixed(1)}%`;

function qualityTone(q: number): string {
  return q >= 65 ? "text-pos-strong dark:text-pos" : q >= 55 ? "text-fg" : "text-muted";
}

export function DowntrendPanel({
  onPlanTrade,
  onSelectSymbol,
}: {
  onPlanTrade?: (symbol: string) => void;
  onSelectSymbol?: (symbol: string) => void;
}) {
  // Buying zones first; "Still falling" is one click away.
  const [zoneFilter, setZoneFilter] = useState<DowntrendZone | "zones" | "all">("zones");

  // Same query keys as the Breakout / Uptrend tabs → shared cache, no extra requests.
  const itemsQ = useQuery({
    queryKey: ["scanner-watchlist-items"],
    queryFn: () => api.watchlist(),
    staleTime: 5 * 60 * 1000,
  });
  const uniqueSymbols = [...new Set((itemsQ.data ?? []).map((i) => i.symbol))];
  const metricsQ = useWatchlistMetrics(["scanner-metrics", uniqueSymbols.join(",")], uniqueSymbols, {
    staleTime: 60 * 60 * 1000,
    enabled: uniqueSymbols.length > 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });

  const all: WatchlistMetric[] = (metricsQ.data ?? [])
    .filter(isDowntrendWatch)
    .sort(
      (a, b) =>
        downtrendZoneRank(a) - downtrendZoneRank(b) ||
        (b.fundamental_score ?? 0) - (a.fundamental_score ?? 0) ||
        a.symbol.localeCompare(b.symbol),
    );
  const counts = all.reduce<Record<string, number>>((acc, m) => {
    const z = downtrendZone(m);
    acc[z] = (acc[z] ?? 0) + 1;
    return acc;
  }, {});
  const inZone = all.filter((m) => downtrendZone(m) !== "Still falling");
  const rows =
    zoneFilter === "all" ? all : zoneFilter === "zones" ? inZone : all.filter((m) => downtrendZone(m) === zoneFilter);
  const loading = itemsQ.isLoading || metricsQ.isLoading;

  const pills: { id: DowntrendZone | "zones" | "all"; label: string; n: number; hint?: string }[] = [
    { id: "zones", label: "In a buying zone", n: inZone.length, hint: "Multiple bottoms + At 200-DMA + Basing" },
    ...DOWN_ZONE_ORDER.map((z) => ({ id: z, label: z, n: counts[z] ?? 0, hint: ZONE_HINT[z] })),
    { id: "all", label: "All", n: all.length },
  ];

  return (
    <div>
      <div className="px-4 sm:px-5 py-2.5 border-b border-line/50 flex flex-wrap items-center gap-2">
        <span className="text-[11px] text-muted mr-1">
          Good-quality stocks that are falling. Buy only at support — repeated bottoms, the 200-DMA, a quiet base — and wait for the bounce.
        </span>
        <div className="glass-well rounded-full p-0.5 inline-flex flex-wrap items-center gap-0.5">
          {pills.map((p) => {
            const active = zoneFilter === p.id;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => setZoneFilter(p.id)}
                aria-pressed={active}
                title={p.hint}
                className={`text-xs font-medium px-3 py-1.5 min-h-[36px] sm:min-h-0 sm:py-1 rounded-full transition-colors ${
                  active ? "bg-brand text-on-brand" : "text-muted hover:text-fg"
                }`}
              >
                {p.label} <span className="tabular-nums opacity-70">{p.n}</span>
              </button>
            );
          })}
        </div>
      </div>

      {loading ? (
        <div className="px-5 py-8 text-center text-muted text-sm animate-pulse">Scanning watchlists…</div>
      ) : rows.length === 0 ? (
        <div className="px-5 py-8 text-center text-muted text-sm">No stocks in this zone right now.</div>
      ) : (
        <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
          <table className="w-full min-w-[960px] text-sm">
            <thead className="sticky top-0 z-10 bg-table-sticky">
              <tr className="border-b border-line text-muted text-xs">
                <th className="py-2.5 px-3 text-center font-medium w-8">#</th>
                <th className="sticky left-0 z-20 bg-table-sticky py-2.5 px-3 text-left font-medium min-w-[130px]">Stock</th>
                <th className="py-2.5 px-3 text-right font-medium">Price</th>
                <th className="py-2.5 px-3 text-center font-medium w-[130px]">3M chart</th>
                <th className="py-2.5 px-3 text-center font-medium">Zone</th>
                <th className="py-2.5 px-3 text-right font-medium" title="Repeated-bounce support level and how many times price bounced from it">
                  Support
                </th>
                <th className="py-2.5 px-3 text-right font-medium" title="Fundamental quality score 0–100">Quality</th>
                <th className="py-2.5 px-3 text-right font-medium">Off high</th>
                <th className="py-2.5 px-3 text-right font-medium" title="Price vs the 200-day average (EMA 220)">vs 200-DMA</th>
                <th className="py-2.5 px-3 text-right font-medium">1M</th>
                <th className="py-2.5 px-3 text-center font-medium" title="Back above the 20-day EMA = the bounce has started (entry confirmation)">
                  Bounce
                </th>
                <th className="py-2.5 px-3 w-8" aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {rows.map((m, i) => {
                const zone = downtrendZone(m);
                const extra = downtrendSignals(m).filter((z) => z !== zone);
                const q = m.fundamental_score ?? 0;
                const bounce = isBouncing(m);
                return (
                  <tr key={m.symbol} className="border-b border-line/50 tr-hover group">
                    <td className="py-2.5 px-3 text-center text-muted text-xs tabular-nums">{i + 1}</td>
                    <td className="sticky left-0 z-[5] bg-table-sticky group-hover:bg-subtle transition-colors py-2.5 px-3 text-left">
                      <button
                        type="button"
                        className="font-semibold text-sm text-fg hover:text-brand"
                        onClick={() => onSelectSymbol?.(m.symbol)}
                      >
                        {m.symbol}
                      </button>
                      <StockBadges m={m} className="ml-1.5" />
                      {isStillGrowing(m) && (
                        <span
                          className="ml-1.5 text-[11px] font-medium text-pos-strong dark:text-pos"
                          title="Business still growing: sales up 10%+ and profit up 15%+. Tracked, not yet proven."
                        >
                          Growing
                        </span>
                      )}
                      {m.display_name && (
                        <div className="text-xs text-muted truncate max-w-[150px]" title={m.display_name}>
                          {m.display_name}
                        </div>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-right tabular-nums font-semibold whitespace-nowrap">
                      {m.last_price != null ? fmtInr(m.last_price) : "—"}
                    </td>
                    <td className="py-2.5 px-3 text-center">
                      <div className="flex justify-center">
                        <Sparkline points={m.trend_3m ?? []} />
                      </div>
                    </td>
                    <td className="py-2.5 px-3 text-center whitespace-nowrap">
                      <span
                        className={`text-[11px] font-medium px-1.5 py-0.5 rounded ${ZONE_TONE[zone]}`}
                        title={zone === "Still falling" && isStage4(m) ? `${ZONE_HINT[zone]} (stage 4)` : ZONE_HINT[zone]}
                      >
                        {zone}
                      </span>
                      {extra.length > 0 && <div className="text-[10px] text-muted mt-0.5">+ {extra.join(", ")}</div>}
                    </td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-xs whitespace-nowrap">
                      {m.support_level != null && m.support_touches ? (
                        <span title={`${m.support_touches} bounces · now ${pct(m.pct_above_support)} above`}>
                          {fmtInr(m.support_level)} <span className="text-muted">×{m.support_touches}</span>
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className={`py-2.5 px-3 text-right tabular-nums font-semibold ${qualityTone(q)}`}>{q.toFixed(0)}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-xs">{pct(pctBelowHigh(m), false)}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-xs">{pct(pctAboveEma220(m))}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-xs">{pct(m.return_1m_pct)}</td>
                    <td className="py-2.5 px-3 text-center text-xs">
                      {zone === "Still falling" ? (
                        <span className="text-muted">—</span>
                      ) : bounce ? (
                        <span className="text-pos-strong dark:text-pos font-medium">↗ Started</span>
                      ) : (
                        <span className="text-muted">Wait</span>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-right whitespace-nowrap">
                      <div className="inline-flex items-center gap-2">
                        {onPlanTrade ? (
                          <button
                            type="button"
                            onClick={() => onPlanTrade(m.symbol)}
                            className="inline-flex items-center gap-1 rounded-full border border-line bg-card px-2 py-0.5 text-[11px] font-medium text-muted hover:text-brand hover:border-brand/40 transition-colors"
                            title={`Plan ${m.symbol} trade in Exit Planner`}
                          >
                            <Crosshair size={11} aria-hidden />
                            Plan
                          </button>
                        ) : null}
                        <a
                          href={`https://www.tradingview.com/chart/?symbol=NSE%3A${encodeURIComponent(m.symbol)}`}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex text-brand opacity-60 hover:opacity-100 transition-opacity"
                          title="Open on TradingView"
                        >
                          <ExternalLink size={13} />
                        </a>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {!loading && rows.length > 0 ? (
        <div className="border-t border-line p-4 sm:p-5 space-y-5">
          <RelativeStrengthHeatmap
            metrics={rows}
            groupBySector={false}
            allowSectorToggle={false}
            embedded
            title="Downtrend relative strength"
            subtitle={`Ranked strongest to weakest across the ${rows.length} filtered match${rows.length !== 1 ? "es" : ""} · click any stock for deep dive`}
            onSelectSymbol={onSelectSymbol}
          />
          <div className="border-t border-line pt-5">
            <LifecycleScatter
              metrics={rows}
              embedded
              height={340}
              title="Downtrend lifecycle map"
              subtitle="Expectations vs acceleration — each dot is a filtered Downtrend match"
              onSelectSymbol={onSelectSymbol}
            />
          </div>
        </div>
      ) : null}

      <div className="px-5 py-2.5 border-t border-line/60 text-[11px] sm:text-[10px] text-muted">
        Downtrend = quality score ≥ 50, ≥ 15% below the 52W high, below the 50-day EMA (or EMA 50 &lt; EMA 220), not a
        Recovery Rally name · Multiple bottoms = 2+ unbroken lows within ±3%, price −2% to +5% from the level · Stage 4 =
        under a falling 200-day average · Value picks the stock, the chart picks the entry: wait for the bounce · Same
        list as the Telegram digest · Not investment advice.
      </div>
    </div>
  );
}
