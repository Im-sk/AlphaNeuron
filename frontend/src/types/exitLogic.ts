/** Exit Logic / thesis-break framework (§21) response types. */

export type ExitState = "Healthy" | "Watch" | "Approaching Exit" | string;

export type ExitSignalSeverity = "high" | "medium" | "low" | string;

export interface ExitSignal {
  name: string;
  severity: ExitSignalSeverity;
  structural: boolean;
  evidence: Record<string, unknown>;
  why: string;
}

export interface ExitSignalsRequired {
  rule: string;
  triggered_count: number;
  structural_count: number;
  note?: string | null;
}

export interface ExitLogicRules {
  never_exit_on_one_quarter: boolean;
  states: Record<string, string>;
  signals_required: Record<string, unknown>;
  structural_signals: string[];
  thresholds: Record<string, unknown>;
  display: string;
}

export interface ExitLogicHolding {
  symbol: string;
  exit_state: ExitState;
  signals_triggered: ExitSignal[];
  signals_required: ExitSignalsRequired;
  signals_unavailable: string[];
  why_text: string;
  confidence: number;
  data_gaps: string[];
  rules?: ExitLogicRules;
  as_of?: string;
}

export interface ExitLogicPortfolioResponse {
  account_scope: string;
  holdings_count: number;
  items: ExitLogicHolding[];
  rules: ExitLogicRules;
  data_gaps: string[];
  as_of: string;
}
