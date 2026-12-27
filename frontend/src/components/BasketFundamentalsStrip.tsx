/**
 * Structured per-basket fundamental metrics for KPI baskets (A4).
 *
 * Mount inside KpiBasketPanel (or standalone):
 *   <BasketFundamentalsStrip basketId={info.id} topN={topN} embedded />
 *   <BasketFundamentalsStrip basketId={info.id} topN={topN} />
 *   <BasketFundamentalsStrip topN={topN} />
 */

import clsx from "clsx";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  fetchBasketAggregate,
  fetchBasketAggregates,
} from "@/api/basketAggregatesApi";
import type {
  AggregateMetric,
  BasketAggregate,
  BasketAggregateMetricKey,
} from "@/types/basketAggregates";
import { ScoreRing } from "@/components/ui";

const CHIP_METRICS: { key: BasketAggregateMetricKey; label: string; suffix: string }[] = [
  { key: "pe", label: "PE", suffix: "" },
  { key: "roe", label: "ROE", suffix: "%" },
  { key: "roce", label: "ROCE", suffix: "%" },
  { key: "operating_margin", label: "OPM", suffix: "%" },
  { key: "net_margin", label: "NPM", suffix: "%" },
  { key: "sales_growth", label: "Sales g", suffix: "%" },
  { key: "profit_growth", label: "Profit g", suffix: "%" },
  { key: "debt_to_equity", label: "D/E", suffix: "×" },
  { key: "piotroski", label: "F-Score", suffix: "" },
];

const BASKET_LABEL: Record<string, string> = {
  momentum: "Momentum",
  trend: "Trend",
  fundamental: "Fundamental",
};

function fmt(n: number | null | undefined, d = 1): string {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toFixed(d);
}

function covTitle(m: AggregateMetric | undefined): string {
  if (!m) return "No data";
  const c = m.coverage;
  const bits = [`${c.used}/${c.total} members`];
  if (m.method) bits.push(m.method);
  if (m.note) bits.push(m.note);
  return bits.join(" · ");
}

function MetricChip({
  label,
  metric,
  suffix,
}: {
  label: string;
  metric: AggregateMetric | undefined;
  suffix: string;
}) {
  const cov = metric?.coverage;
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium bg-subtle dark:bg-white/[0.06] text-fg border border-line"
      title={covTitle(metric)}
    >
      <span className="text-muted">{label}</span>
      <span className="font-semibold tabular-nums">
        {metric?.value == null ? "—" : `${fmt(metric.value)}${suffix}`}
      </span>
      {cov != null ? (
        <span className="text-[11px] text-muted tabular-nums">
          {cov.used}/{cov.total}
        </span>
      ) : null}
    </span>
  );
}

function MetricTile({
  metricKey,
  label,
  metric,
  suffix,
  embedded,
}: {
  metricKey: BasketAggregateMetricKey;
  label: string;
  metric: AggregateMetric | undefined;
  suffix: string;
  embedded: boolean;
}) {
  const cov = metric?.coverage;
  const tileCls = embedded
    ? "rounded-xl border border-line bg-card dark:bg-white/[0.04] px-2.5 py-2 min-w-0"
    : "glass-well px-2.5 py-2 min-w-0";

  if (metricKey === "piotroski") {
    const fScore = metric?.value ?? null;
    return (
      <div
        className={clsx(tileCls, "flex items-center justify-between gap-1.5")}
        title={covTitle(metric)}
      >
        <div className="flex flex-col justify-between gap-1 min-w-0">
          <span className="text-[11px] font-medium text-muted leading-none truncate">
            {label}
          </span>
          {cov != null ? (
            <span className="text-[10px] text-muted/80 tabular-nums leading-none">
              {cov.used}/{cov.total}
            </span>
          ) : (
            <span className="text-[10px] text-muted/60 leading-none">—</span>
          )}
        </div>
        <ScoreRing
          value={fScore}
          max={9}
          size={40}
          strokeWidth={3.5}
          displayValue={fScore != null ? fmt(fScore, 1) : "—"}
          ariaLabel="Piotroski F-Score"
        />
      </div>
    );
  }

  const hasValue = metric?.value != null && !Number.isNaN(metric.value);
  return (
    <div
      className={clsx(tileCls, "flex flex-col justify-between gap-1")}
      title={covTitle(metric)}
    >
      <span className="text-[11px] font-medium text-muted leading-none truncate">
        {label}
      </span>
      <span
        className={clsx(
          "text-sm sm:text-[15px] font-semibold tabular-nums leading-tight truncate",
          hasValue ? "text-fg" : "text-muted"
        )}
      >
        {hasValue ? `${fmt(metric!.value)}${suffix}` : "—"}
      </span>
      {cov != null ? (
        <span className="text-[10px] text-muted/80 tabular-nums leading-none">
          {cov.used}/{cov.total}
        </span>
      ) : (
        <span className="text-[10px] text-muted/60 leading-none">—</span>
      )}
    </div>
  );
}

