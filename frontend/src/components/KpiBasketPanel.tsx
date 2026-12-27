import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import clsx from "clsx";
import { ArrowUpRight, ChevronDown, ChevronRight, ChevronUp, Layers } from "lucide-react";
import { api } from "@/api/client";
import type {
  BasketCadence,
  BasketDataHealth,
  BasketHolding,
  BasketPerformanceSeries,
  PerformanceSeries,
} from "@/types/api";
import { useChartColors, useTheme } from "@/theme/ThemeProvider";
import { glassPopoverTheme } from "@/lib/glassPopoverTheme";
import { fmtTrustedNavFrom, resolveTrustedNavFrom } from "@/lib/trustedNav";
import { InfoButton, InfoBands, InfoDivider, InfoSection } from "@/components/InfoButton";
import { BasketFundamentalsStrip } from "@/components/BasketFundamentalsStrip";
import { KpiBasketDetailModal, type KpiBasketSeriesId } from "@/components/KpiBasketDetailModal";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";

const RANGES = ["1M", "3M", "6M", "1Y"] as const;
type BasketRange = (typeof RANGES)[number];

const TOP_NS = [5, 7] as const;

const CADENCES: { id: BasketCadence; label: string; word: string }[] = [
  { id: "W", label: "Weekly", word: "weekly" },
  { id: "2W", label: "Bi-weekly", word: "bi-weekly" },
  { id: "M", label: "Monthly", word: "monthly" },
];

type ChartRow = {
  date: string;
  momentum: number | null;
  trend: number | null;
  fundamental: number | null;
  nifty50: number | null;
  nifty_midcap150: number | null;
  nifty_smallcap100: number | null;
  portfolio: number | null;
};

const CHART_VALUE_KEYS = [
  "momentum",
  "trend",
  "fundamental",
  "nifty50",
  "nifty_midcap150",
  "nifty_smallcap100",
  "portfolio",
] as const satisfies readonly (keyof ChartRow)[];

function rebaseRowsAtTrustedStart(rows: ChartRow[], trustedFrom: string): ChartRow[] {
  const clipped = rows.filter((r) => r.date >= trustedFrom);
  if (clipped.length === 0) return clipped;

  // Each series rebases to 100 on its own first available day ≥ trustedFrom.
  // Portfolio often starts before KPI baskets (membership log), so a single shared
  // anchor row would leave basket bases undefined and hide those lines entirely.
  const bases: Partial<Record<(typeof CHART_VALUE_KEYS)[number], number>> = {};
  for (const k of CHART_VALUE_KEYS) {
    for (const r of clipped) {
      const v = r[k];
      if (v != null && v > 0) {
        bases[k] = v;
        break;
      }
    }
  }

  return clipped.map((r) => {
    const out: ChartRow = { ...r };
    for (const k of CHART_VALUE_KEYS) {
      const base = bases[k];
      const v = r[k];
      out[k] =
        base != null && v != null && base > 0
          ? Math.round(((100 * v) / base) * 10000) / 10000
          : null;
    }
    return out;
  });
}

function mergeSeries(
  basket: BasketPerformanceSeries | undefined,
  perf: PerformanceSeries | undefined
): ChartRow[] {
  const trustedFrom = resolveTrustedNavFrom(perf);

  const dates = new Set<string>();
  basket?.series.forEach((s) =>
    s.points.forEach((p) => {
      if (p.date >= trustedFrom) dates.add(p.date);
    })
  );
  perf?.points.forEach((p) => {
    if (p.date >= trustedFrom) dates.add(p.date);
  });
  const sorted = [...dates].sort();

  const byId: Record<string, Map<string, number | null>> = {};
  basket?.series.forEach((s) => {
    const m = new Map<string, number | null>();
    s.points.forEach((p) => m.set(p.date, p.index_value ?? null));
    byId[s.id] = m;
  });

  const portfolioByDate = new Map<string, number | null>();
  perf?.points.forEach((p) => {
    if (p.date < trustedFrom) return;
    portfolioByDate.set(p.date, p.portfolio_index ?? null);
  });

  const rows = sorted.map((date) => ({
    date,
    momentum: byId.momentum?.get(date) ?? null,
    trend: byId.trend?.get(date) ?? null,
    fundamental: byId.fundamental?.get(date) ?? null,
    nifty50: byId.nifty50?.get(date) ?? null,
    nifty_midcap150: byId.nifty_midcap150?.get(date) ?? null,
    nifty_smallcap100: byId.nifty_smallcap100?.get(date) ?? null,
    portfolio: portfolioByDate.get(date) ?? null,
  }));

  const rebased = rebaseRowsAtTrustedStart(rows, trustedFrom);

  // ── Alignment clip ───────────────────────────────────────────────────────
  // Discard dates after the last KPI basket point (portfolio may extend further intraday).
  const kpiKeys = ["momentum", "trend", "fundamental"] as const;
  let effectiveEnd: string | null = null;
  for (let i = rebased.length - 1; i >= 0; i--) {
    if (kpiKeys.some((k) => rebased[i]![k] != null)) {
      effectiveEnd = rebased[i]!.date;
      break;
    }
  }
  return effectiveEnd != null ? rebased.filter((r) => r.date <= effectiveEnd!) : rebased;
}

