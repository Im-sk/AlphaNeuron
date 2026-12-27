/** IPO U-Turn Strategy Scanner — types for GET /api/ipo-uturn/scan */

export type IpoUturnStage =
  | "Correcting"
  | "Turning"
  | "U-turn confirmed"
  | "Broken (>15%)";

export interface IpoUturnCandidate {
  symbol: string;
  company_name: string | null;
  listing_date: string;
  days_since_listing: number;
  issue_price: number | null;
  ath: number | null;
  ath_date: string | null;
  max_drawdown_from_ath_pct: number | null;
  current_drawdown_pct: number | null;
  last_close: number | null;
  stage: IpoUturnStage;
  ema5_rising: boolean;
  uturn_confirmed: boolean;
  volume_confirmed: boolean | null;
  volume_ratio: number | null;
  delivery_confirmed: boolean | null;
  delivery_ratio: number | null;
  bars: number;
  confidence: number;
  data_gaps: string[];
}

export interface IpoUturnScanParams {
  lookback_days: number;
  min_corr: number;
  max_corr: number;
  limit: number;
  uturn_lookback: number;
  ath_dip_ratio: number;
  ath_reclaim_ratio: number;
}

export interface IpoUturnScanResponse {
  params: IpoUturnScanParams;
  universe_count: number;
  candidate_count: number;
  returned: number;
  by_stage: Record<string, number>;
  skipped_no_history: number;
  skipped_no_stage: number;
  candidates: IpoUturnCandidate[];
  meta: {
    computed_at: string;
    advisory_only: boolean;
    note?: string;
  };
}

export interface IpoUturnScanQuery {
  min_corr?: number;
  max_corr?: number;
  limit?: number;
  lookback_days?: number;
  uturn_lookback?: number;
}
