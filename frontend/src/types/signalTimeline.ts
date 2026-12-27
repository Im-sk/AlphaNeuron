/** Signal timeline + daily momentum delta types. */

export interface SignalTimelinePoint {
  date: string;
  momentum_score: number | null;
  raw_score?: number | null;
  penalty_total?: number | null;
  classification: string | null;
  trend_score?: number | null;
}

export interface SignalFlipMarker {
  date: string;
  from: string;
  to: string;
  momentum_score?: number | null;
}

export interface SignalHistoryEvent {
  date: string;
  signal_name: string;
  signal_value: string | null;
  explanation?: string | null;
  confidence_score?: number | null;
}

export interface SignalTimelineResponse {
  symbol: string;
  days: number;
  points: SignalTimelinePoint[];
  flips: SignalFlipMarker[];
  signal_events: SignalHistoryEvent[];
  meta: {
    point_count: number;
    flip_count: number;
    raw_history_rows: number;
    signal_history_rows: number;
    trend_score_available: boolean;
    note?: string;
  };
}

export type DailyDeltaScope = "watchlist" | "holdings" | "all";

export interface DailyDeltaItem {
  symbol: string;
  date: string;
  prev_date: string;
  momentum_before: number | null;
  momentum_after: number | null;
  delta: number | null;
  classification_before: string | null;
  classification_after: string | null;
  flipped: boolean;
}

export interface DailyDeltaResponse {
  scope: DailyDeltaScope;
  min_abs: number;
  items: DailyDeltaItem[];
  symbols_without_history: string[];
  count: number;
  meta: {
    symbols_requested: number;
    symbols_with_pair?: number;
  };
}
