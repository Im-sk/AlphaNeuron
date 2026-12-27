/**
 * IpoStrategyScanner — "IPO Trading" strategy scanner
 *
 * Universe: NSE IPOs listed in the last 12 months (auto-populated from NSE API).
 *
 * Entry criteria:
 *   - price_vs_ath   5–15% below all-time-since-listing high (≡ distance_from_52w_high 0.85–0.95)
 *   - u_turn         price > EMA 50  (bust is over, recovery in progress)
 *
 * Stop-loss anchor: EMA 50 price level (dynamic, moves up with the stock).
 * For stocks < 50 trading days old, the IPO issue price is used as the floor.
 */

import { useState } from "react";
import { InfoButton, InfoDivider, InfoSection } from "@/components/InfoButton";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Rocket, ChevronDown, ChevronUp, RefreshCw, TrendingUp, TrendingDown } from "lucide-react";
import { api } from "@/api/client";
import { fmtInr, fmtShortDate } from "@/lib/format";
import type { WatchlistMetric, IPOListing } from "@/types/api";
import { Sparkline, DistBar, StopRiskBar } from "@/components/scanner/ScannerParts";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

// ── Helpers ───────────────────────────────────────────────────────────────────

function monthsAgo(iso: string | null): string {
  if (!iso) return "";
  const ms = Date.now() - new Date(iso).getTime();
  const months = Math.floor(ms / (1000 * 60 * 60 * 24 * 30));
  if (months < 1) return "< 1M ago";
  if (months === 1) return "1M ago";
  return `${months}M ago`;
}

// ── U-turn badge ──────────────────────────────────────────────────────────────

function UTurnBadge({ cmp, ema50 }: { cmp: number | null; ema50: number | null }) {
  if (cmp == null || ema50 == null) return <span className="text-muted text-xs">—</span>;
  const confirmed = cmp > ema50;
  return (
    <span className={confirmed ? "chip chip-pos" : "chip chip-neg"}>
      {confirmed ? <TrendingUp size={12} aria-hidden /> : <TrendingDown size={12} aria-hidden />}
      {confirmed ? "Above EMA 50" : "Below EMA 50"}
    </span>
  );
}

// ── Result row ────────────────────────────────────────────────────────────────

interface RowProps {
  m: WatchlistMetric;
  ipo: IPOListing;
  rank: number;
}

