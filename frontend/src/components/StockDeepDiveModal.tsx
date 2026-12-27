/**
 * D13 — Full Stock Deep Dive Modal (Zerodha/Tijori-inspired Tabbed Architecture).
 *
 * 4 top-level tabs with dynamic proportional space distribution:
 *   1. Overview       — Fundamentals, 52W Range, AlphaNeuron KPIs, 1M–5Y Price Chart, Sector Rank & Scenarios
 *   2. Financials     — Directly shows Yearly & Quarterly Results (bar chart + YoY/QoQ table) + Quality Scores
 *   3. Shareholding   — Dedicated top-level QoQ & YoY Shareholding Pattern + ownership bar + NSE/BSE Filings
 *   4. Signals & Peers — Canon Library, Similar Peers (clickable), Earnings Thesis, Signal Timeline, History & Lifecycle
 */

import { useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft, X } from "lucide-react";
import { GlassModal } from "@/components/GlassModal";
import { SegmentedControl, type SegmentedOption } from "@/components/SegmentedControl";
import { SimilarStocksPanel } from "@/components/SimilarStocksPanel";
import { CanonScoreCard } from "@/components/CanonScoreCard";
import EarningsThesisTracker from "@/components/EarningsThesisTracker";
import {
  DeepDiveHeader,
  LifecycleSection,
  ScoreHistorySection,
  SignalTimelineSection,
  WhatsChangedSection,
} from "@/components/StockDeepDiveSections";
import { StockDeepDiveOverview } from "@/components/StockDeepDiveOverview";
import { StockDeepDiveFinancials } from "@/components/StockDeepDiveFinancials";
import { StockDeepDiveShareholding } from "@/components/StockDeepDiveShareholding";
import {
  fetchStockMomentum,
  fetchStockScoreHistory,
  fetchStockUnified,
  fetchStockWhatsChanged,
} from "@/api/stockDeepDiveApi";
import {
  isStockUnifiedError,
  type StockUnifiedSnapshot,
} from "@/types/stockDeepDive";

const WHATS_CHANGED_DAYS = 180;

export type DeepDiveTab = "overview" | "financials" | "shareholding" | "signals";

const TABS: SegmentedOption<DeepDiveTab>[] = [
  { value: "overview", label: "Overview" },
  { value: "financials", label: "Financials" },
  { value: "shareholding", label: "Shareholding" },
  { value: "signals", label: "Signals & Peers" },
];

export type StockDeepDiveModalProps = {
  symbol: string;
  open: boolean;
  onClose: () => void;
  /** Optional initial tab when launching from contextual cards (e.g. "financials" from After results). */
  initialTab?: DeepDiveTab;
};

