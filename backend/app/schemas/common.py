from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeResponse(BaseModel):
    username: str


class LoginDefaultsResponse(BaseModel):
    """Public prefill for the local login form. Disabled when app_expose_login_defaults is false."""

    exposed: bool
    username: str = ""
    password: str = ""


class AccountCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    broker: str = Field(default="zerodha", max_length=50)
    # Optional: Kite app (developers.kite.trade) for this account when not using server .env.
    kite_api_key: Optional[str] = None
    kite_api_secret: Optional[str] = None


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    broker: str
    created_at: datetime
    holdings_count: int = 0
    trades_count: int = 0
    kite_connected: bool = False
    kite_user_id: Optional[str] = None
    # True if server or this account has Kite API key+secret for OAuth / sync
    kite_app_ready: bool = False
    kite_last_sync_at: Optional[datetime] = None
    # active | expired | unknown — token validity hint from last API outcome.
    kite_session_status: str = "unknown"


class HoldingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    symbol: str
    quantity: float
    avg_price: float
    isin: Optional[str] = None
    exchange: Optional[str] = None
    uploaded_at: datetime


class KiteAppCredentialsUpdate(BaseModel):
    """Set or replace the Kite app id+secret stored for this account (see developers.kite.trade)."""

    kite_api_key: str = Field(..., min_length=1, max_length=200)
    kite_api_secret: str = Field(..., min_length=1, max_length=200)


class KiteStatus(BaseModel):
    """Public Kite state (no secrets). `configured` = server .env has KITE_API_KEY+SECRET."""

    configured: bool
    login_path_template: str
    callback_url: str
    post_login_url: str


class KiteSyncResult(BaseModel):
    holdings_replaced: int
    trades_inserted: int = 0
    trades_skipped: int = 0


class IndexTile(BaseModel):
    symbol: str
    display_name: str
    last_price: Optional[float] = None
    previous_close: Optional[float] = None
    day_change: Optional[float] = None
    day_change_pct: Optional[float] = None
    fetched_at: Optional[datetime] = None


class IndexHistoryPoint(BaseModel):
    date: date
    close: float


class IndexHistory(BaseModel):
    symbol: str
    display_name: str
    range: str
    start_value: Optional[float] = None
    end_value: Optional[float] = None
    change: Optional[float] = None
    change_pct: Optional[float] = None
    points: list[IndexHistoryPoint] = Field(default_factory=list)


