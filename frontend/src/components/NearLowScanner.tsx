/**
 * NearLowScanner — "Recovery Rally" strategy scanner
 *
 * Finds watchlist stocks showing confirmed trend reversals from their 52W/26W low:
 *   - Meaningful distance from low (15–60%) — base built, not a dead-cat
 *   - Price above EMA 50 and at/above EMA 20 — medium- and short-term trend confirmed
 *   - Rising now: 1M return ≥ 0 (reworked 2026-12-21 — the old "3M ≥ +10%" rule rejected stocks
 *     that bottomed 1–3 months ago, because 3 months back they were still higher → only 2 names)
 *   - Still below 52W high — room to run
 *   - Volume confirmation — institutions buying
 *
 * Universe: all symbols across ALL watchlists (deduped).
 *
 * Ranking: recoveryScore() (lib/scannerRank.ts, mirrored in backend scanner_rank.py) —
 * sweet spot ~30 % off the 52W low + 1M momentum + volume + room to the old high.
 * Defaults = the REC_* constants there (same list as the Telegram digest).
 * (Previously sorted by % off the low, which put the most extended names first.)
 */

import { useState, useMemo } from "react";
import { InfoButton, InfoBands, InfoDivider, InfoSection } from "@/components/InfoButton";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { TrendingUp, ChevronDown, ChevronUp, Crosshair, ExternalLink, RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import { fmtInr } from "@/lib/format";
import type { WatchlistMetric } from "@/types/api";
import { Sparkline } from "@/components/scanner/ScannerParts";
import { RelativeStrengthHeatmap } from "@/components/RelativeStrengthHeatmap";
import { LifecycleScatter } from "@/components/LifecycleScatter";
import { StockDeepDiveModal } from "@/components/StockDeepDiveModal";
import {
  recoveryScore,
  REC_EMA20_TOL,
  REC_MAX_OFF_LOW,
  REC_MIN_1M,
  REC_MIN_OFF_LOW,
  REC_MIN_VOL_DAYS,
  REC_WEAK_DIST,
} from "@/lib/scannerRank";
import { useWatchlistMetrics } from "@/hooks/useWatchlistMetrics";

// ── Config ────────────────────────────────────────────────────────────────────

const MIN_RECOVERY_DEFAULT  = REC_MIN_OFF_LOW;   // at least 15% above 52W low
const MAX_RECOVERY_DEFAULT  = REC_MAX_OFF_LOW;   // up to 60% above low (beyond = overextended)
const MIN_1M_RETURN_DEFAULT = REC_MIN_1M;        // still rising: 1M return ≥ 0
const MIN_VOL_DAYS_DEFAULT  = REC_MIN_VOL_DAYS;  // ≥1 high-vol day in last 30 sessions

// ── Types ─────────────────────────────────────────────────────────────────────

type LowPeriod = "52w" | "26w";

function lowPctField(period: LowPeriod): "return_from_52w_low_pct" | "return_from_26w_low_pct" {
  return period === "52w" ? "return_from_52w_low_pct" : "return_from_26w_low_pct";
}

function lowPriceField(period: LowPeriod): "prior_52w_low_completed" | "prior_26w_low_completed" {
  return period === "52w" ? "prior_52w_low_completed" : "prior_26w_low_completed";
}

// ── Recovery bar — % above low ────────────────────────────────────────────────

function RecoveryBar({ pct, min, max }: { pct: number; min: number; max: number }) {
  const range = max - min || 1;
  const fill = Math.max(0, Math.min(((pct - min) / range) * 100, 100));
  const barColor = pct >= 40 ? "#22c55e" : pct >= 25 ? "#84cc16" : "#eab308";
  const textClass =
    pct >= 40
      ? "text-pos-strong dark:text-pos"
      : pct >= 25
        ? "text-emerald-700 dark:text-lime-400"
        : "text-warn-strong dark:text-amber-400";
  return (
    <div className="flex items-center gap-2">
      <div
        style={{
          width: 60,
          height: 4,
          borderRadius: 999,
          background: "var(--track-bg)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            height: "100%",
            width: `${fill}%`,
            borderRadius: 999,
            background: barColor,
            transition: "width 0.4s",
          }}
        />
      </div>
      <span className={`text-xs font-semibold tabular-nums min-w-[44px] ${textClass}`}>
        +{pct.toFixed(1)}%
      </span>
    </div>
  );
}

// ── Period toggle ──────────────────────────────────────────────────────────────

function PeriodToggle({ value, onChange }: { value: LowPeriod; onChange: (v: LowPeriod) => void }) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-xs text-muted">Low ref</span>
      <div className="glass-well rounded-full p-0.5 inline-flex items-center">
        {(["52w", "26w"] as LowPeriod[]).map((v) => {
          const active = value === v;
          return (
            <button
              key={v}
              type="button"
              onClick={() => onChange(v)}
              aria-pressed={active}
              className={`px-3 py-1.5 min-h-[36px] sm:min-h-0 sm:py-1 rounded-full text-xs font-medium transition-colors ${
                active
                  ? "bg-brand text-on-brand"
                  : "text-muted hover:text-fg"
              }`}
            >
              {v === "52w" ? "52W" : "26W"}
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ── EMA50 badge ───────────────────────────────────────────────────────────────

function Ema50Badge({ price, ema50 }: { price: number | null; ema50: number | null }) {
  if (price == null || ema50 == null) return <span className="text-muted text-xs">—</span>;
  const pct = ((price / ema50) - 1) * 100;
  const above = pct >= 0;
  return (
    <div className="flex flex-col items-end text-right">
      <span
        className={`text-xs font-semibold tabular-nums ${
          above ? "text-pos-strong dark:text-pos" : "text-neg-strong dark:text-neg"
        }`}
      >
        {above ? "+" : ""}{pct.toFixed(1)}%
      </span>
      <div className="text-[11px] sm:text-[10px] text-muted">vs EMA 50</div>
    </div>
  );
}

// ── Result row ────────────────────────────────────────────────────────────────

function ResultRow({
  m,
  rank,
  period,
  minRecovery,
  maxRecovery,
  onPlanTrade,
}: {
  m: WatchlistMetric;
  rank: number;
  period: LowPeriod;
  minRecovery: number;
  maxRecovery: number;
  onPlanTrade?: (symbol: string) => void;
}) {
  const recoveryPct = m[lowPctField(period)] ?? 0;
  const lowPrice = m[lowPriceField(period)];
  const distHigh = m.distance_from_52w_high;
  const pctBelowHigh = distHigh != null ? (1 - distHigh) * 100 : null;
  const volDays = m.high_vol_days_30d;
  const ret1m = m.return_1m_pct;

  const volClass =
    volDays != null && volDays >= 5
      ? "text-pos-strong dark:text-pos"
      : volDays != null && volDays >= 3
        ? "text-emerald-700 dark:text-lime-400"
        : "text-muted";

  const ret1mClass =
    ret1m != null && ret1m >= 10
      ? "text-pos-strong dark:text-pos"
      : ret1m != null && ret1m >= 3
        ? "text-emerald-700 dark:text-lime-400"
        : ret1m != null && ret1m >= 0
          ? "text-warn-strong dark:text-amber-400"
          : "text-neg-strong dark:text-neg";

  return (
    <tr className="border-b border-line/50 tr-hover group">
      <td className="py-2.5 px-3 text-center text-muted text-xs tabular-nums w-8">{rank}</td>
      <td className="sticky left-0 z-[5] bg-table-sticky group-hover:bg-subtle transition-colors py-2.5 px-3 min-w-[140px] text-left">
        <div className="font-semibold text-sm text-fg leading-tight">
          {m.symbol}
          {distHigh != null && distHigh < REC_WEAK_DIST && (
            <span
              className="ml-1 text-warn-strong dark:text-amber-400"
              title="Over 20% below the 52-week high: these have done worse than other recovery names"
            >
              ▼
            </span>
          )}
        </div>
        {m.display_name && (
          <div className="text-xs text-muted truncate max-w-[160px]" title={m.display_name}>
            {m.display_name}
          </div>
        )}
      </td>
      <td className="py-2.5 px-3 tabular-nums text-sm font-semibold text-fg text-right whitespace-nowrap">
        {m.last_price != null ? fmtInr(m.last_price) : "—"}
      </td>
      <td className="py-2.5 px-3 w-[130px] text-center">
        <div className="flex justify-center">
          <Sparkline points={m.trend_3m ?? []} />
        </div>
      </td>
      <td className="py-2.5 px-3 whitespace-nowrap text-center">
        <div className="inline-flex flex-col items-center">
          <RecoveryBar pct={recoveryPct} min={minRecovery} max={maxRecovery} />
          <div className="text-[11px] sm:text-[10px] text-muted mt-0.5">
            {lowPrice != null ? `${period === "52w" ? "52W" : "26W"} low ≈ ${fmtInr(lowPrice)}` : ""}
          </div>
        </div>
      </td>
      <td className="py-2.5 px-3 whitespace-nowrap text-right tabular-nums align-middle">
        <Ema50Badge price={m.last_price} ema50={m.ema_50_price} />
      </td>
      <td className="py-2.5 px-3 tabular-nums text-sm font-semibold text-right whitespace-nowrap">
        {ret1m != null ? (
          <span className={ret1mClass}>
            {ret1m >= 0 ? "+" : ""}{ret1m.toFixed(1)}%
          </span>
        ) : (
          <span className="text-muted text-xs">—</span>
        )}
      </td>
      <td className="py-2.5 px-3 tabular-nums text-xs text-right whitespace-nowrap text-muted">
        {pctBelowHigh != null ? `-${pctBelowHigh.toFixed(1)}%` : "—"}
      </td>
      <td className="py-2.5 px-3 text-right tabular-nums whitespace-nowrap">
        {volDays != null ? (
          <div className="flex items-center justify-end gap-1">
            <span className={`text-sm font-semibold tabular-nums ${volClass}`}>
              {volDays}
            </span>
            <span className="text-[11px] sm:text-[10px] text-muted">days</span>
          </div>
        ) : (
          <span className="text-muted text-xs">—</span>
        )}
      </td>
      <td className="py-2.5 px-3 text-right tabular-nums text-sm font-semibold text-fg" title="Recovery score (0–100)">
        {recoveryScore(m).toFixed(0)}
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
}

// ── Main component ────────────────────────────────────────────────────────────

export default function NearLowScanner({
  alwaysOpen = false,
  onPlanTrade,
}: {
  alwaysOpen?: boolean;
  onPlanTrade?: (symbol: string) => void;
}) {
  const [expanded, setExpanded] = useState(alwaysOpen);
  const [period, setPeriod] = useState<LowPeriod>("52w");
  const [minRecovery, setMinRecovery] = useState(MIN_RECOVERY_DEFAULT);
  const [maxRecovery, setMaxRecovery] = useState(MAX_RECOVERY_DEFAULT);
  const [requireAboveEma50, setRequireAboveEma50] = useState(true);
  const [requireEmaUptrend, setRequireEmaUptrend] = useState(false);
  const [min1mReturn, setMin1mReturn] = useState(MIN_1M_RETURN_DEFAULT);
  const [minVolDays, setMinVolDays] = useState(MIN_VOL_DAYS_DEFAULT);
  const [deepDiveSymbol, setDeepDiveSymbol] = useState<string | null>(null);
  // manualRefresh: true means user explicitly clicked Refresh — triggers live data fetch
  const [manualRefresh, setManualRefresh] = useState(false);
  const qc = useQueryClient();

  // Step 1: fetch all watchlist list IDs (lightweight, always fine to load)
  const listsQ = useQuery({
    queryKey: ["near-low-watchlist-lists"],
    queryFn: api.watchlistLists,
    staleTime: 5 * 60 * 1000,
  });

  const listsData = listsQ.data ?? [];

  // Step 2: fetch items for all lists, dedupe symbols (lightweight)
  const allItemsQ = useQuery({
    queryKey: ["near-low-all-items", listsData.map((l) => l.id).join(",")],
    queryFn: async () => {
      const results = await Promise.all(listsData.map((l) => api.watchlist(l.id)));
      return results.flat();
    },
    staleTime: 5 * 60 * 1000,
    enabled: listsData.length > 0,
  });

  const uniqueSymbols = useMemo(() => {
    const items = allItemsQ.data ?? [];
    return [...new Set(items.map((i) => i.symbol))];
  }, [allItemsQ.data]);

  // Step 3: metrics — served from DB cache on open, only refreshed when user clicks Refresh.
  // The 15-min scheduler keeps scores fresh — no need to re-fetch on every page open.
  const metricsQ = useWatchlistMetrics(["near-low-metrics", uniqueSymbols.join(","), manualRefresh], uniqueSymbols, {
    // Very long stale time — we serve whatever is in DB. User explicitly refreshes when needed.
    staleTime: 60 * 60 * 1000,
    enabled: uniqueSymbols.length > 0,
    // Don't refetch on window focus or reconnect — data is stable between market sessions
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });

  function handleRefresh() {
    // Invalidate + refetch — this is the ONE place that triggers a live data pull
    qc.invalidateQueries({ queryKey: ["near-low-metrics"] });
    setManualRefresh((v) => !v);
  }

  const allMetrics: WatchlistMetric[] = metricsQ.data ?? [];

  const results = useMemo(() => {
    const pctKey = lowPctField(period);
    return allMetrics
      .filter((m) => {
        // 1. Meaningful recovery from low
        const recoveryPct = m[pctKey];
        if (recoveryPct == null || recoveryPct < minRecovery || recoveryPct > maxRecovery) return false;

        // 2. Still below 52W high (room to run — at least 5% below)
        const distHigh = m.distance_from_52w_high;
        if (distHigh != null && distHigh >= 0.95) return false;

        // 3. Price above EMA50 and at/above EMA20 (trend confirmed, not rolling over)
        if (requireAboveEma50) {
          if (m.last_price == null || m.ema_50_price == null) return false;
          if (m.last_price <= m.ema_50_price) return false;
          if (m.ema_20_price == null || m.last_price < m.ema_20_price * (1 - REC_EMA20_TOL / 100)) return false;
        }

        // 3b. EMA50 above EMA220 (long-term uptrend structure)
        if (requireEmaUptrend) {
          if (m.ema_50_price == null || m.ema_220_price == null) return false;
          if (m.ema_50_price <= m.ema_220_price) return false;
        }

        // 4. Still rising now (1M momentum — see header note on why not 3M)
        if (m.return_1m_pct == null || m.return_1m_pct < min1mReturn) return false;

        // 5. Volume confirmation
        const vd = m.high_vol_days_30d;
        if (vd == null || vd < minVolDays) return false;

        return true;
      })
      // Best setup first (not "most extended first")
      .sort((a, b) => recoveryScore(b) - recoveryScore(a) || a.symbol.localeCompare(b.symbol));
  }, [allMetrics, period, minRecovery, maxRecovery, requireAboveEma50, requireEmaUptrend, min1mReturn, minVolDays]);

  const loading = listsQ.isLoading || allItemsQ.isLoading || metricsQ.isLoading;
  const subtitle = `Stocks ${minRecovery}–${maxRecovery}% above their ${period === "52w" ? "52-week" : "26-week"} low, above EMA 50 and EMA 20, still rising this month — confirmed trend reversal.`;

  const infoPopover = (
    <InfoButton width={340}>
      <InfoSection title="Recovery Rally">
        Finds stocks that have made a confirmed trend reversal — bounced 20–55% above their 52-week or 26-week low, are trading above EMA 50, and have sustained 3-month positive momentum. Targets beaten-down quality names coming back to life.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Entry criteria">
        15–60% above 52W/26W low + above EMA 50 and EMA 20 + 1-month return ≥ 0 + at least 1 high-volume day in recent sessions.
      </InfoSection>
      <InfoBands
        title="Recovery zone guide"
        bands={[
          { color: "green", range: "20–35%", label: "Early recovery — still close to lows, higher upside potential" },
          { color: "brand", range: "35–50%", label: "Mid recovery — trend confirmed, still room to run" },
          { color: "amber", range: "50–55%", label: "Late recovery — approaching the cap, watch for resistance" },
        ]}
      />
      <InfoDivider />
      <InfoSection title="Why this range?">
        Below 20% = too early, trend not confirmed. Above 55% = likely already in momentum phase, covered by the Breakout scanner instead.
      </InfoSection>
    </InfoButton>
  );

  return (
    <div className={alwaysOpen ? "card-data flex flex-col gap-0 min-w-0 overflow-hidden" : "card flex flex-col gap-0 overflow-hidden"}>
      {alwaysOpen ? (
        <div className="px-4 sm:px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 border-b border-line">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
              <TrendingUp size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-sm sm:text-base font-semibold text-fg leading-tight">Recovery Rally</h2>
                {loading ? (
                  <span className="chip chip-neutral animate-pulse">scanning…</span>
                ) : (
                  <span className="chip chip-neutral tabular-nums">
                    {results.length} match{results.length !== 1 ? "es" : ""}
                  </span>
                )}
                {infoPopover}
              </div>
              <p className="mt-0.5 text-xs text-muted leading-relaxed truncate">
                {subtitle}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleRefresh}
            disabled={metricsQ.isFetching}
            className="btn-ghost btn-sm rounded-full shrink-0"
            title="Refresh scores from DB (data updated every 15 min by scheduler)"
          >
            <RefreshCw size={12} className={metricsQ.isFetching ? "animate-spin" : ""} aria-hidden />
            Refresh
          </button>
        </div>
      ) : (
        <div className="p-3 sm:p-5 flex items-start justify-between gap-3 hover:bg-hover/30 transition-colors">
          <button
            type="button"
            className="flex items-start gap-3 min-w-0 flex-1 text-left"
            onClick={() => setExpanded((v) => !v)}
            aria-expanded={expanded}
          >
            <div className="mt-0.5 w-8 h-8 rounded-lg glass-well flex items-center justify-center shrink-0 text-fg/80">
              <TrendingUp size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-fg text-sm">Recovery Rally</span>
                {infoPopover}
              </div>
              <p className="mt-1 text-xs text-muted leading-relaxed truncate">
                {subtitle}
              </p>
            </div>
          </button>
          <div className="flex items-center gap-2 shrink-0 mt-1">
            <button
              type="button"
              className="btn-ghost btn-sm rounded-full"
              title="Refresh scores from DB (data updated every 15 min by scheduler)"
              onClick={handleRefresh}
              disabled={metricsQ.isFetching}
            >
              <RefreshCw size={12} className={metricsQ.isFetching ? "animate-spin" : ""} aria-hidden />
              <span className="sr-only">Refresh</span>
            </button>
            {loading ? (
              <span className="text-xs text-muted animate-pulse">scanning…</span>
            ) : (
              <span className="chip chip-neutral tabular-nums">
                {results.length} match{results.length !== 1 ? "es" : ""}
              </span>
            )}
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              aria-label={expanded ? "Collapse Recovery Rally" : "Expand Recovery Rally"}
              className="p-1 text-muted hover:text-fg transition-colors"
            >
              {expanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
            </button>
          </div>
        </div>
      )}

      {/* Expanded scanner */}
      {expanded && (
        <div className={alwaysOpen ? "" : "border-t border-line"}>
          {/* Filter controls */}
          <div className="px-4 sm:px-5 py-3 flex flex-wrap items-center gap-3 sm:gap-4 border-b border-line bg-subtle/60">
            <PeriodToggle value={period} onChange={setPeriod} />

            {/* Recovery range from low */}
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted">Recovery from {period === "52w" ? "52W" : "26W"} low</span>
              <div className="flex items-center gap-1">
                <input
                  type="number"
                  min={5}
                  max={49}
                  step={5}
                  value={minRecovery}
                  onChange={(e) => {
                    const v = Math.max(5, Math.min(49, Number(e.target.value)));
                    setMinRecovery(v);
                    if (v >= maxRecovery) setMaxRecovery(v + 5);
                  }}
                  className="w-14 sm:w-12 min-h-[40px] sm:min-h-0 text-xs text-center rounded-md px-1 py-0.5 bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand"
                />
                <span className="text-muted text-xs">%–</span>
                <input
                  type="number"
                  min={10}
                  max={100}
                  step={5}
                  value={maxRecovery}
                  onChange={(e) => {
                    const v = Math.max(10, Math.min(100, Number(e.target.value)));
                    setMaxRecovery(v);
                    if (v <= minRecovery) setMinRecovery(Math.max(5, v - 5));
                  }}
                  className="w-14 sm:w-12 min-h-[40px] sm:min-h-0 text-xs text-center rounded-md px-1 py-0.5 bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand"
                />
                <span className="text-muted text-xs">%</span>
              </div>
            </div>

            {/* Above EMA50 toggle */}
            <button
              type="button"
              onClick={() => setRequireAboveEma50((v) => !v)}
              aria-pressed={requireAboveEma50}
              className={`inline-flex items-center gap-1.5 text-xs font-medium px-3 py-2 min-h-[40px] sm:min-h-0 sm:py-1 rounded-full border transition-colors ${
                requireAboveEma50
                  ? "bg-brand text-on-brand border-brand"
                  : "bg-card dark:bg-subtle text-muted border-line hover:text-fg hover:border-line-strong"
              }`}
            >
              Price above EMA 50 &amp; 20
            </button>

            {/* EMA50 > EMA220 uptrend structure toggle */}
            <button
              type="button"
              onClick={() => setRequireEmaUptrend((v) => !v)}
              aria-pressed={requireEmaUptrend}
              className={`inline-flex items-center gap-1.5 text-xs font-medium px-3 py-2 min-h-[40px] sm:min-h-0 sm:py-1 rounded-full border transition-colors ${
                requireEmaUptrend
                  ? "bg-brand text-on-brand border-brand"
                  : "bg-card dark:bg-subtle text-muted border-line hover:text-fg hover:border-line-strong"
              }`}
            >
              EMA 50 &gt; EMA 220
            </button>

            {/* Min 1M return */}
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted">1M return ≥</span>
              <input
                type="number"
                min={-10}
                max={30}
                step={1}
                value={min1mReturn}
                onChange={(e) => setMin1mReturn(Math.max(-10, Number(e.target.value)))}
                className="w-14 sm:w-12 min-h-[40px] sm:min-h-0 text-xs text-center rounded-md px-1 py-0.5 bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand"
              />
              <span className="text-xs text-muted">%</span>
            </div>

            {/* High-vol days */}
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted">High-vol days ≥</span>
              <input
                type="number"
                min={1}
                max={20}
                step={1}
                value={minVolDays}
                onChange={(e) => setMinVolDays(Math.max(1, Number(e.target.value)))}
                className="w-14 sm:w-12 min-h-[40px] sm:min-h-0 text-xs text-center rounded-md px-1 py-0.5 bg-card dark:bg-subtle text-fg border border-line-strong focus:outline-none focus:border-brand"
              />
              <span className="text-xs text-muted">in last 30 sessions (1.5× avg)</span>
            </div>
          </div>

          {/* Results */}
          {loading ? (
            <div className="px-5 py-8 text-center text-muted text-sm">Scanning all watchlists…</div>
          ) : results.length === 0 ? (
            <div className="px-5 py-8 text-center">
              <div className="text-muted text-sm">No matches with current filters.</div>
              <div className="text-muted text-xs mt-1">
                Try widening the recovery range, reducing min 1M return, or toggling off &ldquo;Price above EMA 50&rdquo;.
              </div>
            </div>
          ) : (
            <>
              <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
                <table className="w-full text-sm min-w-[900px]">
                  <thead className="sticky top-0 z-10 bg-table-sticky">
                    <tr className="border-b border-line text-muted text-xs">
                      <th className="py-2.5 px-3 text-center font-medium w-8">#</th>
                      <th className="sticky left-0 z-20 bg-table-sticky py-2.5 px-3 text-left font-medium min-w-[140px]">Stock</th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">Price</th>
                      <th className="py-2.5 px-3 text-center font-medium w-[130px]">3M chart</th>
                      <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap">
                        Recovery from {period === "52w" ? "52W" : "26W"} low
                      </th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">vs EMA 50</th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">1M return</th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">Below 52W high</th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap">Vol days (30d)</th>
                      <th className="py-2.5 px-3 text-right font-medium whitespace-nowrap" title="0–100: ~30% off the 52W low 30 · 1M momentum 25 · volume days 20 · rel volume 10 · room to the old high 15">Score</th>
                      <th className="py-2.5 px-3 w-8 text-center font-medium" aria-label="Link" />
                    </tr>
                  </thead>
                  <tbody>
                    {results.map((m, i) => (
                      <ResultRow
                        key={m.symbol}
                        m={m}
                        rank={i + 1}
                        period={period}
                        minRecovery={minRecovery}
                        maxRecovery={maxRecovery}
                        onPlanTrade={onPlanTrade}
                      />
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="border-t border-line p-4 sm:p-5 space-y-5">
                <RelativeStrengthHeatmap
                  metrics={results}
                  groupBySector={false}
                  allowSectorToggle={false}
                  embedded
                  title="Recovery Rally relative strength"
                  subtitle={`Ranked strongest to weakest across the ${results.length} filtered match${results.length !== 1 ? "es" : ""} · click any stock for deep dive`}
                  onSelectSymbol={setDeepDiveSymbol}
                />
                <div className="border-t border-line pt-5">
                  <LifecycleScatter
                    metrics={results}
                    embedded
                    height={340}
                    title="Recovery Rally lifecycle map"
                    subtitle="Expectations vs acceleration — each dot is a filtered match from this scanner"
                    onSelectSymbol={setDeepDiveSymbol}
                  />
                </div>
              </div>
            </>
          )}

          <div className="px-5 py-2.5 border-t border-line/60 text-[11px] sm:text-[10px] text-muted">
            Universe: all stocks in all your watchlists · Recovery = % above trailing {period === "52w" ? "52W" : "26W"} low · EMA 50 confirms medium-term uptrend · High-vol days = sessions where volume &gt; 1.5× 3M avg · Not investment advice.
          </div>
        </div>
      )}

      <StockDeepDiveModal
        symbol={deepDiveSymbol ?? ""}
        open={deepDiveSymbol !== null}
        onClose={() => setDeepDiveSymbol(null)}
      />
    </div>
  );
}
