/** KPI basket-level fundamental aggregates (A4). */

export type AggregateMethod = "harmonic" | "arithmetic" | "median";

export interface Coverage {
  used: number;
  total: number;
  pct: number | null;
}

export interface AggregateMetric {
  value: number | null;
  coverage: Coverage;
  method: AggregateMethod | string;
  note?: string;
  excluded_negative?: number;
}

export type BasketAggregateMetricKey =
  | "pe"
  | "roe"
  | "roce"
  | "operating_margin"
  | "net_margin"
  | "sales_growth"
  | "profit_growth"
  | "debt_to_equity"
  | "piotroski";

export interface SectorConcentration {
  top_sector: string | null;
  top_sector_share: number | null;
  hhi: number | null;
  coverage: Coverage;
  breakdown: Array<{ sector: string; count: number; share: number }>;
}

export interface BasketOverlap {
  count: number;
  symbols: string[];
  holding_universe: number;
  accounts?: string;
}

export interface BasketAggregate {
  basket_id: string;
  top_n: number;
  members: string[];
  member_count: number;
  member_resolution: string;
  member_as_of: string | null;
  weighting: string;
  metrics: Record<BasketAggregateMetricKey, AggregateMetric>;
  sector_concentration: SectorConcentration;
  overlap: BasketOverlap;
  sources: { unified: number; fundamentals: number; missing: number };
  data_gaps: string[];
  as_of: string | null;
  methodology?: Record<string, string>;
}

export interface BasketAggregatesResponse {
  top_n: number;
  accounts: string;
  baskets: BasketAggregate[];
  as_of: string | null;
}

export type KpiBasketAggregateId = "momentum" | "trend" | "fundamental";
