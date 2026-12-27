/** D11 growth scenarios + A3 sector ranking response types. */

export interface GrowthScenarioPoint {
  scenario: "bear" | "base" | "bull" | string;
  years: number;
  revenue_cagr: number | null;
  eps_cagr: number | null;
  revenue_index: number | null;
  eps: number | null;
  terminal_pe: number | null;
  price_implied: number | null;
  upside_pct: number | null;
  annualized_return_pct?: number | null;
  market_implied_eps_cagr?: number | null;
}

export interface GrowthScenariosCurrent {
  sales_growth: number | null;
  profit_growth: number | null;
  eps: number | null;
  forward_eps?: number | null;
  pe: number | null;
  forward_pe?: number | null;
  roe: number | null;
  last_price: number | null;
  growth_visibility: number | null;
  forward_eps_cagr?: number | null;
  consensus_eps_growth?: number | null;
  sustainable_growth?: number | null;
  forward_source?: string | null;
}

export interface GrowthScenariosAssumptions {
  revenue_index_today: number;
  sales_growth_clamp_pct: number[];
  profit_growth_clamp_pct: number[];
  bull_cagr_cap: number;
  scenario_multipliers: Record<string, number>;
  gv_modulation: {
    high_threshold: number;
    low_threshold: number;
    applied_growth_visibility: number | null;
  };
  pe_mode: string;
  pe_factors: Record<string, number> | null;
  pe_defaults: Record<string, number> | null;
  formula: Record<string, string>;
  inputs_used: Record<string, unknown>;
}

export interface GrowthScenariosResponse {
  symbol: string;
  current: GrowthScenariosCurrent | null;
  horizons: Record<string, GrowthScenarioPoint[]>;
  scenarios: Record<string, Record<string, GrowthScenarioPoint>>;
  assumptions: GrowthScenariosAssumptions | Record<string, unknown>;
  data_gaps: string[];
}

export interface SectorMetricRank {
  value: number | null;
  percentile: number | null;
  rank: number | null;
  n: number;
  /** The real figures behind the part, in words. */
  detail?: string;
}

export interface SectorCompositeRank {
  percentile: number | null;
  rank: number | null;
  n: number;
  metrics_used: string[];
  weight?: number;
  band?: "top" | "middle" | "bottom" | null;
  too_few?: boolean;
}

export interface SectorValuation {
  pe: number | null;
  sector_pe: number | null;
  label: "expensive" | "cheap" | "in_line" | null;
}

export interface SectorForward {
  growth_visibility: number | null;
  mps: number | null;
  /** Share of the growth-visibility inputs that has data. */
  inputs_pct: number;
  research_entered: boolean;
}

export interface SectorRankingItem {
  symbol: string;
  sector: string | null;
  peer_count: number;
  metrics: Record<string, SectorMetricRank>;
  composite: SectorCompositeRank;
  valuation: SectorValuation;
  forward: SectorForward;
  data_gaps: string[];
}

export interface SectorRankingListResponse {
  count: number;
  items: SectorRankingItem[];
  assumptions: Record<string, unknown>;
  data_gaps: string[];
}

export interface SectorRankingSymbolResponse {
  symbol: string;
  ranking: SectorRankingItem | null;
  assumptions: Record<string, unknown>;
  data_gaps: string[];
}
