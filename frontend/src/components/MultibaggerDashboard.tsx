/**
 * 100X Multibagger Research — scanner + research CRM on Analyze page.
 */

import { useMemo, useState } from "react";
import clsx from "clsx";
import { SegmentedControl } from "@/components/SegmentedControl";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDownRight,
  ArrowUpRight,
  ChevronDown,
  ChevronUp,
  FlaskConical,
  Minus,
  Plus,
  RefreshCw,
} from "lucide-react";
import { InfoButton, InfoBands, InfoDivider, InfoSection } from "@/components/InfoButton";
import { api } from "@/api/client";
import type { MultibaggerGem, MultibaggerResearchEntry } from "@/types/api";
import { fmtNum, fmtPct } from "@/lib/format";
import { MultibaggerResearchCard } from "@/components/MultibaggerResearchCard";
import { MultibaggerScoreModal } from "@/components/MultibaggerScoreModal";
import { GlassModal } from "@/components/GlassModal";

type Tab = "scanner" | "research";

function tierBadge(tier: string) {
  const map: Record<string, string> = {
    A: "chip chip-pos",
    B: "chip chip-brand",
    C: "chip chip-warn",
    Reject: "chip chip-neutral",
  };
  return map[tier] ?? map.Reject;
}

function InstDelta({ change }: { change: number | null | undefined }) {
  if (change != null && change > 0.2) {
    return (
      <span className="inline-flex items-center justify-center gap-0.5 text-xs font-medium tabular-nums text-pos-strong dark:text-pos">
        <ArrowUpRight size={12} aria-hidden />
        <span>{Math.abs(change).toFixed(1)}</span>
      </span>
    );
  }
  if (change != null && change < -0.2) {
    return (
      <span className="inline-flex items-center justify-center gap-0.5 text-xs font-medium tabular-nums text-neg-strong dark:text-neg">
        <ArrowDownRight size={12} aria-hidden />
        <span>{Math.abs(change).toFixed(1)}</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center justify-center gap-0.5 text-xs font-medium tabular-nums text-muted">
      <Minus size={12} aria-hidden />
      {change != null ? <span>{Math.abs(change).toFixed(1)}</span> : null}
    </span>
  );
}

function ScannerRow({
  gem,
  onAdd,
  adding,
}: {
  gem: MultibaggerGem;
  onAdd: () => void;
  adding: boolean;
}) {
  return (
    <tr className="border-b border-line/60 last:border-b-0 tr-hover">
      <td className="sticky left-0 z-10 bg-table-sticky border-r border-line/60 py-2.5 px-3">
        <div className="font-semibold text-sm text-fg">{gem.symbol}</div>
        <div className="text-xs text-muted truncate max-w-[150px]">{gem.name}</div>
      </td>
      <td className="py-2.5 px-3 text-sm tabular-nums text-center text-fg">
        {gem.market_cap_crore != null ? `${fmtNum(gem.market_cap_crore, 0)}` : "—"}
      </td>
      <td className="py-2.5 px-3 text-sm tabular-nums text-center text-fg">
        {gem.sales_growth != null ? fmtPct(gem.sales_growth) : "—"}
      </td>
      <td className="py-2.5 px-3 text-sm tabular-nums text-center text-fg">
        {gem.roce != null ? fmtPct(gem.roce) : "—"}
      </td>
      <td className="py-2.5 px-3 text-sm tabular-nums text-center text-fg">
        {gem.roe != null ? fmtPct(gem.roe) : "—"}
      </td>
      {/* FII Δ — quarterly change in FII holding (percentage points) */}
      <td
        className="py-2.5 px-3 text-center"
        title={`FII: ${gem.fii_holding != null ? fmtPct(gem.fii_holding) : "—"} | Change: ${gem.fii_change != null ? `${gem.fii_change > 0 ? "+" : ""}${gem.fii_change.toFixed(2)}pp` : "—"}`}
      >
        <InstDelta change={gem.fii_change} />
      </td>
      {/* DII Δ */}
      <td
        className="py-2.5 px-3 text-center"
        title={`DII: ${gem.dii_holding != null ? fmtPct(gem.dii_holding) : "—"} | Change: ${gem.dii_change != null ? `${gem.dii_change > 0 ? "+" : ""}${gem.dii_change.toFixed(2)}pp` : "—"}`}
      >
        <InstDelta change={gem.dii_change} />
      </td>
      <td className="py-2.5 px-3 text-sm tabular-nums text-center font-semibold text-fg">
        {fmtNum(gem.multibagger_score, 0)}
      </td>
      <td className="py-2.5 px-3 text-sm tabular-nums text-center text-fg">
        {gem.nms_mb_score != null ? fmtNum(gem.nms_mb_score, 0) : "—"}
      </td>
      <td className="py-2.5 px-3 text-center">
        <span className={tierBadge(gem.tier)}>{gem.tier}</span>
      </td>
      <td className="py-2.5 px-3 text-center">
        {gem.in_research ? (
          <span className="chip chip-neutral">In list</span>
        ) : (
          <button
            type="button"
            disabled={adding}
            onClick={onAdd}
            className="btn-ghost btn-sm rounded-full text-brand hover:text-brand"
          >
            <Plus size={12} aria-hidden />
            Research
          </button>
        )}
      </td>
    </tr>
  );
}

export function MultibaggerDashboard({ alwaysOpen = false }: { alwaysOpen?: boolean }) {
  const [expanded, setExpanded] = useState(alwaysOpen);
  const [tab, setTab] = useState<Tab>("scanner");
  const [mcapMin, setMcapMin] = useState(500);
  const [mcapMax, setMcapMax] = useState(10000);
  const [minGrowth, setMinGrowth] = useState(10);
  const [minRoce, setMinRoce] = useState(0);
  const [minScore, setMinScore] = useState(0);
  const [fiiOnly, setFiiOnly] = useState(false);
  const [scoreModalEntry, setScoreModalEntry] = useState<MultibaggerResearchEntry | null>(null);
  const [notesEntry, setNotesEntry] = useState<MultibaggerResearchEntry | null>(null);
  const [notesText, setNotesText] = useState({ moat: "", risks: "", runway: "" });

  const qc = useQueryClient();

  const screenQ = useQuery({
    queryKey: ["multibagger-screen", mcapMin, mcapMax, minGrowth, minRoce, minScore, fiiOnly],
    queryFn: () =>
      api.multibaggerScreen({
        mcap_min: mcapMin,
        mcap_max: mcapMax,
        min_sales_growth: minGrowth,
        min_roce: minRoce,
        min_score: minScore,
        fii_buying_only: fiiOnly,
        limit: 50,
      }),
    enabled: expanded || alwaysOpen,
    staleTime: 5 * 60_000,    // 5 min — don't re-fetch on every tab switch
    gcTime: 30 * 60_000,      // keep in memory 30 min so re-opening tab is instant
    placeholderData: keepPreviousData,
  });

  const universeQ = useQuery({
    queryKey: ["multibagger-universe"],
    queryFn: () => api.multibaggerUniverseStatus(),
    enabled: expanded || alwaysOpen,
    staleTime: 120_000,
  });

  const [universeRefreshing, setUniverseRefreshing] = useState(false);
  const triggerUniverseRefresh = async () => {
    if (universeRefreshing) return;
    setUniverseRefreshing(true);
    try {
      await api.multibaggerUniverseRefresh();
      // Poll status every 30s while running — give user feedback
      setTimeout(() => {
        qc.invalidateQueries({ queryKey: ["multibagger-universe"] });
        setUniverseRefreshing(false);
      }, 3000);
    } catch {
      setUniverseRefreshing(false);
    }
  };

  const researchQ = useQuery({
    queryKey: ["multibagger-research"],
    queryFn: () => api.multibaggerResearchList(),
    enabled: expanded || alwaysOpen,
    staleTime: 30_000,
  });

  const addMut = useMutation({
    mutationFn: (gem: MultibaggerGem) =>
      api.multibaggerResearchAdd({
        symbol: gem.symbol,
        name: gem.name,
        sector: gem.sector ?? undefined,
        theme: gem.theme ?? undefined,
      }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["multibagger-research"] });
      await qc.invalidateQueries({ queryKey: ["multibagger-screen"] });
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => api.multibaggerResearchDelete(id),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["multibagger-research"] });
      await qc.invalidateQueries({ queryKey: ["multibagger-screen"] });
    },
  });

  const notesMut = useMutation({
    mutationFn: async () => {
      if (!notesEntry) return;
      return api.multibaggerResearchUpdate(notesEntry.id, {
        notes_moat: notesText.moat,
        notes_risks: notesText.risks,
        notes_industry_runway: notesText.runway,
      });
    },
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["multibagger-research"] });
      setNotesEntry(null);
    },
  });

  const researchList = researchQ.data ?? [];
  const gems = screenQ.data?.gems ?? [];

  const tierGroups = useMemo(() => {
    const g: Record<string, MultibaggerResearchEntry[]> = { A: [], B: [], C: [], Reject: [] };
    for (const r of researchList) {
      const t = ["A", "B", "C"].includes(r.tier) ? r.tier : "Reject";
      g[t]!.push(r);
    }
    return g;
  }, [researchList]);

  const infoButton = (
    <InfoButton width={360}>
      <InfoSection title="100X Multibagger Research">
        A two-step workflow: screen micro-cap NSE stocks by fundamental quality, then track shortlisted names with a research CRM. Built for identifying potential multibaggers before they're widely known.
      </InfoSection>
      <InfoDivider />
      <InfoSection title="Scanner tab">
        Filters NSE stocks by mcap range, sales CAGR, ROCE, ROE, FII buying, and minimum score. Shows Multibagger Score (0–100) + NMS-MB (Next Multibagger Score, new evolved weights). Add promising names to your Research list.
      </InfoSection>
      <InfoSection title="Research list tab">
        Your personal CRM for researched names. Track Tier A/B/C conviction, enter manual scores (order book, mgmt, capex, moat, industry), take quarterly score snapshots, and view score history chart over time.
      </InfoSection>
      <InfoDivider />
      <InfoBands
        title="Tier bands"
        bands={[
          { color: "green", range: "Tier A", label: "90–100 — portfolio candidate" },
          { color: "brand", range: "Tier B", label: "80–89 — watch closely" },
          { color: "amber", range: "Tier C", label: "70–79 — monitor" },
          { color: "red", range: "Reject", label: "<70 — revisit later" },
        ]}
      />
      <InfoDivider />
      <InfoSection title="Improving scores">
        Auto-computed pillars: revenue, earnings, margins, institutional, valuation. Manual pillars (default 5/10): order book, capex, management, moat, industry. Enter these in the Research card to get High confidence scores.
      </InfoSection>
    </InfoButton>
  );

  const universeControls = universeQ.data ? (
    <div className="flex flex-wrap items-center gap-2 shrink-0">
      <span
        className="chip chip-neutral tabular-nums"
        title={`Screened ${universeQ.data.fundamentals_count} of ~${universeQ.data.nse_universe_total} NSE symbols (${fmtNum(universeQ.data.coverage_pct, 1)}% fundamentals coverage) · ${universeQ.data.research_count} in research list`}
      >
        {universeQ.data.fundamentals_count}/{universeQ.data.nse_universe_total} NSE ·{" "}
        {fmtNum(universeQ.data.coverage_pct, 1)}%
      </span>
      <button
        type="button"
        onClick={triggerUniverseRefresh}
        disabled={universeRefreshing || universeQ.data.refresh_running}
        title="Refresh Yahoo fundamentals for all NSE symbols (~20 min background job). Expands scanner universe beyond current watchlist."
        className="btn-ghost btn-sm rounded-full"
      >
        <RefreshCw
          size={12}
          className={universeRefreshing || universeQ.data.refresh_running ? "animate-spin" : ""}
          aria-hidden
        />
        {universeRefreshing || universeQ.data.refresh_running ? "Refreshing…" : "Refresh"}
      </button>
    </div>
  ) : null;

  const isExpanded = alwaysOpen || expanded;

  return (
    <article
      className={
        alwaysOpen
          ? "card-data p-4 sm:p-5 flex flex-col gap-4 min-w-0"
          : "card flex flex-col min-w-0"
      }
    >
      {alwaysOpen ? (
        <header className="flex flex-wrap items-start justify-between gap-3 pb-3 border-b border-line">
          <div className="flex items-start gap-3 min-w-0">
            <div className="glass-well w-9 h-9 rounded-xl flex items-center justify-center text-fg shrink-0">
              <FlaskConical size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-fg tracking-tight">
                  Multibagger Screener &amp; Research
                </h2>
                {infoButton}
              </div>
              <p className="mt-0.5 text-xs text-muted leading-relaxed">
                Screen micro-cap NSE stocks by growth, quality, and institutional flow — then track shortlisted names quarterly.
              </p>
            </div>
          </div>
          {universeControls}
        </header>
      ) : (
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="flex w-full items-start justify-between gap-3 p-4 sm:p-5 text-left hover:bg-hover/30 transition-colors"
        >
          <div className="flex items-start gap-3 min-w-0">
            <div className="glass-well w-9 h-9 rounded-xl flex items-center justify-center text-fg shrink-0">
              <FlaskConical size={16} aria-hidden />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-fg font-semibold">Multibagger Screener &amp; Research</span>
                {infoButton}
              </div>
              <p className="mt-0.5 text-xs text-muted leading-relaxed max-w-2xl">
                Screen micro-cap NSE stocks by growth, quality, and valuation — then track shortlisted names quarterly.
              </p>
            </div>
          </div>
          {expanded ? (
            <ChevronUp size={16} className="text-muted shrink-0 mt-1" />
          ) : (
            <ChevronDown size={16} className="text-muted shrink-0 mt-1" />
          )}
        </button>
      )}

      {isExpanded ? (
        <div
          className={
            alwaysOpen
              ? "flex flex-col gap-4 min-w-0"
              : "border-t border-line p-4 sm:p-5 flex flex-col gap-4 min-w-0"
          }
        >
          {!alwaysOpen && universeQ.data ? (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs text-muted">
                Screened {universeQ.data.fundamentals_count} of ~{universeQ.data.nse_universe_total} NSE
                symbols ({fmtNum(universeQ.data.coverage_pct, 1)}% coverage) ·{" "}
                {universeQ.data.research_count} in research list
              </p>
              {universeControls}
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <SegmentedControl<"scanner" | "research">
              value={tab}
              onChange={setTab}
              size="sm"
              aria-label="Multibagger views"
              options={[
                { value: "scanner", label: "Scanner" },
                { value: "research", label: `Research list (${researchList.length})` },
              ]}
            />
            {tab === "scanner" && screenQ.isFetching ? (
              <span className="text-[11px] text-muted">Updating scan…</span>
            ) : null}
          </div>

          {tab === "scanner" ? (
            <>
              <div
                className="glass-well p-3.5 flex flex-wrap gap-3 items-end text-xs"
                onClick={(e) => e.stopPropagation()}
              >
                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-muted">Mcap min (Cr)</span>
                  <input
                    type="number"
                    value={mcapMin}
                    onChange={(e) => setMcapMin(Number(e.target.value))}
                    className="input-base h-9 w-24 rounded-xl px-3 py-0 text-xs tabular-nums"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-muted">Mcap max (Cr)</span>
                  <input
                    type="number"
                    value={mcapMax}
                    onChange={(e) => setMcapMax(Number(e.target.value))}
                    className="input-base h-9 w-24 rounded-xl px-3 py-0 text-xs tabular-nums"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-muted">Min sales CAGR %</span>
                  <input
                    type="number"
                    value={minGrowth}
                    onChange={(e) => setMinGrowth(Number(e.target.value))}
                    className="input-base h-9 w-20 rounded-xl px-3 py-0 text-xs tabular-nums"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-muted">Min ROCE %</span>
                  <input
                    type="number"
                    value={minRoce}
                    onChange={(e) => setMinRoce(Number(e.target.value))}
                    className="input-base h-9 w-20 rounded-xl px-3 py-0 text-xs tabular-nums"
                  />
                </label>
                <label className="flex flex-col gap-1">
                  <span className="text-[11px] text-muted">Min score</span>
                  <input
                    type="number"
                    value={minScore}
                    onChange={(e) => setMinScore(Number(e.target.value))}
                    className="input-base h-9 w-20 rounded-xl px-3 py-0 text-xs tabular-nums"
                  />
                </label>
                <button
                  type="button"
                  role="switch"
                  aria-checked={fiiOnly}
                  onClick={() => setFiiOnly((v) => !v)}
                  className={clsx(
                    "h-9 px-3.5 rounded-full text-xs font-medium transition-colors border inline-flex items-center gap-1.5",
                    fiiOnly
                      ? "bg-brand text-on-brand border-brand shadow-sm"
                      : "bg-card text-muted border-line hover:text-fg hover:bg-hover"
                  )}
                >
                  FII buying
                </button>
              </div>

              {screenQ.isLoading && !screenQ.data ? (
                <div className="text-sm text-muted py-8 text-center">Scanning…</div>
              ) : gems.length === 0 ? (
                <div className="glass-well text-sm text-muted py-8 px-4 text-center">
                  No matches in fundamentals DB for these filters. Coverage grows as more NSE symbols
                  are fetched — try widening market cap or lowering growth thresholds.
                </div>
              ) : (
                <div className="overflow-x-auto max-h-[520px] overflow-y-auto rounded-xl border border-line">
                  <table className="w-full text-sm min-w-[760px]">
                    <thead className="sticky top-0 z-20 bg-table-sticky shadow-sticky">
                      <tr className="text-[11px] uppercase tracking-wider text-muted border-b border-line">
                        <th className="sticky left-0 z-20 bg-table-sticky border-r border-line/60 py-2.5 px-3 text-left font-medium whitespace-nowrap">
                          Company
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          Mcap Cr
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          Sales CAGR
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          ROCE
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          ROE
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          <span className="inline-flex items-center gap-1">
                            FII Δ
                            <InfoButton width={280}>
                              <InfoSection title="FII Δ — Foreign Institutional Change">
                                Quarterly change in FII (Foreign Institutional Investor) holding, in percentage points vs previous quarter. Positive = accumulating, negative = reducing, flat = stable.
                              </InfoSection>
                              <InfoDivider />
                              <InfoBands
                                title="Direction guide"
                                bands={[
                                  { color: "green", range: "+0.2pp+", label: "FIIs increasing their stake" },
                                  { color: "muted", range: "±0.2pp", label: "No significant change" },
                                  { color: "red", range: "-0.2pp-", label: "FIIs reducing their stake" },
                                ]}
                              />
                              <InfoDivider />
                              <InfoSection title="Note">
                                Hover a row to see exact FII % holding and change. Data from latest quarterly filing.
                              </InfoSection>
                            </InfoButton>
                          </span>
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          <span className="inline-flex items-center gap-1">
                            DII Δ
                            <InfoButton width={280}>
                              <InfoSection title="DII Δ — Domestic Institutional Change">
                                Quarterly change in DII (Domestic Institutional Investor = Mutual Funds + Insurance + Banks) holding. Same direction logic as FII.
                              </InfoSection>
                              <InfoDivider />
                              <InfoSection title="Why it matters">
                                DII accumulation alongside FII = strong institutional conviction. DII buying when FII sells = domestic funds taking the other side (often a positive for mid/small caps).
                              </InfoSection>
                            </InfoButton>
                          </span>
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          <span className="inline-flex items-center gap-1">
                            Score
                            <InfoButton width={320}>
                              <InfoSection title="Multibagger Score (0–100)">
                                Legacy composite score using 10 business quality pillars. Higher = stronger multibagger characteristics.
                              </InfoSection>
                              <InfoDivider />
                              <InfoSection title="Auto-computed pillars">
                                Revenue scalability (12%), Earnings visibility (12%), Margins (10%), Institutional (8%), Valuation (10%).
                              </InfoSection>
                              <InfoSection title="Manual pillars (default 5/10 until you enter them)">
                                Management execution (12%), Order book (8%), Capex (8%), Moat (12%), Industry tailwind (8%).
                              </InfoSection>
                              <InfoDivider />
                              <InfoSection title="Improve scores">
                                Add a stock to Research list → enter manual scores → Score improves immediately.
                              </InfoSection>
                            </InfoButton>
                          </span>
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          <span className="inline-flex items-center gap-1">
                            NMS-MB
                            <InfoButton width={320}>
                              <InfoSection title="NMS-MB — Next Multibagger Score (0–100)">
                                Evolved version of the Multibagger Score with rebalanced weights + new Promoter Quality pillar. More emphasis on earnings visibility and order book strength.
                              </InfoSection>
                              <InfoDivider />
                              <InfoSection title="Key differences from Score">
                                Earnings visibility 18% (was 12%) · Order book 12% (was 8%) · Promoter quality 5% (new) · Valuation comfort 5% (was 10%). Less weight on valuation — multibagger hunt tolerates higher multiples.
                              </InfoSection>
                              <InfoDivider />
                              <InfoBands
                                title="Tier bands"
                                bands={[
                                  { color: "green", range: "90–100", label: "Tier A — portfolio candidate" },
                                  { color: "brand", range: "80–89", label: "Tier B — watch closely" },
                                  { color: "amber", range: "70–79", label: "Tier C — monitor" },
                                  { color: "red", range: "<70", label: "Reject — revisit later" },
                                ]}
                              />
                            </InfoButton>
                          </span>
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky">
                          <span className="inline-flex items-center gap-1">
                            Tier
                            <InfoButton width={300}>
                              <InfoSection title="Tier — Research conviction level">
                                Derived from the NMS-MB score. Guides how much research attention to give each name.
                              </InfoSection>
                              <InfoDivider />
                              <InfoBands
                                title="Tier guide"
                                bands={[
                                  { color: "green", range: "Tier A", label: "90–100 — Strong candidate for portfolio or deep research" },
                                  { color: "brand", range: "Tier B", label: "80–89 — Watch closely, track quarterly results" },
                                  { color: "amber", range: "Tier C", label: "70–79 — Monitor, lower priority" },
                                  { color: "red", range: "Reject", label: "<70 — Doesn't meet threshold, revisit later" },
                                ]}
                              />
                              <InfoDivider />
                              <InfoSection title="How to move a Reject to Tier B/A">
                                Add to Research list → enter manual scores (order book, mgmt, capex, moat, industry) → NMS-MB score rises → tier upgrades automatically.
                              </InfoSection>
                            </InfoButton>
                          </span>
                        </th>
                        <th className="py-2.5 px-3 text-center font-medium whitespace-nowrap bg-table-sticky" />
                      </tr>
                    </thead>
                    <tbody>
                      {gems.map((g) => (
                        <ScannerRow
                          key={g.symbol}
                          gem={g}
                          adding={addMut.isPending}
                          onAdd={() => addMut.mutate(g)}
                        />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : (
            <>
              {researchQ.isLoading ? (
                <div className="text-sm text-muted py-8 text-center">Loading research list…</div>
              ) : researchList.length === 0 ? (
                <div className="glass-well text-sm text-muted py-8 px-4 text-center flex flex-col items-center gap-2">
                  <Plus size={20} className="opacity-40" aria-hidden />
                  Add companies from the Scanner tab to build your multibagger research list.
                </div>
              ) : (
                <div className="space-y-6">
                  {(["A", "B", "C"] as const).map((tier) =>
                    tierGroups[tier]!.length > 0 ? (
                      <section key={tier}>
                        <h3 className="kpi-label font-semibold mb-2.5">
                          Tier {tier}
                          {tier === "A"
                            ? " · Portfolio candidates (90–100)"
                            : tier === "B"
                            ? " · Watch closely (80–89)"
                            : " · Monitor (70–79)"}
                        </h3>
                        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                          {tierGroups[tier]!.map((entry) => (
                            <ResearchCardWithHistory
                              key={entry.id}
                              entry={entry}
                              onUpdateQuarter={() => setScoreModalEntry(entry)}
                              onEdit={() => {
                                setNotesEntry(entry);
                                setNotesText({
                                  moat: entry.notes_moat ?? "",
                                  risks: entry.notes_risks ?? "",
                                  runway: entry.notes_industry_runway ?? "",
                                });
                              }}
                              onDelete={() => {
                                if (confirm(`Remove ${entry.symbol} from research?`)) {
                                  deleteMut.mutate(entry.id);
                                }
                              }}
                            />
                          ))}
                        </div>
                      </section>
                    ) : null
                  )}
                  {tierGroups.Reject!.length > 0 ? (
                    <section>
                      <h3 className="kpi-label font-semibold mb-2.5">
                        Below 70 · Reject / revisit
                      </h3>
                      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                        {tierGroups.Reject!.map((entry) => (
                          <ResearchCardWithHistory
                            key={entry.id}
                            entry={entry}
                            onUpdateQuarter={() => setScoreModalEntry(entry)}
                            onEdit={() => {
                              setNotesEntry(entry);
                              setNotesText({
                                moat: entry.notes_moat ?? "",
                                risks: entry.notes_risks ?? "",
                                runway: entry.notes_industry_runway ?? "",
                              });
                            }}
                            onDelete={() => {
                              if (confirm(`Remove ${entry.symbol} from research?`)) {
                                deleteMut.mutate(entry.id);
                              }
                            }}
                          />
                        ))}
                      </div>
                    </section>
                  ) : null}
                </div>
              )}
            </>
          )}
        </div>
      ) : null}

      <MultibaggerScoreModal
        entry={scoreModalEntry}
        open={scoreModalEntry != null}
        onClose={() => setScoreModalEntry(null)}
      />

      <GlassModal
        open={notesEntry != null}
        onClose={() => setNotesEntry(null)}
        panelClassName="max-w-lg p-6"
      >
        {notesEntry ? (
          <>
            <h3 className="font-semibold text-fg mb-3">Research notes · {notesEntry.symbol}</h3>
            <div className="space-y-3 text-sm">
              <label className="block">
                <span className="kpi-label">Competitive moat</span>
                <textarea
                  className="input-base mt-1 w-full min-h-[72px]"
                  value={notesText.moat}
                  onChange={(e) => setNotesText((t) => ({ ...t, moat: e.target.value }))}
                />
              </label>
              <label className="block">
                <span className="kpi-label">Industry runway (5–10y)</span>
                <textarea
                  className="input-base mt-1 w-full min-h-[72px]"
                  value={notesText.runway}
                  onChange={(e) => setNotesText((t) => ({ ...t, runway: e.target.value }))}
                />
              </label>
              <label className="block">
                <span className="kpi-label">Risk factors</span>
                <textarea
                  className="input-base mt-1 w-full min-h-[72px]"
                  value={notesText.risks}
                  onChange={(e) => setNotesText((t) => ({ ...t, risks: e.target.value }))}
                />
              </label>
            </div>
            <div className="flex justify-end gap-2 mt-4">
              <button
                type="button"
                className="btn-ghost btn-sm rounded-full"
                onClick={() => setNotesEntry(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn-primary btn-sm rounded-full"
                disabled={notesMut.isPending}
                onClick={() => notesMut.mutate()}
              >
                Save
              </button>
            </div>
          </>
        ) : null}
      </GlassModal>
    </article>
  );
}

function ResearchCardWithHistory({
  entry,
  onUpdateQuarter,
  onEdit,
  onDelete,
}: {
  entry: MultibaggerResearchEntry;
  onUpdateQuarter: () => void;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const historyQ = useQuery({
    queryKey: ["multibagger-history", entry.id],
    queryFn: () => api.multibaggerHistory(entry.id),
    staleTime: 60_000,
  });

  return (
    <MultibaggerResearchCard
      entry={entry}
      history={historyQ.data}
      showHistory={(historyQ.data?.length ?? 0) >= 2}
      onUpdateQuarter={onUpdateQuarter}
      onEdit={onEdit}
      onDelete={onDelete}
    />
  );
}