class WatchlistMetric(BaseModel):
    symbol: str
    display_name: Optional[str] = None
    last_price: Optional[float] = None
    previous_close: Optional[float] = None
    day_change: Optional[float] = None
    day_change_pct: Optional[float] = None
    momentum_score: Optional[float] = None
    raw_momentum_score: Optional[float] = None
    previous_momentum_score: Optional[float] = None
    classification: Optional[str] = None
    ai_signal: Optional[str] = None
    volume: Optional[float] = None
    volume_1w_avg: Optional[float] = None
    volume_1m_avg: Optional[float] = None
    volume_3m_avg: Optional[float] = None
    delivery_pct: Optional[float] = None
    rsi: Optional[float] = None
    return_1w_pct: Optional[float] = None
    return_1m_pct: Optional[float] = None
    return_3m_pct: Optional[float] = None
    return_6m_pct: Optional[float] = None
    return_1y_pct: Optional[float] = None
    relative_volume: Optional[float] = None
    distance_from_52w_high: Optional[float] = None
    return_from_52w_low_pct: Optional[float] = None
    return_from_26w_low_pct: Optional[float] = None
    prior_52w_low_completed: Optional[float] = None
    prior_26w_low_completed: Optional[float] = None
    sessions_near_52w_high: Optional[int] = None
    pullback_from_local_peak_60d_pct: Optional[float] = None
    max_drawdown_vs_trailing_52w_high_126d_pct: Optional[float] = None
    prior_52w_high_completed: Optional[float] = None
    ema_alignment: Optional[float] = None
    breakout_strength: Optional[float] = None
    ema_220_price: Optional[float] = None
    high_vol_days_30d: Optional[int] = None
    high_vol_days_20d: Optional[int] = None
    high_vol_days_10d: Optional[int] = None
    ema_50_price: Optional[float] = None
    pct_vs_pivot: Optional[float] = None
    pivot_age_sessions: Optional[int] = None
    pivot_base_depth_pct: Optional[float] = None
    sessions_above_pivot: Optional[int] = None
    ema_20_price: Optional[float] = None
    range_25d_pct: Optional[float] = None
    ema_220_slope_20d_pct: Optional[float] = None
    support_level: Optional[float] = None
    support_touches: Optional[int] = None
    pct_above_support: Optional[float] = None
    support_last_touch_sessions: Optional[int] = None
    rank_1m: Optional[float] = None
    rank_3m: Optional[float] = None
    rank_6m: Optional[float] = None
    rank_1y: Optional[float] = None
    rank_rvol: Optional[float] = None
    rank_52w: Optional[float] = None
    rank_ema: Optional[float] = None
    rank_benchmark: Optional[float] = None
    rank_sector: Optional[float] = None
    benchmark_relative_3m: Optional[float] = None
    penalty_total: Optional[float] = None
    penalties: list[str] = Field(default_factory=list)
    momentum_confidence: Optional[float] = None
    fundamental_score: Optional[float] = None
    sales_growth: Optional[float] = None    # latest reported, percent
    profit_growth: Optional[float] = None
    quality_score: Optional[float] = None
    valuation_score: Optional[float] = None
    growth_score: Optional[float] = None
    governance_score: Optional[float] = None
    delivery_score: Optional[float] = None
    data_coverage: float = 0.0
    # Institutional Accumulation Momentum (powered by shareholding history)
    institutional_score: Optional[float] = None
    institutional_smoothed_score: Optional[float] = None
    institutional_signal: Optional[str] = None
    institutional_signal_tags: list[str] = Field(default_factory=list)
    institutional_quarter: Optional[str] = None
    institutional_previous_quarter: Optional[str] = None
    institutional_confidence: Optional[float] = None
    institutional_source: Optional[str] = None
    promoter_holding: Optional[float] = None
    fii_holding: Optional[float] = None
    dii_holding: Optional[float] = None
    mutual_fund_holding: Optional[float] = None
    retail_holding: Optional[float] = None
    insurance_holding: Optional[float] = None
    promoter_change: Optional[float] = None
    fii_change: Optional[float] = None
    dii_change: Optional[float] = None
    mutual_fund_change: Optional[float] = None
    retail_change: Optional[float] = None
    fii_score: Optional[float] = None
    dii_score: Optional[float] = None
    promoter_score: Optional[float] = None
    retail_score: Optional[float] = None
    # Multi-quarter accumulation trend (trailing 4 quarters)
    fii_cumulative_4q: Optional[float] = None
    dii_cumulative_4q: Optional[float] = None
    promoter_cumulative_4q: Optional[float] = None
    retail_cumulative_4q: Optional[float] = None
    fii_pos_streak: Optional[int] = None
    dii_pos_streak: Optional[int] = None
    promoter_pos_streak: Optional[int] = None
    retail_neg_streak: Optional[int] = None
    fii_trend_direction: Optional[str] = None
    dii_trend_direction: Optional[str] = None
    promoter_trend_direction: Optional[str] = None
    retail_trend_direction: Optional[str] = None
    trend_3m: list[float] = Field(default_factory=list)
    fetched_at: Optional[datetime] = None
    # B2 — Narrative Momentum Score (§12.13)
    nms: Optional[float] = None
    nms_band: Optional[str] = None
    # B1 — EGR
    egr_ratio: Optional[float] = None
    egr_norm: Optional[float] = None
    egr_label: Optional[str] = None
    # B1 — FRGS
    frgs: Optional[float] = None
    frgs_confidence: Optional[str] = None
    # B3 — Phase + Risk
    phase_label: Optional[str] = None
    phase_confidence: Optional[str] = None
    risk_label: Optional[str] = None
    # Lifecycle scatter (B4 future panel)
    lifecycle_x: Optional[float] = None
    lifecycle_y: Optional[float] = None
    # Rerating confidence
    rerating_confidence: Optional[str] = None


class SymbolSearchResult(BaseModel):
    symbol: str
    yahoo_symbol: str
    name: str
    exchange: Optional[str] = None
    quote_type: Optional[str] = None


class WatchlistListRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    position: int
    created_at: datetime


class WatchlistListCreate(BaseModel):
    name: str = Field(default="New list", min_length=1, max_length=120)


class WatchlistListUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class WatchlistItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    list_id: int
    symbol: str
    company_name: Optional[str] = None
    note: Optional[str] = None
    position: int
    created_at: datetime


