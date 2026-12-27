export interface Account {
  id: number;
  name: string;
  broker: string;
  created_at: string;
  holdings_count: number;
  trades_count: number;
  kite_connected: boolean;
  kite_user_id: string | null;
  /** Server .env or this account has a Kite app id+secret — OAuth / sync can run. */
  kite_app_ready: boolean;
  /** ISO UTC last successful Kite holdings sync. */
  kite_last_sync_at: string | null;
  /** active | expired | unknown */
  kite_session_status: string;
}

export interface KiteStatus {
  configured: boolean;
  login_path_template: string;
  callback_url: string;
  post_login_url: string;
}

export interface KiteSyncResult {
  holdings_replaced: number;
  trades_inserted: number;
  trades_skipped: number;
}

export interface IndexTile {
  symbol: string;
  display_name: string;
  last_price: number | null;
  previous_close: number | null;
  day_change: number | null;
  day_change_pct: number | null;
  fetched_at: string | null;
}

export interface IndexHistoryPoint {
  date: string;
  close: number;
}

export interface IndexHistory {
  symbol: string;
  display_name: string;
  range: string;
  start_value: number | null;
  end_value: number | null;
  change: number | null;
  change_pct: number | null;
  points: IndexHistoryPoint[];
}

export interface Mmi {
  value: number | null;
  zone: string | null;
  fetched_at: string | null;
}

export interface SectorSlice {
  sector: string;
  value: number;
  pct: number;
}

