/** Signal change alert types (Lane F2). */

export type SignalAlertType =
  | "momentum_cross"
  | "classification_flip"
  | "phase_flip"
  | "score_jump"
  | "state_transition";

export type SignalAlertSeverity = "info" | "warn" | "high";

export interface SignalAlert {
  id: number;
  symbol: string;
  alert_type: SignalAlertType | string;
  severity: SignalAlertSeverity | string;
  title: string;
  detail: Record<string, unknown> | string | null;
  created_at: string | null;
  read_at: string | null;
  dedupe_key: string;
}

export interface SignalAlertListResponse {
  items: SignalAlert[];
  count: number;
}

export interface SignalAlertUnreadCountResponse {
  count: number;
}

export interface SignalAlertScanResponse {
  dry_run: boolean;
  since_hours: number;
  created?: number;
  skipped?: number;
  errors?: number;
  candidates?: number;
  would_create?: number;
  alerts?: Array<{
    symbol: string;
    alert_type: string;
    severity: string;
    title: string;
    detail: Record<string, unknown>;
    dedupe_key: string;
  }>;
  error?: string;
}

export interface SignalAlertMarkReadResponse {
  updated: number;
}
