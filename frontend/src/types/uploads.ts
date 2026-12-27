/** Tradebook upload → background rebuild, and Console Tax P&L reconciliation. */

export interface TradebookUploadQueued {
  mode: "rebuild" | "import_only";
  state?: "queued";
  file?: string;
  already_uploaded?: boolean;
  parsed?: number;
  first_trade_date?: string;
  last_trade_date?: string;
  inserted?: number;
  duplicates_skipped?: number;
  error_count?: number;
}

export interface TradebookRebuildStatus {
  state: "idle" | "validating" | "applying" | "done" | "failed";
  file?: string;
  started_at?: string;
  finished_at?: string;
  error?: string;
  file_removed?: boolean;
  backup?: string;
  result?: {
    trade_count: number;
    window: { from: string; through: string; days: number };
    pre_file_basket: Record<string, number>;
    imports: { file: string; inserted: number; duplicates_skipped: number }[];
  };
}

export interface TaxReconcileRow {
  head: "intraday" | "short_term" | "long_term";
  label: string;
  console: number | null;
  app: number | null;
  diff: number | null;
  match: boolean | null;
}

export interface TaxReconcile {
  fy: string;
  has_statement: boolean;
  filename?: string;
  uploaded_at?: string;
  rows?: TaxReconcileRow[];
  all_match?: boolean;
  unmatched_sells?: number;
  hint?: string | null;
}
