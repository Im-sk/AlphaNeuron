/** Sector rotation dashboard types (deterministic; no AI narrative). */

export type RotationQuadrant =
  | "Leading"
  | "Weakening"
  | "Lagging"
  | "Improving";

export interface SectorRotationBreadth {
  pct_above_dma20: number | null;
  pct_above_dma50: number | null;
  pct_positive: number | null;
}

export interface SectorRotationWindowMetrics {
  equal_weight_return: number | null;
  median_return: number | null;
  nifty_return: number | null;
  rs: number | null;
  rs_prev: number | null;
  rank: number | null;
  rank_prev: number | null;
  /** Positive = improved rank (moved up). */
  rank_change: number | null;
  n_members_returning: number;
  breadth: SectorRotationBreadth;
}

export interface SectorRotationRow {
  sector: string;
  member_count: number;
  members: string[];
  thin_coverage: boolean;
  windows: Record<string, SectorRotationWindowMetrics>;
  rs_level: number | null;
  rs_change: number | null;
  quadrant: RotationQuadrant | null;
  primary_window: number;
  sector_index_symbol?: string | null;
  sector_index_return?: number | null;
}

export interface SectorRotationThinSector {
  sector: string;
  member_count: number;
  members: string[];
  reason: string;
}

export interface SectorRotationCoverage {
  ohlcv_symbols: number;
  with_sector: number;
  coverage_pct: number;
  sector_source_counts?: {
    stock_unified_snapshot?: number;
    price_cache?: number;
  };
}

export interface SectorRotationResponse {
  as_of: string | null;
  windows: number[];
  primary_window: number;
  sectors: SectorRotationRow[];
  thin_sectors: SectorRotationThinSector[];
  coverage: SectorRotationCoverage;
  methodology: Record<string, unknown>;
  data_gaps: string[];
  meta: {
    computed_at: string;
    nifty_symbol: string;
    nifty_tip: string | null;
    calendar_sessions?: number;
    eligible_sectors?: number;
    ai_narrative: boolean;
  };
}

export interface SectorRotationSeriesPoint {
  date: string;
  rs: number | null;
  sector_eq_return: number | null;
  nifty_return: number | null;
  sector_index: number | null;
  nifty_index: number | null;
  relative_ratio: number | null;
}

export interface SectorRotationSeriesResponse {
  sector: string;
  days: number;
  window: number;
  as_of?: string;
  points: SectorRotationSeriesPoint[];
  member_count: number;
  members: string[];
  thin_coverage?: boolean;
  coverage: SectorRotationCoverage;
  methodology: Record<string, unknown>;
  data_gaps: string[];
  meta: Record<string, unknown>;
}
