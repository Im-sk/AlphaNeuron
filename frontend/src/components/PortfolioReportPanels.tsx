import type { HoldingDetail, PortfolioSummary, SectorSlice } from "@/types/api";
import { fmtInr, fmtPct, signClass } from "@/lib/format";
import { SectorDonut } from "@/components/SectorDonut";
import { RealizedPnlReport } from "@/components/RealizedPnlReport";
import { TaxReportPanel } from "@/components/TaxReportPanel";

/** Current-value weights — same idea as Trendlyne “Stock distribution” (excludes zero-value rows). */
export function stockDistributionSlices(holdings: HoldingDetail[]): SectorSlice[] {
  const withVal = holdings.filter((x) => (x.current_value ?? 0) > 0);
  const total = withVal.reduce((s, x) => s + (x.current_value ?? 0), 0);
  if (total <= 0) return [];
  const sorted = [...withVal].sort(
    (a, b) => (b.current_value ?? 0) - (a.current_value ?? 0)
  );
  const topN = 7;
  const top = sorted.slice(0, topN);
  const rest = sorted.slice(topN);
  const restVal = rest.reduce((s, x) => s + (x.current_value ?? 0), 0);
  const rows: SectorSlice[] = top.map((x) => ({
    sector: x.symbol,
    value: x.current_value ?? 0,
    pct: ((x.current_value ?? 0) / total) * 100,
  }));
  if (restVal > 0) {
    rows.push({
      sector: "Others",
      value: restVal,
      pct: (restVal / total) * 100,
    });
  }
  return rows;
}

type Props = {
  subId: string;
  summary: PortfolioSummary | undefined;
  /** Same account selection string used elsewhere on Portfolio (e.g. "all" or account name). */
  accounts?: string;
};

export function PortfolioReportPanels({ subId, summary, accounts = "all" }: Props) {
  const h = summary?.holdings ?? [];
  const s = summary;

  switch (subId) {
    case "summary":
    default:
      return (
        <div className="card w-full min-w-0 p-6 space-y-4">
          <h2 className="text-base font-semibold text-fg">Summary</h2>
          <p className="text-sm text-muted">
            Portfolio-level snapshot from your synced accounts and latest quotes
            (same engine as the KPI row above).
          </p>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
            <div className="rounded-lg border border-line bg-subtle/40 px-4 py-3">
              <dt className="text-muted text-xs uppercase tracking-wider">
                Current value
              </dt>
              <dd className="text-lg font-semibold text-fg mt-1">
                {fmtInr(s?.current_value)}
              </dd>
            </div>
            <div className="rounded-lg border border-line bg-subtle/40 px-4 py-3">
              <dt className="text-muted text-xs uppercase tracking-wider">
                Invested
              </dt>
              <dd className="text-lg font-semibold text-fg mt-1">
                {fmtInr(s?.invested)}
              </dd>
            </div>
            <div className="rounded-lg border border-line bg-subtle/40 px-4 py-3">
              <dt className="text-muted text-xs uppercase tracking-wider">
                Day P&amp;L
              </dt>
              <dd className={`text-lg font-semibold mt-1 ${signClass(s?.day_pnl)}`}>
                {fmtInr(s?.day_pnl)}{" "}
                <span className="text-sm font-normal text-muted">
                  ({fmtPct(s?.day_pnl_pct)})
                </span>
              </dd>
            </div>
            <div className="rounded-lg border border-line bg-subtle/40 px-4 py-3">
              <dt className="text-muted text-xs uppercase tracking-wider">
                Unrealized P&amp;L
              </dt>
              <dd className={`text-lg font-semibold mt-1 ${signClass(s?.total_pnl)}`}>
                {fmtInr(s?.total_pnl)}{" "}
                <span className="text-sm font-normal text-muted">
                  ({fmtPct(s?.total_pnl_pct)})
                </span>
              </dd>
            </div>
          </dl>
        </div>
      );

    case "realized-pnl":
      return <RealizedPnlReport accounts={accounts} />;

    case "tax-report":
      return <TaxReportPanel accounts={accounts} />;

    case "diversification": {
      const slices = stockDistributionSlices(h);
      return (
        <div className="space-y-6 print:space-y-4">
          <div className="card w-full min-w-0 p-4 overflow-hidden">
            <p className="text-xs text-muted mb-2">
              Stock weights = current value ÷ total portfolio value (held positions with
              a price).
            </p>
            {slices.length > 0 ? (
              <SectorDonut sectors={slices} title="Stock distribution" />
            ) : (
              <p className="text-sm text-muted py-8 text-center">
                No valued holdings — sync from Kite and refresh quotes.
              </p>
            )}
            <p className="text-xs text-muted mt-3 border-t border-line pt-3">
              <strong className="text-fg/90">Insight:</strong> consider capping any
              single name at a target weight (e.g. 10%) when rebalancing — same idea as
              allocation hints on professional portfolio reports.
            </p>
          </div>
        </div>
      );
    }

  }
}
