/**
 * §12.12d — Portfolio Fundamentals panel: weighted KPIs, contributors, sector breakdown.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchPortfolioFundamentals } from "@/api/portfolioFundamentalsApi";
import type {
  FundamentalsMetricKey,
  PortfolioFundamentalsResponse,
  WeightedMetric,
} from "@/types/portfolioFundamentals";

const METRIC_TILES: { key: FundamentalsMetricKey; label: string; suffix?: string }[] = [
  { key: "pe", label: "Wtd PE", suffix: "" },
  { key: "roe", label: "Wtd ROE", suffix: "%" },
  { key: "roce", label: "Wtd ROCE", suffix: "%" },
  { key: "operating_margin", label: "Wtd OPM", suffix: "%" },
  { key: "net_profit_margin", label: "Wtd NPM", suffix: "%" },
  { key: "debt_to_equity", label: "Wtd D/E", suffix: "×" },
  { key: "sales_growth", label: "Wtd Sales g", suffix: "%" },
  { key: "profit_growth", label: "Wtd Profit g", suffix: "%" },
];

function fmt(n: number | null | undefined, d = 1): string {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toFixed(d);
}

function MetricTile({
  label,
  metric,
  suffix = "",
}: {
  label: string;
  metric: WeightedMetric | undefined;
  suffix?: string;
}) {
  const cov = metric?.coverage_pct;
  return (
    <div className="rounded-xl p-3 h-full bg-subtle/60 dark:bg-subtle/40 ring-1 ring-transparent">
      <div className="text-[11px] uppercase tracking-wider text-muted">{label}</div>
      <div className="text-lg font-semibold tabular-nums mt-0.5">
        {metric?.value == null ? "—" : `${fmt(metric.value, metric.method === "harmonic" ? 1 : 1)}${suffix}`}
      </div>
      <div className="mt-1 flex items-center justify-between gap-1 text-[10px] text-muted">
        <span>{metric?.method === "harmonic" ? "harmonic" : "arith."}</span>
        <span className="tabular-nums">
          {cov == null ? "cov —" : `cov ${fmt(cov, 0)}%`}
        </span>
      </div>
      {metric?.note ? (
        <p className="mt-1 text-[10px] text-amber-600 dark:text-amber-400 leading-snug line-clamp-2">
          {metric.note}
        </p>
      ) : null}
    </div>
  );
}

function ContributorsTable({
  data,
  metric,
}: {
  data: PortfolioFundamentalsResponse;
  metric: FundamentalsMetricKey;
}) {
  const block = data.contributors[metric];
  if (!block || (block.top.length === 0 && block.bottom.length === 0)) {
    return (
      <p className="text-[11px] text-muted py-2">No contributors for this metric.</p>
    );
  }
  const rows = [
    ...block.top.map((r) => ({ ...r, side: "top" as const })),
    ...block.bottom
      .filter((b) => !block.top.some((t) => t.symbol === b.symbol))
      .map((r) => ({ ...r, side: "bottom" as const })),
  ];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-[11px] uppercase tracking-wider text-muted border-b border-line">
            <th className="text-left py-1.5 font-medium">Symbol</th>
            <th className="text-right py-1.5 font-medium">Value</th>
            <th className="text-right py-1.5 font-medium">Weight</th>
            <th className="text-right py-1.5 font-medium">Contribution</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((r) => (
            <tr key={`${r.side}-${r.symbol}`} className="tabular-nums">
              <td className="py-1.5 font-medium">
                {r.symbol}
                {r.excluded ? (
                  <span className="ml-1 text-[10px] text-amber-600 dark:text-amber-400">excl.</span>
                ) : null}
              </td>
              <td className="py-1.5 text-right">{fmt(r.value, 1)}</td>
              <td className="py-1.5 text-right text-muted">{fmt(r.weight_pct, 1)}%</td>
              <td className="py-1.5 text-right text-muted">
                {r.contribution == null ? "—" : fmt(r.contribution, 3)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SectorTable({ data }: { data: PortfolioFundamentalsResponse }) {
  if (!data.sectors.length) {
    return <p className="text-[11px] text-muted py-2">No sector breakdown.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-[11px] uppercase tracking-wider text-muted border-b border-line">
            <th className="text-left py-1.5 font-medium">Sector</th>
            <th className="text-right py-1.5 font-medium">Weight</th>
            <th className="text-right py-1.5 font-medium">PE</th>
            <th className="text-right py-1.5 font-medium">ROE</th>
            <th className="text-right py-1.5 font-medium">ROCE</th>
            <th className="text-right py-1.5 font-medium">OPM</th>
            <th className="text-right py-1.5 font-medium">D/E</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {data.sectors.map((s) => (
            <tr key={s.sector} className="tabular-nums">
              <td className="py-1.5 font-medium truncate max-w-[10rem]">{s.sector}</td>
              <td className="py-1.5 text-right text-muted">{fmt(s.weight_pct, 1)}%</td>
              <td className="py-1.5 text-right">{fmt(s.weighted.pe?.value, 1)}</td>
              <td className="py-1.5 text-right">{fmt(s.weighted.roe?.value, 1)}</td>
              <td className="py-1.5 text-right">{fmt(s.weighted.roce?.value, 1)}</td>
              <td className="py-1.5 text-right">{fmt(s.weighted.operating_margin?.value, 1)}</td>
              <td className="py-1.5 text-right">{fmt(s.weighted.debt_to_equity?.value, 2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PortfolioFundamentalsPanel({ accounts = "all" }: { accounts?: string }) {
  const q = useQuery({
    queryKey: ["portfolio-fundamentals", accounts],
    queryFn: () => fetchPortfolioFundamentals(accounts),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  if (q.isLoading) {
    return (
      <section className="card p-4">
        <h3 className="text-sm font-semibold">Portfolio Fundamentals</h3>
        <p className="mt-2 text-[11px] text-muted">Loading…</p>
      </section>
    );
  }

  if (q.isError || !q.data) {
    return (
      <section className="card p-4">
        <h3 className="text-sm font-semibold">Portfolio Fundamentals</h3>
        <p className="mt-2 text-[11px] text-neg">
          {q.error instanceof Error ? q.error.message : "Unavailable"}
        </p>
      </section>
    );
  }

  const data = q.data;
  const flags = data.flags;
  const flagBits: string[] = [];
  if (flags.negative_earnings.length) {
    flagBits.push(`${flags.negative_earnings.length} neg. earnings`);
  }
  if (flags.missing_fundamentals.length) {
    flagBits.push(`${flags.missing_fundamentals.length} missing fund.`);
  }
  if (data.freshness.stale_symbols.length) {
    flagBits.push(`${data.freshness.stale_symbols.length} stale (>${data.freshness.stale_threshold_days}d)`);
  }

  return (
    <section
      className={
        "card p-4 space-y-4 transition-opacity" +
        (q.isPlaceholderData ? " opacity-60" : "")
      }
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold">Portfolio Fundamentals</h3>
        <span className="text-[11px] text-muted">
          value-weighted · PE harmonic · accounts={data.accounts_param}
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        {METRIC_TILES.map((t) => (
          <MetricTile
            key={t.key}
            label={t.label}
            metric={data.weighted[t.key]}
            suffix={t.suffix}
          />
        ))}
      </div>

      {flagBits.length > 0 && (
        <p className="text-[11px] text-amber-600 dark:text-amber-400">
          Flags: {flagBits.join(" · ")}
        </p>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted mb-2">
            Contributors (ROE)
          </h4>
          <ContributorsTable data={data} metric="roe" />
        </div>
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wider text-muted mb-2">
            Contributors (PE)
          </h4>
          <ContributorsTable data={data} metric="pe" />
        </div>
      </div>

      <div>
        <h4 className="text-xs font-semibold uppercase tracking-wider text-muted mb-2">
          Sector breakdown
        </h4>
        <SectorTable data={data} />
      </div>

      <p className="text-[10px] text-muted leading-relaxed">
        {data.methodology.pe}. Others: {data.methodology.others}. Source:{" "}
        {data.methodology.data_source}. Freshness: oldest{" "}
        {data.freshness.oldest_fundamentals_at?.slice(0, 10) ?? "—"} · newest{" "}
        {data.freshness.newest_fundamentals_at?.slice(0, 10) ?? "—"}.
      </p>
    </section>
  );
}
