/** D3 — Score explainability response types. */

export type ScoreExplainType =
  | "growth_visibility"
  | "mps"
  | "nms"
  | "conviction"
  | "capital_allocation"
  | "fundamental_score"
  | "momentum_score"
  | string;

export type ConfidenceLevel = "High" | "Medium" | "Low" | string;
export type FreshnessStatus = "fresh" | "aging" | "stale" | string;

export interface ScoreExplainPillar {
  name: string;
  key?: string;
  score: number | null;
  max: number;
  note?: string | null;
}

export interface ScoreExplainWhatChangedItem {
  label: string;
  delta: number;
}

export interface ScoreExplainWhatChanged {
  items: ScoreExplainWhatChangedItem[];
  net: number;
  since_date: string | null;
  prior_score: number | null;
}

export interface ScoreExplainConfidence {
  level: ConfidenceLevel;
  reason: string;
}

export interface ScoreExplainFreshness {
  status: FreshnessStatus;
  days: number | null;
}

export interface ScoreExplainPayload {
  symbol: string;
  score_type: ScoreExplainType;
  score: number | null;
  confidence: ScoreExplainConfidence;
  data_updated_at: string | null;
  freshness: ScoreExplainFreshness;
  pillars: ScoreExplainPillar[];
  what_changed: ScoreExplainWhatChanged | null;
  data_gaps: string[];
}

export interface ScoreExplainAllResponse {
  symbol: string;
  available: ScoreExplainType[];
  scores: Record<string, ScoreExplainPayload>;
  data_gaps?: string[];
}
