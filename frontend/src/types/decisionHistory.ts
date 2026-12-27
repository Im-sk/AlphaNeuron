/** §28 Decision History + §23 Thesis Change Log types. */

export interface ScoreChangeBlock {
  before: number | null;
  after: number | null;
  net: number | null;
}

export interface DecisionHistoryItem {
  id: number;
  symbol: string;
  account_scope: string;
  previous_state: string | null;
  new_state: string;
  timestamp: string | null;
  decision_date: string;
  trigger: string | null;
  reason: string | null;
  score_changes: {
    gv?: ScoreChangeBlock;
    mps?: ScoreChangeBlock;
    capital_allocation?: ScoreChangeBlock;
  };
  thesis_changes: string[];
  confidence: string | null;
  gv_before: number | null;
  gv_after: number | null;
  mps_before: number | null;
  mps_after: number | null;
  alloc_before: number | null;
  alloc_after: number | null;
  /** Set when scoring was recalibrated between the two readings, so GV/Cap are not comparable. */
  recalibrated_on?: string | null;
}

export interface DecisionHistoryListResponse {
  items: DecisionHistoryItem[];
  count: number;
}

export interface ThesisLogEntry {
  date: string;
  recalibrated_on?: string | null;
  timestamp: string | null;
  state: string;
  previous: string | null;
  changes: string[];
  mps: ScoreChangeBlock;
  growth_visibility: ScoreChangeBlock;
  capital_allocation: ScoreChangeBlock;
  trigger: string | null;
  reason: string | null;
  confidence: string | null;
}

export interface ThesisLogResponse {
  symbol: string;
  account_scope: string;
  entries: ThesisLogEntry[];
}
