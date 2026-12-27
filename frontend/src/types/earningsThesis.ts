export type ThesisColor = "green" | "yellow" | "red" | "unknown";
export type ThesisStatus = "intact" | "watch" | "at_risk" | "unknown" | "none";

export interface ThesisMetricRule {
  label: string;
  unit: string;
  direction: "higher" | "lower";
  tol_kind: "pp" | "abs" | "rel";
  green_tol: number;
  yellow_band: number;
  derivable: boolean;
}

export interface ThesisRules {
  statuses: string[];
  metrics: Record<string, ThesisMetricRule>;
  periods: string;
  grading: string;
  stale_days: { manual: number; snapshot: number };
  rollup: Record<string, string>;
  price_overlay: string;
}

export interface ThesisActual {
  value: number | null;
  basis: string | null;
  asof: string | null;
  confidence: "high" | "low" | null;
  stale: boolean;
  note: string | null;
}

export interface GuidanceItemEval {
  id: number;
  symbol: string;
  metric: string;
  period: string;
  target_value: number;
  target_high: number | null;
  weight: number;
  miss_band: number | null;
  source_note: string | null;
  source_date: string | null;
  thesis_note: string | null;
  actual_value: number | null;
  actual_asof: string | null;
  actual_note: string | null;
  label?: string;
  unit?: string;
  direction?: "higher" | "lower";
  status: ThesisColor;
  reason: string;
  shortfall?: number | null;
  gap?: number | null;
  exceeds_range?: boolean;
  actual?: ThesisActual | null;
  period_end?: string;
}

export interface ThesisRollup {
  thesis_status: ThesisStatus;
  color: ThesisColor | "none";
  counts: Record<ThesisColor, number>;
  coverage: number;
  red_share: number;
  yellow_share: number;
  reasons: string[];
}

export interface PriceStructure {
  available: boolean;
  last_close: number | null;
  last_date: string | null;
  dma_50: number | null;
  dma_200: number | null;
  above_50: boolean | null;
  above_200: boolean | null;
  pct_vs_200: number | null;
  high_52w: number | null;
  pct_from_52w_high: number | null;
  stale: boolean;
  bars: number;
}

export interface ThesisCompany {
  symbol: string;
  items: GuidanceItemEval[];
  rollup: ThesisRollup;
  thesis_note: string | null;
  latest_quarter: string | null;
  price_structure: PriceStructure | null;
  rules: ThesisRules;
}

export interface ThesisOverviewRow {
  symbol: string;
  held: boolean;
  item_count: number;
  thesis_status: ThesisStatus;
  color: ThesisColor | "none";
  counts: Record<ThesisColor, number>;
  coverage: number;
  above_200: boolean | null;
  above_50: boolean | null;
  pct_from_52w_high: number | null;
}

export interface ThesisOverview {
  accounts: string;
  companies: ThesisOverviewRow[];
  rules: ThesisRules;
}

export interface GuidanceInput {
  metric: string;
  period: string;
  target_value: number;
  target_high?: number | null;
  weight?: number;
  miss_band?: number | null;
  source_note?: string | null;
  source_date?: string | null;
  thesis_note?: string | null;
}
