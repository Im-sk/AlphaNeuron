/**
 * Portfolio alerts panel — Robinhood Action Center-style risk & threshold cards
 * with mini ScoreRing threshold donuts, strict Red/Amber/Green semantics, and
 * 1-click Stock Deep Dive links.
 */

import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowUpRight, CheckCircle2, Info, ShieldAlert } from "lucide-react";
import clsx from "clsx";
import { fetchPortfolioAlerts } from "@/api/portfolioAlertsApi";
import type {
  PortfolioAlert,
  PortfolioAlertSeverity,
} from "@/types/portfolioAlerts";
import { ScoreRing, type ScoreRingTone } from "@/components/ui/ScoreRing";

const SEV_RANK: Record<string, number> = { high: 0, warn: 1, info: 2 };

const TYPE_LABEL: Record<string, string> = {
  allocation_over_max: "Over max",
  allocation_under_min: "Under min",
  allocation_above_target: "Above range",
  allocation_below_target: "Below range",
  top_n_concentration: "Top-N",
  sector_concentration: "Sector",
  drawdown_from_cost: "Drawdown",
  day_move_holding: "Day move",
  portfolio_day_pnl: "Portfolio day",
  trailing_stop_52w: "52W trailing",
  trade_plan_stop: "Stop hit",
  trade_plan_target: "Target hit",
};

const DEFAULT_VISIBLE = 6;

function isPositiveAlert(a: PortfolioAlert): boolean {
  if (a.type === "trade_plan_target") return true;
  if (a.type === "day_move_holding" || a.type === "portfolio_day_pnl") {
    const vals = a.values ?? {};
    const pct = Number(vals.day_pnl_pct ?? vals.day_change_pct ?? vals.pct ?? NaN);
    if (Number.isFinite(pct) && pct > 0) return true;
  }
  return false;
}

function alertSemantic(a: PortfolioAlert): {
  tone: ScoreRingTone;
  badgeCls: string;
  accentBorder: string;
  Icon: typeof ShieldAlert;
} {
  if (isPositiveAlert(a)) {
    return {
      tone: "pos",
      badgeCls: "bg-pos/15 text-pos-strong dark:text-pos",
      accentBorder: "border-l-pos",
      Icon: CheckCircle2,
    };
  }
  if (a.severity === "high") {
    return {
      tone: "neg",
      badgeCls: "bg-neg/15 text-neg-strong dark:text-neg",
      accentBorder: "border-l-neg",
      Icon: ShieldAlert,
    };
  }
  if (a.severity === "warn") {
    return {
      tone: "warn",
      badgeCls: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
      accentBorder: "border-l-warn",
      Icon: AlertTriangle,
    };
  }
  return {
    tone: "brand",
    badgeCls: "bg-fg/[0.07] dark:bg-white/[0.09] text-muted",
    accentBorder: "border-l-brand",
    Icon: Info,
  };
}

/** Extract a clean numeric percentage gauge (if present) from `alert.values` for the ring. */
function extractGauge(a: PortfolioAlert): { value: number; max: number; display: string } | null {
  const vals = a.values ?? {};
  const keys = [
    "allocation_pct",
    "weight_pct",
    "sector_pct",
    "top_weight_pct",
    "top_n_pct",
    "below_high_pct",
    "drawdown_pct",
    "pct_below_52w_high",
    "day_pnl_pct",
    "day_change_pct",
  ];
  for (const k of keys) {
    const raw = vals[k];
    if (typeof raw === "number" && Number.isFinite(raw)) {
      const abs = Math.abs(raw);
      const isDrop = raw < 0 || k === "below_high_pct" || k === "pct_below_52w_high";
      const sign = isDrop ? "−" : k.includes("day") && raw > 0 ? "+" : "";
      const display = abs >= 10 ? `${sign}${Math.round(abs)}%` : `${sign}${abs.toFixed(1)}%`;
      const max = abs > 50 || k === "top_weight_pct" || k === "below_high_pct" ? 100 : 50;
      return { value: abs, max, display };
    }
  }
  return null;
}

function isStockSymbol(sym: string): boolean {
  const s = sym.trim().toUpperCase();
  return Boolean(s) && s !== "PORTFOLIO" && !s.includes(" ") && s.length <= 20;
}

