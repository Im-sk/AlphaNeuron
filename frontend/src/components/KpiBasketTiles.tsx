/**
 * Compact KPI basket tiles: **latest session %** (today when data includes today;
 * otherwise last close vs prior day) plus **WTD %** (Mon anchor → latest). Click opens modal.
 * Fourth tile: Your Portfolio (day move + week-to-date from performance index).
 */

import { useMemo, useState } from "react";
import clsx from "clsx";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import type {
  BasketPerformanceSeries,
  BasketPoint,
  PortfolioSummary,
  PerformancePoint,
} from "@/types/api";
import { fmtIsoDateTime, fmtPct } from "@/lib/format";
import { portfolioWtdFromPerfPoints } from "@/lib/portfolioWtd";
import {
  KpiBasketDetailModal,
  type KpiBasketSeriesId,
} from "@/components/KpiBasketDetailModal";
import { PortfolioDetailModal } from "@/components/PortfolioDetailModal";

const TILE_QUERY_RANGE = "3M" as const;
const CADENCE = "W";
const TOP_N_OPTIONS = [5, 7] as const;
type TileTopN = 5 | 7;

const BASKETS: { id: KpiBasketSeriesId; label: string }[] = [
  { id: "momentum", label: "Momentum Basket" },
  { id: "trend", label: "Trend Basket" },
  { id: "fundamental", label: "Fundamental Basket" },
];

function deltaToneClass(v: number | null | undefined, neutralClass = "text-fg"): string {
  if (v == null || Number.isNaN(v)) return neutralClass;
  if (v > 0) return "text-pos-strong dark:text-pos";
  if (v < 0) return "text-neg-strong dark:text-neg";
  return neutralClass;
}

