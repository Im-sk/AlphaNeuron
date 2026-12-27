/**
 * D13 — Stock deep dive types (own module; does not edit types/api.ts).
 */

export interface StockUnifiedSnapshot {
  symbol: string;
  last_price: number | null;
  previous_close: number | null;
  day_change_pct: number | null;
  price_source: string | null;
  pe: number | null;
  peg: number | null;
  roe: number | null;
  roce: number | null;
  beta: number | null;
  eps: number | null;
  book_value: number | null;
  market_cap: number | null;
  debt_to_equity: number | null;
  operating_margin: number | null;
  net_profit_margin: number | null;
  sales_growth: number | null;
  profit_growth: number | null;
  sector: string | null;
  fundamentals_source: string | null;
  momentum_score: number | null;
  trend_score: number | null;
  fundamental_score: number | null;
  return_1m: number | null;
  return_3m: number | null;
  return_6m: number | null;
  return_1y: number | null;
  relative_volume: number | null;
  rank_52w: number | null;
  ema_alignment: number | null;
  nms: number | null;
  nms_band: string | null;
  egr_ratio: number | null;
  egr_label: string | null;
  frgs: number | null;
  phase_label: string | null;
  risk_label: string | null;
  promoter_holding: number | null;
  fii_holding: number | null;
  dii_holding: number | null;
  fii_change: number | null;
  dii_change: number | null;
  institutional_score: number | null;
  growth_visibility: number | null;
  mps: number | null;
  nms_mb_score: number | null;
  conviction_score: number | null;
  price_updated_at: string | null;
  fundamentals_updated_at: string | null;
  scores_updated_at: string | null;
  snapshot_built_at: string;
}

/** Backend returns this (HTTP 200) when no unified row exists. */
export interface StockUnifiedError {
  error: string;
}

export type StockUnifiedResponse = StockUnifiedSnapshot | StockUnifiedError;

export function isStockUnifiedError(
  r: StockUnifiedResponse
): r is StockUnifiedError {
  if (r == null || typeof r !== "object") return false;
  if (!("error" in r) || typeof (r as StockUnifiedError).error !== "string") {
    return false;
  }
  const sym = (r as { symbol?: unknown }).symbol;
  return typeof sym !== "string" || sym.length === 0;
}

export interface ScoreHistoryPoint {
  date: string;
  growth_visibility?: number | null;
  mps?: number | null;
  nms_mb_score?: number | null;
  capital_allocation_score?: number | null;
  confidence?: number | null;
}

export interface FinancialDelta {
  revenue_pct: number | null;
  operating_profit_pct: number | null;
  net_profit_pct: number | null;
  debt_pct: number | null;
}

export interface FinancialPeriodRow {
  period_key: string;
  label: string;
  fiscal_year: number | null;
  revenue_cr: number | null;
  operating_profit_cr: number | null;
  net_profit_cr: number | null;
  debt_cr: number | null;
  opm_pct: number | null;
  npm_pct: number | null;
  eps: number | null;
  yoy: FinancialDelta | null;
  qoq: FinancialDelta | null;
}

export interface StockFinancialsResponse {
  symbol: string;
  currency: string;
  unit: string;
  yearly: FinancialPeriodRow[];
  quarterly: FinancialPeriodRow[];
  source: string;
}

export type DeepDiveChartRange = "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y";
