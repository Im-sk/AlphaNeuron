/** Trend Template scanner — types for GET /api/trend-template/scan */

export type TrendTemplateMode = "template" | "near-high" | "ema";
export type TrendTemplateScope = "watchlist" | "all";

export type TrendStageLabel =
  | "Stage 2 (template met)"
  | "Near-template (6-7/8)"
  | "Not in template";

export type ProximityBucket =
  | "new_52w_high"
  | "within_2pct"
  | "within_5pct"
  | "within_25pct"
  | "beyond_25pct";

export type EmaState =
  | "aligned_bull"
  | "partial_bull"
  | "mixed"
  | "bearish"
  | "insufficient";

export type CriterionKey =
  | "price_above_150_and_200"
  | "sma150_above_sma200"
  | "sma200_rising_1m"
  | "sma50_above_150_and_200"
  | "price_above_sma50"
  | "price_30pct_above_52w_low"
  | "within_25pct_of_52w_high"
  | "rs_rank_ge_70";

export interface CriterionDetail {
  pass: boolean;
  value: Record<string, unknown> | null;
}

export interface TrendTemplateResult {
  symbol: string;
  as_of: string | null;
  close: number | null;
  criteria_passed: number;
  criteria_total: number;
  criteria: Record<CriterionKey, CriterionDetail>;
  stage: TrendStageLabel;
  proximity_bucket: ProximityBucket | null;
  pct_of_high: number | null;
  pct_below_high: number | null;
  days_since_high: number | null;
  high_52w: number | null;
  low_52w: number | null;
  ema_state: EmaState;
  ema20: number | null;
  ema50: number | null;
  ema100: number | null;
  ema200: number | null;
  relvol: number | null;
  volume_up_day_ratio: number | null;
  sma50: number | null;
  sma150: number | null;
  sma200: number | null;
  bars: number;
}

export interface TrendTemplateScanResponse {
  mode: TrendTemplateMode;
  scope: TrendTemplateScope;
  min_criteria: number;
  limit: number;
  universe_count: number;
  evaluated: number;
  skipped_short_history: number;
  match_count: number;
  returned: number;
  by_stage: Record<string, number>;
  by_proximity_bucket: Record<string, number>;
  by_ema_state: Record<string, number>;
  results: TrendTemplateResult[];
  rules: Record<string, unknown>;
  meta: {
    computed_at: string;
    elapsed_ms: number;
    advisory_only: boolean;
    source: string;
    note?: string;
  };
}

export interface TrendTemplateScanQuery {
  mode?: TrendTemplateMode;
  min_criteria?: number;
  limit?: number;
  scope?: TrendTemplateScope;
}
