/** Turnaround / Re-rating detector types — GET /api/turnaround/scan|/{symbol} */

export type TurnaroundStage =
  | "No signal"
  | "Early turnaround"
  | "Confirming"
  | "Re-rating underway"
  | "Late / priced in";

export type TurnaroundConfidence = "High" | "Medium" | "Low";

export interface TurnaroundCriterionEvidence {
  [key: string]: number | string | boolean | null | undefined;
}

export interface TurnaroundTriggeredCriterion {
  key: string;
  label: string;
  category: string;
  evidence: TurnaroundCriterionEvidence;
}

export interface TurnaroundRiskFlag {
  key: string;
  label: string;
  evidence: TurnaroundCriterionEvidence;
}

export interface TurnaroundComponents {
  governance: number;
  financial_inflection: number;
  special_situation: number;
  valuation: number;
  business_relevance: number;
  momentum: number;
  risk_penalty: number;
}

export interface TurnaroundCandidate {
  symbol: string;
  stage: TurnaroundStage;
  score: number;
  confidence: TurnaroundConfidence;
  components: TurnaroundComponents;
  triggered_criteria: TurnaroundTriggeredCriterion[];
  risk_flags: TurnaroundRiskFlag[];
  missing_criteria: string[];
  sector: string | null;
  last_price: number | null;
  pe: number | null;
  pct_below_52w_high: number | null;
  rank_52w: number | null;
  phase_label: string | null;
  nms_band: string | null;
  egr_label: string | null;
  frgs: number | null;
  sales_growth_pct: number | null;
  profit_growth_pct: number | null;
  operating_margin_pct: number | null;
  debt_to_equity: number | null;
  fiscal_years: number[];
  /** Price gate (2026-12-21): stage before the gate, live price state, 3M chart. */
  fundamental_stage?: TurnaroundStage | null;
  price_state?: "Confirmed" | "Stabilising" | "Falling" | null;
  trend_3m?: number[];
  return_3m_pct?: number | null;
  return_1m_pct?: number | null;
}

export interface TurnaroundRules {
  weights: Record<string, number>;
  thresholds: Record<string, number>;
  stages: TurnaroundStage[];
  stage_logic: Record<string, string>;
  not_implementable: string[];
}

export interface TurnaroundScanResponse {
  params: {
    min_score: number;
    limit: number;
    symbols: string[] | null;
    universe?: string;
  };
  rules: TurnaroundRules;
  universe_count: number;
  candidate_count: number;
  returned: number;
  by_stage: Record<string, number>;
  candidates: TurnaroundCandidate[];
  meta: {
    computed_at: string;
    advisory_only: boolean;
    engine?: string;
    note?: string;
  };
}

export interface TurnaroundSymbolResponse {
  rules: TurnaroundRules;
  result: TurnaroundCandidate & {
    all_criteria?: Array<{
      key: string;
      label: string;
      triggered: boolean;
      category: string;
      weight_hint?: number;
      evidence: TurnaroundCriterionEvidence;
    }>;
  };
  meta: {
    computed_at: string;
    advisory_only: boolean;
    engine?: string;
  };
}

export interface TurnaroundScanQuery {
  min_score?: number;
  limit?: number;
  symbols?: string;
  include_no_signal?: boolean;
}