function toYmd(d: Date): string {
  const y = d.getFullYear();
  const mo = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${mo}-${day}`;
}

/** Monday 00:00 local of the calendar week containing `d` (week starts Monday). */
function mondayOfWeekContaining(d: Date): Date {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const dow = x.getDay();
  const offset = dow === 0 ? -6 : 1 - dow;
  x.setDate(x.getDate() + offset);
  return x;
}

/**
 * Week-to-date % on the basket index.
 *
 * Lifecycle:
 *   Mon–Fri  → anchor = last close BEFORE this week's Monday (Friday's close).
 *              Accumulates Mon session, then Tue, then Wed … as cache refreshes.
 *   Sat/Sun  → return 0: the trading week has ended; clean slate before next Monday.
 *   Mon morning (no data yet) → anchor = last Friday, latest = last Friday → 0%.
 *   Mon post-refresh → shows Monday's session return, grows through the week.
 */
export function wtdPctFromBasketPoints(points: BasketPoint[] | undefined): number | null {
  // Weekend: week is over — reset to 0 until Monday's first session.
  const todayDow = new Date().getDay(); // 0 = Sun, 6 = Sat
  if (todayDow === 0 || todayDow === 6) return 0;

  if (!points?.length) return null;
  const valid = points
    .map((p) => ({ date: p.date, v: p.index_value }))
    .filter((p): p is { date: string; v: number } => p.v != null && !Number.isNaN(p.v));
  if (valid.length < 1) return null;
  valid.sort((a, b) => a.date.localeCompare(b.date));
  const latest = valid[valid.length - 1]!;
  const mondayStr = toYmd(mondayOfWeekContaining(new Date()));
  // Walk backwards to find the last close before Monday (Friday or earlier).
  let anchor: { date: string; v: number } | undefined;
  for (let i = valid.length - 1; i >= 0; i--) {
    if (valid[i]!.date < mondayStr) {
      anchor = valid[i];
      break;
    }
  }
  if (!anchor) return null; // no pre-week close available (brand-new data) → show "—"
  if (anchor.v === 0) return null;
  return ((latest.v / anchor.v) - 1) * 100;
}

/** One-day move on the basket index: latest point vs prior trading day in the series. */
export type SessionMove = { pct: number | null; lineLabel: string };

export function sessionMoveFromBasketPoints(points: BasketPoint[] | undefined): SessionMove {
  if (!points?.length) return { pct: null, lineLabel: "Today" };
  const valid = points
    .map((p) => ({ date: p.date, v: p.index_value }))
    .filter((p): p is { date: string; v: number } => p.v != null && !Number.isNaN(p.v));
  if (valid.length < 2) return { pct: null, lineLabel: "Today" };
  valid.sort((a, b) => a.date.localeCompare(b.date));
  const latest = valid[valid.length - 1]!;
  const prev = valid[valid.length - 2]!;
  if (prev.v === 0) return { pct: null, lineLabel: "Today" };
  const pct = ((latest.v / prev.v) - 1) * 100;
  const todayStr = toYmd(new Date());
  const lineLabel = latest.date === todayStr ? "Today" : `Last session (${latest.date})`;
  return { pct, lineLabel };
}

function seriesById(
  data: BasketPerformanceSeries | undefined,
  id: KpiBasketSeriesId
): BasketPoint[] | undefined {
  return data?.series?.find((s) => s.id === id)?.points;
}

export function KpiBasketTiles() {
  const [topN, setTopN] = useState<TileTopN>(7);
  const [selected, setSelected] = useState<{
    id: KpiBasketSeriesId;
    label: string;
  } | null>(null);
  const [portfolioModalOpen, setPortfolioModalOpen] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [navRefreshing, setNavRefreshing] = useState(false);
  const queryClient = useQueryClient();

  const queryKey = ["basket-performance-cached", TILE_QUERY_RANGE, topN, CADENCE];

  const { data, isLoading } = useQuery({
    queryKey,
    queryFn: () => api.basketPerformanceCached(TILE_QUERY_RANGE, topN, CADENCE),
    staleTime: 30_000,
  });

  const handleRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await api.triggerBasketRefresh().catch((e) => {
        if (e?.status !== 409) throw e;
      });
      const start = Date.now();
      while (Date.now() - start < 180_000) {
        await new Promise((r) => setTimeout(r, 4_000));
        const st = await api.basketRefreshStatus().catch(() => ({ running: true }));
        if (!st.running) break;
      }
      await queryClient.invalidateQueries({ queryKey });
      await queryClient.refetchQueries({ queryKey });
    } catch {
      // swallow
    } finally {
      setRefreshing(false);
    }
  };

  const wtdById = useMemo(() => {
    const out: Record<KpiBasketSeriesId, number | null> = {
      momentum: wtdPctFromBasketPoints(seriesById(data, "momentum")),
      trend: wtdPctFromBasketPoints(seriesById(data, "trend")),
      fundamental: wtdPctFromBasketPoints(seriesById(data, "fundamental")),
    };
    return out;
  }, [data]);

  const sessionById = useMemo(() => {
    const out: Record<KpiBasketSeriesId, SessionMove> = {
      momentum: sessionMoveFromBasketPoints(seriesById(data, "momentum")),
      trend: sessionMoveFromBasketPoints(seriesById(data, "trend")),
      fundamental: sessionMoveFromBasketPoints(seriesById(data, "fundamental")),
    };
    return out;
  }, [data]);

  const { data: portfolioData, isLoading: portfolioLoading } = useQuery({
    queryKey: ["portfolio-summary-tiles"],
    queryFn: () => api.summary("all"),
    staleTime: 60_000,
    gcTime: 30 * 60_000,
  });

  const { data: portfolioPerfData } = useQuery({
    queryKey: ["portfolio-perf-tiles-1m"],
    queryFn: () => api.performance("all", "1M"),
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
  });

  const { data: portfolioHealth } = useQuery({
    queryKey: ["portfolio-data-health"],
    queryFn: () => api.portfolioDataHealth("all"),
    staleTime: 60_000,
  });

  const portfolioHealthHint = useMemo(() => {
    if (!portfolioHealth || portfolioHealth.ok) return null;
    const top =
      portfolioHealth.issues.find((i) => i.severity === "error") ??
      portfolioHealth.issues[0];
    return top?.message ?? null;
  }, [portfolioHealth]);

  const handleNavRefresh = async () => {
    if (navRefreshing) return;
    setNavRefreshing(true);
    try {
      await api.reconcileNav();
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["portfolio-summary-tiles"] }),
        queryClient.invalidateQueries({ queryKey: ["portfolio-perf-tiles-1m"] }),
        queryClient.invalidateQueries({ queryKey: ["portfolio-performance-trusted"] }),
        queryClient.invalidateQueries({ queryKey: ["portfolio-performance"] }),
        queryClient.invalidateQueries({ queryKey: ["portfolio-data-health"] }),
      ]);
      await Promise.all([
        queryClient.refetchQueries({ queryKey: ["portfolio-summary-tiles"] }),
        queryClient.refetchQueries({ queryKey: ["portfolio-perf-tiles-1m"] }),
      ]);
    } catch {
      // swallow
    } finally {
      setNavRefreshing(false);
    }
  };

  return (
    <section aria-label="KPI basket overview">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div
          role="group"
          aria-label="Basket size"
          className="glass-well rounded-full p-0.5 inline-flex items-center gap-0.5"
        >
          {TOP_N_OPTIONS.map((n) => (
            <button
              key={n}
              type="button"
              aria-pressed={topN === n}
              onClick={() => setTopN(n)}
              className={clsx(
                "px-3 py-1 text-xs rounded-full transition-colors",
                topN === n
                  ? "bg-brand text-on-brand font-semibold shadow-sm"
                  : "font-medium text-muted hover:text-fg"
              )}
            >
              Top {n}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-3">
          {data?.cached_at ? (
            <span
              className="text-[11px] text-muted tabular-nums"
              title="Server time when this basket cache snapshot was written (not the latest stock tick)."
            >
              Cache built {fmtIsoDateTime(data.cached_at) ?? data.cached_at}
            </span>
          ) : null}
          <button
            type="button"
            onClick={handleRefresh}
            disabled={refreshing || isLoading}
            title="Refresh basket data"
            className="btn-ghost btn-sm rounded-full"
          >
            <RefreshCw size={12} className={clsx(refreshing && "animate-spin")} />
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {BASKETS.map(({ id, label }) => (
          <BasketKpiTile
            key={id}
            label={label}
            session={isLoading ? { pct: null, lineLabel: "Today" } : sessionById[id]}
            wtdPct={isLoading ? null : wtdById[id]}
            onOpen={() => setSelected({ id, label })}
          />
        ))}
        <PortfolioTile
          summary={portfolioData ?? null}
          perfPoints={portfolioPerfData?.points ?? []}
          isLoading={portfolioLoading}
          navRefreshing={navRefreshing}
          healthHint={portfolioHealthHint}
          onRefreshNav={handleNavRefresh}
          onOpen={() => setPortfolioModalOpen(true)}
        />
      </div>

      <KpiBasketDetailModal
        seriesId={selected?.id ?? null}
        label={selected?.label ?? null}
        open={selected != null}
        onClose={() => setSelected(null)}
        topN={topN}
        cadence={CADENCE}
      />
      <PortfolioDetailModal
        open={portfolioModalOpen}
        onClose={() => setPortfolioModalOpen(false)}
      />
    </section>
  );
}

function BasketKpiTile({
  label,
  session,
  wtdPct,
  onOpen,
}: {
  label: string;
  session: SessionMove;
  wtdPct: number | null;
  onOpen: () => void;
}) {
  const hasPct = session.pct != null && !Number.isNaN(session.pct);
  const sUp = hasPct && session.pct! > 0;
  const sDown = hasPct && session.pct! < 0;

  return (
    <button
      type="button"
      onClick={onOpen}
      className="card card-hover p-4 flex flex-col gap-2 min-w-0 text-left w-full"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="kpi-label font-semibold truncate">{label}</span>
      </div>
      <div
        className={clsx(
          "text-2xl font-semibold tracking-tight tabular-nums",
          hasPct ? deltaToneClass(session.pct) : "text-fg"
        )}
      >
        {hasPct ? fmtPct(session.pct) : "—"}
      </div>
      <div
        className={clsx(
          "text-xs font-medium flex items-center gap-1",
          hasPct ? deltaToneClass(session.pct, "text-muted") : "text-muted"
        )}
      >
        {hasPct ? (
          <>
            {sUp ? <ArrowUp size={13} aria-hidden /> : sDown ? <ArrowDown size={13} aria-hidden /> : null}
            <span>{session.lineLabel}</span>
          </>
        ) : (
          <span>{session.lineLabel}</span>
        )}
      </div>
      <div className="text-xs text-muted border-t border-line pt-2.5 mt-0.5 flex items-center justify-between gap-2">
        <span>This week</span>
        {wtdPct != null && !Number.isNaN(wtdPct) ? (
          <span className={clsx("font-semibold tabular-nums", deltaToneClass(wtdPct, "text-fg"))}>
            {fmtPct(wtdPct)}
          </span>
        ) : (
          <span className="tabular-nums">—</span>
        )}
      </div>
    </button>
  );
}

function PortfolioTile({
  summary,
  perfPoints,
  isLoading = false,
  navRefreshing = false,
  healthHint = null,
  onRefreshNav,
  onOpen,
}: {
  summary: PortfolioSummary | null;
  perfPoints: PerformancePoint[];
  isLoading?: boolean;
  navRefreshing?: boolean;
  healthHint?: string | null;
  onRefreshNav?: () => void;
  onOpen: () => void;
}) {
  const dayPct = summary?.day_pnl_pct ?? null;
  const displayPct = dayPct ?? summary?.total_pnl_pct ?? null;

  // Show "Today" only on actual trading days (Mon–Fri).
  // On weekends, the day_pnl_pct reflects Friday's close — label it "Last session".
  const todayDow = new Date().getDay(); // 0 = Sun, 6 = Sat
  const isTradingDay = todayDow >= 1 && todayDow <= 5;
  const sessionLabel =
    dayPct != null
      ? isTradingDay
        ? "Today"
        : "Last session"
      : displayPct != null
        ? "Since buy"
        : "Today";

  const wtdPct = useMemo(
    () => portfolioWtdFromPerfPoints(perfPoints, dayPct),
    [perfPoints, dayPct]
  );

  const hasPct = displayPct != null && !Number.isNaN(displayPct);
  const up = hasPct && displayPct! > 0;
  const down = hasPct && displayPct! < 0;

  if (isLoading) {
    return (
      <div className="card p-4 flex flex-col gap-2 min-w-0 w-full">
        <div className="h-3 w-24 skeleton" />
        <div className="h-7 w-20 skeleton" />
        <div className="h-3 w-14 skeleton" />
        <div className="border-t border-line pt-2.5 mt-0.5">
          <div className="h-3 w-28 skeleton" />
        </div>
      </div>
    );
  }

  return (
    <div className="card card-hover flex flex-col min-w-0 w-full">
      <div className="flex items-center justify-between gap-2 px-4 pt-4">
        <span className="kpi-label font-semibold truncate">Your Portfolio</span>
        {onRefreshNav ? (
          <button
            type="button"
            title="Refresh NAV history"
            aria-label="Refresh NAV history"
            disabled={navRefreshing}
            onClick={onRefreshNav}
            className="shrink-0 p-1 -mr-1 rounded-full text-muted hover:text-fg hover:bg-hover transition-colors disabled:opacity-50"
          >
            <RefreshCw size={12} className={clsx(navRefreshing && "animate-spin")} />
          </button>
        ) : null}
      </div>
      <button
        type="button"
        onClick={onOpen}
        className="px-4 pb-4 pt-1.5 flex flex-col gap-2 min-w-0 text-left w-full flex-1"
      >
        <div
          className={clsx(
            "text-2xl font-semibold tracking-tight tabular-nums",
            hasPct ? deltaToneClass(displayPct) : "text-fg"
          )}
        >
          {hasPct ? fmtPct(displayPct) : "—"}
        </div>
        <div
          className={clsx(
            "text-xs font-medium flex items-center gap-1",
            hasPct ? deltaToneClass(displayPct, "text-muted") : "text-muted"
          )}
        >
          {hasPct ? (
            <>
              {up ? <ArrowUp size={13} aria-hidden /> : down ? <ArrowDown size={13} aria-hidden /> : null}
              <span>{sessionLabel}</span>
            </>
          ) : (
            <span>{sessionLabel}</span>
          )}
        </div>
        <div className="text-xs text-muted border-t border-line pt-2.5 mt-0.5 space-y-1 w-full">
          <div className="flex items-center justify-between gap-2">
            <span>This week</span>
            {wtdPct != null && !Number.isNaN(wtdPct) ? (
              <span className={clsx("font-semibold tabular-nums", deltaToneClass(wtdPct, "text-fg"))}>
                {fmtPct(wtdPct)}
              </span>
            ) : (
              <span className="tabular-nums">—</span>
            )}
          </div>
          {healthHint ? (
            <span
              className="block text-[11px] text-warn-strong dark:text-warn leading-snug"
              title={healthHint}
            >
              Data check: tap refresh if numbers look wrong
            </span>
          ) : null}
        </div>
      </button>
    </div>
  );
}
