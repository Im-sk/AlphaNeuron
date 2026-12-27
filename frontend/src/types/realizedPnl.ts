/** Realized P&L report types (§12.11). */

export type TermFlag = "short" | "long" | "intraday";

export interface ClosedTradeRow {
  symbol: string;
  buy_date: string;
  sell_date: string;
  qty: number;
  buy_price: number;
  sell_price: number;
  holding_days: number;
  realized_pnl: number;
  return_pct: number;
  term: TermFlag;
  account_id?: number | null;
}

export interface UnmatchedSell {
  symbol: string;
  sell_date: string;
  qty: number;
  sell_price: number;
  note: string;
  account_id?: number | null;
}

export interface RealizedStats {
  closed_trade_count: number;
  total_realized_pnl: number;
  win_rate_pct: number | null;
  avg_holding_days: number | null;
  profit_factor: number | null;
  gross_profit: number;
  gross_loss: number;
  short_term_count: number;
  long_term_count: number;
  short_term_pnl: number;
  long_term_pnl: number;
  intraday_count?: number;
  intraday_pnl?: number;
}

export interface LifetimeReturn {
  realized_pnl: number;
  unrealized_pnl_on_open_lots: number;
  total_pnl: number;
  open_lots_cost: number;
  open_lots_value: number;
  xirr_pct: number | null;
  xirr_reliable?: boolean;
  xirr_note?: string | null;
  period_return_pct?: number | null;
  span_days?: number;
  xirr_short_period: boolean;
  first_trade_date: string | null;
  last_trade_date: string | null;
}

export interface SymbolRealizedRow {
  symbol: string;
  realized_pnl: number;
  closed_trades: number;
  win_rate_pct: number | null;
  avg_holding_days: number | null;
}

export interface SeriesPoint {
  date: string;
  daily_realized: number;
  cumulative_realized: number;
}

export interface MonthlyPoint {
  month: string;
  realized_pnl: number;
}

export interface ParityInfo {
  ok: boolean;
  fifo_realized_total: number;
  closed_lots_total: number;
  delta: number;
  tradebook_summary_realized_pnl: number | null;
}

export interface RealizedPnlSummary {
  has_trades: boolean;
  trade_count: number;
  stats: RealizedStats;
  lifetime: LifetimeReturn;
  by_symbol: SymbolRealizedRow[];
  top_winners: SymbolRealizedRow[];
  top_losers: SymbolRealizedRow[];
  open_lots_count: number;
  unmatched_sells_count: number;
  unmatched_note: string | null;
  unmatched_totals?: { count: number; qty: number; value: number };
  incomplete_ledger_warning?: string | null;
  parity: ParityInfo;
  notes: string[];
}

export interface RealizedPnlSeries {
  has_trades: boolean;
  series: SeriesPoint[];
  monthly: MonthlyPoint[];
  lifetime?: LifetimeReturn;
  unmatched_note: string | null;
  parity: ParityInfo;
}

export interface RealizedPnlLedger {
  total: number;
  limit: number;
  offset: number;
  sort: string;
  order: "asc" | "desc";
  items: ClosedTradeRow[];
  unmatched_sells: UnmatchedSell[];
  unmatched_note: string | null;
  stats: RealizedStats;
  parity: ParityInfo;
}
