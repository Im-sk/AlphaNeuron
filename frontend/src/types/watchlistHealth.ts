/** Watchlist Health Score types (PROJECT.md §15 #1). */

export type WatchlistHealthScope = "watchlist" | "holdings" | "all";

export type WatchlistHealthLetterBand = "A" | "B" | "C" | "D" | "F";

export interface WatchlistHealthSubScore {
  score: number;
  reasons: string[];
  bullish_share?: number | null;
  bearish_share?: number | null;
  mean_momentum_score?: number | null;
  pct_fresh?: number | null;
  pct_aging?: number | null;
  pct_stale?: number | null;
  pct_missing?: number | null;
  stdev?: number | null;
  high_conviction_share?: number | null;
  low_confidence_share?: number | null;
  pct_complete?: number | null;
  [key: string]: unknown;
}

export interface WatchlistHealthDragSymbol {
  symbol: string;
  drag_penalty: number;
  why: string[];
  classification?: string | null;
  momentum_score?: number | null;
  conviction_proxy?: number | null;
}

export interface WatchlistHealthMethodology {
  weights: {
    signal_quality: number;
    data_freshness: number;
    conviction_spread: number;
    data_completeness: number;
  };
  freshness_hours: {
    fresh_max: Record<string, number>;
    aging_max: Record<string, number>;
  };
  high_conviction_threshold: number;
  completeness_keys: string[];
  letter_bands: { min: number; band: string }[];
  project_ref?: string;
  [key: string]: unknown;
}

export interface WatchlistHealthResponse {
  overall_score: number;
  letter_band: WatchlistHealthLetterBand | string;
  scope: WatchlistHealthScope | string;
  list_id: number | null;
  list: { list_id: number; list_name: string } | null;
  n_symbols: number;
  symbols: string[];
  sub_scores: {
    signal_quality: WatchlistHealthSubScore;
    data_freshness: WatchlistHealthSubScore;
    conviction_spread: WatchlistHealthSubScore;
    data_completeness: WatchlistHealthSubScore;
  };
  drag_symbols: WatchlistHealthDragSymbol[];
  methodology: WatchlistHealthMethodology;
  data_gaps: string[];
  computed_at: string;
}
