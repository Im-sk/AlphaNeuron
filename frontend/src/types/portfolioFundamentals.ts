/** Portfolio Fundamentals §12.12d — value-weighted holding fundamentals. */

export type FundamentalsMethod = "harmonic" | "arithmetic";

export interface WeightedMetric {
  value: number | null;
  coverage_pct: number | null;
  method: FundamentalsMethod;
  note?: string;
}

export type FundamentalsMetricKey =
  | "pe"
  | "roe"
  | "roce"
  | "operating_margin"
  | "net_profit_margin"
  | "debt_to_equity"
  | "sales_growth"
  | "profit_growth";

export interface HoldingFundamentalsRow {
  symbol: string;
  sector: string | null;
  quantity: number;
  last_price: number | null;
  price_source: string | null;
  current_value: number;
  weight_pct: number | null;
  pe: number | null;
  roe: number | null;
  roce: number | null;
  operating_margin: number | null;
  net_profit_margin: number | null;
  debt_to_equity: number | null;
  sales_growth: number | null;
  profit_growth: number | null;
  eps: number | null;
  data_source: string | null;
  fundamentals_source: string | null;
  fundamentals_updated_at: string | null;
  flags: string[];
}

export interface ContributorRow {
  symbol: string;
  value: number | null;
  weight_pct: number | null;
  contribution: number | null;
  earnings_yield?: number;
  excluded?: boolean;
  reason?: string;
}

export interface ContributorsBlock {
  top: ContributorRow[];
  bottom: ContributorRow[];
}

export interface SectorFundamentalsSlice {
  sector: string;
  value: number;
  weight_pct: number;
  weighted: Record<FundamentalsMetricKey, WeightedMetric>;
}

export interface PortfolioFundamentalsFlags {
  negative_earnings: string[];
  missing_price: string[];
  missing_fundamentals: string[];
}

export interface PortfolioFundamentalsFreshness {
  oldest_fundamentals_at: string | null;
  newest_fundamentals_at: string | null;
  stale_symbols: string[];
  stale_threshold_days: number;
}

export interface PortfolioFundamentalsResponse {
  accounts: number[];
  accounts_param: string;
  total_value: number;
  as_of: string;
  methodology: {
    pe: string;
    others: string;
    weights: string;
    units: string;
    data_source: string;
  };
  weighted: Record<FundamentalsMetricKey, WeightedMetric>;
  holdings: HoldingFundamentalsRow[];
  contributors: Partial<Record<FundamentalsMetricKey, ContributorsBlock>>;
  sectors: SectorFundamentalsSlice[];
  flags: PortfolioFundamentalsFlags;
  freshness: PortfolioFundamentalsFreshness;
}