export function StockDeepDiveModal({
  symbol,
  open,
  onClose,
  initialTab = "overview",
}: StockDeepDiveModalProps) {
  const rootSym = symbol.trim().toUpperCase();
  const [activeSym, setActiveSym] = useState(rootSym);
  const [activeTab, setActiveTab] = useState<DeepDiveTab>(initialTab);

  useEffect(() => {
    setActiveSym(rootSym);
    if (open) setActiveTab(initialTab);
  }, [rootSym, open, initialTab]);

  const sym = activeSym || rootSym;
  const enabled = open && Boolean(sym);

  const unifiedQ = useQuery({
    queryKey: ["stock-deep-dive", "unified", sym],
    queryFn: () => fetchStockUnified(sym),
    enabled,
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    placeholderData: keepPreviousData,
  });

  const momentumQ = useQuery({
    queryKey: ["stock-deep-dive", "momentum", sym],
    queryFn: () => fetchStockMomentum(sym),
    enabled,
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    placeholderData: keepPreviousData,
  });

  const changesQ = useQuery({
    queryKey: ["stock-deep-dive", "changes", sym, WHATS_CHANGED_DAYS],
    queryFn: () => fetchStockWhatsChanged(sym, WHATS_CHANGED_DAYS),
    enabled: enabled && activeTab === "signals",
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    placeholderData: keepPreviousData,
  });

  const historyQ = useQuery({
    queryKey: ["stock-deep-dive", "score-history", sym],
    queryFn: () => fetchStockScoreHistory(sym, "all"),
    enabled: enabled && activeTab === "signals",
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    placeholderData: keepPreviousData,
  });

  const unifiedRaw = unifiedQ.data;
  const snap: StockUnifiedSnapshot | null =
    unifiedRaw && !isStockUnifiedError(unifiedRaw) ? unifiedRaw : null;
  const unifiedErrorMsg =
    unifiedQ.isError
      ? unifiedQ.error instanceof Error
        ? unifiedQ.error.message
        : "Failed to load unified snapshot"
      : unifiedRaw && isStockUnifiedError(unifiedRaw)
        ? unifiedRaw.error
        : null;

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      labelledBy="stock-deep-dive-title"
      panelClassName="max-w-5xl p-5 sm:p-6"
    >
      <button
        type="button"
        onClick={onClose}
        className="absolute top-3 right-3 sm:top-4 sm:right-4 z-10 p-1.5 rounded-xl inline-flex items-center justify-center min-h-[44px] min-w-[44px] sm:min-h-0 sm:min-w-0 text-muted hover:text-fg glass-control transition-colors"
        aria-label="Close"
      >
        <X size={16} />
      </button>

      <div className="space-y-4 min-w-0">
        {/* Peer navigation breadcrumb when user clicked a peer from Similar Peers */}
        {rootSym && sym !== rootSym ? (
          <button
            type="button"
            onClick={() => setActiveSym(rootSym)}
            className="btn-ghost btn-sm rounded-full text-xs inline-flex items-center gap-1.5"
          >
            <ArrowLeft size={13} aria-hidden />
            <span>Back to {rootSym}</span>
          </button>
        ) : null}

        <div className="pr-10 sm:pr-10">
          <DeepDiveHeader
            symbol={sym || symbol}
            snap={snap}
            isLoading={unifiedQ.isLoading && !snap}
            isPlaceholder={unifiedQ.isPlaceholderData}
            errorMessage={unifiedErrorMsg}
          />
        </div>

        {/* Apple Liquid Glass gliding tab bar — dynamically distributes across all active tabs */}
        <SegmentedControl
          value={activeTab}
          onChange={setActiveTab}
          options={TABS}
          size="sm"
          fullWidth
          aria-label="Stock deep dive sections"
        />

        {/* Active Tab Panel */}
        <div key={`${sym}-${activeTab}`} className="glass-tab-enter min-w-0">
          {sym && activeTab === "overview" ? (
            <StockDeepDiveOverview
              symbol={sym}
              snap={snap}
              metric={momentumQ.data ?? null}
            />
          ) : null}

          {sym && activeTab === "financials" ? (
            <StockDeepDiveFinancials symbol={sym} />
          ) : null}

          {sym && activeTab === "shareholding" ? (
            <StockDeepDiveShareholding symbol={sym} />
          ) : null}

          {sym && activeTab === "signals" ? (
            <div className="space-y-4">
              <SimilarStocksPanel
                symbol={sym}
                onSelectSymbol={(peer) => {
                  setActiveSym(peer.trim().toUpperCase());
                  setActiveTab("overview");
                }}
              />
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 items-stretch [&>*]:min-w-0">
                <CanonScoreCard symbol={sym} />
                <SignalTimelineSection symbol={sym} days={180} />
              </div>
              <EarningsThesisTracker symbol={sym} />
              <WhatsChangedSection
                items={changesQ.data?.items ?? []}
                days={WHATS_CHANGED_DAYS}
                isLoading={changesQ.isLoading}
                isError={changesQ.isError}
                errorMessage={
                  changesQ.error instanceof Error ? changesQ.error.message : undefined
                }
                isPlaceholder={changesQ.isPlaceholderData}
              />
              <ScoreHistorySection
                points={historyQ.data ?? []}
                isLoading={historyQ.isLoading}
                isError={historyQ.isError}
                errorMessage={
                  historyQ.error instanceof Error ? historyQ.error.message : undefined
                }
                isPlaceholder={historyQ.isPlaceholderData}
              />
              <LifecycleSection
                metric={momentumQ.data ?? null}
                isLoading={momentumQ.isLoading}
                isError={momentumQ.isError}
                errorMessage={
                  momentumQ.error instanceof Error ? momentumQ.error.message : undefined
                }
                isPlaceholder={momentumQ.isPlaceholderData}
              />
            </div>
          ) : null}
        </div>
      </div>
    </GlassModal>
  );
}
