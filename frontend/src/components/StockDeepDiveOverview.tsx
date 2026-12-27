/**
 * StockDeepDiveOverview — Zerodha/Tijori-inspired Overview tab enhanced with
 * AlphaNeuron's custom KPIs, 52W Range bar, interactive 1M–5Y Price Chart,
 * Sector Ranking, and Growth Scenarios (gap-free dynamic layout).
 */

import { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";
import clsx from "clsx";
import { Info } from "lucide-react";
import type { WatchlistMetric } from "@/types/api";
import type {
  DeepDiveChartRange,
  StockUnifiedSnapshot,
} from "@/types/stockDeepDive";
import { fetchStockChart } from "@/api/stockDeepDiveApi";
import { GrowthScenariosCard } from "@/components/GrowthScenariosCard";
import { SectorRankingCard } from "@/components/SectorRankingCard";
import { RecentFilingsCard } from "@/components/RecentFilingsCard";
import { ScoreExplainPopover } from "@/components/ScoreExplainPopover";
import { GlassPopover } from "@/components/GlassPopover";
import { InfoBands, InfoDivider, InfoSection, type Band } from "@/components/InfoButton";
import { useChartColors } from "@/theme/ThemeProvider";
import { glassPopoverTheme } from "@/lib/glassPopoverTheme";
import { fmtNum, fmtPct, signClass } from "@/lib/format";

const CHART_RANGES: readonly DeepDiveChartRange[] = [
  "1M",
  "3M",
  "6M",
  "1Y",
  "3Y",
  "5Y",
];

function scoreTone(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "text-muted";
  if (v >= 70) return "text-pos-strong dark:text-pos";
  if (v >= 45) return "text-brand";
  if (v >= 30) return "text-warn-strong dark:text-warn";
  return "text-neg-strong dark:text-neg";
}

function fmtShortDate(iso: string, range: DeepDiveChartRange): string {
  const parts = iso.split("-");
  if (parts.length !== 3) return iso;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const m = months[Math.max(0, Math.min(11, Number(parts[1]) - 1))] ?? parts[1];
  if (range === "1M" || range === "3M") return `${Number(parts[2])} ${m}`;
  return `${m}'${parts[0].slice(2)}`;
}

function PriceTooltip({ active, payload, label }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const T = glassPopoverTheme();
  const pt = payload[0]?.payload as { time: string; close: number; high?: number; low?: number } | undefined;
  if (!pt) return null;
  return (
    <div
      className="glass-popover px-3 py-2 text-xs tabular-nums"
      style={{ borderRadius: 12 }}
    >
      <div className="text-[11px] font-medium" style={{ color: T.muted }}>
        {label}
      </div>
      <div className="text-sm font-semibold mt-0.5" style={{ color: T.heading }}>
        ₹{fmtNum(pt.close, 2)}
      </div>
      {pt.high != null && pt.low != null ? (
        <div className="text-[10px] mt-0.5" style={{ color: T.muted }}>
          H ₹{fmtNum(pt.high, 1)} · L ₹{fmtNum(pt.low, 1)}
        </div>
      ) : null}
    </div>
  );
}

export function StockDeepDiveOverview({
  symbol,
  snap,
  metric,
}: {
  symbol: string;
  snap: StockUnifiedSnapshot | null;
  metric: WatchlistMetric | null;
}) {
  const [range, setRange] = useState<DeepDiveChartRange>("1Y");
  const colors = useChartColors();

  const chartQ = useQuery({
    queryKey: ["stock-deep-dive", "chart", symbol, range],
    queryFn: () => fetchStockChart(symbol, range),
    enabled: Boolean(symbol),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  const chartPoints = useMemo(() => {
    const candles = chartQ.data?.candles ?? [];
    return candles
      .filter((c) => c.close != null)
      .map((c) => ({
        time: c.time,
        close: c.close as number,
        high: c.high,
        low: c.low,
      }));
  }, [chartQ.data]);

  const periodStats = useMemo(() => {
    if (chartPoints.length < 2) return null;
    const first = chartPoints[0]!.close;
    const last = chartPoints[chartPoints.length - 1]!.close;
    const pct = first > 0 ? ((last - first) / first) * 100 : null;
    return { first, last, pct };
  }, [chartPoints]);

  // Remember true 1Y candle 52W High/Low when loaded so switching to 3Y/5Y/3M never corrupts it
  const [cached1yRange, setCached1yRange] = useState<{
    symbol: string;
    low: number;
    high: number;
  } | null>(null);

  // Compute 52W High/Low from 1Y candles (preferred) or metric ratios
  const range52w = useMemo(() => {
    const price = snap?.last_price ?? metric?.last_price ?? null;
    if (range === "1Y" && chartPoints.length > 5 && price != null) {
      let low = Infinity;
      let high = -Infinity;
      for (const p of chartPoints) {
        const lo = p.low ?? p.close;
        const hi = p.high ?? p.close;
        if (lo < low) low = lo;
        if (hi > high) high = hi;
      }
      if (Number.isFinite(low) && Number.isFinite(high) && high > low) {
        if (
          !cached1yRange ||
          cached1yRange.symbol !== symbol ||
          cached1yRange.low !== low ||
          cached1yRange.high !== high
        ) {
          setCached1yRange({ symbol, low, high });
        }
        const pct = Math.max(0, Math.min(100, ((price - low) / (high - low)) * 100));
        return { low, high, pct };
      }
    }
    if (cached1yRange && cached1yRange.symbol === symbol && price != null && cached1yRange.high > cached1yRange.low) {
      const { low, high } = cached1yRange;
      const pct = Math.max(0, Math.min(100, ((price - low) / (high - low)) * 100));
      return { low, high, pct };
    }
    if (
      price != null &&
      metric?.distance_from_52w_high != null &&
      metric?.return_from_52w_low_pct != null
    ) {
      // Backend stores distance_from_52w_high as price / high_52w ratio (e.g. 0.996 = 0.4% below high),
      // or occasionally as negative pct (e.g. -5.2). Handle both safely.
      const d = metric.distance_from_52w_high;
      const high =
        d > 0 && d <= 1.05
          ? price / d
          : d < 0 && d > -1
            ? price / (1 + d)
            : d < 0
              ? price / (1 + d / 100)
              : null;
      const lowDenom = 1 + metric.return_from_52w_low_pct / 100;
      const low = lowDenom > 0 ? price / lowDenom : null;
      if (high != null && low != null && high > low && high >= price * 0.98) {
        const pct = Math.max(0, Math.min(100, ((price - low) / (high - low)) * 100));
        return { low, high, pct };
      }
    }
    return null;
  }, [snap?.last_price, metric, range, chartPoints, cached1yRange, symbol]);

  const pbRatio =
    snap?.last_price != null && snap?.book_value != null && snap.book_value > 0
      ? snap.last_price / snap.book_value
      : null;

  const fundamentals = [
    { label: "PE", value: snap?.pe != null ? fmtNum(snap.pe, 2) : "—" },
    { label: "P/B", value: pbRatio != null ? fmtNum(pbRatio, 2) : "—" },
    { label: "ROE", value: snap?.roe != null ? `${fmtNum(snap.roe, 1)}%` : "—" },
    { label: "ROCE", value: snap?.roce != null ? `${fmtNum(snap.roce, 1)}%` : "—" },
    { label: "OPM", value: snap?.operating_margin != null ? `${fmtNum(snap.operating_margin, 1)}%` : "—" },
    { label: "D/E", value: snap?.debt_to_equity != null ? `${fmtNum(snap.debt_to_equity, 2)}×` : "—" },
    { label: "Sales g", value: snap?.sales_growth != null ? `${fmtNum(snap.sales_growth, 1)}%` : "—" },
    { label: "Profit g", value: snap?.profit_growth != null ? `${fmtNum(snap.profit_growth, 1)}%` : "—" },
  ];

  const rawTrend = snap?.trend_score ?? null;
  const normalizedTrend =
    rawTrend != null && rawTrend > 100 ? rawTrend / 100 : rawTrend;

  const kpiTiles: Array<{
    label: string;
    value: string;
    tone: string;
    explain?: "nms" | "growth_visibility" | "mps" | "conviction";
    info?: {
      title: string;
      purpose: string;
      bands?: Band[];
    };
  }> = [
    {
      label: "Momentum",
      value: snap?.momentum_score != null ? fmtNum(snap.momentum_score, 0) : "—",
      tone: scoreTone(snap?.momentum_score),
      info: {
        title: "Momentum Score (0–100)",
        purpose:
          "Ranks price strength across 1M–1Y, relative volume & institutional accumulation — built to identify stocks attracting active buying.",
        bands: [
          { color: "green", range: "70–100", label: "Strong leadership & active demand" },
          { color: "brand", range: "45–69", label: "Constructive / emerging momentum" },
          { color: "red", range: "<45", label: "Lagging or weak price action" },
        ],
      },
    },
    {
      label: "Trend",
      value: normalizedTrend != null ? fmtNum(normalizedTrend, 0) : "—",
      tone: scoreTone(normalizedTrend),
      info: {
        title: "Trend Score (0–100) — Pure Price",
        purpose:
          "Measures pure price trend structure (multi-horizon returns, 52W proximity & EMA alignment) — built to confirm clean uptrends without institutional bias.",
        bands: [
          { color: "green", range: "70–100", label: "Clean Stage-2 uptrend" },
          { color: "amber", range: "45–69", label: "Base building / mixed trend" },
          { color: "red", range: "<45", label: "Downtrend or heavy overhead supply" },
        ],
      },
    },
    {
      label: "Fundamental",
      value: snap?.fundamental_score != null ? fmtNum(snap.fundamental_score, 0) : "—",
      tone: scoreTone(snap?.fundamental_score),
      info: {
        title: "Fundamental Score (0–100)",
        purpose:
          "Price-free business health composite (Quality 35%, Governance 22%, Growth 18%, Valuation 15%, Delivery 10%) — built to avoid weak businesses.",
        bands: [
          { color: "green", range: "72–100", label: "Strong business fundamentals" },
          { color: "brand", range: "56–71", label: "Good quality" },
          { color: "amber", range: "40–55", label: "Fair / watch closely" },
          { color: "red", range: "<40", label: "Weak fundamentals" },
        ],
      },
    },
    {
      label: "NMS",
      value: snap?.nms != null ? fmtNum(snap.nms, 0) : "—",
      tone: scoreTone(snap?.nms),
      explain: "nms",
    },
    {
      label: "Growth Vis.",
      value: snap?.growth_visibility != null ? fmtNum(snap.growth_visibility, 0) : "—",
      tone: scoreTone(snap?.growth_visibility),
      explain: "growth_visibility",
    },
    {
      label: "MPS",
      value: snap?.mps != null ? fmtNum(snap.mps, 0) : "—",
      tone: scoreTone(snap?.mps),
      explain: "mps",
    },
    {
      label: "FRGS",
      value: snap?.frgs != null ? fmtNum(snap.frgs, 0) : "—",
      tone: scoreTone(snap?.frgs),
      info: {
        title: "FRGS — Forward Rerating Growth Score (0–100)",
        purpose:
          "Estimates whether the stock can re-rate higher over the next 1–2 years from margin expansion, order book, capex & sector tailwinds — built to spot future re-rating candidates.",
        bands: [
          { color: "green", range: "70–100", label: "Strong forward re-rating triggers" },
          { color: "brand", range: "45–69", label: "Moderate / developing catalysts" },
          { color: "muted", range: "<45", label: "Limited forward catalyst visibility" },
        ],
      },
    },
    {
      label: "Conviction",
      value: snap?.conviction_score != null ? fmtNum(snap.conviction_score, 0) : "—",
      tone: scoreTone(snap?.conviction_score),
      explain: "conviction",
    },
    {
      label: "EGR",
      value: snap?.egr_label ? snap.egr_label : snap?.egr_ratio != null ? fmtNum(snap.egr_ratio, 2) : "—",
      tone:
        snap?.egr_label === "healthy" || snap?.egr_label === "strong"
          ? "text-pos-strong dark:text-pos"
          : snap?.egr_label === "dangerous" || snap?.egr_label === "expensive"
            ? "text-neg-strong dark:text-neg"
            : "text-fg",
      info: {
        title: "EGR — Expected Growth vs Price Rerating",
        purpose:
          "Compares how fast the business is growing against how far the stock price has already run — built to warn when price outruns earnings.",
        bands: [
          { color: "green", range: "strong", label: "Growth well ahead of price" },
          { color: "brand", range: "healthy", label: "Good growth-to-price balance" },
          { color: "muted", range: "fair", label: "Priced roughly in line" },
          { color: "amber", range: "expensive", label: "Price running ahead of growth" },
          { color: "red", range: "dangerous", label: "Significantly stretched vs growth" },
        ],
      },
    },
    {
      label: "Phase",
      value: snap?.phase_label ?? "—",
      tone: "text-fg",
      info: {
        title: "Phase — Stock Lifecycle Stage",
        purpose:
          "Classifies where the stock sits in its market cycle (Dormant → Accumulation → Recognition → Momentum → Euphoric → Post-Mania) — built to enter early and avoid chasing tops.",
        bands: [
          { color: "green", range: "Recognition", label: "Sweet spot — story forming early" },
          { color: "brand", range: "Momentum", label: "Confirmed trend with participation" },
          { color: "orange", range: "Euphoric", label: "Crowded & extended — protect gains" },
          { color: "muted", range: "Dormant", label: "Quiet / awaiting a fresh catalyst" },
        ],
      },
    },
  ];

  const isUp = (periodStats?.pct ?? 0) >= 0;
  const strokeColor = isUp ? colors.brand : "var(--neg)";

  return (
    <div className="space-y-4">
      {/* 1. Fundamentals + 52W Range Bar (Zerodha/Tijori style) */}
      <section className="card p-4 space-y-3.5">
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
          {fundamentals.map((f) => (
            <div key={f.label} className="glass-well px-3 py-2">
              <div className="text-[10px] font-medium uppercase tracking-wider text-muted">
                {f.label}
              </div>
              <div className="text-sm font-semibold tabular-nums text-fg mt-0.5">
                {f.value}
              </div>
            </div>
          ))}
        </div>

        {range52w ? (
          <div className="pt-2 border-t border-line flex flex-col sm:flex-row sm:items-center gap-2 sm:gap-4">
            <span className="text-[11px] font-medium text-muted shrink-0">
              52W Range
            </span>
            <div className="flex items-center gap-3 flex-1 min-w-0">
              <span className="text-xs font-semibold tabular-nums text-fg shrink-0">
                ₹{fmtNum(range52w.low, 0)}
              </span>
              <div className="relative flex-1 h-2 rounded-full bg-gradient-to-r from-neg/70 via-warn/70 to-pos/80">
                <span
                  className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-3 h-3 rounded-full bg-fg border-2 border-card shadow-sm"
                  style={{ left: `${range52w.pct}%` }}
                  title={`Current price at ${Math.round(range52w.pct)}% of 52W range`}
                />
              </div>
              <span className="text-xs font-semibold tabular-nums text-fg shrink-0">
                ₹{fmtNum(range52w.high, 0)}
              </span>
            </div>
          </div>
        ) : null}
      </section>

      {/* 2. AlphaNeuron Custom KPIs Strip */}
      <section className="card p-4 space-y-2.5">
        <div className="flex items-baseline justify-between gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
            AlphaNeuron KPIs
          </h3>
          <span className="text-[11px] text-muted">
            Hover or tap any KPI for meaning &amp; breakdown
          </span>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
          {kpiTiles.map((tile) => {
            const inner = (
              <div className="glass-well w-full px-3 py-2 flex items-center justify-between gap-2 h-full cursor-help hover:border-line-strong transition-colors">
                <span className="inline-flex items-center gap-1 text-[11px] text-muted min-w-0">
                  <span className="truncate">{tile.label}</span>
                  <Info size={11} className="shrink-0 opacity-55" aria-hidden />
                </span>
                <span className={clsx("text-sm font-semibold tabular-nums capitalize shrink-0", tile.tone)}>
                  {tile.value}
                </span>
              </div>
            );
            if (tile.explain) {
              return (
                <div key={tile.label} className="w-full [&>*]:!flex [&>*]:w-full [&>*>*]:w-full">
                  <ScoreExplainPopover symbol={symbol} scoreType={tile.explain}>
                    {inner}
                  </ScoreExplainPopover>
                </div>
              );
            }
            if (tile.info) {
              const info = tile.info;
              return (
                <GlassPopover
                  key={tile.label}
                  width={320}
                  showCaret
                  touchToggle
                  content={
                    <div className="p-3 space-y-2">
                      <InfoSection title={info.title}>{info.purpose}</InfoSection>
                      {info.bands?.length ? (
                        <>
                          <InfoDivider />
                          <InfoBands title="How to read" bands={info.bands} />
                        </>
                      ) : null}
                    </div>
                  }
                >
                  {inner}
                </GlassPopover>
              );
            }
            return (
              <div key={tile.label} className="w-full">{inner}</div>
            );
          })}
        </div>
      </section>

      {/* 3. Interactive Price Chart (1M → 5Y) */}
      <section className="card p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-baseline gap-2.5">
            <h3 className="text-sm font-semibold text-fg tracking-tight">Price Chart</h3>
            {periodStats?.pct != null ? (
              <span className={clsx("text-xs font-semibold tabular-nums", signClass(periodStats.pct))}>
                {fmtPct(periodStats.pct)} ({range})
              </span>
            ) : null}
          </div>
          <div
            role="tablist"
            aria-label="Chart timeframe"
            className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
          >
            {CHART_RANGES.map((r) => {
              const active = range === r;
              return (
                <button
                  key={r}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setRange(r)}
                  className={clsx(
                    "px-2.5 py-1 rounded-full text-[11px] font-medium transition-colors",
                    active
                      ? "bg-brand text-on-brand font-semibold shadow-sm"
                      : "text-muted hover:text-fg"
                  )}
                >
                  {r}
                </button>
              );
            })}
          </div>
        </div>

        <div className="h-[230px] w-full">
          {chartQ.isLoading && chartPoints.length === 0 ? (
            <div className="h-full rounded-xl bg-hover animate-pulse" />
          ) : chartPoints.length < 2 ? (
            <div className="h-full rounded-xl border border-dashed border-line flex items-center justify-center text-xs text-muted">
              Price history unavailable for {symbol} ({range}).
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartPoints} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id={`dd-price-${symbol}`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={strokeColor} stopOpacity={0.28} />
                    <stop offset="100%" stopColor={strokeColor} stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke={colors.grid} vertical={false} />
                <XAxis
                  dataKey="time"
                  tickFormatter={(v) => fmtShortDate(String(v), range)}
                  tick={{ fill: colors.axis, fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                  minTickGap={42}
                />
                <YAxis
                  orientation="right"
                  domain={["dataMin - 2%", "dataMax + 2%"]}
                  tickFormatter={(v) => `₹${Math.round(Number(v)).toLocaleString("en-IN")}`}
                  tick={{ fill: colors.axis, fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                  width={62}
                />
                <Tooltip content={<PriceTooltip />} />
                <Area
                  type="monotone"
                  dataKey="close"
                  stroke={strokeColor}
                  strokeWidth={2}
                  fill={`url(#dd-price-${symbol})`}
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </div>
      </section>

      {/* 4. Sector Ranking & Growth Scenarios stacked cleanly (no vertical void) */}
      <div className="space-y-4">
        <SectorRankingCard symbol={symbol} />
        <GrowthScenariosCard symbol={symbol} />
        <RecentFilingsCard symbol={symbol} />
      </div>
    </div>
  );
}