function OverlapBadge({ basket }: { basket: BasketAggregate }) {
  const n = basket.overlap?.count ?? 0;
  const syms = basket.overlap?.symbols ?? [];
  if (n <= 0) {
    return (
      <span
        className="chip chip-neutral"
        title="No overlap with your current holdings"
      >
        Overlap 0
      </span>
    );
  }
  return (
    <span
      className="chip chip-brand"
      title={`Also in portfolio: ${syms.join(", ")}`}
    >
      Overlap {n}
      {syms.length ? ` · ${syms.slice(0, 3).join(", ")}${syms.length > 3 ? "…" : ""}` : ""}
    </span>
  );
}

function SectorHint({ basket }: { basket: BasketAggregate }) {
  const sc = basket.sector_concentration;
  if (!sc?.top_sector || sc.top_sector_share == null) return null;
  const pct = Math.round(sc.top_sector_share * 100);
  return (
    <span
      className="chip chip-neutral"
      title={`HHI ${sc.hhi ?? "—"} · equal-weight sector shares`}
    >
      {sc.top_sector} {pct}%
    </span>
  );
}

function SingleBasketGrid({
  basket,
  embedded,
  isStale,
}: {
  basket: BasketAggregate;
  embedded: boolean;
  isStale: boolean;
}) {
  return (
    <div
      className={clsx(
        "grid grid-cols-3 gap-2 transition-opacity duration-150",
        isStale && "opacity-70"
      )}
    >
      {CHIP_METRICS.map(({ key, label, suffix }) => (
        <MetricTile
          key={key}
          metricKey={key}
          label={label}
          metric={basket.metrics?.[key]}
          suffix={suffix}
          embedded={embedded}
        />
      ))}
    </div>
  );
}

function SingleBasketSkeleton({ embedded }: { embedded: boolean }) {
  const tileCls = embedded
    ? "rounded-xl border border-line bg-card dark:bg-white/[0.04] px-2.5 py-2"
    : "glass-well px-2.5 py-2";
  return (
    <div className="grid grid-cols-3 gap-2">
      {Array.from({ length: 9 }).map((_, i) => (
        <div key={i} className={clsx(tileCls, "flex flex-col gap-1.5 min-h-[60px]")}>
          <div className="h-2.5 w-10 rounded skeleton" />
          <div className="h-4 w-14 rounded skeleton" />
          <div className="h-2 w-8 rounded skeleton" />
        </div>
      ))}
    </div>
  );
}

function BasketRow({ basket, showLabel }: { basket: BasketAggregate; showLabel: boolean }) {
  return (
    <div className="flex flex-col gap-1.5 min-h-[52px]">
      <div className="flex flex-wrap items-center gap-1.5">
        {showLabel ? (
          <span className="text-xs font-semibold text-fg w-24 shrink-0">
            {BASKET_LABEL[basket.basket_id] ?? basket.basket_id}
          </span>
        ) : null}
        <OverlapBadge basket={basket} />
        <SectorHint basket={basket} />
        {basket.member_count > 0 ? (
          <span className="text-[11px] text-muted tabular-nums">
            n={basket.member_count}
          </span>
        ) : (
          <span className="text-[11px] text-muted">no members</span>
        )}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {CHIP_METRICS.map(({ key, label, suffix }) => (
          <MetricChip
            key={key}
            label={label}
            metric={basket.metrics?.[key]}
            suffix={suffix}
          />
        ))}
      </div>
    </div>
  );
}

