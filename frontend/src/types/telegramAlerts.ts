export interface TelegramLastRun {
  at: string;
  sent: number;
  built: number;
  errors: number;
}

export interface TelegramStatus {
  configured: boolean;
  token_set: boolean;
  chat_id_set: boolean;
  enabled_flag: boolean;
  token_masked: string;
  chat_id_masked: string;
  app_url: string;
  max_messages_per_run: number;
  last_run: TelegramLastRun | null;
  dedupe_keys_tracked: number;
}

export interface TelegramScannerDigestResult {
  configured: boolean;
  dry_run: boolean;
  mode: "evening" | "morning";
  sent: boolean;
  messages: number;
  errors: string[];
  preview: string | null;
  format: "rich" | "markdown" | null;
  counts?: Record<string, number>;
  llm_summary: { enabled: boolean; used: boolean; error?: string };
}

export interface TelegramFilingsResult {
  sent: boolean;
  messages: number;
  filings?: number;
  error?: string;
  skipped?: string;
}

export interface TelegramFilingPreviewItem {
  id: number;
  symbol: string;
  in_holdings: boolean;
  filed_at: string | null;
  sent_at: string | null;
  category: string | null;
  headline: string;
  url: string | null;
  points: string[];
  short: string | null;
  verdict: string | null;
  big: boolean;
  day1_pct: number | null;
  week_pct: number | null;
}

export interface TelegramFilingsPreviewResult {
  pending_count: number;
  preview_messages: string[];
  items: TelegramFilingPreviewItem[];
}
