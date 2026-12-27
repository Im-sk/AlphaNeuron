/** Canon library score — Phase 1 deterministic composite (§12.9). */

export type CanonConfidence = "High" | "Medium" | "Low";

export type CanonBand =
  | "Strong"
  | "Good"
  | "Mixed"
  | "Weak"
  | "Insufficient";

export interface CanonSubScore {
  key: string;
  label: string;
  framework: string;
  score: number | null;
  weight: number;
  evidence: Record<string, unknown>;
}

export interface CanonScoreRules {
  version: string;
  phase: number;
  weights: Record<string, number>;
  bands: Record<string, number>;
  thresholds: Record<string, number>;
  presets: string[];
  disclaimer?: string;
}

export interface CanonScoreResponse {
  symbol: string;
  overall: number | null;
  band: CanonBand;
  sub_scores: CanonSubScore[];
  presets: string[];
  data_gaps: string[];
  confidence: CanonConfidence;
  rules?: CanonScoreRules;
}

export interface CanonScoreListItem {
  symbol: string;
  overall: number | null;
  band: CanonBand;
  presets: string[];
  confidence: CanonConfidence;
  sub_scores: Array<{
    key?: string;
    score?: number | null;
    framework?: string;
  }>;
}

export interface CanonScoreListResponse {
  scope: "watchlist" | "holdings" | "all";
  preset: string | null;
  min_score: number | null;
  limit: number;
  count: number;
  total_scanned: number;
  items: CanonScoreListItem[];
  rules?: CanonScoreRules;
  data_gaps?: string[];
}