function SkeletonRow({ showLabel }: { showLabel: boolean }) {
  return (
    <div className="flex flex-col gap-1.5 min-h-[52px]">
      <div className="flex items-center gap-1.5">
        {showLabel ? <div className="h-3.5 w-20 skeleton" /> : null}
        <div className="h-4 w-16 rounded-full skeleton" />
      </div>
      <div className="flex flex-wrap gap-1.5">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="h-5 w-16 rounded-full skeleton" />
        ))}
      </div>
    </div>
  );
}

export function BasketFundamentalsStrip({
  basketId,
  topN = 7,
  accounts = "all",
  embedded = false,
}: {
  /** When set, fetch a single basket; otherwise all three KPI baskets. */
  basketId?: string;
  topN?: number;
  accounts?: string;
  /** When true, omit outer border/chrome so it sits cleanly inside a parent panel. */
  embedded?: boolean;
}) {
  const single = Boolean(basketId);

  const q = useQuery({
    queryKey: ["basket-aggregates", basketId ?? "all", topN, accounts],
    queryFn: async () => {
      if (basketId) {
        const one = await fetchBasketAggregate(basketId, topN, accounts);
        return { baskets: [one] };
      }
      return fetchBasketAggregates(topN, accounts, "all");
    },
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });

  const baskets = q.data?.baskets ?? [];
  const loading = q.isLoading && baskets.length === 0;

  if (single) {
    const basket = baskets[0];
    return (
      <section
        className={clsx(
          "flex flex-col gap-3 min-w-0",
          !embedded && "glass-well p-4"
        )}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="kpi-label font-semibold">Basket fundamentals</h3>
          {basket ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <OverlapBadge basket={basket} />
              <SectorHint basket={basket} />
              {basket.member_count > 0 ? (
                <span className="text-[11px] text-muted tabular-nums">
                  n={basket.member_count}
                </span>
              ) : (
                <span className="text-[11px] text-muted">no members</span>
              )}
            </div>
          ) : loading ? (
            <div className="flex items-center gap-1.5">
              <div className="h-4 w-20 rounded-full skeleton" />
              <div className="h-4 w-16 rounded-full skeleton" />
            </div>
          ) : null}
        </div>

        {q.isError ? (
          <p className="text-[11px] text-warn-strong dark:text-warn">
            Fundamentals unavailable
          </p>
        ) : null}

        {loading ? (
          <SingleBasketSkeleton embedded={embedded} />
        ) : !basket ? (
          <p className="text-[11px] text-muted py-1">No basket data yet.</p>
        ) : (
          <SingleBasketGrid
            basket={basket}
            embedded={embedded}
            isStale={q.isPlaceholderData}
          />
        )}
      </section>
    );
  }

  return (
    <section
      className={clsx(
        "min-h-[72px]",
        !embedded && "border-t border-line pt-4 mt-4"
      )}
    >
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="kpi-label font-semibold">Basket fundamentals</h3>
        <span className="text-[11px] text-muted">
          Top {topN} · Weighted across basket holdings
        </span>
      </div>
      {q.isError ? (
        <p className="text-[11px] text-warn-strong dark:text-warn mb-2">
          Fundamentals unavailable
        </p>
      ) : null}
      <div className="flex flex-col gap-3.5">
        {loading ? (
          <>
            <SkeletonRow showLabel />
            <SkeletonRow showLabel />
            <SkeletonRow showLabel />
          </>
        ) : baskets.length === 0 ? (
          <p className="text-[11px] text-muted py-1">No basket data yet.</p>
        ) : (
          baskets.map((b) => (
            <BasketRow key={b.basket_id} basket={b} showLabel />
          ))
        )}
      </div>
    </section>
  );
}