export interface TradePlan {
  id: number;
  symbol: string;
  kind: "new" | "holding";
  status: "active" | "closed";
  entry_price: number;
  stop_price: number;
  target_price: number | null;
  planned_qty: number | null;
  risk_pct: number | null;
  capital_base: number | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface TradePlanCreate {
  symbol: string;
  kind: "new" | "holding";
  entry_price: number;
  stop_price: number;
  target_price?: number | null;
  planned_qty?: number | null;
  risk_pct?: number | null;
  capital_base?: number | null;
  notes?: string | null;
}

export interface TradePlanUpdate {
  entry_price?: number;
  stop_price?: number;
  target_price?: number | null;
  planned_qty?: number | null;
  risk_pct?: number | null;
  capital_base?: number | null;
  notes?: string | null;
  status?: "active" | "closed";
}

export interface HoldingDetail {
  symbol: string;
  long_name: string | null;
  sector: string | null;
  quantity: number;
  avg_price: number;
  last_price: number | null;
  previous_close: number | null;
  invested: number;
  current_value: number | null;
  day_pnl: number | null;
  total_pnl: number | null;
  total_pnl_pct: number | null;
  pe: number | null;
  peg: number | null;
  beta: number | null;
  roe: number | null;
  roce: number | null;
  eps: number | null;
  book_value: number | null;
  debt_to_equity: number | null;
  market_cap: number | null;
  dividend_yield: number | null;
  sales_growth: number | null;
  profit_growth: number | null;
  operating_margin: number | null;
  net_profit_margin: number | null;
  fundamentals_source: string | null;
  fundamentals_confidence: number | null;
  fundamentals_updated_at: string | null;
}

export type ChartRange = "1D" | "1W" | "1M" | "3M" | "6M" | "1Y";

export interface Candle {
  time: string; // YYYY-MM-DD
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  volume: number | null;
}

export interface ChartHistoryResponse {
  symbol: string;
  range: ChartRange;
  candles: Candle[];
}

export interface ShareholdingQuarter {
  quarter: string;
  quarter_label: string | null;
  quarter_end: string | null;
  promoter_holding: number | null;
  fii_holding: number | null;
  dii_holding: number | null;
  mutual_fund_holding: number | null;
  insurance_holding: number | null;
  government_holding: number | null;
  retail_holding: number | null;
  others_holding: number | null;
  pledged_pct: number | null;
  promoter_change: number | null;
  fii_change: number | null;
  dii_change: number | null;
  mutual_fund_change: number | null;
  retail_change: number | null;
  insurance_change: number | null;
  pledged_change: number | null;
  source: string;
  confidence_score: number | null;
  sum_check_pct: number | null;
  anomalies: string[];
}

export interface ShareholdingResponse {
  symbol: string;
  source: string;
  confidence_score: number;
  is_stale: boolean;
  fetched_at: string | null;
  history: ShareholdingQuarter[];
}

export interface FilingMetaRead {
  exchange: string;
  symbol: string;
  period: string | null;
  quarter: string | null;
  quarter_end: string | null;
  submission_date: string | null;
  submission_link: string | null;
  file_type: string | null;
}

export interface OfficialFilingsResponse {
  symbol: string;
  nse: FilingMetaRead[];
  bse: FilingMetaRead[];
  parsed_rows: ShareholdingQuarter[];
  notes: string[];
}

export interface FundamentalsRead {
  symbol: string;
  pe: number | null;
  peg: number | null;
  roe: number | null;
  roce: number | null;
  beta: number | null;
  eps: number | null;
  book_value: number | null;
  debt_to_equity: number | null;
  market_cap: number | null;
  dividend_yield: number | null;
  sales_growth: number | null;
  profit_growth: number | null;
  operating_margin: number | null;
  net_profit_margin: number | null;
  source: string | null;
  confidence_score: number | null;
  updated_at: string | null;
}

export interface PortfolioSummary {
  accounts: number[];
  invested: number;
  current_value: number;
  day_pnl: number;
  day_pnl_pct: number;
  total_pnl: number;
  total_pnl_pct: number;
  weighted_pe: number | null;
  weighted_peg: number | null;
  weighted_beta: number | null;
  weighted_roe: number | null;
  weighted_roce: number | null;
  portfolio_beta: number | null;
  jensen_alpha_pct: number | null;
  portfolio_return_pct?: number | null;
  nifty_return_pct?: number | null;
  sharpe_ratio: number | null;
  max_drawdown_pct: number | null;
  sortino_ratio?: number | null;
  treynor_ratio_pct?: number | null;
  calmar_ratio?: number | null;
  upside_capture_pct?: number | null;
  downside_capture_pct?: number | null;
  risk_metrics_range?: string | null;
  risk_metrics_days?: number | null;
  risk_metrics_reliable?: boolean;
  risk_free_rate_annual_pct?: number | null;
  sector_breakdown: SectorSlice[];
  holdings: HoldingDetail[];
  unmatched_symbols: string[];
  as_of: string;
}

export interface WatchlistMetric {
  symbol: string;
  display_name: string | null;
  last_price: number | null;
  previous_close: number | null;
  day_change: number | null;
  day_change_pct: number | null;
  momentum_score: number | null;
  raw_momentum_score: number | null;
  previous_momentum_score: number | null;
  classification: string | null;
  ai_signal: string | null;
  volume: number | null;
  volume_1w_avg: number | null;
  volume_1m_avg: number | null;
  volume_3m_avg: number | null;
  delivery_pct: number | null;
  rsi: number | null;
  return_1w_pct: number | null;
  return_1m_pct: number | null;
  return_3m_pct: number | null;
  return_6m_pct: number | null;
  return_1y_pct: number | null;
  relative_volume: number | null;
  distance_from_52w_high: number | null;
  /** % above trailing ~1Y low close (recovery vs euphoria). */
  return_from_52w_low_pct: number | null;
  /** % above trailing ~26W (126-session) low close. */
  return_from_26w_low_pct: number | null;
  /** Min close over the last 252 completed sessions — 52W low anchor for display. */
  prior_52w_low_completed: number | null;
  /** Min close over the last 126 completed sessions — 26W low anchor for display. */
  prior_26w_low_completed: number | null;
  /** Consecutive sessions at/above ~99.8% of trailing 252d high (not a 1–2d spike). */
  sessions_near_52w_high: number | null;
  /** (Peak − trough after peak) / peak in last 60 completed sessions, %. */
  pullback_from_local_peak_60d_pct: number | null;
  /** Worst drawdown vs trailing 52W high over last 126 sessions (recovery depth). */
  max_drawdown_vs_trailing_52w_high_126d_pct: number | null;
  /** Max close over the last 252 *completed* sessions (before today in IST). */
  prior_52w_high_completed: number | null;
  ema_alignment: number | null;
  breakout_strength: number | null;
  ema_220_price: number | null;
  /** Count of trading days in the last 30 sessions where volume > 1.5× 3M avg. */
  high_vol_days_30d: number | null;
  /** Count of trading days in the last 20 sessions where volume > 1.5× 3M avg. */
  high_vol_days_20d: number | null;
  /** Count of trading days in the last 10 sessions where volume > 1.5× 3M avg. */
  high_vol_days_10d: number | null;
  /** EMA 50 price level — stop-loss anchor for the IPO Trading strategy. */
  ema_50_price: number | null;
  /** Breakout pivot = highest close of the prior year excl. the last 2 weeks (backend momentum._pivot_features). */
  pct_vs_pivot?: number | null;
  pivot_age_sessions?: number | null;
  pivot_base_depth_pct?: number | null;
  sessions_above_pivot?: number | null;
  ema_20_price?: number | null;
  /** Close range over the last 25 sessions, % (consolidation). */
  range_25d_pct?: number | null;
  /** EMA220 change over 20 sessions, % (rising long-term average). */
  ema_220_slope_20d_pct?: number | null;
  support_level?: number | null;
  support_touches?: number | null;
  pct_above_support?: number | null;
  support_last_touch_sessions?: number | null;
  /** 3M return minus NIFTY 3M return, percentage points. */
  benchmark_relative_3m?: number | null;
  rank_1m: number | null;
  rank_3m: number | null;
  rank_6m: number | null;
  rank_1y: number | null;
  rank_rvol: number | null;
  rank_52w: number | null;
  rank_ema: number | null;
  rank_benchmark: number | null;
  rank_sector: number | null;
  penalty_total: number | null;
  penalties: string[];
  momentum_confidence: number | null;
  /** 0–100 Fundamental Score: price-free business health composite.
   *  Quality 35% · Governance 22% · Growth 18% · Valuation 15% · Delivery 10%. */
  fundamental_score: number | null;
  sales_growth?: number | null;
  profit_growth?: number | null;
  quality_score: number | null;
  valuation_score: number | null;
  growth_score: number | null;
  governance_score: number | null;
  delivery_score?: number | null;
  /** 0–1 fraction of total pillar weight covered by non-null data */
  data_coverage?: number;
  // Institutional Accumulation Momentum
  institutional_score: number | null;
  institutional_smoothed_score: number | null;
  institutional_signal: string | null;
  institutional_signal_tags: string[];
  institutional_quarter: string | null;
  institutional_previous_quarter: string | null;
  institutional_confidence: number | null;
  institutional_source: string | null;
  promoter_holding: number | null;
  fii_holding: number | null;
  dii_holding: number | null;
  mutual_fund_holding: number | null;
  retail_holding: number | null;
  insurance_holding: number | null;
  promoter_change: number | null;
  fii_change: number | null;
  dii_change: number | null;
  mutual_fund_change: number | null;
  retail_change: number | null;
  fii_score: number | null;
  dii_score: number | null;
  promoter_score: number | null;
  retail_score: number | null;
  // Multi-quarter accumulation trend (trailing 4 quarters)
  fii_cumulative_4q: number | null;
  dii_cumulative_4q: number | null;
  promoter_cumulative_4q: number | null;
  retail_cumulative_4q: number | null;
  fii_pos_streak: number | null;
  dii_pos_streak: number | null;
  promoter_pos_streak: number | null;
  retail_neg_streak: number | null;
  fii_trend_direction: string | null;
  dii_trend_direction: string | null;
  promoter_trend_direction: string | null;
  retail_trend_direction: string | null;
  trend_3m: number[];
  fetched_at: string | null;
  // B2 — NMS (Narrative Momentum Score)
  nms?: number | null;
  nms_band?: string | null;
  // B1 — EGR
  egr_ratio?: number | null;
  egr_norm?: number | null;
  egr_label?: string | null;
  // B1 — FRGS
  frgs?: number | null;
  frgs_confidence?: string | null;
  // B3 — Phase + Risk
  phase_label?: string | null;
  phase_confidence?: string | null;
  risk_label?: string | null;
  lifecycle_x?: number | null;
  lifecycle_y?: number | null;
  rerating_confidence?: string | null;
}

export interface SymbolSearchResult {
  symbol: string;
  yahoo_symbol: string;
  name: string;
  exchange: string | null;
  quote_type: string | null;
}

export interface WatchlistListRead {
  id: number;
  name: string;
  position: number;
  created_at: string;
}

export interface WatchlistItemRead {
  id: number;
  list_id: number;
  symbol: string;
  company_name: string | null;
  note: string | null;
  position: number;
  created_at: string;
}

export interface DeliveryMetric {
  symbol: string;
  avg_delivery_1w: number | null;
  avg_delivery_1m: number | null;
  delivery_trend: string | null;
  delivery_strength: string | null;
  ai_delivery_signal: string | null;
  updated_at: string | null;
}

export interface PerformancePoint {
  date: string;
  invested: number;
  current_value: number;
  total_pnl: number;
  portfolio_index?: number | null;
  nifty_index?: number | null;
  portfolio_return_pct?: number | null;
  nifty_return_pct?: number | null;
}

export interface PerformanceSeries {
  range: string;
  points: PerformancePoint[];
  return_method?: string;
  /** Portfolio return index only shown from this date (excludes backfill). */
  trusted_nav_from?: string | null;
}

export interface PortfolioDataHealthIssue {
  code: string;
  severity: "error" | "warning" | "info" | string;
  message: string;
  detail?: Record<string, unknown>;
}

export interface PortfolioDataHealth {
  ok: boolean;
  issues: PortfolioDataHealthIssue[];
  last_nav_date?: string | null;
  expected_nav_through?: string | null;
  return_method?: string | null;
  wtd_pct?: number | null;
}

/** KPI basket performance (Analyze) */
export interface BasketScoreInput {
  symbol: string;
  momentum_score?: number | null;
  trend_score?: number | null;
  fundamental_score?: number | null;
}

export interface BasketPerformanceRequest {
  scores: BasketScoreInput[];
  top_n: number;
  range: string;
}

export interface BasketPoint {
  date: string;
  index_value?: number | null;
}

export interface BasketHolding {
  rebalance_date: string;
  symbols: string[];
}

export interface BasketSeries {
  id: string;
  label: string;
  basket_type: "kpi" | "benchmark" | string;
  symbols?: string[] | null;
  /** Today's live top-N by fresh scores — may differ from symbols mid-period. */
  live_symbols?: string[] | null;
  points: BasketPoint[];
  /** Reshuffle membership over time (empty for benchmarks). */
  holdings?: BasketHolding[];
  /** "reshuffle" | "point_in_time" | "benchmark" */
  method?: string | null;
}

export type BasketCadence = "W" | "2W" | "M";

export interface BasketPerformanceSeries {
  range: string;
  top_n: number;
  cadence?: BasketCadence | string;
  series: BasketSeries[];
  warnings: string[];
  as_of: string;
  /** True when served from SQLite cache; false after on-demand compute. */
  cache_hit?: boolean;
  cached_at?: string | null;
  next_refresh_hint?: string | null;
}

export interface BasketDataHealth {
  ok: boolean;
  issues: PortfolioDataHealthIssue[];
  cache_combinations_ok: number;
  cache_combinations_total: number;
  membership_log_entries: number;
  newest_cache_at?: string | null;
  probe_range: string;
  probe_top_n: number;
  cadence_curves_distinct?: boolean | null;
}

export interface IPOListing {
  symbol: string;
  company_name: string | null;
  listing_date: string | null;   // ISO date string e.g. "2024-04-22"
  issue_price: number | null;
  exchange: string;
  source: string;
}

/** 100X Multibagger Research */
export interface MultibaggerSubScores {
  revenue_scalability: number;
  earnings_visibility: number;
  margin_expansion: number;
  institutional_conviction: number;
  valuation_comfort: number;
  mgmt_execution: number;
  order_book: number;
  capex: number;
  moat: number;
  industry_tailwind: number;
}

export interface MultibaggerGem {
  symbol: string;
  name: string;
  sector: string | null;
  theme: string | null;
  market_cap_crore: number | null;
  pe: number | null;
  peg: number | null;
  sales_growth: number | null;
  profit_growth: number | null;
  roe: number | null;
  roce: number | null;
  debt_to_equity: number | null;
  operating_margin: number | null;
  net_profit_margin: number | null;
  promoter_holding: number | null;
  fii_holding: number | null;
  dii_holding: number | null;
  fii_change: number | null;
  dii_change: number | null;
  sub_scores: MultibaggerSubScores;
  multibagger_score: number;
  nms_mb_score?: number | null;
  nms_mb_tier?: string | null;
  promoter_quality?: number | null;
  tier: string;
  in_watchlist: boolean;
  in_research: boolean;
  research_id?: number | null;
}

export interface MultibaggerScreenResult {
  gems: MultibaggerGem[];
  total_matched: number;
  nse_universe_coverage: number;
  nse_universe_total: number;
  filters_applied: {
    mcap_min: number;
    mcap_max: number;
    min_sales_growth: number;
    min_roce: number;
    min_roe: number;
    min_score: number;
    fii_buying_only: boolean;
    sector: string | null;
    theme: string | null;
  };
}

export interface SignalTrackResult {
  status: "ok" | "pending" | "no_data" | "split";
  ret?: number | null;
  vs_nifty?: number | null;
  vs_list?: number | null;
}

export interface SignalTrackItem {
  source: "scanner" | "holding" | "analyst";
  signal_type: string;
  label: string;
  symbol: string;
  signal_date: string;
  results: Record<string, SignalTrackResult>;
}

export interface SignalTrackRow {
  signal_type: string;
  label: string;
  horizon: number;
  direction: "buy" | "avoid" | "watch";
  signals: number;
  results: number;
  beat_list_pct: number | null;
  beat_nifty_pct: number | null;
  range_low_pct: number | null;
  range_high_pct: number | null;
  median_return_pct: number | null;
  median_vs_list_pct: number | null;
  stop_hit_pct: number | null;
  verdict: string;
}

export interface SignalTrackRecord {
  since: string | null;
  total_signals: number;
  older_rule_signals: number;
  min_results: number;
  min_signal_days: number;
  summary: SignalTrackRow[];
  recent: SignalTrackItem[];
}

export interface PortfolioOptimizerSettingsRead {
  account_scope: string;
  target_holdings: number;
  /** Effective single-stock cap in % (your own value, else the config default). */
  max_position_pct: number;
  max_position_pct_is_custom?: boolean;
  updated_at?: string | null;
}

export interface PortfolioOptimizerHoldingScore {
  symbol: string;
  weight_pct: number;
  target_weight_pct: number;
  allocation_tier?: number | null;  // 1 = top 40% pool, 2 = mid 35%, 3 = bottom 25%
  conviction_score?: number | null;
  growth_visibility?: number | null;
  growth_visibility_confidence?: string | null;
  mps?: number | null;
  mps_confidence?: string | null;
  nms_mb_score?: number | null;
  multibagger_score_legacy?: number | null;
  thesis_health?: number | null;
  thesis_label?: string | null;
  capital_allocation_score?: number | null;
  recommendation?: string | null;
  recommendation_reasons: string[];
  slot_efficiency?: number | null;
  tier?: string | null;
  potential_3x_pct?: number | null;
  potential_5x_pct?: number | null;
  potential_10x_pct?: number | null;
  sub_scores: Record<string, number>;
  growth_visibility_groups: Record<string, number>;
  mps_groups: Record<string, number>;
  confidence?: string | null;
  data_notes: string[];
}

export interface PortfolioOptimizerTransition {
  symbol: string;
  from_state: string | null;
  to_state: string;
  date: string;
  reasons: string[];
  gv_before?: number | null;
  gv_after?: number | null;
  mps_before?: number | null;
  mps_after?: number | null;
  alloc_before?: number | null;
  alloc_after?: number | null;
  recalibrated_on?: string | null;
}

export interface PortfolioOptimizerAnalysis {
  account_scope: string;
  target_holdings: number;
  holdings_count: number;
  invested: number;
  current_value: number;
  total_pnl: number;
  total_pnl_pct: number;
  portfolio_growth_visibility?: number | null;
  portfolio_mps?: number | null;
  portfolio_conviction?: number | null;
  portfolio_thesis_health?: number | null;
  holdings: PortfolioOptimizerHoldingScore[];
  next_rupee_queue: Array<{
    rank: number;
    symbol: string;
    capital_allocation_score?: number | null;
    conviction_score?: number | null;
    recommendation?: string | null;
    reasons?: string[];
    weight_pct?: number | null;
    target_weight_pct?: number | null;
    growth_visibility?: number | null;
    mps?: number | null;
    thesis_health?: number | null;
    thesis_label?: string | null;
  }>;
  replacement_queue: Array<{
    symbol: string;
    capital_allocation_score?: number | null;
    thesis_health?: number | null;
    thesis_label?: string | null;
    weight_pct?: number | null;
    gap_to_median?: number | null;
    note?: string | null;
  }>;
  sector_overlap: Array<{
    sector: string;
    count: number;
    weight_pct: number;
    avg_capital_allocation: number;
    symbols: string[];
    flag?: string | null;
  }>;
  recent_transitions: PortfolioOptimizerTransition[];
  new_transitions: PortfolioOptimizerTransition[];
  as_of: string;
  warnings: string[];
}

export interface MultibaggerResearchEntry extends MultibaggerGem {
  id: number;
  notes_moat: string | null;
  notes_mgmt: string | null;
  notes_order_book: string | null;
  notes_capex: string | null;
  notes_risks: string | null;
  notes_industry_runway: string | null;
  notes_customer_concentration: string | null;
  export_revenue_pct: number | null;
  latest_quarter: string | null;
  latest_snapshot_score: number | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface MultibaggerSnapshot {
  id: number;
  quarter_label: string;
  snapshot_date: string;
  multibagger_score: number;
  score_delta: number | null;
  tier: string;
  sub_scores: MultibaggerSubScores;
  auto_data: Record<string, unknown>;
  notes: string | null;
  created_at: string | null;
}

export interface MultibaggerUniverseStatus {
  fundamentals_count: number;
  nse_universe_total: number;
  research_count: number;
  coverage_pct: number;
}

// D12 — What's Changed
export interface MetricChangeDetail {
  before: number | string | null;
  after: number | string | null;
  delta: number | null;
}

export interface StockMetricChangeItem {
  symbol: string;
  change_date: string;
  quarter_label: string | null;
  headline: string | null;
  changes: Record<string, MetricChangeDetail>;
}

export interface StockMetricChangesResponse {
  count: number;
  items: StockMetricChangeItem[];
}

// A1 — Tradebook
export interface TradebookSymbolPnl {
  symbol: string;
  realized_pnl: number;
  bought_value: number;
  sold_value: number;
  win_rate: number | null;
  unmatched_sell_qty: number;
}

export interface TradebookSummary {
  has_trades: boolean;
  trade_count: number;
  first_trade_date?: string;
  last_trade_date?: string;
  realized_pnl?: number;
  unrealized_pnl_on_open_lots?: number;
  open_lots_cost?: number;
  open_lots_value?: number;
  xirr_pct?: number | null;
  xirr_reliable?: boolean;
  xirr_note?: string | null;
  period_return_pct?: number | null;
  win_rate_pct?: number | null;
  span_days?: number;
  xirr_short_period?: boolean;
  unmatched_sell_count?: number;
  unmatched_sell_qty?: number;
  unmatched_sell_value?: number;
  incomplete_ledger_warning?: string | null;
  symbols_missing_price?: string[];
  symbols_without_corporate_action_data?: string[];
  has_unmatched_sells?: boolean;
  by_symbol?: TradebookSymbolPnl[];
}

export interface TradebookUploadResult {
  parsed: number;
  inserted: number;
  duplicates_skipped: number;
  errors: string[];
  error_count: number;
}

export interface AnalystViewRow {
  symbol: string;
  held: boolean;
  app_view: string;
  app_stance: "positive" | "neutral" | "negative" | null;
  price: number | null;
  target: number | null;
  gap_pct: number | null;
  analysts: number;
  analyst_stance: "positive" | "neutral" | "negative" | null;
  profit_growth_next_pct: number | null;
  checked: boolean;
  as_of: string | null;
  flag: "app_keener" | "analysts_keener" | null;
}

export interface AnalystViewRefresh {
  running: boolean;
  done: number;
  total: number;
}

export interface AnalystView {
  rows: AnalystViewRow[];
  refresh: AnalystViewRefresh;
  min_analysts: number;
  positive_gap_pct: number;
  negative_gap_pct: number;
}
