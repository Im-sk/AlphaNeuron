/** Portfolio alerts — allocation / P&L / trade-plan (compute-on-request). */

export type PortfolioAlertSeverity = "info" | "warn" | "high";

export type PortfolioAlertType =
  | "allocation_over_max"
  | "allocation_under_min"
  | "allocation_above_target"
  | "allocation_below_target"
  | "top_n_concentration"
  | "sector_concentration"
  | "drawdown_from_cost"
  | "day_move_holding"
  | "portfolio_day_pnl"
  | "trailing_stop_52w"
  | "trade_plan_stop"
  | "trade_plan_target"
  | string;

export interface PortfolioAlert {
  type: PortfolioAlertType;
  severity: PortfolioAlertSeverity | string;
  symbol: string;
  title: string;
  detail: string;
  values: Record<string, unknown>;
  suggested_note: string;
}

export interface PortfolioAlertsRules {
  min_position_pct: number;
  max_position_pct: number;
  range_tolerance_pct: number;
  top_n_concentration: number;
  top_n_weight_pct: number;
  sector_concentration_pct: number;
  drawdown_levels_pct: number[];
  day_move_holding_pct: number;
  portfolio_day_pnl_pct: number;
  trailing_stop_below_52w_pct: number;
  trade_plan_near_pct: number;
  ohlcv_lookback_days: number;
  [key: string]: unknown;
}

export interface PortfolioAlertsResponse {
  accounts: string;
  min_severity: string;
  count: number;
  alerts: PortfolioAlert[];
  counts_by_type: Record<string, number>;
  counts_by_severity: Record<string, number>;
  rules: PortfolioAlertsRules | Record<string, unknown>;
  data_gaps: string[];
  holdings_count: number;
  as_of: string | null;
  error?: string;
}

export interface PortfolioAlertsQuery {
  accounts?: string;
  min_severity?: PortfolioAlertSeverity | string;
  range_tolerance_pct?: number;
  top_n_concentration?: number;
  top_n_weight_pct?: number;
  sector_concentration_pct?: number;
  day_move_holding_pct?: number;
  portfolio_day_pnl_pct?: number;
  trailing_stop_below_52w_pct?: number;
  trade_plan_near_pct?: number;
}
