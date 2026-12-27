/**
 * PROJECT.md §15 #8 — "Stocks like this" peer comparison panel.
 */

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchSimilarStocks } from "@/api/similarStocksApi";
import { ScoreRing } from "@/components/ui";
import type {
  SimilarFeatureChip,
  SimilarStockPeer,
  SignalScopeLabel,
} from "@/types/similarStocks";

const FEATURE_LABELS: Record<string, string> = {
  momentum_score: "Mom",
  trend_score: "Trend",
  fundamental_score: "Fund",
  growth_visibility: "GV",
  mps: "MPS",
  nms: "NMS",
  frgs: "FRGS",
  egr_ratio: "EGR",
  pe: "PE",
  roe: "ROE",
  sales_growth: "SG",
  profit_growth: "PG",
  rank_1m: "R1m",
  rank_3m: "R3m",
  rank_6m: "R6m",
  rank_1y: "R1y",
  rank_52w: "R52w",
  rank_ema: "R-EMA",
  market_cap_band: "Cap",
};

function featLabel(f: string): string {
  return FEATURE_LABELS[f] ?? f;
}

function scopeBadge(label: SignalScopeLabel): { text: string; className: string } {
  if (label === "sector-wide") {
    return {
      text: "Sector-wide signal",
      className: "chip chip-warn",
    };
  }
  if (label === "stock-specific") {
    return {
      text: "Stock-specific signal",
      className: "chip chip-brand",
    };
  }
  return {
    text: "Signal scope unclear",
    className: "chip chip-neutral",
  };
}

function ChipRow({ chips, tone }: { chips: SimilarFeatureChip[]; tone: "pos" | "muted" }) {
  if (!chips.length) return null;
  const cls = tone === "pos" ? "chip chip-pos" : "chip chip-neutral";
  return (
    <div className="flex flex-wrap gap-1 pt-0.5">
      {chips.slice(0, 3).map((c) => (
        <span
          key={c.feature}
          className={`${cls} !px-1.5 !py-0 !text-[10px] tabular-nums`}
          title={`${c.feature}: ${c.query_value ?? "—"} → ${c.peer_value ?? "—"}`}
        >
          {featLabel(c.feature)}
        </span>
      ))}
    </div>
  );
}

function PeerCard({
  peer,
  onSelect,
}: {
  peer: SimilarStockPeer;
  onSelect?: (symbol: string) => void;
}) {
  const interactive = Boolean(onSelect);
  return (
    <li
      className={
        "glass-well p-3 flex flex-col gap-2 transition-colors" +
        (interactive
          ? " cursor-pointer hover:border-line-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
          : "")
      }
      onClick={interactive ? () => onSelect?.(peer.symbol) : undefined}
      onKeyDown={
        interactive
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onSelect?.(peer.symbol);
              }
            }
          : undefined
      }
      role={interactive ? "button" : undefined}
      tabIndex={interactive ? 0 : undefined}
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <ScoreRing
          value={peer.similarity}
          max={100}
          size={40}
          strokeWidth={3.8}
          displayValue={peer.similarity.toFixed(0)}
          tone="brand"
          ariaLabel={`${peer.symbol} similarity ${peer.similarity.toFixed(0)}`}
        />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="text-xs font-semibold text-fg tabular-nums truncate">
              {peer.symbol}
            </span>
            {peer.same_sector && (
              <span className="chip chip-pos !px-1.5 !py-0 !text-[10px] shrink-0">
                same sector
              </span>
            )}
          </div>
          {peer.sector && (
            <div className="text-[11px] text-muted truncate mt-0.5">
              {peer.sector}
            </div>
          )}
        </div>
      </div>

      {(peer.phase_label || peer.momentum_classification) && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted">
          {peer.phase_label && <span>{peer.phase_label}</span>}
          {peer.phase_label && peer.momentum_classification && (
            <span aria-hidden="true">·</span>
          )}
          {peer.momentum_classification && (
            <span>{peer.momentum_classification}</span>
          )}
        </div>
      )}

      <div className="mt-auto">
        <ChipRow chips={peer.similar_features} tone="pos" />
      </div>
    </li>
  );
}

export function SimilarStocksPanel({
  symbol,
  onSelectSymbol,
  scope = "all",
  n = 5,
}: {
  symbol: string;
  onSelectSymbol?: (symbol: string) => void;
  scope?: "watchlist" | "all";
  n?: number;
}) {
  const q = useQuery({
    queryKey: ["similar-stocks", symbol, scope, n],
    queryFn: () => fetchSimilarStocks(symbol, { n, scope }),
    enabled: Boolean(symbol?.trim()),
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });

  if (!symbol?.trim()) return null;

  if (q.isLoading) {
    return (
      <section className="card p-4 sm:p-5 space-y-3.5">
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Similar Peers</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol} · top {n}</span>
        </div>
        <p className="text-xs text-muted">Loading…</p>
      </section>
    );
  }

  if (q.isError || !q.data) {
    return (
      <section className="card p-4 sm:p-5 space-y-3.5">
        <div className="flex items-baseline justify-between gap-2 pb-3 border-b border-line">
          <h3 className="text-sm font-semibold text-fg tracking-tight">Similar Peers</h3>
          <span className="text-[11px] text-muted tabular-nums shrink-0">{symbol} · top {n}</span>
        </div>
        <p className="text-xs text-neg-strong dark:text-neg">
          {q.error instanceof Error ? q.error.message : "Unavailable"}
        </p>
      </section>
    );
  }

  const data = q.data;
  const gaps = data.data_gaps ?? [];
  const badge = scopeBadge(data.signal_scope?.label ?? "unknown");
  const peers = data.peers ?? [];

  return (
    <section
      className={
        "card p-4 sm:p-5 space-y-3.5 transition-opacity" +
        (q.isPlaceholderData ? " opacity-60" : "")
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-line">
        <h3 className="text-sm font-semibold text-fg tracking-tight">Similar Peers</h3>
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <span
            className={badge.className}
            title={
              data.signal_scope?.share != null
                ? `${((data.signal_scope.share ?? 0) * 100).toFixed(0)}% of same-sector peers share ${data.signal_scope.query_classification ?? "class"}`
                : data.signal_scope?.note
            }
          >
            {badge.text}
          </span>
          <span className="text-[11px] text-muted tabular-nums">
            {data.symbol} · top {data.n}
          </span>
        </div>
      </div>

      {(data.query?.sector || data.query?.momentum_classification) && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted">
          {data.query?.sector && <span>{data.query.sector}</span>}
          {data.query?.sector && data.query?.momentum_classification && (
            <span aria-hidden="true">·</span>
          )}
          {data.query?.momentum_classification && (
            <span>{data.query.momentum_classification}</span>
          )}
        </div>
      )}

      {peers.length === 0 ? (
        <p className="text-xs text-muted">No similar peers in scope.</p>
      ) : (
        <ul className="grid gap-2.5 [grid-template-columns:repeat(auto-fit,minmax(min(100%,205px),1fr))]">
          {peers.map((p) => (
            <PeerCard key={p.symbol} peer={p} onSelect={onSelectSymbol} />
          ))}
        </ul>
      )}

      {gaps.length > 0 && (
        <p className="pt-2.5 border-t border-line text-[11px] text-muted">
          Data gaps: {gaps.slice(0, 3).join(", ")}
          {gaps.length > 3 ? ` +${gaps.length - 3}` : ""}
        </p>
      )}
    </section>
  );
}
