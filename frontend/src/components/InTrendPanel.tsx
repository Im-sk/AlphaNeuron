/**
 * InTrendPanel — "Uptrend" sub-tab of the Trend scanner (2026-12-21; "In Trend" until the Downtrend tab
 * was added — falling stocks at the 200-DMA / multiple bottoms now live in DowntrendPanel).
 *
 * Stocks already trending at/near their highs WITHOUT a real base (shallow pullbacks). They are
 * not breakout buys (those live in the Breakout tab); this view answers "is it at a good entry
 * now?" with an entry zone and a trend-strength score. Rules: lib/scannerRank.ts (isInTrend,
 * trendZone, trendStrength), mirrored in backend scanner_rank.py → same list in Telegram.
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
  isInTrend,
  pctAboveEma50,
  pctBelowHigh,
  trendStrength,
  trendZone,
  trendZoneRank,
  type TrendZone,
} from "@/lib/scannerRank";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

const ZONE_TONE: Record<TrendZone, string> = {
  "Buy zone": "bg-pos/15 text-pos-strong dark:text-pos",
  Consolidating: "bg-violet-500/15 text-violet-700 dark:text-violet-300",
  "Riding highs": "bg-brand/15 text-brand",
  "Pulling back": "bg-subtle text-fg/80",
  Extended: "bg-amber-500/15 text-warn-strong dark:text-amber-400",
};

const ZONE_HINT: Record<TrendZone, string> = {
  "Buy zone": "3–10% off the high and back near the 20-day EMA — the usual pullback entry in a trend",
  Consolidating: "Tight sideways range (≤10% over 25 sessions) after a strong 6-month run — a base forming; buy near the range low or on the breakout",
  "Riding highs": "Within 3% of the high — strong, but buying here means paying the top; wait for a dip",
  "Pulling back": "Dipping but still well above the 20-day EMA — watch for it to reach support",
  Extended: "More than 15% above the 50-day EMA or 40% above the 200-day — rallied too sharply; wait for consolidation or a pullback",
};

const pct = (v: number | null | undefined, sign = true) =>
  v == null ? "—" : `${sign && v > 0 ? "+" : ""}${v.toFixed(1)}%`;

function strengthTone(s: number): string {
  return s >= 70 ? "text-pos-strong dark:text-pos" : s >= 50 ? "text-fg" : "text-muted";
}

export function InTrendPanel({
  onPlanTrade,
  onSelectSymbol,
}: {
  onPlanTrade?: (symbol: string) => void;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const [zoneFilter, setZoneFilter] = useState<TrendZone | "all">("all");

  // Same query keys as the Breakout tab → shared cache, no extra requests.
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
    .filter(isInTrend)
    .sort(
      (a, b) =>
        trendZoneRank(a) - trendZoneRank(b) ||
        trendStrength(b) - trendStrength(a) ||
        a.symbol.localeCompare(b.symbol),
    );
  const counts = all.reduce<Record<string, number>>((acc, m) => {
    const z = trendZone(m) ?? "—";
    acc[z] = (acc[z] ?? 0) + 1;
    return acc;
  }, {});
  const rows = zoneFilter === "all" ? all : all.filter((m) => trendZone(m) === zoneFilter);
  const loading = itemsQ.isLoading || metricsQ.isLoading;

  return (
    <div>
      <div className="px-4 sm:px-5 py-2.5 border-b border-line/50 flex flex-wrap items-center gap-2">
        <span className="text-[11px] text-muted mr-1">
          Stocks in an uptrend (not breakouts). Buy at the good zones — pullbacks and tight bases — don&apos;t chase.
        </span>
        <div className="glass-well rounded-2xl sm:rounded-full p-0.5 inline-flex flex-wrap items-center gap-0.5">
          {(["all", "Buy zone", "Consolidating", "Riding highs", "Pulling back", "Extended"] as const).map((z) => {
            const active = zoneFilter === z;
            const n = z === "all" ? all.length : counts[z] ?? 0;
            return (
              <button
                key={z}
                type="button"
                onClick={() => setZoneFilter(z)}
                aria-pressed={active}
                title={z === "all" ? undefined : ZONE_HINT[z]}
                className={`text-xs font-medium px-3 py-1.5 min-h-[36px] sm:min-h-0 sm:py-1 rounded-full transition-colors ${
                  active ? "bg-brand text-on-brand" : "text-muted hover:text-fg"
                }`}
              >
                {z === "all" ? "All" : z} <span className="tabular-nums opacity-70">{n}</span>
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
          <table className="w-full min-w-[860px] text-sm">
            <thead className="sticky top-0 z-10 bg-table-sticky">
              <tr className="border-b border-line text-muted text-xs">
                <th className="py-2.5 px-3 text-center font-medium w-8">#</th>
                <th className="sticky left-0 z-20 bg-table-sticky py-2.5 px-3 text-left font-medium min-w-[130px]">Stock</th>
                <th className="py-2.5 px-3 text-right font-medium">Price</th>
                <th className="py-2.5 px-3 text-center font-medium w-[130px]">3M chart</th>
                <th className="py-2.5 px-3 text-center font-medium">Zone</th>
                <th className="py-2.5 px-3 text-right font-medium" title="0–100: 3M return 30 · 6M return 20 · vs NIFTY 3M 20 · EMA alignment 15 · near the high 15">
                  Strength
                </th>
                <th className="py-2.5 px-3 text-right font-medium">Off high</th>
                <th className="py-2.5 px-3 text-right font-medium" title="Price vs 20-day EMA (buy-zone support)">vs EMA 20</th>
                <th className="py-2.5 px-3 text-right font-medium">vs EMA 50</th>
                <th className="py-2.5 px-3 text-right font-medium">3M</th>
                <th className="py-2.5 px-3 w-8" aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {rows.map((m, i) => {
                const zone = trendZone(m);
                const str = trendStrength(m);
                const e20 = m.last_price != null && m.ema_20_price ? (m.last_price / m.ema_20_price - 1) * 100 : null;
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
                      {zone ? (
                        <span className={`text-[11px] font-medium px-1.5 py-0.5 rounded ${ZONE_TONE[zone]}`} title={ZONE_HINT[zone]}>
                          {zone}
                        </span>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className={`py-2.5 px-3 text-right tabular-nums font-semibold ${strengthTone(str)}`}>{str.toFixed(0)}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-xs">{pct(pctBelowHigh(m), false)}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-xs">{pct(e20)}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-xs">{pct(pctAboveEma50(m))}</td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-xs">{pct(m.return_3m_pct)}</td>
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
            title="Uptrend relative strength"
            subtitle={`Ranked strongest to weakest across the ${rows.length} filtered match${rows.length !== 1 ? "es" : ""} · click any stock for deep dive`}
            onSelectSymbol={onSelectSymbol}
          />
          <div className="border-t border-line pt-5">
            <LifecycleScatter
              metrics={rows}
              embedded
              height={340}
              title="Uptrend lifecycle map"
              subtitle="Expectations vs acceleration — each dot is a filtered Uptrend match"
              onSelectSymbol={onSelectSymbol}
            />
          </div>
        </div>
      ) : null}

      <div className="px-5 py-2.5 border-t border-line/60 text-[11px] sm:text-[10px] text-muted">
        Uptrend = EMA 50 &gt; EMA 220, price above EMA 50, 3M ≥ 10%, within 15% of the 52W high, and not a Breakout base
        setup · Falling stocks at the 200-DMA or multiple bottoms are in the Downtrend tab · Same list as the Telegram digest · Not investment advice.
      </div>
    </div>
  );
}