function displayAlertHeading(a: PortfolioAlert): string {
  if (isStockSymbol(a.symbol)) return a.symbol;
  if (a.type === "sector_concentration") {
    const sec = a.values?.sector;
    return sec ? `${String(sec)} Sector` : "Sector Check";
  }
  if (a.type === "top_n_concentration") {
    const n = a.values?.top_n ?? 3;
    return `Top ${String(n)} Holdings`;
  }
  if (a.type === "portfolio_day_pnl") return "Portfolio Day";
  return a.symbol || "Portfolio";
}

function AlertCard({
  alert,
  onSelectSymbol,
}: {
  alert: PortfolioAlert;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const sem = alertSemantic(alert);
  const gauge = extractGauge(alert);
  const typeText = TYPE_LABEL[alert.type] ?? alert.type.replace(/_/g, " ");
  const clickableStock = onSelectSymbol && isStockSymbol(alert.symbol);
  const heading = displayAlertHeading(alert);
  const Icon = sem.Icon;

  return (
    <div
      className={clsx(
        "glass-well p-3.5 border-l-[3px] flex items-start gap-3 transition-colors hover:border-line-strong",
        sem.accentBorder
      )}
    >
      {/* Left visual: threshold ScoreRing or severity icon circle */}
      {gauge ? (
        <ScoreRing
          value={gauge.value}
          max={gauge.max}
          size={46}
          strokeWidth={4}
          displayValue={gauge.display}
          tone={sem.tone}
          ariaLabel={`${heading} ${typeText} ${gauge.display}`}
        />
      ) : (
        <div
          className={clsx(
            "w-11 h-11 rounded-full flex items-center justify-center shrink-0",
            sem.badgeCls
          )}
        >
          <Icon size={17} aria-hidden />
        </div>
      )}

      {/* Body */}
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-xs font-semibold text-fg truncate">
              {heading}
            </span>
            <span
              className={clsx(
                "text-[10px] font-semibold px-2 py-0.5 rounded-full shrink-0",
                sem.badgeCls
              )}
            >
              {typeText}
            </span>
          </div>
          {clickableStock ? (
            <button
              type="button"
              onClick={() => onSelectSymbol(alert.symbol)}
              className="text-[11px] font-medium text-brand hover:underline inline-flex items-center gap-0.5 shrink-0"
              title={`Open ${alert.symbol} deep dive`}
            >
              <span>Inspect</span>
              <ArrowUpRight size={12} aria-hidden />
            </button>
          ) : null}
        </div>

        <p className="text-xs text-fg/90 leading-snug">{alert.title}</p>
        {alert.detail ? (
          <p className="text-[11px] text-muted leading-snug">{alert.detail}</p>
        ) : alert.suggested_note ? (
          <p className="text-[11px] text-muted leading-snug">{alert.suggested_note}</p>
        ) : null}
      </div>
    </div>
  );
}

/** Shared with HomeUpdatesCard (tab count) — same key, one request. */
export function usePortfolioAlerts(
  accounts = "all",
  minSeverity: PortfolioAlertSeverity | string = "info"
) {
  return useQuery({
    queryKey: ["portfolio-alerts", accounts, minSeverity],
    queryFn: () => fetchPortfolioAlerts({ accounts, min_severity: minSeverity }),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  });
}

export function PortfolioAlertsPanel({
  accounts = "all",
  minSeverity = "info",
  embedded = false,
  onSelectSymbol,
}: {
  accounts?: string;
  minSeverity?: PortfolioAlertSeverity | string;
  embedded?: boolean;
  onSelectSymbol?: (symbol: string) => void;
}) {
  const [sevFilter, setSevFilter] = useState<"all" | "high" | "warn" | "info">("all");
  const [showAll, setShowAll] = useState(false);

  const q = usePortfolioAlerts(accounts, minSeverity);

  const allAlerts = [...(q.data?.alerts ?? [])].sort(
    (a, b) => (SEV_RANK[a.severity] ?? 3) - (SEV_RANK[b.severity] ?? 3)
  );
  const filtered =
    sevFilter === "all"
      ? allAlerts
      : allAlerts.filter((a) => a.severity === sevFilter);
  const visible = showAll ? filtered : filtered.slice(0, DEFAULT_VISIBLE);
  const loading = q.isLoading && !q.data;
  const counts = q.data?.counts_by_severity ?? {};
  const totalCount = q.data?.count ?? allAlerts.length;
  const highN = counts.high ?? 0;
  const warnN = counts.warn ?? 0;
  const infoN = counts.info ?? Math.max(0, totalCount - highN - warnN);

  return (
    <section
      className={clsx(
        embedded ? "flex flex-col min-w-0 gap-3" : "card p-4 flex flex-col min-w-0 gap-3",
        "transition-opacity",
        q.isPlaceholderData && "opacity-75"
      )}
    >
      {/* Top filter & severity breakdown strip */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 pb-2.5 border-b border-line">
        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
          {(
            [
              { id: "all" as const, label: `All (${totalCount})`, tone: "brand" },
              ...(highN ? [{ id: "high" as const, label: `${highN} high`, tone: "neg" }] : []),
              ...(warnN ? [{ id: "warn" as const, label: `${warnN} warn`, tone: "warn" }] : []),
              ...(infoN ? [{ id: "info" as const, label: `${infoN} info`, tone: "neutral" }] : []),
            ]
          ).map((f) => {
            const active = sevFilter === f.id;
            return (
              <button
                key={f.id}
                type="button"
                onClick={() => {
                  setSevFilter(f.id);
                  setShowAll(false);
                }}
                className={clsx(
                  "px-2.5 py-1 rounded-full font-medium transition-colors border",
                  active
                    ? f.tone === "neg"
                      ? "bg-neg/15 text-neg-strong dark:text-neg border-neg/35"
                      : f.tone === "warn"
                        ? "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/35"
                        : "bg-brand text-on-brand border-brand"
                    : "border-line text-muted hover:text-fg hover:bg-hover"
                )}
              >
                {f.label}
              </button>
            );
          })}
        </div>

        {/* Compact severity proportional bar */}
        {totalCount > 0 ? (
          <div className="flex items-center gap-2 min-w-[120px] max-w-[180px] flex-1 sm:flex-initial">
            <div className="h-1.5 w-full rounded-full overflow-hidden flex bg-subtle">
              {highN > 0 ? (
                <div className="bg-neg" style={{ width: `${(highN / totalCount) * 100}%` }} />
              ) : null}
              {warnN > 0 ? (
                <div className="bg-warn" style={{ width: `${(warnN / totalCount) * 100}%` }} />
              ) : null}
              {infoN > 0 ? (
                <div className="bg-brand/60" style={{ width: `${(infoN / totalCount) * 100}%` }} />
              ) : null}
            </div>
          </div>
        ) : null}
      </div>

      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="glass-well h-20 animate-pulse" />
          ))}
        </div>
      ) : q.isError && !q.data ? (
        <div className="glass-well py-8 px-4 text-center space-y-2">
          <p className="text-xs text-neg">
            {q.error instanceof Error ? q.error.message : "Unavailable"}
          </p>
          <button
            type="button"
            onClick={() => void q.refetch()}
            className="btn-ghost btn-sm rounded-full text-xs"
          >
            Retry
          </button>
        </div>
      ) : filtered.length === 0 ? (
        <div className="glass-well py-8 px-4 text-center text-xs text-muted">
          No active alerts at current thresholds.
        </div>
      ) : (
        <>
          <div
            className={clsx(
              showAll && "max-h-[440px] overflow-y-auto pr-1 [scrollbar-gutter:stable]"
            )}
          >
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {visible.map((a, i) => (
                <AlertCard
                  key={`${a.type}-${a.symbol}-${i}`}
                  alert={a}
                  onSelectSymbol={onSelectSymbol}
                />
              ))}
            </div>
          </div>

          <div className="pt-2 border-t border-line flex items-center justify-between text-[11px] text-muted">
            <span>Allocation, drawdown &amp; trade-plan checks</span>
            {filtered.length > DEFAULT_VISIBLE ? (
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                className="text-brand font-medium hover:underline"
              >
                {showAll ? "Show less" : `Show all (${filtered.length})`}
              </button>
            ) : (
              <span>{filtered.length} shown</span>
            )}
          </div>
        </>
      )}
    </section>
  );
}