function ResultRow({ m, ipo, rank }: RowProps) {
  const dist = m.distance_from_52w_high ?? 0;
  const stopPrice = m.ema_50_price ?? null;
  const issuePriceFallback = ipo.issue_price;

  // gain from IPO issue price
  const gainFromIssue =
    m.last_price != null && issuePriceFallback != null
      ? ((m.last_price - issuePriceFallback) / issuePriceFallback) * 100
      : null;

  return (
    <tr className="border-b border-line/50 tr-hover group">
      {/* Rank */}
      <td className="py-2.5 px-3 text-muted text-xs tabular-nums w-8">{rank}</td>

      {/* Symbol + name */}
      <td className="sticky left-0 z-[5] bg-table-sticky group-hover:bg-subtle transition-colors py-2.5 px-3 min-w-[140px]">
        <div className="font-semibold text-sm text-fg leading-tight">{m.symbol}</div>
        {m.display_name && (
          <div className="text-xs text-muted truncate max-w-[160px]" title={m.display_name}>
            {m.display_name}
          </div>
        )}
      </td>

      {/* CMP */}
      <td className="py-2.5 px-3 tabular-nums text-sm font-semibold text-fg text-right whitespace-nowrap">
        {m.last_price != null ? fmtInr(m.last_price) : "—"}
      </td>

      {/* Listing date */}
      <td className="py-2.5 px-3 whitespace-nowrap">
        <div className="text-xs font-medium text-fg">{fmtShortDate(ipo.listing_date)}</div>
        <div className="text-[11px] sm:text-[10px] text-muted">{monthsAgo(ipo.listing_date)}</div>
      </td>

      {/* Issue price + gain */}
      <td className="py-2.5 px-3 whitespace-nowrap">
        {issuePriceFallback != null ? (
          <div>
            <span className="text-xs text-muted">Issue: </span>
            <span className="text-sm font-semibold text-fg tabular-nums">{fmtInr(issuePriceFallback)}</span>
            {gainFromIssue != null && (
              <div
                className={`text-[11px] font-semibold tabular-nums ${
                  gainFromIssue >= 0 ? "text-pos-strong dark:text-pos" : "text-neg-strong dark:text-neg"
                }`}
              >
                {gainFromIssue >= 0 ? "+" : ""}
                {gainFromIssue.toFixed(1)}%
              </div>
            )}
          </div>
        ) : (
          <span className="text-muted text-xs">—</span>
        )}
      </td>

      {/* Sparkline */}
      <td className="py-2.5 px-3 w-[130px]">
        <Sparkline points={m.trend_3m ?? []} />
      </td>

      {/* % below ATH */}
      <td className="py-2.5 px-3 whitespace-nowrap">
        <DistBar dist={dist} />
        <div className="text-[11px] sm:text-[10px] text-muted mt-0.5">
          {m.prior_52w_high_completed != null ? `ATH ≈ ${fmtInr(m.prior_52w_high_completed)}` : ""}
        </div>
      </td>

      {/* U-turn signal */}
      <td className="py-2.5 px-3 whitespace-nowrap">
        <UTurnBadge cmp={m.last_price} ema50={m.ema_50_price ?? null} />
      </td>

      {/* EMA 50 stop-loss */}
      <td className="py-2.5 px-3 whitespace-nowrap">
        {stopPrice != null ? (
          <div>
            <span className="text-sm font-semibold tabular-nums text-warn-strong dark:text-amber-400">
              {fmtInr(stopPrice)}
            </span>
            {m.last_price != null && (
              <div className="text-[11px] sm:text-[10px] text-muted">
                {(((m.last_price - stopPrice) / m.last_price) * 100).toFixed(1)}% below CMP
              </div>
            )}
          </div>
        ) : issuePriceFallback != null ? (
          /* Fallback: stock too new for EMA 50 */
          <div>
            <span className="text-sm font-semibold tabular-nums text-warn-strong dark:text-amber-400">
              {fmtInr(issuePriceFallback)}
            </span>
            <div className="text-[11px] sm:text-[10px] text-muted">issue price floor</div>
          </div>
        ) : (
          <span className="text-muted text-xs">—</span>
        )}
      </td>

      {/* Stop-loss risk bar */}
      <td className="py-2.5 px-3 whitespace-nowrap">
        {m.last_price != null && (stopPrice ?? issuePriceFallback) != null ? (
          <StopRiskBar cmp={m.last_price} stop={(stopPrice ?? issuePriceFallback)!} showLabel />
        ) : (
          <span className="text-muted text-xs">—</span>
        )}
      </td>
    </tr>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

export default function IpoStrategyScanner({ alwaysOpen = false }: { alwaysOpen?: boolean }) {
  const [expanded, setExpanded] = useState(alwaysOpen);
  const [distMin, setDistMin] = useState(5);  // % below ATH lower bound
  const [distMax, setDistMax] = useState(15); // % below ATH upper bound
  const [requireUturn, setRequireUturn] = useState(true);
  const qc = useQueryClient();

  // ── Fetch IPO universe ───────────────────────────────────────────────────
  const { data: ipoListings = [], isLoading: ipoLoading } = useQuery({
    queryKey: ["ipo-listings"],
    queryFn: () => api.ipoListings(12),
    staleTime: 1000 * 60 * 60 * 6, // 6h
  });

  // ── Fetch metrics for all IPO symbols ───────────────────────────────────
  const ipoSymbols = ipoListings.map((l) => l.symbol);
  const { data: allMetrics = [], isLoading: metricsLoading } = useWatchlistMetrics(["ipo-metrics", ipoSymbols.join(",")], ipoSymbols, {
    enabled: ipoSymbols.length > 0,
    staleTime: 1000 * 60 * 5,
  });

  // ── Manual NSE refresh mutation ──────────────────────────────────────────
  const refreshMutation = useMutation({
    mutationFn: () => api.ipoRefresh(),
    onSuccess: () => {
      setTimeout(() => qc.invalidateQueries({ queryKey: ["ipo-listings"] }), 3000);
    },
  });

  // ── Filter ───────────────────────────────────────────────────────────────
  const ipoMap = new Map(ipoListings.map((l) => [l.symbol, l]));
  const distMinRatio = 1 - distMax / 100; // convert % to ratio
  const distMaxRatio = 1 - distMin / 100;

  const matches = allMetrics.filter((m) => {
    const dist = m.distance_from_52w_high;
    if (dist == null) return false;
    if (dist < distMinRatio || dist > distMaxRatio) return false;
    if (requireUturn && m.ema_50_price != null && m.last_price != null) {
      if (m.last_price <= m.ema_50_price) return false;
    }
    return true;
  });

  const isLoading = ipoLoading || (ipoSymbols.length > 0 && metricsLoading);
  const countLabel =
    ipoListings.length === 0
      ? "0 IPOs"
      : `${matches.length} match${matches.length !== 1 ? "es" : ""}`;
  const subtitle = `Buy strong IPOs ${distMin}–${distMax}% below ATH after the bust — EMA 50 U-turn confirmed.`;

  const infoPopover = (
    <InfoButton width={320}>
      <InfoSection title="IPO Trading">
        Finds recent IPOs from your watchlists that have corrected 5–15% below their all-time high after listing, and are now showing an EMA 50 U-turn — a confirmed recovery setup.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Logic">
        Strong IPOs often correct after the initial listing excitement. This scanner catches them when the technical picture recovers — above EMA 50 with volume. Issue price acts as the floor reference for stocks under 50 trading days old.
      </InfoSection>
      <InfoSection title="Stop-loss reference">
        EMA 50 (dynamic — moves up with the stock as it recovers).
      </InfoSection>
    </InfoButton>
  );

  // ── Render ────────────────────────────────────────────────────────────────

  return (
    <div className={alwaysOpen ? "card-data flex flex-col gap-0 min-w-0 overflow-hidden" : "card flex flex-col gap-0 overflow-hidden"}>
      {/* Header: compact section header in alwaysOpen mode, collapsible tile otherwise */}
      {alwaysOpen ? (
        <div className="px-4 sm:px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 border-b border-line">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
              <Rocket size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-sm sm:text-base font-semibold text-fg leading-tight">IPO Trading</h2>
                {isLoading ? (
                  <span className="chip chip-neutral animate-pulse">scanning…</span>
                ) : (
                  <span className="chip chip-neutral tabular-nums">{countLabel}</span>
                )}
                {infoPopover}
              </div>
              <p className="mt-0.5 text-xs text-muted leading-relaxed truncate">
                {subtitle}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {refreshMutation.isSuccess && (
              <span className="text-[11px] font-medium text-pos-strong dark:text-pos">
                Queued — updates in ~10s
              </span>
            )}
            <button
              type="button"
              onClick={() => refreshMutation.mutate()}
              disabled={refreshMutation.isPending}
              className="btn-ghost btn-sm rounded-full"
              title="Re-fetch IPO universe from NSE"
            >
              <RefreshCw size={12} className={refreshMutation.isPending ? "animate-spin" : ""} aria-hidden />
              {refreshMutation.isPending ? "Refreshing…" : "Refresh NSE"}
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          className="p-3 sm:p-5 text-left w-full hover:bg-hover/30 transition-colors"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3 min-w-0">
              <div className="mt-0.5 w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
                <Rocket size={16} aria-hidden />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-fg text-sm">IPO Trading</span>
                  {infoPopover}
                </div>
                <p className="mt-1 text-xs text-muted leading-relaxed truncate">
                  {subtitle}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2 shrink-0 mt-1">
              {isLoading ? (
                <span className="text-xs text-muted animate-pulse">scanning…</span>
              ) : (
                <span className="chip chip-neutral tabular-nums">{countLabel}</span>
              )}
              {expanded ? <ChevronUp size={15} className="text-muted" /> : <ChevronDown size={15} className="text-muted" />}
            </div>
          </div>
        </button>
      )}

      {/* ── Expanded body ───────────────────────────────────────────────── */}
      {expanded && (
        <div>
          {/* Controls row */}
          <div
            className={`flex flex-wrap items-center gap-3 px-4 sm:px-5 py-3 border-b border-line bg-subtle/60 ${alwaysOpen ? "" : "border-t"}`}
          >
            {/* Distance from ATH filter */}
            <div className="flex items-center gap-2 text-xs text-muted">
              <span>% below ATH:</span>
              <input
                type="number"
                min={0}
                max={distMax - 1}
                value={distMin}
                onChange={(e) => setDistMin(Math.max(0, Math.min(Number(e.target.value), distMax - 1)))}
                className="w-14 sm:w-12 px-1 py-0.5 min-h-[40px] sm:min-h-0 rounded-md text-xs bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand text-center"
              />
              <span>–</span>
              <input
                type="number"
                min={distMin + 1}
                max={50}
                value={distMax}
                onChange={(e) => setDistMax(Math.max(distMin + 1, Math.min(Number(e.target.value), 50)))}
                className="w-14 sm:w-12 px-1 py-0.5 min-h-[40px] sm:min-h-0 rounded-md text-xs bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand text-center"
              />
              <span>%</span>
            </div>

            {/* U-turn toggle */}
            <button
              type="button"
              role="switch"
              aria-checked={requireUturn}
              onClick={() => setRequireUturn((v) => !v)}
              className={`px-3 py-1.5 rounded-full text-xs font-medium transition-colors border ${
                requireUturn
                  ? "bg-brand text-on-brand border-brand shadow-sm"
                  : "bg-card text-muted border-line hover:text-fg hover:bg-hover"
              }`}
            >
              U-turn confirmed (price &gt; EMA 50)
            </button>

            {/* IPO universe info + refresh (in collapsed mode) */}
            <div className="ml-auto flex flex-wrap items-center gap-2 text-xs text-muted">
              <span className="tabular-nums">
                {ipoListings.length} IPO{ipoListings.length !== 1 ? "s" : ""} in universe
              </span>
              {!alwaysOpen && (
                <>
                  <button
                    type="button"
                    onClick={() => refreshMutation.mutate()}
                    disabled={refreshMutation.isPending}
                    className="btn-ghost btn-sm rounded-full"
                    title="Re-fetch IPO universe from NSE"
                  >
                    <RefreshCw size={11} className={refreshMutation.isPending ? "animate-spin" : ""} aria-hidden />
                    {refreshMutation.isPending ? "Refreshing…" : "Refresh NSE"}
                  </button>
                  {refreshMutation.isSuccess && (
                    <span className="text-[11px] font-medium text-pos-strong dark:text-pos">
                      Queued — data updates in ~10s
                    </span>
                  )}
                </>
              )}
            </div>
          </div>

          {/* Table */}
          <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
            {isLoading ? (
              <div className="flex items-center justify-center py-12 text-muted text-sm gap-2">
                <RefreshCw size={14} className="animate-spin" />
                Loading IPO universe…
              </div>
            ) : ipoListings.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-12 text-muted text-sm gap-3">
                <Rocket size={28} className="text-muted/40" aria-hidden />
                <div className="text-center">
                  <div className="font-medium text-fg">No IPO listings found</div>
                  <div className="text-xs mt-1 text-muted">
                    Click &ldquo;Refresh NSE&rdquo; to fetch recent IPOs from NSE,
                    or add stocks manually to a watchlist.
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => refreshMutation.mutate()}
                  disabled={refreshMutation.isPending}
                  className="btn-primary btn-sm rounded-full"
                >
                  <RefreshCw size={12} className={refreshMutation.isPending ? "animate-spin" : ""} aria-hidden />
                  {refreshMutation.isPending ? "Fetching from NSE…" : "Fetch from NSE"}
                </button>
              </div>
            ) : matches.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 text-muted text-sm gap-2">
                <Rocket size={24} className="text-muted/40" aria-hidden />
                <span>No IPO stocks match current filters</span>
                <span className="text-xs text-muted">Try widening the % below ATH range or disabling the U-turn filter</span>
              </div>
            ) : (
              <table className="w-full text-sm border-collapse min-w-[900px]">
                <thead className="sticky top-0 z-10 bg-table-sticky">
                  <tr className="border-b border-line text-xs font-medium text-muted">
                    <th className="py-2.5 px-3 text-left font-medium w-8">#</th>
                    <th className="sticky left-0 z-20 bg-table-sticky py-2.5 px-3 text-left font-medium min-w-[140px]">Stock</th>
                    <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">CMP</th>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">Listed</th>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">Issue price</th>
                    <th className="py-2.5 px-3 text-left font-medium w-[130px]">Price chart</th>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">% below ATH</th>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">U-turn</th>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">EMA 50 stop</th>
                    <th className="py-2.5 px-3 text-left font-medium whitespace-nowrap">Stop risk</th>
                  </tr>
                </thead>
                <tbody>
                  {matches.map((m, i) => (
                    <ResultRow
                      key={m.symbol}
                      m={m}
                      ipo={ipoMap.get(m.symbol) ?? {
                        symbol: m.symbol,
                        company_name: m.display_name ?? null,
                        listing_date: null,
                        issue_price: null,
                        exchange: "NSE",
                        source: "watchlist",
                      }}
                      rank={i + 1}
                    />
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
