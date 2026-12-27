import { useState, type ReactNode } from "react";
import clsx from "clsx";
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Search,
  Trash2,
} from "lucide-react";
import type { DeliveryMetric, WatchlistMetric } from "@/types/api";
import { fmtInr, fmtNum, fmtPct, signClass } from "@/lib/format";
import { dayMovementFromDelta, dayMovementRowClass } from "@/lib/dayMovement";
import type { WatchlistSortKey } from "@/stores/watchlistStore";
import {
  upsideLabelClass,
  type TrendScoreBreakdown,
  type UpsidePotentialResult,
} from "@/lib/momentumModes";
import { FundScorePopover } from "@/components/FundScorePopover";
import {
  TrendScorePopover,
  DecisionSignalPopover,
  UpsidePopover,
  MomentumScorePopover,
} from "@/components/KpiPopover";

export type WatchlistCardRow = {
  symbol: string;
  note?: string;
  metric: WatchlistMetric | null;
  delivery: DeliveryMetric | null;
  trendScore: TrendScoreBreakdown | null;
  upside: UpsidePotentialResult | null;
  /** Already computed by the panel (enrichSignalWithRerating(decisionSignal(...))). */
  signal: { label: string; tone: string; reason: string };
  displayScore: number | null;
  displayClassification: string;
};

/** Pure style/format helpers owned by CustomWatchlistPanel, passed in so the
 *  card shares the exact table styling without duplicating logic. */
export type WatchlistCardHelpers = {
  classificationClass: (label: string | null | undefined) => string;
  deliveryStrengthClass: (label: string | null | undefined) => string;
  stockScorePillClass: (label: string) => string;
  stockScoreBandLabel: (score: number | null | undefined) => string;
  stockScoreNumClass: (score: number | null | undefined) => string;
  fmtReturnPct: (v: number | null | undefined) => string;
  trendArrow: (t: string | null | undefined) => string;
};

export const CARD_SORT_OPTIONS: { key: WatchlistSortKey; label: string }[] = [
  { key: "symbol", label: "Stock name" },
  { key: "last_price", label: "LTP" },
  { key: "day_change_pct", label: "Day chg %" },
  { key: "return_1w_pct", label: "Week %" },
  { key: "return_1m_pct", label: "Month %" },
  { key: "return_3m_pct", label: "Quarter %" },
  { key: "return_1y_pct", label: "Year %" },
  { key: "delivery_pct", label: "Delivery %" },
  { key: "avg_delivery_1w", label: "1W Delivery %" },
  { key: "avg_delivery_1m", label: "1M Delivery %" },
  { key: "fii_change", label: "FII Δ" },
  { key: "dii_change", label: "DII Δ" },
  { key: "rsi", label: "RSI" },
  { key: "fundamental_score", label: "Fund. Score" },
  { key: "momentum_score", label: "Momentum score" },
  { key: "trend_score", label: "Trend Score" },
  { key: "nms", label: "NMS" },
  { key: "egr_norm", label: "EGR" },
  { key: "frgs", label: "FRGS" },
  { key: "upside_potential", label: "Upside" },
];

const ICON_BTN =
  "inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md text-muted hover:bg-hover hover:text-fg active:bg-hover disabled:opacity-30";