function fmtY(v: number): string {
  const pct = v - 100;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(1)}%`;
}

function fmtCacheMeta(b: BasketPerformanceSeries | undefined): string | null {
  if (!b) return null;
  const parts: string[] = [];
  if (b.cached_at) {
    try {
      const d = new Date(b.cached_at);
      parts.push(`Basket cache built ${d.toLocaleString()}`);
    } catch {
      parts.push("Basket data cached");
    }
  }
  if (b.cache_hit === false) {
    parts.push("Computed on demand (cache was empty)");
  }
  if (b.next_refresh_hint) {
    parts.push(b.next_refresh_hint);
  }
  return parts.length ? parts.join(" · ") : null;
}

function basketHealthChip(health: BasketDataHealth | undefined): {
  tone: "ok" | "warn" | "error" | "loading";
  label: string;
  title: string;
} {
  if (!health) {
    return { tone: "loading", label: "Checking…", title: "Running basket data health check" };
  }
  const errors = health.issues.filter((i) => i.severity === "error");
  const warnings = health.issues.filter((i) => i.severity === "warning");
  const parts: string[] = [];
  if (health.newest_cache_at) {
    try {
      parts.push(`Cache built ${new Date(health.newest_cache_at).toLocaleString()}`);
    } catch {
      parts.push("Cache timestamp unavailable");
    }
  }
  parts.push(`${health.cache_combinations_ok}/${health.cache_combinations_total} cache combos OK`);
  if (health.cadence_curves_distinct === false) {
    parts.push("W / 2W / M curves look identical");
  } else if (health.cadence_curves_distinct === true) {
    parts.push("Cadence curves distinct");
  }
  for (const i of [...errors, ...warnings].slice(0, 4)) {
    parts.push(i.message);
  }
  const title = parts.join("\n");

  if (errors.length > 0) {
    return { tone: "error", label: "Data issue", title };
  }
  if (warnings.length > 0 || !health.ok) {
    return { tone: "warn", label: "Warnings", title };
  }
  return { tone: "ok", label: "Data OK", title };
}

type KpiId = "momentum" | "trend" | "fundamental";

/** Human-readable label for the last reshuffle date. */
function fmtReshuffleDate(dateStr: string | null, cachedAt: string | null | undefined): string | null {
  if (!dateStr) return null;
  const today = new Date();
  const todayYmd = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  const yestYmd = `${yesterday.getFullYear()}-${String(yesterday.getMonth() + 1).padStart(2, "0")}-${String(yesterday.getDate()).padStart(2, "0")}`;

  let timeStr = "";
  if (dateStr === todayYmd && cachedAt) {
    const parsed = new Date(cachedAt.replace(" ", "T"));
    if (!isNaN(parsed.getTime())) {
      timeStr = ` · ${parsed.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: true })}`;
    }
  }

  if (dateStr === todayYmd) return `Today${timeStr}`;
  if (dateStr === yestYmd) return "Yesterday";
  const [, m, d] = dateStr.split("-");
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${months[parseInt(m!, 10) - 1]} ${parseInt(d!, 10)}`;
}

