/** Piotroski F-Score / Altman Z / EV/EBITDA quality scores. */

export type AltmanZone = "Safe" | "Grey" | "Distress";
export type QualityConfidence = "High" | "Medium" | "Low";

export interface PiotroskiTests {
  roa_positive: boolean | null;
  ocf_positive: boolean | null;
  roa_increasing: boolean | null;
  accruals_quality: boolean | null;
  leverage_decreasing: boolean | null;
  current_ratio_increasing: boolean | null;
  no_dilution: boolean | null;
  gross_margin_increasing: boolean | null;
  asset_turnover_increasing: boolean | null;
}

export interface PiotroskiBlock {
  score: number | null;
  max_score: number;
  tests: PiotroskiTests;
  tests_evaluable: number;
  labels: Record<string, string>;
}

export interface AltmanBlock {
  z: number | null;
  zone: AltmanZone | null;
  variant: string;
  components: Record<string, number | null>;
  fiscal_year: number | null;
  data_gaps: string[];
  zones: { safe_gt: number; grey_from: number; distress_lt: number };
}

export interface FinancialExclusion {
  excluded: boolean;
  reason: string;
  sector?: string | null;
  industry?: string | null;
  altman_note?: string;
}

export interface QualityScoresResponse {
  symbol: string;
  piotroski: PiotroskiBlock;
  altman: AltmanBlock | null;
  ev_ebitda: number | null;
  confidence: QualityConfidence;
  data_gaps: string[];
  fiscal_years_used: number[];
  fiscal_years_available?: number[];
  sector?: string | null;
  industry?: string | null;
  financial_exclusion?: FinancialExclusion | null;
}

export interface QualityScoresBatchResponse {
  symbols: string[];
  results: QualityScoresResponse[];
  count: number;
}

export interface QualityIngestResponse {
  status: string;
  running?: boolean;
  message?: string;
  max_symbols?: number;
  symbols_count?: number;
  success_count?: number;
  fail_count?: number;
  elapsed_s?: number;
  [key: string]: unknown;
}
