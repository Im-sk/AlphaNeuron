/**
 * D11 — 5/10y bear/base/bull growth scenarios card.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchGrowthScenarios } from "@/api/scenariosApi";
import type { GrowthScenarioPoint } from "@/types/scenarios";
import { InfoButton, InfoDivider, InfoRow, InfoSection } from "@/components/InfoButton";

function fmt(n: number | null | undefined, d = 1): string {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toFixed(d);
}

const SCENARIO_LABELS: Record<"bear" | "base" | "bull", string> = {
  bear: "Bear",
  base: "Base",
  bull: "Bull",
};

function ScenarioRow({ label, points }: { label: string; points: GrowthScenarioPoint[] }) {
  const by = Object.fromEntries(points.map((p) => [p.scenario, p]));
  const order = ["bear", "base", "bull"] as const;
  return (
    <div className="space-y-1.5">
      <div className="text-[11px] font-medium text-muted uppercase tracking-wider">{label}</div>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
        {order.map((scen) => {
          const p = by[scen];
          const up = p?.upside_pct;
          const tone =
            up == null
              ? "text-muted"
              : up >= 0
              ? "text-pos-strong dark:text-pos"
              : "text-neg-strong dark:text-neg";
          return (
            <div key={scen} className="glass-well p-3 flex flex-col gap-0.5">
              <div className="text-[11px] font-medium uppercase tracking-wider text-muted">
                {SCENARIO_LABELS[scen]}
              </div>
              <div className="text-base font-semibold text-fg tabular-nums">
                ₹{fmt(p?.price_implied, 0)}
              </div>
              <div className={`text-xs font-medium tabular-nums ${tone}`}>
                {up == null
                  ? "—"
                  : `${up >= 0 ? "+" : ""}${fmt(up, 0)}%${
                      p?.annualized_return_pct != null
                        ? ` (${fmt(p.annualized_return_pct, 1)}%/yr)`
                        : ""
                    }`}
              </div>
              <div className="mt-1 text-[11px] text-muted tabular-nums">
                EPS {fmt(p?.eps, 1)} · PE {fmt(p?.terminal_pe, 0)}
              </div>
              {p?.market_implied_eps_cagr != null && scen === "base" && (
                <div className="text-[11px] text-muted tabular-nums">
                  Price implies {fmt(p.market_implied_eps_cagr, 1)}% EPS CAGR
                </div>
              )}
              <div className="text-[11px] text-muted tabular-nums">
                Rev idx {fmt(p?.revenue_index, 0)}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function GrowthScenariosCard({ symbol }: { symbol: string }) {
  const q = useQuery({
    queryKey: ["growth-scenarios", symbol],
    queryFn: () => fetchGrowthScenarios(symbol),
    enabled: Boolean(symbol?.trim()),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  if (!symbol?.trim()) return null;

  if (q.isLoading) {
    return (
      <section className="card p-4 sm:p-5 h-full flex flex-col gap-3.5">
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Growth Scenarios</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol} · 5y / 10y</span>
        </div>
        <p className="text-xs text-muted">Loading…</p>
      </section>
    );
  }

  if (q.isError || !q.data) {
    return (
      <section className="card p-4 sm:p-5 h-full flex flex-col gap-3.5">
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Growth Scenarios</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol} · 5y / 10y</span>
        </div>
        <p className="text-xs text-neg-strong dark:text-neg">
          {q.error instanceof Error ? q.error.message : "Unavailable"}
        </p>
      </section>
    );
  }

  const data = q.data;
  const cur = data.current;
  const gaps = data.data_gaps ?? [];

  return (
    <section
      className={
        "card p-4 sm:p-5 h-full flex flex-col gap-3.5 transition-opacity" +
        (q.isPlaceholderData ? " opacity-60" : "")
      }
    >
      <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
        <div className="flex items-center gap-1.5">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Growth Scenarios</h3>
          <InfoButton width={340}>
            <InfoSection title="Realistic 3-Pillar Forward Earnings Model">
              Blends sell-side analyst consensus (with a 15% optimism haircut), Damodaran sustainable reinvestment growth (ROE × Retention), trailing growth, and a 12% long-run base rate — then fades growth linearly over 10 years.
            </InfoSection>
            {cur ? (
              <>
                <InfoDivider />
                <div className="space-y-1">
                  <InfoRow
                    label="Analyst consensus"
                    value={cur.consensus_eps_growth != null ? `${fmt(cur.consensus_eps_growth, 1)}% (×0.85 haircut)` : "No coverage (fallback)"}
                  />
                  <InfoRow
                    label="ROE × Retention"
                    value={cur.sustainable_growth != null ? `${fmt(cur.sustainable_growth, 1)}%` : "—"}
                  />
                  <InfoRow
                    label="Blended Fwd g"
                    value={cur.forward_eps_cagr != null ? `${fmt(cur.forward_eps_cagr, 1)}% starting CAGR` : "—"}
                  />
                  <InfoRow
                    label="Terminal PE basis"
                    value={cur.forward_pe != null ? `Forward PE (${fmt(cur.forward_pe, 1)}×)` : `Trailing PE (${fmt(cur.pe, 0)}×)`}
                  />
                </div>
              </>
            ) : null}
          </InfoButton>
        </div>
        <span className="text-[11px] text-muted tabular-nums shrink-0">{data.symbol} · 5y / 10y</span>
      </div>

      {cur && (
        <div className="glass-well px-3 py-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {cur.forward_eps_cagr != null && (
            <span className="text-muted">
              Fwd g <strong className="font-semibold text-brand tabular-nums">{fmt(cur.forward_eps_cagr, 1)}%</strong>
            </span>
          )}
          {cur.forward_eps != null && (
            <span className="text-muted">
              Fwd EPS <strong className="font-medium text-fg tabular-nums">{fmt(cur.forward_eps, 1)}</strong>
            </span>
          )}
          {cur.forward_pe != null && (
            <span className="text-muted">
              Fwd PE <strong className="font-medium text-fg tabular-nums">{fmt(cur.forward_pe, 0)}</strong>
            </span>
          )}
          <span className="text-muted">
            SG <strong className="font-medium text-fg tabular-nums">{fmt(cur.sales_growth, 0)}%</strong>
          </span>
          <span className="text-muted">
            PG <strong className="font-medium text-fg tabular-nums">{fmt(cur.profit_growth, 0)}%</strong>
          </span>
          <span className="text-muted">
            EPS <strong className="font-medium text-fg tabular-nums">{fmt(cur.eps, 1)}</strong>
          </span>
          <span className="text-muted">
            PE <strong className="font-medium text-fg tabular-nums">{fmt(cur.pe, 0)}</strong>
          </span>
          <span className="text-muted">
            ROE <strong className="font-medium text-fg tabular-nums">{fmt(cur.roe, 0)}%</strong>
          </span>
          {cur.growth_visibility != null && (
            <span className="text-muted">
              GV <strong className="font-medium text-fg tabular-nums">{fmt(cur.growth_visibility, 0)}</strong>
            </span>
          )}
        </div>
      )}

      <div className="flex-1 flex flex-col justify-between gap-3.5">
        <ScenarioRow label="5 years" points={data.horizons["5y"] ?? []} />
        <ScenarioRow label="10 years" points={data.horizons["10y"] ?? []} />
      </div>

      {gaps.length > 0 && (
        <p className="pt-2.5 border-t border-line text-[11px] text-muted">
          Data gaps: {gaps.slice(0, 4).join(", ")}
          {gaps.length > 4 ? ` +${gaps.length - 4}` : ""}
        </p>
      )}
    </section>
  );
}
