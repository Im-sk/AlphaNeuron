/** 'Stocks like this' peer comparison types (PROJECT.md §15 #8). */

export type SimilarStocksScope = "watchlist" | "all";

export type SignalScopeLabel = "sector-wide" | "stock-specific" | "unknown";

export interface SimilarFeatureChip {
  feature: string;
  query_value: number | null;
  peer_value: number | null;
  delta: number | null;
  abs_z_delta: number | null;
}

export interface SimilarStockPeer {
  symbol: string;
  similarity: number;
  cosine?: number;
  sector: string | null;
  phase_label: string | null;
  momentum_classification: string | null;
  market_cap_band: string | null;
  same_sector: boolean;
  same_phase: boolean;
  feature_overlap: number;
  similar_features: SimilarFeatureChip[];
  different_features: SimilarFeatureChip[];
}

export interface SimilarStocksSignalScope {
  label: SignalScopeLabel;
  query_sector: string | null;
  query_classification: string | null;
  same_sector_peer_count: number;
  same_classification_count: number;
  share: number | null;
  threshold: number;
  min_peers: number;
  note?: string;
}

export interface SimilarStocksQueryMeta {
  sector: string | null;
  phase_label: string | null;
  momentum_classification: string | null;
  market_cap_band: string | null;
  feature_count: number;
}

export interface SimilarStocksResponse {
  symbol: string;
  scope: SimilarStocksScope | string;
  n: number;
  query?: SimilarStocksQueryMeta;
  peers: SimilarStockPeer[];
  signal_scope: SimilarStocksSignalScope;
  methodology: {
    weights: Record<string, number>;
    standardization: string;
    distance: string;
    sector_match_bonus: number;
    phase_match_bonus: number;
    min_feature_overlap: number;
    similarity_scale: string;
    deterministic: boolean;
    no_ai: boolean;
    [key: string]: unknown;
  };
  data_gaps: string[];
  meta: {
    candidate_count: number;
    compared_count: number;
    computed_at: string;
  };
}