function reshuffleChange(
  holdings: BasketHolding[] | undefined,
  currentSymbols: string[]
): {
  entered: string[];
  left: string[];
} {
  if (!holdings || holdings.length < 2) return { entered: [], left: [] };

  const currentSet = new Set(currentSymbols);
  let activeIdx = -1;
  for (let i = holdings.length - 1; i >= 0; i--) {
    const h = new Set(holdings[i]?.symbols ?? []);
    if (h.size === currentSet.size && [...h].every((s) => currentSet.has(s))) {
      activeIdx = i;
      break;
    }
  }
  if (activeIdx < 1) return { entered: [], left: [] };

  const current = new Set(holdings[activeIdx]?.symbols ?? []);
  const prev = new Set(holdings[activeIdx - 1]?.symbols ?? []);
  return {
    entered: [...current].filter((s) => !prev.has(s)),
    left: [...prev].filter((s) => !current.has(s)),
  };
}

type LineKey =
  | "momentum"
  | "trend"
  | "fundamental"
  | "portfolio"
  | "nifty50"
  | "nifty_midcap150"
  | "nifty_smallcap100";

export function KpiBasketPanel({ alwaysOpen = false }: { alwaysOpen?: boolean }) {
  const colors = useChartColors();
  const { theme } = useTheme();
  const popover = glassPopoverTheme(theme === "dark");
  const [range, setRange] = useState<BasketRange>("1M");
  const [topN, setTopN] = useState<5 | 7>(7);
  const [cadence, setCadence] = useState<BasketCadence>("W");
  const [hidden, setHidden] = useState<Set<LineKey>>(new Set());
  const [panelOpen, setPanelOpen] = useState(alwaysOpen);
  const [activeBasket, setActiveBasket] = useState<string>("momentum");
  const [historyModal, setHistoryModal] = useState<{
    id: KpiBasketSeriesId;
    label: string;
  } | null>(null);

  const toggleLine = (key: LineKey) =>
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const basketQ = useQuery({
    queryKey: ["basket-performance-cached", range, topN, cadence],
    queryFn: () => api.basketPerformanceCached(range, topN, cadence),
    staleTime: 30_000,
    enabled: panelOpen,
  });

  const basketHealthQ = useQuery({
    queryKey: ["basket-data-health", range, topN],
    queryFn: () => api.basketDataHealth(range, topN),
    staleTime: 60_000,
    enabled: panelOpen,
  });

  const healthChip = useMemo(
    () => basketHealthChip(basketHealthQ.data),
    [basketHealthQ.data]
  );

  const perfQ = useQuery({
    queryKey: ["portfolio-performance-trusted", "all", range],
    queryFn: () => api.performance("all", range),
    staleTime: 60_000,
    gcTime: 10 * 60_000,
    enabled: panelOpen,
    refetchOnMount: "always",
  });

  const chartData = useMemo(
    () => mergeSeries(basketQ.data, perfQ.data),
    [basketQ.data, perfQ.data]
  );

  const cadenceWord = CADENCES.find((c) => c.id === cadence)?.word ?? "weekly";

  const kpiInfo = useMemo(() => {
    const data = basketQ.data;
    const ids: KpiId[] = ["momentum", "trend", "fundamental"];
    return ids.map((id) => {
      const s = data?.series.find((x) => x.id === id);
      const currentSymbols = s?.symbols ?? [];
      const holdings = s?.holdings ?? [];

      const lastReshuffleDate =
        holdings.length > 0 ? holdings[holdings.length - 1]!.rebalance_date : null;
      const todayYmd = new Date().toISOString().slice(0, 10);
      const reshuffledToday = lastReshuffleDate === todayYmd;

      const pendingChange: { entering: string[]; leaving: string[] } = (() => {
        if (reshuffledToday) return { entering: [], leaving: [] };
        const liveSyms = s?.live_symbols;
        if (!liveSyms?.length || !currentSymbols.length) return { entering: [], leaving: [] };
        const committedSet = new Set(currentSymbols);
        const liveSet = new Set(liveSyms);
        return {
          entering: [...liveSet].filter((x) => !committedSet.has(x)),
          leaving: [...committedSet].filter((x) => !liveSet.has(x)),
        };
      })();

      return {
        id,
        symbols: currentSymbols,
        holdings,
        method: s?.method ?? null,
        reshuffles: s?.holdings?.length ?? 0,
        change: reshuffleChange(holdings, currentSymbols),
        pendingChange,
        lastReshuffleDate,
      };
    });
  }, [basketQ.data]);

  const midCapLegend =
    basketQ.data?.series.find((s) => s.id === "nifty_midcap150")?.label ?? "NIFTY Midcap";
  const smallCapLegend =
    basketQ.data?.series.find((s) => s.id === "nifty_smallcap100")?.label ?? "NIFTY Smallcap";

  const lineSeries = useMemo(
    (): {
      key: LineKey;
      name: string;
      color: string;
      width: number;
      dash?: string;
    }[] => [
      { key: "momentum", name: "Momentum basket", color: colors.brand, width: 2 },
      { key: "trend", name: "Trend basket", color: "var(--pos)", width: 2 },
      { key: "fundamental", name: "Fundamental basket", color: "var(--neg)", width: 2 },
      { key: "portfolio", name: "Your portfolio", color: "#f59e0b", width: 2.5 },
      { key: "nifty50", name: "NIFTY 50", color: "#3b82f6", width: 1.75, dash: "5 3" },
      { key: "nifty_midcap150", name: midCapLegend, color: "#a855f7", width: 1.75, dash: "5 3" },
      { key: "nifty_smallcap100", name: smallCapLegend, color: "#14b8a6", width: 1.75, dash: "2 2" },
    ],
    [colors.brand, midCapLegend, smallCapLegend]
  );

  // Portfolio perf failing should NOT block the basket chart — it just removes the portfolio line.
  const loading = basketQ.isLoading || perfQ.isLoading;
  const error = basketQ.error ?? null;
  const perfError = perfQ.isError;

  const cacheMeta = useMemo(() => fmtCacheMeta(basketQ.data), [basketQ.data]);

  const hasKpiData = useMemo(() => {
    if (!basketQ.data) return false;
    return (["momentum", "trend", "fundamental"] as const).some((id) => {
      const s = basketQ.data.series.find((x) => x.id === id);
      return (s?.points?.length ?? 0) > 0;
    });
  }, [basketQ.data]);

  const { minY, maxY } = useMemo(() => {
    if (chartData.length === 0) return { minY: 98, maxY: 102 };
    const vals = chartData.flatMap((r) =>
      (Object.keys(r) as (keyof ChartRow)[])
        .filter((k) => k !== "date" && !hidden.has(k as LineKey))
        .map((k) => r[k] as number | null)
        .filter((v): v is number => v != null && Number.isFinite(v))
    );
    if (vals.length === 0) return { minY: 98, maxY: 102 };
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const pad = (max - min) * 0.08 || 2;
    return { minY: min - pad, maxY: max + pad };
  }, [chartData, hidden]);

  return (
    <article
      className={
        alwaysOpen
          ? "card-data p-4 sm:p-5 flex flex-col gap-5 min-w-0"
          : "card flex flex-col gap-0 overflow-hidden min-w-0 sm:col-span-2 lg:col-span-3"
      }
    >
      <div
        role={alwaysOpen ? undefined : "button"}
        tabIndex={alwaysOpen ? undefined : 0}
        onClick={alwaysOpen ? undefined : () => setPanelOpen((v) => !v)}
        aria-expanded={alwaysOpen ? undefined : panelOpen}
        className={clsx(
          "flex w-full items-start justify-between gap-3 text-left",
          !alwaysOpen && "p-5 transition-colors hover:bg-hover/30 cursor-pointer"
        )}
        onKeyDown={
          alwaysOpen
            ? undefined
            : (e) => {
                if (e.key === "Enter" || e.key === " ") setPanelOpen((v) => !v);
              }
        }
      >
        <div className="flex items-start gap-3 min-w-0">
          <div className="glass-well w-9 h-9 rounded-xl flex items-center justify-center text-fg shrink-0">
            <Layers size={16} aria-hidden />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-sm sm:text-base font-semibold text-fg tracking-tight">
                KPI baskets vs benchmarks
              </h2>
              <InfoButton width={340}>
                <InfoSection title="KPI Baskets vs Benchmarks">
                  Simulates three equal-weight reshuffling baskets — Momentum, Trend, Fundamental — built from your watchlist's top-5 or top-7 ranked stocks. Compared against NIFTY 50, Midcap, Smallcap, and your actual portfolio.
                </InfoSection>
                <InfoDivider />
                <InfoSection title="How the baskets work">
                  The basket swaps its holdings every W (weekly) / 2W (bi-weekly) / M (monthly) trading days based on the latest KPI rankings. All curves are rebased to 100 on your trusted NAV start date for a fair vs-NIFTY comparison.
                </InfoSection>
                <InfoDivider />
                <InfoSection title="What to look for">
                  If Momentum basket consistently outperforms NIFTY, your top-momentum watchlist names are adding alpha. If it underperforms, the basket rotation frequency or ranking signal may need tuning.
                </InfoSection>
                <InfoBands
                  title="Cadence options"
                  bands={[
                    { color: "brand", range: "Weekly", label: "Reshuffles every 5 trading days — captures fast moves" },
                    { color: "amber", range: "Bi-weekly", label: "Every 10 days — balanced signal vs noise" },
                    { color: "muted", range: "Monthly", label: "Every 21 days — reduces churn, longer-term signal" },
                  ]}
                />
              </InfoButton>
            </div>
            <p className="mt-0.5 text-xs text-muted leading-relaxed">
              Reshuffling Momentum, Trend, and Fundamental baskets vs NIFTY benchmarks &amp; your
              portfolio. All lines start {fmtTrustedNavFrom(resolveTrustedNavFrom(perfQ.data))} (no
              data before daily portfolio tracking).
            </p>
          </div>
        </div>
        {!alwaysOpen &&
          (panelOpen ? (
            <ChevronUp size={16} className="text-muted shrink-0 mt-0.5" aria-hidden />
          ) : (
            <ChevronDown size={16} className="text-muted shrink-0 mt-0.5" aria-hidden />
          ))}
      </div>

      {panelOpen ? (
        <div
          className={
            alwaysOpen
              ? "flex flex-col gap-4"
              : "flex flex-col gap-4 border-t border-line p-5"
          }
        >
          {/* Controls toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div
              className={clsx(
                "chip",
                healthChip.tone === "ok" && "chip-pos",
                healthChip.tone === "warn" && "chip-warn",
                healthChip.tone === "error" && "chip-neg",
                healthChip.tone === "loading" && "chip-neutral"
              )}
              title={healthChip.title}
            >
              <span
                className={clsx(
                  "h-1.5 w-1.5 rounded-full shrink-0",
                  healthChip.tone === "ok" && "bg-pos",
                  healthChip.tone === "warn" && "bg-warn",
                  healthChip.tone === "error" && "bg-neg",
                  healthChip.tone === "loading" && "bg-muted animate-pulse"
                )}
                aria-hidden
              />
              {healthChip.label}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div
                role="group"
                aria-label="Time range"
                className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
              >
                {RANGES.map((r) => (
                  <button
                    key={r}
                    type="button"
                    aria-pressed={range === r}
                    onClick={() => setRange(r)}
                    className={clsx(
                      "px-2.5 py-1 text-xs rounded-full transition-colors",
                      range === r
                        ? "bg-brand text-on-brand font-semibold shadow-sm"
                        : "font-medium text-muted hover:text-fg"
                    )}
                  >
                    {r}
                  </button>
                ))}
              </div>

              <div
                role="group"
                aria-label="Basket size"
                className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
              >
                {TOP_NS.map((n) => (
                  <button
                    key={n}
                    type="button"
                    aria-pressed={topN === n}
                    onClick={() => setTopN(n)}
                    className={clsx(
                      "px-2.5 py-1 text-xs rounded-full transition-colors",
                      topN === n
                        ? "bg-brand text-on-brand font-semibold shadow-sm"
                        : "font-medium text-muted hover:text-fg"
                    )}
                  >
                    Top {n}
                  </button>
                ))}
              </div>

              <div
                role="group"
                aria-label="Reshuffle cadence"
                title="Reshuffle cadence"
                className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
              >
                {CADENCES.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    aria-pressed={cadence === c.id}
                    onClick={() => setCadence(c.id)}
                    className={clsx(
                      "px-2.5 py-1 text-xs rounded-full transition-colors",
                      cadence === c.id
                        ? "bg-brand text-on-brand font-semibold shadow-sm"
                        : "font-medium text-muted hover:text-fg"
                    )}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {error ? (
            <p className="text-sm text-neg-strong dark:text-neg">
              Could not load basket performance. Try again later.
            </p>
          ) : perfError ? (
            <p className="text-xs text-muted">
              Portfolio line unavailable — basket data shown below.
            </p>
          ) : null}

          <div className="glass-well p-3 sm:p-4">
            <div className="h-[260px] w-full min-h-[240px] sm:h-[320px] sm:min-h-[280px]">
              {loading && chartData.length === 0 ? (
                <div className="h-full flex items-center justify-center text-muted text-sm">
                  Loading…
                </div>
              ) : chartData.length === 0 ? (
                <div className="h-full flex items-center justify-center text-muted text-sm">
                  Not enough price history to plot yet.
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke={colors.grid} />
                    <XAxis
                      dataKey="date"
                      tick={{ fontSize: 11, fill: colors.axis }}
                      stroke={colors.axis}
                      tickFormatter={(d) => d.slice(5)}
                      minTickGap={28}
                    />
                    <YAxis
                      domain={[minY, maxY]}
                      tick={{ fontSize: 11, fill: colors.axis }}
                      stroke={colors.axis}
                      tickFormatter={fmtY}
                      width={50}
                    />
                    <Tooltip
                      contentStyle={{
                        ...popover.card,
                        borderRadius: 14,
                        fontSize: 12,
                      }}
                      labelStyle={{ color: popover.label }}
                      itemStyle={{ color: popover.body }}
                      formatter={(value: unknown) => {
                        const n =
                          typeof value === "number"
                            ? value
                            : typeof value === "string" && value !== ""
                              ? Number(value)
                              : NaN;
                        return Number.isFinite(n) ? fmtY(n) : "—";
                      }}
                    />
                    {lineSeries.map((s) => (
                      <Line
                        key={s.key}
                        type="monotone"
                        dataKey={s.key}
                        name={s.name}
                        stroke={s.color}
                        strokeWidth={s.width}
                        strokeDasharray={s.dash}
                        dot={false}
                        connectNulls={s.key !== "portfolio"}
                        hide={hidden.has(s.key)}
                      />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              )}
            </div>

            {chartData.length > 0 ? (
              <div className="mt-3 pt-3 border-t border-line flex flex-wrap justify-center gap-1.5">
                {lineSeries.map((s) => {
                  const off = hidden.has(s.key);
                  return (
                    <button
                      key={s.key}
                      type="button"
                      onClick={() => toggleLine(s.key)}
                      aria-pressed={!off}
                      title={off ? `Show ${s.name}` : `Hide ${s.name}`}
                      className={clsx(
                        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition-colors",
                        off
                          ? "border-line text-muted/60 hover:text-muted"
                          : "border-line bg-card dark:bg-white/[0.06] text-fg hover:border-line-strong"
                      )}
                    >
                      <span
                        aria-hidden
                        className="inline-block h-2.5 w-2.5 rounded-full"
                        style={{
                          backgroundColor: off ? "transparent" : s.color,
                          border: `1.5px solid ${s.color}`,
                        }}
                      />
                      <span className={clsx(off && "line-through")}>{s.name}</span>
                    </button>
                  );
                })}
              </div>
            ) : null}
          </div>

          {/* Native <details> disclosure with Lucide ChevronRight */}
          <details className="group min-w-0 w-full [&>summary::-webkit-details-marker]:hidden">
            <summary
              title="Click to show or hide explanation and server notes"
              className="glass-well inline-flex cursor-pointer list-none items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium text-muted hover:text-fg hover:border-line-strong select-none transition-colors"
            >
              <ChevronRight
                size={14}
                aria-hidden
                className="text-muted transition-transform duration-150 group-open:rotate-90"
              />
              <span>How this chart works</span>
            </summary>
            <div className="mt-2 w-full space-y-2 glass-well p-3.5 text-xs text-muted leading-relaxed">
              <p>
                Top {topN} from <strong className="text-fg">all watchlists</strong> (Momentum, Trend,
                Fundamental) uses only <strong className="text-fg">saved ranking snapshots</strong>{" "}
                from the server. Returns are chained between snapshots at roughly{" "}
                <strong className="text-fg">{cadenceWord}</strong> spacing on trading days. No
                synthetic history before the log. <strong className="text-fg">All series</strong>{" "}
                (baskets, benchmarks, portfolio) are clipped from{" "}
                <strong className="text-fg">
                  {fmtTrustedNavFrom(resolveTrustedNavFrom(perfQ.data))}
                </strong>{" "}
                and rebased to 100% on that day for a fair vs-NIFTY comparison.
              </p>
              {!loading && basketQ.data && !hasKpiData ? (
                <p className="text-warn-strong dark:text-warn">
                  KPI basket lines stay off until at least two snapshots exist for this top-N.
                  Benchmarks and portfolio still plot.
                </p>
              ) : null}
              {cacheMeta ? <p className="text-muted">{cacheMeta}</p> : null}
              {basketQ.data?.warnings?.length ? (
                <ul className="list-disc space-y-0.5 pl-4 text-warn-strong dark:text-warn">
                  {basketQ.data.warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          </details>

          {/* Unified 3-Tab Basket Inspector */}
          {(() => {
            const tabMeta: Record<KpiId, { label: string; color: string }> = {
              momentum: { label: "Momentum Basket", color: colors.brand },
              trend: { label: "Trend Basket", color: "var(--pos)" },
              fundamental: { label: "Fundamental Basket", color: "var(--neg)" },
            };
            const selectedInfo =
              kpiInfo.find((info) => info.id === activeBasket) ?? kpiInfo[0]!;
            const selectedMeta = tabMeta[selectedInfo.id];
            const reshuffleLabel = fmtReshuffleDate(
              selectedInfo.lastReshuffleDate,
              basketQ.data?.cached_at
            );
            const isToday = reshuffleLabel?.startsWith("Today") ?? false;
            const { entered, left } = selectedInfo.change;
            const { entering: pendingEnter, leaving: pendingLeave } =
              selectedInfo.pendingChange;

            return (
              <div className="pt-1">
                {/* Header bar: 3-tab Apple Liquid Glass droplet bar + selected basket status */}
                <div className="flex flex-wrap items-center justify-between gap-2.5 pb-3 border-b border-line">
                  <SegmentedControl<string>
                    value={selectedInfo.id}
                    onChange={setActiveBasket}
                    size="sm"
                    aria-label="Select KPI basket"
                    options={kpiInfo.map((info): SegmentedOption<string> => {
                      const meta = tabMeta[info.id];
                      return {
                        value: info.id,
                        label: meta.label,
                        icon: (
                          <span
                            aria-hidden
                            className="inline-block h-2 w-2 rounded-full"
                            style={{ backgroundColor: meta.color }}
                          />
                        ),
                      };
                    })}
                  />

                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    {selectedInfo.method === "reshuffle" ? (
                      <span className="chip chip-brand tabular-nums">
                        {selectedInfo.reshuffles} reshuffles
                      </span>
                    ) : selectedInfo.method === "log_pending" ? (
                      <span
                        className="chip chip-neutral"
                        title="Waiting for at least two saved KPI ranking snapshots before drawing this curve."
                      >
                        awaiting history
                      </span>
                    ) : selectedInfo.method === "point_in_time" ? (
                      <span
                        className="chip chip-neutral"
                        title="Legacy cached series; refresh cache for log-only behaviour."
                      >
                        point-in-time
                      </span>
                    ) : null}

                    {reshuffleLabel ? (
                      <span
                        className={clsx(
                          "text-[11px] inline-flex items-center gap-1.5",
                          isToday ? "text-brand font-medium" : "text-muted"
                        )}
                      >
                        <span
                          className={clsx(
                            "inline-block w-1.5 h-1.5 rounded-full shrink-0",
                            isToday ? "bg-brand" : "bg-muted/50"
                          )}
                          aria-hidden
                        />
                        Reshuffled {reshuffleLabel}
                      </span>
                    ) : null}

                    <button
                      type="button"
                      onClick={() =>
                        setHistoryModal({
                          id: selectedInfo.id as KpiBasketSeriesId,
                          label: selectedMeta.label,
                        })
                      }
                      className="btn-ghost btn-sm rounded-full text-[11px] inline-flex items-center gap-1"
                    >
                      <span>Open full history</span>
                      <ArrowUpRight size={12} aria-hidden />
                    </button>
                  </div>
                </div>

                {/* 2-Column Balanced Split Body */}
                <div
                  key={selectedInfo.id}
                  role="tabpanel"
                  aria-label={`${selectedMeta.label} details`}
                  className="glass-tab-enter grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)] gap-4 pt-4"
                >
                  {/* Left Column — Current Holdings & Last Reshuffle */}
                  <div className="glass-well p-4 flex flex-col gap-3.5 min-w-0">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="kpi-label font-semibold">Current holdings</h3>
                      {selectedInfo.symbols.length > 0 ? (
                        <span className="text-[11px] text-muted tabular-nums">
                          Top {selectedInfo.symbols.length}
                        </span>
                      ) : null}
                    </div>

                    {selectedInfo.symbols.length ? (
                      <div className="grid grid-cols-2 sm:grid-cols-3 gap-1.5">
                        {selectedInfo.symbols.map((sym, idx) => (
                          <div
                            key={sym}
                            className="card !rounded-xl !bg-card dark:!bg-white/[0.05] !shadow-none px-2.5 py-2 flex items-center gap-1.5 min-w-0"
                            title={`#${idx + 1} ${sym}`}
                          >
                            <span className="text-[10px] font-semibold text-muted tabular-nums shrink-0">
                              #{idx + 1}
                            </span>
                            <span className="font-mono text-xs font-semibold text-fg truncate">
                              {sym}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-xs text-muted">No holdings recorded yet.</p>
                    )}

                    {/* Last Reshuffle Changes */}
                    {entered.length || left.length ? (
                      <div className="border-t border-line pt-3 flex flex-col gap-2">
                        <span className="text-[11px] font-medium text-muted">
                          Last reshuffle changes
                        </span>
                        <div className="flex flex-col gap-1.5">
                          {entered.length > 0 ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-[11px] font-medium text-pos-strong dark:text-pos w-14 shrink-0">
                                Added
                              </span>
                              {entered.map((sym) => (
                                <span
                                  key={`in-${sym}`}
                                  className="chip chip-pos font-mono"
                                >
                                  +{sym}
                                </span>
                              ))}
                            </div>
                          ) : null}
                          {left.length > 0 ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-[11px] font-medium text-neg-strong dark:text-neg w-14 shrink-0">
                                Removed
                              </span>
                              {left.map((sym) => (
                                <span
                                  key={`out-${sym}`}
                                  className="chip chip-neg font-mono"
                                >
                                  −{sym}
                                </span>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      </div>
                    ) : selectedInfo.method === "reshuffle" ? (
                      <div className="border-t border-line pt-3 text-[11px] text-muted">
                        No change at last reshuffle
                      </div>
                    ) : null}

                    {/* Pending next-reshuffle notice */}
                    {pendingEnter.length || pendingLeave.length ? (
                      <div
                        className="border-t border-line pt-3 flex flex-wrap items-center gap-1.5"
                        title="Based on today's live scores — not committed until the next scheduled reshuffle"
                      >
                        <span className="chip chip-warn">Pending next reshuffle</span>
                        {pendingEnter.map((sym) => (
                          <span
                            key={`pend-in-${sym}`}
                            className="chip chip-pos font-mono"
                          >
                            +{sym}
                          </span>
                        ))}
                        {pendingLeave.map((sym) => (
                          <span
                            key={`pend-out-${sym}`}
                            className="chip chip-neg font-mono"
                          >
                            −{sym}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  {/* Right Column — Dedicated Fundamentals for THIS Basket Only */}
                  <div className="glass-well p-4 min-w-0">
                    <BasketFundamentalsStrip
                      basketId={selectedInfo.id}
                      topN={topN}
                      embedded
                    />
                  </div>
                </div>
              </div>
            );
          })()}
        </div>
      ) : null}

      <KpiBasketDetailModal
        seriesId={historyModal?.id ?? null}
        label={historyModal?.label ?? null}
        open={historyModal != null}
        onClose={() => setHistoryModal(null)}
        topN={topN}
        cadence={cadence}
      />
    </article>
  );
}