function Sparkline({ points }: { points: number[] }) {
  if (points.length < 2) return <div className="text-muted text-xs">—</div>;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const width = 180;
  const height = 44;
  const path = points
    .map((p, i) => {
      const x = (i / (points.length - 1)) * width;
      const y = height - ((p - min) / span) * height;
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  const up = points[points.length - 1] >= points[0];
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      className="block h-8 w-full"
      role="img"
      aria-label="3 month trend"
    >
      <polyline
        points={path}
        fill="none"
        stroke={up ? "var(--pos)" : "var(--neg)"}
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function Def({
  label,
  children,
  className,
}: {
  label: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] uppercase tracking-wider text-muted">{label}</dt>
      <dd className={clsx("mt-0.5 text-sm tabular-nums break-words", className)}>{children}</dd>
    </div>
  );
}

function pill(cls: string, children: ReactNode) {
  return (
    <span
      className={clsx(
        "inline-flex items-center whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-medium",
        cls,
      )}
    >
      {children}
    </span>
  );
}

function WatchlistCard({
  row,
  h,
  isFirst,
  isLast,
  onOpenChart,
  onEditNote,
  onDeepDive,
  onRemove,
  onMove,
}: {
  row: WatchlistCardRow;
  h: WatchlistCardHelpers;
  isFirst: boolean;
  isLast: boolean;
  onOpenChart: (symbol: string, anchor: HTMLElement) => void;
  onEditNote: (symbol: string, note: string | undefined, anchor: HTMLElement) => void;
  onDeepDive: (symbol: string) => void;
  onRemove: (symbol: string) => void;
  onMove: (symbol: string, dir: -1 | 1) => void;
}) {
  const [open, setOpen] = useState(false);
  const m = row.metric;
  const d = row.delivery;
  const tint = dayMovementRowClass(dayMovementFromDelta(m?.day_change_pct));
  const name =
    m?.display_name && m.display_name !== row.symbol ? m.display_name : null;

  return (
    <li className={clsx("glass-card px-4 py-3.5", tint)}>
      {/* Header: symbol/name + price/day change */}
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-base font-semibold leading-tight text-fg">{row.symbol}</div>
          {name ? <div className="truncate text-xs text-muted">{name}</div> : null}
        </div>
        <div className="shrink-0 text-right tabular-nums">
          <div className="text-base font-semibold text-fg">
            {m?.last_price != null ? fmtInr(m.last_price) : "—"}
          </div>
          <div className={clsx("text-sm font-medium", signClass(m?.day_change_pct))}>
            {m?.day_change_pct != null ? fmtPct(m.day_change_pct) : "—"}
          </div>
        </div>
      </div>

      {/* Note chip */}
      <button
        type="button"
        onClick={(e) => onEditNote(row.symbol, row.note, e.currentTarget)}
        className={clsx(
          "glass-well mt-2.5 flex min-h-[44px] w-full items-center px-3 text-left text-xs text-muted hover:bg-hover transition-colors",
          !row.note?.length && "italic",
        )}
        aria-label={row.note?.length ? `Edit note for ${row.symbol}` : `Add note for ${row.symbol}`}
      >
        <span className="truncate">{row.note?.length ? row.note : "Add note"}</span>
      </button>

      {/* Decision signal + momentum */}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
        <DecisionSignalPopover m={m} d={d} signal={row.signal}>
          <span
            className={clsx(
              "inline-flex max-w-full items-center whitespace-nowrap rounded-full border px-3 py-1 text-[11px] font-medium",
              row.signal.tone,
            )}
          >
            {row.signal.label}
          </span>
        </DecisionSignalPopover>
      </div>

      <div className="mt-2 flex items-center justify-between gap-3">
        <MomentumScorePopover m={m}>
          <div
            className={clsx(
              "inline-flex items-center gap-2 tabular-nums",
              signClass(row.displayScore),
            )}
          >
            <span className="text-[11px] uppercase tracking-wider text-muted">Momentum</span>
            <span className="text-base font-semibold">
              {row.displayScore != null ? fmtNum(row.displayScore, 1) : "—"}
            </span>
            {pill(h.classificationClass(row.displayClassification), row.displayClassification)}
          </div>
        </MomentumScorePopover>
        <div className="w-20 shrink-0">
          <Sparkline points={m?.trend_3m ?? []} />
        </div>
      </div>

      {/* Phase / NMS / Risk chips + upside */}
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {m?.phase_label ? (
          <span
            className={clsx(
              "text-[11px] px-2 py-0.5 rounded-full font-medium",
              m.phase_label === "Recognition"
                ? "bg-pos/15 text-pos"
                : m.phase_label === "Momentum"
                  ? "bg-brand/15 text-brand"
                  : m.phase_label === "Accumulation"
                    ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-300"
                    : m.phase_label === "Euphoric"
                      ? "bg-orange-500/15 text-orange-600 dark:text-orange-300"
                      : m.phase_label === "Post-Mania"
                        ? "bg-neg/15 text-neg"
                        : "bg-muted/15 text-muted",
            )}
          >
            {m.phase_label}
          </span>
        ) : null}
        {m?.nms != null ? (
          <span
            className={clsx(
              "text-[11px] px-2 py-0.5 rounded-full font-semibold tabular-nums bg-subtle/60",
              m.nms >= 85
                ? "text-red-500"
                : m.nms >= 75
                  ? "text-orange-400"
                  : m.nms >= 60
                    ? "text-pos"
                    : m.nms >= 40
                      ? "text-amber-400"
                      : "text-muted",
            )}
          >
            NMS {fmtNum(m.nms, 0)}
          </span>
        ) : null}
        {m?.risk_label ? (
          <span
            className={clsx(
              "text-[11px] px-2 py-0.5 rounded-full font-medium",
              m.risk_label === "Low"
                ? "bg-pos/15 text-pos"
                : m.risk_label === "Medium"
                  ? "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                  : m.risk_label === "High"
                    ? "bg-orange-500/15 text-orange-600 dark:text-orange-300"
                    : "bg-neg/15 text-neg",
            )}
          >
            Risk: {m.risk_label}
          </span>
        ) : null}
        <UpsidePopover upside={row.upside} m={m}>
          {row.upside?.score != null ? (
            <span className="inline-flex items-center gap-1.5 text-xs tabular-nums">
              <span className="text-[11px] uppercase tracking-wider text-muted">Upside</span>
              <span className="font-semibold">{fmtNum(row.upside.score, 0)}</span>
              <span className={clsx("text-[11px] font-medium", upsideLabelClass(row.upside.label))}>
                {row.upside.label}
              </span>
            </span>
          ) : (
            <span className="text-xs text-muted">Upside —</span>
          )}
        </UpsidePopover>
      </div>

      {/* Action row */}
      <div className="mt-2.5 pt-2 border-t border-line -mx-1 flex items-center justify-between">
        <button
          type="button"
          className={ICON_BTN}
          onClick={(e) => onOpenChart(row.symbol, e.currentTarget)}
          aria-label={`Open detailed chart for ${row.symbol}`}
          title="Detailed chart"
        >
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
            <polyline points="3 17 9 11 13 15 21 7" />
          </svg>
        </button>
        <button
          type="button"
          className={ICON_BTN}
          onClick={() => onMove(row.symbol, -1)}
          disabled={isFirst}
          aria-label="Move up"
          title="Move up"
        >
          <ChevronUp size={18} />
        </button>
        <button
          type="button"
          className={ICON_BTN}
          onClick={() => onMove(row.symbol, 1)}
          disabled={isLast}
          aria-label="Move down"
          title="Move down"
        >
          <ChevronDown size={18} />
        </button>
        <button
          type="button"
          className={clsx(ICON_BTN, "hover:text-brand")}
          onClick={() => onDeepDive(row.symbol)}
          aria-label={`Deep dive ${row.symbol}`}
          title="Deep dive"
        >
          <Search size={18} />
        </button>
        <a
          href={`https://www.tradingview.com/chart/?symbol=NSE%3A${encodeURIComponent(row.symbol)}`}
          target="_blank"
          rel="noreferrer"
          className={clsx(ICON_BTN, "text-brand")}
          aria-label={`Open ${row.symbol} on TradingView`}
          title="Open TradingView chart"
        >
          <ExternalLink size={18} />
        </a>
        <button
          type="button"
          className={clsx(ICON_BTN, "hover:text-neg")}
          onClick={() => onRemove(row.symbol)}
          aria-label={`Remove ${row.symbol} from watchlist`}
          title="Remove from watchlist"
        >
          <Trash2 size={18} />
        </button>
      </div>

      {/* More expander */}
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="glass-well mt-1.5 flex min-h-[44px] w-full items-center justify-center gap-1 text-xs font-medium text-muted hover:bg-hover hover:text-fg transition-colors"
      >
        {open ? "Less" : "More"}
        {open ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
      </button>

      {open ? (
        <dl className="mt-3 pt-3 border-t border-line grid grid-cols-2 gap-x-4 gap-y-3">
          <Def label="1M" className={signClass(m?.return_1m_pct)}>
            {h.fmtReturnPct(m?.return_1m_pct)}
          </Def>
          <Def label="3M" className={signClass(m?.return_3m_pct)}>
            {h.fmtReturnPct(m?.return_3m_pct)}
          </Def>
          <Def label="6M" className={signClass(m?.return_6m_pct)}>
            {h.fmtReturnPct(m?.return_6m_pct)}
          </Def>
          <Def label="1Y" className={signClass(m?.return_1y_pct)}>
            {h.fmtReturnPct(m?.return_1y_pct)}
          </Def>
          <Def
            label="RSI"
            className={
              m?.rsi != null && m.rsi >= 70
                ? "text-warn"
                : m?.rsi != null && m.rsi <= 35
                  ? "text-neg"
                  : ""
            }
          >
            {m?.rsi != null ? fmtNum(m.rsi, 1) : "—"}
          </Def>
          <Def label="Rel. volume">
            {m?.relative_volume != null ? `${fmtNum(m.relative_volume, 2)}x` : "—"}
          </Def>
          <Def label="Delivery (1W / 1M)">
            <span className="inline-flex flex-wrap items-center gap-1">
              {pill(
                h.deliveryStrengthClass(d?.delivery_strength),
                <>
                  {d?.avg_delivery_1w != null ? fmtPct(d.avg_delivery_1w) : "—"}{" "}
                  {h.trendArrow(d?.delivery_trend)}
                </>,
              )}
              {pill(
                h.deliveryStrengthClass(d?.delivery_strength),
                <>{d?.avg_delivery_1m != null ? fmtPct(d.avg_delivery_1m) : "—"}</>,
              )}
            </span>
          </Def>
          <Def label="Fund. score" className={h.stockScoreNumClass(m?.fundamental_score)}>
            <FundScorePopover m={m}>
              <span className="inline-flex items-center gap-2">
                <span className="font-semibold">
                  {m?.fundamental_score != null ? fmtNum(m.fundamental_score, 1) : "—"}
                </span>
                {pill(
                  h.stockScorePillClass(h.stockScoreBandLabel(m?.fundamental_score)),
                  h.stockScoreBandLabel(m?.fundamental_score),
                )}
              </span>
            </FundScorePopover>
          </Def>
          <Def label="Trend score" className={signClass(row.trendScore?.score)}>
            <TrendScorePopover m={m} ts={row.trendScore}>
              <span className="inline-flex items-center gap-2">
                <span className="font-semibold">
                  {row.trendScore?.score != null ? fmtNum(row.trendScore.score, 1) : "—"}
                </span>
                {pill(
                  h.classificationClass(row.trendScore?.classification ?? "No Data"),
                  row.trendScore?.classification ?? "No Data",
                )}
              </span>
            </TrendScorePopover>
          </Def>
          <Def label="52W high dist.">
            {m?.distance_from_52w_high != null
              ? fmtPct(m.distance_from_52w_high * 100)
              : "—"}
          </Def>
          <Def label="FII Δ" className={signClass(m?.fii_change)}>
            {m?.fii_change != null
              ? `${m.fii_change > 0 ? "+" : ""}${fmtNum(m.fii_change, 2)} pp`
              : "—"}
          </Def>
          <Def label="DII Δ" className={signClass(m?.dii_change)}>
            {m?.dii_change != null
              ? `${m.dii_change > 0 ? "+" : ""}${fmtNum(m.dii_change, 2)} pp`
              : "—"}
          </Def>
        </dl>
      ) : null}
    </li>
  );
}

export function WatchlistCardList({
  rows,
  helpers,
  sortKey,
  sortDir,
  onSort,
  firstSymbol,
  lastSymbol,
  onOpenChart,
  onEditNote,
  onDeepDive,
  onRemove,
  onMove,
}: {
  rows: WatchlistCardRow[];
  helpers: WatchlistCardHelpers;
  sortKey: WatchlistSortKey;
  sortDir: "asc" | "desc";
  /** Same handler as the table headers (store.setSort: same key toggles direction). */
  onSort: (key: WatchlistSortKey) => void;
  firstSymbol?: string;
  lastSymbol?: string;
  onOpenChart: (symbol: string, anchor: HTMLElement) => void;
  onEditNote: (symbol: string, note: string | undefined, anchor: HTMLElement) => void;
  onDeepDive: (symbol: string) => void;
  onRemove: (symbol: string) => void;
  onMove: (symbol: string, dir: -1 | 1) => void;
}) {
  return (
    <div className="w-full min-w-0">
      <div className="flex items-center gap-2 border-b border-line bg-table-sticky px-4 py-2.5">
        <label htmlFor="wl-card-sort" className="shrink-0 text-xs font-medium text-muted">
          Sort
        </label>
        <select
          id="wl-card-sort"
          value={sortKey}
          onChange={(e) => {
            const next = e.target.value as WatchlistSortKey;
            if (next !== sortKey) onSort(next);
          }}
          className="input-base min-h-[44px] min-w-0 flex-1 text-base"
        >
          {CARD_SORT_OPTIONS.map((o) => (
            <option key={o.key} value={o.key}>
              {o.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => onSort(sortKey)}
          className={clsx(ICON_BTN, "glass-control shrink-0 rounded-xl")}
          aria-label={sortDir === "desc" ? "Sorted descending, tap to reverse" : "Sorted ascending, tap to reverse"}
          title="Reverse sort"
        >
          {sortDir === "desc" ? <ArrowDown size={16} /> : <ArrowUp size={16} />}
        </button>
      </div>
      <ul className="max-h-[none] space-y-3 p-3">
        {rows.map((row) => (
          <WatchlistCard
            key={row.symbol}
            row={row}
            h={helpers}
            isFirst={firstSymbol === row.symbol}
            isLast={lastSymbol === row.symbol}
            onOpenChart={onOpenChart}
            onEditNote={onEditNote}
            onDeepDive={onDeepDive}
            onRemove={onRemove}
            onMove={onMove}
          />
        ))}
      </ul>
    </div>
  );
}
