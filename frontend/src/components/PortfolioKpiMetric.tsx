import type { PortfolioSummary } from "@/types/api";
import type { Range } from "@/components/PerformanceChart";
import {
  GlassPopover,
  GlassPopoverMiniTile,
} from "@/components/GlassPopover";
import { glassPopoverTheme } from "@/lib/glassPopoverTheme";
import clsx from "clsx";

export type KpiMetricId =
  | "pe"
  | "peg"
  | "avg_beta"
  | "portfolio_beta"
  | "jensen_alpha"
  | "sharpe"
  | "sortino"
  | "treynor"
  | "calmar"
  | "capture"
  | "max_dd"
  | "roe"
  | "roce";

interface Props {
  id: KpiMetricId;
  name: string;
  value: string;
  summary?: PortfolioSummary;
  range: Range;
  compact?: boolean;
}

function KpiPopoverBody({
  id,
  name,
  value,
  summary,
  range,
}: Props) {
  const T = glassPopoverTheme();
  const rf = summary?.risk_free_rate_annual_pct ?? 6.5;
  const days = summary?.risk_metrics_days;
  const reliable = summary?.risk_metrics_reliable;
  const isRisk = [
    "portfolio_beta",
    "jensen_alpha",
    "sharpe",
    "sortino",
    "treynor",
    "calmar",
    "capture",
    "max_dd",
  ].includes(id);

  const copy: Record<KpiMetricId, { lead: string; detail: string }> = {
    pe: {
      lead: "Portfolio price-to-earnings (value-weighted harmonic average).",
      detail: "Averages each holding's earnings yield (1/PE) by its share of portfolio value, then inverts it — the standard way to combine P/Es. Loss-making holdings (no positive P/E) are skipped. Same number as the Fundamentals panel.",
    },
    peg: {
      lead: "Weighted PEG ratio (P/E ÷ growth).",
      detail: "Below 1 often suggests growth is cheap vs earnings; above 2 can mean stretched expectations.",
    },
    avg_beta: {
      lead: "Weighted average of each stock's Yahoo beta.",
      detail: "Static snapshot of market sensitivity by position size — not the same as portfolio regression beta.",
    },
    portfolio_beta: {
      lead: "Regression vs NIFTY 50 daily returns.",
      detail: "Uses your actual EOD portfolio returns, so weights and correlations each session are embedded. β≈1 moves with the index; β<1 is less market-sensitive.",
    },
    jensen_alpha: {
      lead: "CAPM alpha vs NIFTY 50 over the window.",
      detail: `α = portfolio return − [risk-free + β × (NIFTY − risk-free)]. Risk-free assumed ${rf}% p.a.`,
    },
    sharpe: {
      lead: "Return per unit of daily volatility (annualized).",
      detail: `Excess return vs ${rf}% p.a. risk-free, divided by volatility. Above 1 is strong; below 0 means poor risk-adjusted returns.`,
    },
    sortino: {
      lead: "Sharpe's stricter sibling — only bad days count.",
      detail: `Excess return vs ${rf}% p.a. risk-free divided by downside deviation only, so upside swings aren't penalised. Above ~1.5 is strong for a long-only book.`,
    },
    treynor: {
      lead: "Excess return per unit of market (beta) risk.",
      detail: `Annualized return above ${rf}% p.a. risk-free, divided by portfolio β. Hidden when β is near zero (ratio becomes meaningless).`,
    },
    calmar: {
      lead: "Annualized return vs worst drawdown.",
      detail: "Return ÷ |max drawdown| — reward earned per unit of worst pain. Needs 6M+ of history to stabilise; treat short-window values as rough.",
    },
    capture: {
      lead: "How much of NIFTY's up and down days you capture.",
      detail: "Up capture >100% = you amplify rallies; down capture <100% = you cushion falls. Negative down capture means you tended to rise on index down days. Ideal: high up, low down.",
    },
    max_dd: {
      lead: "Worst peak-to-trough drop in this window.",
      detail: "Measured along your daily EOD return path — how far the portfolio fell from a recent high before recovering.",
    },
    roe: {
      lead: "Weighted return on equity (Yahoo).",
      detail: "Higher ROE can indicate efficient use of shareholder capital; compare within sector context.",
    },
    roce: {
      lead: "Weighted return on capital employed.",
      detail: "Uses Yahoo ROCE or ROIC where available; weighted by position size.",
    },
  };

  const c = copy[id];

  return (
    <div>
      <div className="px-4 pt-4 pb-3" style={{ borderBottom: `1px solid ${T.divider}` }}>
        <div
          className="text-[10px] font-semibold uppercase tracking-[0.14em]"
          style={{ color: T.label }}
        >
          {name}
        </div>
        <div
          className="mt-2 text-2xl font-bold tabular-nums tracking-tight"
          style={{ color: T.heading }}
        >
          {value}
        </div>
        <p className="mt-2 text-xs leading-relaxed" style={{ color: T.body }}>
          {c.lead}
        </p>
      </div>
      <div className="px-4 py-3 space-y-3">
        <p className="text-[11px] leading-relaxed" style={{ color: T.muted }}>
          {c.detail}
        </p>
        {isRisk ? (
          <div className="grid grid-cols-2 gap-2">
            <GlassPopoverMiniTile label="Window" value={range} theme={T} />
            <GlassPopoverMiniTile
              label="Sessions"
              value={days != null ? String(days) : "—"}
              theme={T}
            />
            {id === "jensen_alpha" || id === "portfolio_beta" ? (
              <GlassPopoverMiniTile
                label="NIFTY return"
                value={
                  summary?.nifty_return_pct != null
                    ? `${summary.nifty_return_pct > 0 ? "+" : ""}${summary.nifty_return_pct.toFixed(2)}%`
                    : "—"
                }
                theme={T}
              />
            ) : null}
            {id === "jensen_alpha" || id === "sharpe" ? (
              <GlassPopoverMiniTile label="Risk-free" value={`${rf}% p.a.`} theme={T} />
            ) : null}
          </div>
        ) : null}
        {isRisk && reliable === false && (days ?? 0) > 0 ? (
          <p className="text-[11px] leading-snug text-amber-600 dark:text-amber-400">
            Early estimate — needs ~20+ EOD sessions for stability.
          </p>
        ) : null}
      </div>
    </div>
  );
}

export function PortfolioKpiMetric(props: Props) {
  const disabled = props.value === "—";

  return (
    <GlassPopover
      disabled={disabled}
      content={<KpiPopoverBody {...props} />}
      anchorClassName="h-full"
    >
      <div
        className={clsx(
          "glass-well h-full flex flex-col justify-center transition-colors duration-150 cursor-default",
          props.compact ? "px-2.5 py-2" : "px-3 py-2.5",
          !disabled &&
            "hover:bg-white/75 dark:hover:bg-white/[0.08] hover:border-line-strong",
          disabled && "opacity-65"
        )}
      >
        <div
          className={clsx(
            "uppercase tracking-wider text-muted truncate",
            props.compact ? "text-[10px] font-medium" : "text-[11px]"
          )}
        >
          {props.name}
        </div>
        <div
          className={clsx(
            "font-semibold tabular-nums text-fg mt-0.5 truncate",
            props.compact ? "text-[15px] leading-tight" : "text-lg"
          )}
        >
          {props.value}
        </div>
      </div>
    </GlassPopover>
  );
}
