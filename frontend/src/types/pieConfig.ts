/** PIE config + position-range types (§37). */

export type PositionRangeAction = "ACCUMULATE" | "HOLD" | "TRIM" | "REDUCE" | string;

export interface PositionRangeItem {
  symbol?: string;
  target_low_pct: number;
  target_high_pct: number;
  current_pct: number;
  action: PositionRangeAction;
  gap_pct: number;
  rationale: string;
  center_pct?: number;
  allocation_tier?: number;
  optimizer_recommendation?: string;
}

export interface PositionRangesResponse {
  account_scope: string;
  target_holdings: number;
  min_position_pct: number;
  max_position_pct: number;
  holdings_count: number;
  items: PositionRangeItem[];
  warnings?: string[];
  as_of?: string | null;
}

export interface PieConfigSourceStatus {
  path: string;
  exists: boolean;
  source: "defaults" | "file" | "defaults_invalid_file" | string;
  mtime: number | null;
}

export interface PieConfigResponse {
  config: Record<string, unknown>;
  source: PieConfigSourceStatus;
  validation_ok: boolean;
  validation_problems: string[];
}