class WatchlistItemAdd(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    company_name: Optional[str] = Field(default=None, max_length=160)
    note: Optional[str] = Field(default=None, max_length=500)
    list_id: Optional[int] = None


class WatchlistNoteUpdate(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    note: Optional[str] = Field(default=None, max_length=500)
    list_id: int = Field(..., ge=1)


class WatchlistReorderRequest(BaseModel):
    list_id: int = Field(..., ge=1)
    symbols: list[str] = Field(default_factory=list)


class TradePlanCreate(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=30)
    kind: str = Field(default="new", pattern="^(new|holding)$")
    entry_price: float = Field(..., gt=0)
    stop_price: float = Field(..., gt=0)
    target_price: Optional[float] = Field(default=None, gt=0)
    planned_qty: Optional[float] = Field(default=None, gt=0)
    risk_pct: Optional[float] = Field(default=None, gt=0, le=100)
    capital_base: Optional[float] = Field(default=None, gt=0)
    notes: Optional[str] = Field(default=None, max_length=500)


class TradePlanUpdate(BaseModel):
    entry_price: Optional[float] = Field(default=None, gt=0)
    stop_price: Optional[float] = Field(default=None, gt=0)
    target_price: Optional[float] = Field(default=None, gt=0)
    planned_qty: Optional[float] = Field(default=None, gt=0)
    risk_pct: Optional[float] = Field(default=None, gt=0, le=100)
    capital_base: Optional[float] = Field(default=None, gt=0)
    notes: Optional[str] = Field(default=None, max_length=500)
    status: Optional[str] = Field(default=None, pattern="^(active|closed)$")


class TradePlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    kind: str
    status: str
    entry_price: float
    stop_price: float
    target_price: Optional[float] = None
    planned_qty: Optional[float] = None
    risk_pct: Optional[float] = None
    capital_base: Optional[float] = None
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class DeliveryMetricRead(BaseModel):
    symbol: str
    avg_delivery_1w: Optional[float] = None
    avg_delivery_1m: Optional[float] = None
    delivery_trend: Optional[str] = None
    delivery_strength: Optional[str] = None
    ai_delivery_signal: Optional[str] = None
    delivery_spike: Optional[float] = None
    delivery_divergence: Optional[str] = None
    delivery_signal_detail: Optional[str] = None
    updated_at: Optional[datetime] = None


class MmiRead(BaseModel):
    value: Optional[float] = None
    zone: Optional[str] = None
    fetched_at: Optional[datetime] = None


class SectorSlice(BaseModel):
    sector: str
    value: float
    pct: float


class HoldingDetail(BaseModel):
    symbol: str
    long_name: Optional[str] = None
    sector: Optional[str] = None
    quantity: float
    avg_price: float
    last_price: Optional[float] = None
    previous_close: Optional[float] = None
    invested: float
    current_value: Optional[float] = None
    day_pnl: Optional[float] = None
    total_pnl: Optional[float] = None
    total_pnl_pct: Optional[float] = None
    pe: Optional[float] = None
    peg: Optional[float] = None
    beta: Optional[float] = None
    roe: Optional[float] = None
    roce: Optional[float] = None
    eps: Optional[float] = None
    book_value: Optional[float] = None
    debt_to_equity: Optional[float] = None
    market_cap: Optional[float] = None
    dividend_yield: Optional[float] = None
    sales_growth: Optional[float] = None
    profit_growth: Optional[float] = None
    operating_margin: Optional[float] = None
    net_profit_margin: Optional[float] = None
    fundamentals_source: Optional[str] = None
    fundamentals_confidence: Optional[float] = None
    fundamentals_updated_at: Optional[datetime] = None


class Candle(BaseModel):
    time: date
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    close: Optional[float] = None
    volume: Optional[float] = None


class ChartHistoryResponse(BaseModel):
    symbol: str
    range: str
    candles: list[Candle] = Field(default_factory=list)


class ShareholdingQuarter(BaseModel):
    quarter: str
    quarter_label: Optional[str] = None
    quarter_end: Optional[date] = None
    promoter_holding: Optional[float] = None
    fii_holding: Optional[float] = None
    dii_holding: Optional[float] = None
    mutual_fund_holding: Optional[float] = None
    insurance_holding: Optional[float] = None
    government_holding: Optional[float] = None
    retail_holding: Optional[float] = None
    others_holding: Optional[float] = None
    pledged_pct: Optional[float] = None
    promoter_change: Optional[float] = None
    fii_change: Optional[float] = None
    dii_change: Optional[float] = None
    mutual_fund_change: Optional[float] = None
    retail_change: Optional[float] = None
    insurance_change: Optional[float] = None
    pledged_change: Optional[float] = None
    source: str
    confidence_score: Optional[float] = None
    sum_check_pct: Optional[float] = None
    anomalies: list[str] = Field(default_factory=list)


class ShareholdingResponse(BaseModel):
    symbol: str
    source: str
    confidence_score: float
    is_stale: bool = False
    fetched_at: Optional[datetime] = None
    history: list[ShareholdingQuarter] = Field(default_factory=list)


class FilingMetaRead(BaseModel):
    exchange: str
    symbol: str
    period: Optional[str] = None
    quarter: Optional[str] = None
    quarter_end: Optional[date] = None
    submission_date: Optional[date] = None
    submission_link: Optional[str] = None
    file_type: Optional[str] = None


class OfficialFilingsResponse(BaseModel):
    symbol: str
    nse: list[FilingMetaRead] = Field(default_factory=list)
    bse: list[FilingMetaRead] = Field(default_factory=list)
    parsed_rows: list[ShareholdingQuarter] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class FundamentalsRead(BaseModel):
    symbol: str
    pe: Optional[float] = None
    peg: Optional[float] = None
    roe: Optional[float] = None
    roce: Optional[float] = None
    beta: Optional[float] = None
    eps: Optional[float] = None
    book_value: Optional[float] = None
    debt_to_equity: Optional[float] = None
    market_cap: Optional[float] = None
    dividend_yield: Optional[float] = None
    sales_growth: Optional[float] = None
    profit_growth: Optional[float] = None
    operating_margin: Optional[float] = None
    net_profit_margin: Optional[float] = None
    source: Optional[str] = None
    confidence_score: Optional[float] = None
    validation_status: Optional[str] = None
    updated_at: Optional[datetime] = None


class PortfolioSummary(BaseModel):
    accounts: list[int]
    invested: float
    current_value: float
    day_pnl: float
    day_pnl_pct: float
    total_pnl: float
    total_pnl_pct: float
    weighted_pe: Optional[float] = None
    weighted_peg: Optional[float] = None
    weighted_beta: Optional[float] = None
    weighted_roe: Optional[float] = None
    weighted_roce: Optional[float] = None
    # Return-based vs NIFTY 50 (from portfolio_nav_daily EOD returns).
    portfolio_beta: Optional[float] = None
    jensen_alpha_pct: Optional[float] = None
    portfolio_return_pct: Optional[float] = None
    nifty_return_pct: Optional[float] = None
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: Optional[float] = None
    sortino_ratio: Optional[float] = None
    treynor_ratio_pct: Optional[float] = None
    calmar_ratio: Optional[float] = None
    upside_capture_pct: Optional[float] = None
    downside_capture_pct: Optional[float] = None
    risk_metrics_range: Optional[str] = None
    risk_metrics_days: Optional[int] = None
    risk_metrics_reliable: bool = False
    risk_free_rate_annual_pct: Optional[float] = None
    sector_breakdown: list[SectorSlice] = Field(default_factory=list)
    holdings: list[HoldingDetail] = Field(default_factory=list)
    unmatched_symbols: list[str] = Field(default_factory=list)
    as_of: datetime


class PerformancePoint(BaseModel):
    date: date
    invested: float
    current_value: float
    total_pnl: float
    portfolio_index: Optional[float] = None
    nifty_index: Optional[float] = None
    portfolio_return_pct: Optional[float] = None
    nifty_return_pct: Optional[float] = None


class PerformanceSeries(BaseModel):
    range: str
    points: list[PerformancePoint]
    return_method: str = "holdings_mtm"
    trusted_nav_from: Optional[date] = None


class PortfolioDataHealthIssue(BaseModel):
    code: str
    severity: str  # error | warning | info
    message: str
    detail: dict = Field(default_factory=dict)


class PortfolioDataHealth(BaseModel):
    ok: bool
    issues: list[PortfolioDataHealthIssue] = Field(default_factory=list)
    last_nav_date: Optional[date] = None
    expected_nav_through: Optional[date] = None
    return_method: Optional[str] = None
    wtd_pct: Optional[float] = None


# ── KPI basket performance (Analyze page) ───────────────────────────────────


class BasketScoreInput(BaseModel):
    """Per-symbol KPI scores sent from the client (trend is computed in the SPA)."""

    symbol: str
    momentum_score: Optional[float] = None
    trend_score: Optional[float] = None
    fundamental_score: Optional[float] = None


class BasketPerformanceRequest(BaseModel):
    scores: list[BasketScoreInput] = Field(default_factory=list)
    top_n: int = Field(default=7, ge=1, le=50)
    range: str = Field(default="3M", description="1M | 3M | 6M | 1Y")


class BasketPoint(BaseModel):
    date: date
    index_value: Optional[float] = None


class BasketHolding(BaseModel):
    """One reshuffle: the equal-weight basket held from `rebalance_date` onward."""

    rebalance_date: date
    symbols: list[str] = Field(default_factory=list)


class BasketSeries(BaseModel):
    id: str
    label: str
    basket_type: str  # "kpi" | "benchmark"
    symbols: Optional[list[str]] = None  # committed basket (last cadence-aligned reshuffle)
    # Today's live top-N based on fresh scores — differs from symbols mid-period.
    # Populated on every cache read; None for benchmarks.
    live_symbols: Optional[list[str]] = None
    points: list[BasketPoint] = Field(default_factory=list)
    # Membership over time; empty for benchmarks and point-in-time baskets.
    holdings: list[BasketHolding] = Field(default_factory=list)
    # How the basket curve was built: "reshuffle" | "point_in_time" | "benchmark".
    method: Optional[str] = None


class BasketPerformanceSeries(BaseModel):
    range: str
    top_n: int
    cadence: str = "W"  # "W" weekly | "2W" bi-weekly | "M" monthly
    series: list[BasketSeries] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    as_of: datetime
    cache_hit: bool = True
    cached_at: Optional[datetime] = None
    next_refresh_hint: Optional[str] = None


class BasketDataHealth(BaseModel):
    ok: bool
    issues: list[PortfolioDataHealthIssue] = Field(default_factory=list)
    cache_combinations_ok: int = 0
    cache_combinations_total: int = 24
    membership_log_entries: int = 0
    newest_cache_at: Optional[datetime] = None
    probe_range: str = "3M"
    probe_top_n: int = 7
    cadence_curves_distinct: Optional[bool] = None


# ── Portfolio Optimizer (Analyze — Portfolio Intelligence Engine) ─────────────


class PortfolioOptimizerSettingsRead(BaseModel):
    account_scope: str
    target_holdings: int
    max_position_pct: float  # effective cap (your override, else the config default)
    max_position_pct_is_custom: bool = False
    updated_at: Optional[datetime] = None


class PortfolioOptimizerSettingsUpdate(BaseModel):
    # Personal choices - bounds are only sanity limits, not a recommendation.
    target_holdings: Optional[int] = Field(default=None, ge=1, le=200)
    max_position_pct: Optional[float] = Field(default=None, ge=2, le=100)
    reset_max_position_pct: bool = False  # true = go back to the default cap


class PortfolioOptimizerHoldingScore(BaseModel):
    symbol: str
    weight_pct: float = 0.0
    target_weight_pct: float = 0.0
    allocation_tier: Optional[int] = None        # 1 = top (40% pool), 2 = mid (35%), 3 = bottom (25%)
    conviction_score: Optional[float] = None
    growth_visibility: Optional[float] = None
    growth_visibility_confidence: Optional[str] = None
    mps: Optional[float] = None
    mps_confidence: Optional[str] = None
    nms_mb_score: Optional[float] = None
    multibagger_score_legacy: Optional[float] = None
    thesis_health: Optional[float] = None
    thesis_label: Optional[str] = None
    capital_allocation_score: Optional[float] = None
    recommendation: Optional[str] = None
    recommendation_reasons: list[str] = Field(default_factory=list)
    slot_efficiency: Optional[float] = None
    tier: Optional[str] = None
    potential_3x_pct: Optional[float] = None
    potential_5x_pct: Optional[float] = None
    potential_10x_pct: Optional[float] = None
    sub_scores: dict[str, float] = Field(default_factory=dict)
    growth_visibility_groups: dict[str, float] = Field(default_factory=dict)
    mps_groups: dict[str, float] = Field(default_factory=dict)
    confidence: Optional[str] = None
    data_notes: list[str] = Field(default_factory=list)


class PortfolioOptimizerAnalysis(BaseModel):
    account_scope: str
    target_holdings: int
    max_position_pct: Optional[float] = None
    holdings_count: int
    invested: float
    current_value: float
    total_pnl: float
    total_pnl_pct: float
    portfolio_growth_visibility: Optional[float] = None
    portfolio_mps: Optional[float] = None
    portfolio_conviction: Optional[float] = None
    portfolio_thesis_health: Optional[float] = None
    holdings: list[PortfolioOptimizerHoldingScore] = Field(default_factory=list)
    next_rupee_queue: list[dict] = Field(default_factory=list)
    replacement_queue: list[dict] = Field(default_factory=list)
    sector_overlap: list[dict] = Field(default_factory=list)
    recent_transitions: list[dict] = Field(default_factory=list)
    new_transitions: list[dict] = Field(default_factory=list)
    as_of: datetime
    warnings: list[str] = Field(default_factory=list)
