from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    broker: Mapped[str] = mapped_column(String(50), default="zerodha", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Kite Connect: one Zerodha login / access token per app account (label).
    kite_access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    kite_user_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    kite_user_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    kite_token_set_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Optional per-account Kite app (developers.kite.trade). If set, these override
    # server KITE_API_KEY / KITE_API_SECRET for this account’s OAuth and API calls.
    kite_api_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    kite_api_secret: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # api_key string used for the last OAuth exchange — must pair with kite_access_token
    # (fixes mismatch when global vs per-account credentials change after login).
    kite_session_api_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Last successful Kite holdings sync (UTC).
    kite_last_sync_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # active | expired | unknown — drives reconnect UX (token still stored when expired).
    kite_session_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="unknown"
    )

    holdings: Mapped[list["Holding"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    trades: Mapped[list["Trade"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class Holding(Base):
    __tablename__ = "holdings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    avg_price: Mapped[float] = mapped_column(Float, nullable=False)
    isin: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    exchange: Mapped[Optional[str]] = mapped_column(String(10), nullable=True, default="NSE")
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Last broker snapshot when synced via Kite (optional; yfinance still used for full quote UI).
    kite_last_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    kite_close_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    kite_quote_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    account: Mapped[Account] = relationship(back_populates="holdings")

    __table_args__ = (UniqueConstraint("account_id", "symbol", name="uq_holding_account_symbol"),)


class Trade(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(4), nullable=False)  # BUY / SELL
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    order_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    trade_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    account: Mapped[Account] = relationship(back_populates="trades")

    __table_args__ = (
        UniqueConstraint(
            "account_id", "trade_id", "symbol", name="uq_trade_account_tradeid_symbol"
        ),
    )




class PortfolioNavDaily(Base):
    """Mutual-fund-style EOD NAV — chained after market close each session.

    ``portfolio_nav`` / ``nifty_nav`` compound from an inception base of 100 using
    daily **price** returns (sells do not crash the series). One row per
    ``account_scope`` per session date (e.g. ``all``, ``1``, ``1,3``).
    """

    __tablename__ = "portfolio_nav_daily"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_scope: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    nav_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    portfolio_nav: Mapped[float] = mapped_column(Float, nullable=False, default=100.0)
    nifty_nav: Mapped[float] = mapped_column(Float, nullable=False, default=100.0)
    daily_return_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    nifty_daily_return_pct: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )
    holdings_mtm: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Cost basis of the basket on nav_date (₹). Value chart = holdings_mtm vs invested.
    invested: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_method: Mapped[str] = mapped_column(
        String(20), nullable=False, default="price_chain"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("account_scope", "nav_date", name="uq_nav_scope_date"),
    )


class HoldingsSnapshotDaily(Base):
    """Frozen holdings basket at EOD — used to gap-fill performance without Kite."""

    __tablename__ = "holdings_snapshot_daily"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    exchange: Mapped[Optional[str]] = mapped_column(String(10), nullable=True, default="NSE")
    # Average buy price at snapshot time → invested = Σ qty × avg_price (NULL on pre-2026-12-18 rows)
    avg_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "account_id", "snapshot_date", "symbol", name="uq_holdings_snap_acct_date_sym"
        ),
    )


class PriceCache(Base):
    __tablename__ = "price_cache"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    previous_close: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    peg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    beta: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roce: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sector: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    industry: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    market_cap: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    long_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )




class IndexCache(Base):
    __tablename__ = "index_cache"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(60), nullable=False)
    last_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    previous_close: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    day_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    day_change_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MmiCache(Base):
    __tablename__ = "mmi_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    zone: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class IndexHistoryCache(Base):
    """JSON-serialised historical close series per (index symbol, range).

    One row per (symbol, range_key). Refreshed on read when stale.
    """

    __tablename__ = "index_history_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    range_key: Mapped[str] = mapped_column(String(10), nullable=False)
    data_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("symbol", "range_key", name="uq_index_history_symbol_range"),
    )


class StockMomentum(Base):
    __tablename__ = "stock_momentum"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    momentum_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    raw_momentum_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    previous_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_1m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_3m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_6m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_1y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    relative_volume: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    distance_from_52w_high: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ema_alignment: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    breakout_strength: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_1m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_3m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_6m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_1y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_rvol: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_52w: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_ema: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_benchmark: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_sector: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    benchmark_relative_3m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sector: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    delivery_participation: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    volatility_3m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    drawdown_from_52w_high: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    avg_volume_1m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ema_220_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    high_vol_days_30d: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    high_vol_days_20d: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    high_vol_days_10d: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    prior_52w_low_completed: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    prior_26w_low_completed: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_from_26w_low_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ema_50_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    penalty_total: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    penalties_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    classification: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class IPOListing(Base):
    """Recent IPOs (listed within last ~12 months) fetched from NSE."""
    __tablename__ = "ipo_listings"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    company_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    listing_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    issue_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    exchange: Mapped[str] = mapped_column(String(10), default="NSE", nullable=False)
    source: Mapped[str] = mapped_column(String(40), default="nse_api", nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MomentumScoreHistory(Base):
    __tablename__ = "momentum_score_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    raw_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    smoothed_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    penalty_total: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    classification: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class DeliveryDailyMetric(Base):
    """Per-symbol NSE delivery percentage by trade date.

    Cached separately from the rollup so we avoid re-fetching historical MTO
    files and can recompute 1W/1M windows cheaply in SQLite/local pandas.
    """

    __tablename__ = "delivery_daily_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    traded_quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    delivered_quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    delivery_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("symbol", "trade_date", name="uq_delivery_daily_symbol_date"),
    )


class DeliveryMetric(Base):
    __tablename__ = "delivery_metrics"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    avg_delivery_1w: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    avg_delivery_1m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    delivery_trend: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    delivery_strength: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    ai_delivery_signal: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    delivery_spike: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    delivery_divergence: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    delivery_signal_detail: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class WatchlistList(Base):
    """Named watchlist bucket; items are scoped per list (symbol may repeat across lists)."""

    __tablename__ = "watchlist_lists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="List 1")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    items: Mapped[list["WatchlistItem"]] = relationship(
        "WatchlistItem",
        back_populates="watchlist_list",
        cascade="all, delete-orphan",
    )


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (
        UniqueConstraint("list_id", "symbol", name="uq_watchlist_item_list_symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    list_id: Mapped[int] = mapped_column(
        ForeignKey("watchlist_lists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    company_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    watchlist_list: Mapped["WatchlistList"] = relationship(
        "WatchlistList", back_populates="items"
    )


class StockFundamentals(Base):
    __tablename__ = "stock_fundamentals"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    pe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    peg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roce: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    beta: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    eps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    book_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    debt_to_equity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    market_cap: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dividend_yield: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sales_growth: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    profit_growth: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    operating_margin: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    net_profit_margin: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    validation_status: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    reconciliation_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class OhlcvDaily(Base):
    __tablename__ = "ohlcv_daily"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    open: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    high: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    low: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    close: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    adjusted_close: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    volume: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="yahoo")
    corporate_action_adjusted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("symbol", "trade_date", "source", name="uq_ohlcv_symbol_date_source"),
    )


class FundamentalsSourceValue(Base):
    __tablename__ = "fundamentals_source_values"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    metric: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    validation_status: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    payload_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("symbol", "metric", "source", "as_of", name="uq_fund_source_metric_asof"),
    )


class CorporateAction(Base):
    __tablename__ = "corporate_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    action_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    action_type: Mapped[str] = mapped_column(String(40), nullable=False)
    ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SymbolAlias(Base):
    __tablename__ = "symbol_aliases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    old_symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    new_symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    effective_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    source: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)


class DataAuditLog(Base):
    __tablename__ = "data_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    symbol: Mapped[Optional[str]] = mapped_column(String(30), nullable=True, index=True)
    source: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="info", index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class AnalyticsSnapshot(Base):
    __tablename__ = "analytics_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    signal_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("symbol", "snapshot_date", "signal_type", name="uq_analytics_snapshot"),
    )


class SignalHistory(Base):
    __tablename__ = "signal_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    signal_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    signal_value: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    explanation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    feature_version: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class ShareholdingHistory(Base):
    """Quarterly shareholding pattern per symbol.

    One row per (symbol, quarter, source) so we can reconcile across sources
    and trace back which filing produced the values powering the institutional
    accumulation engine.
    """

    __tablename__ = "shareholding_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    # Canonical quarter token (e.g. "2024Q3"). Stable for ordering and joins.
    quarter: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    quarter_label: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    quarter_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    promoter_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fii_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dii_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mutual_fund_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    insurance_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    government_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    retail_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    others_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # % of promoter holding that's pledged. High values (>50%) often signal
    # promoter financial stress and historically correlate with downside.
    pledged_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Quarter-on-quarter changes (percentage points). Computed at ingestion time.
    promoter_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fii_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dii_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mutual_fund_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    retail_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    insurance_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pledged_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="screener")
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    payload_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("symbol", "quarter", "source", name="uq_shareholding_symbol_q_src"),
    )


class InstitutionalMomentum(Base):
    """Latest institutional accumulation snapshot per symbol.

    Cached output of the institutional shareholding scoring engine. Joined to
    `stock_momentum` to power the composite "institutional accumulation
    momentum" score and the watchlist tooltip.
    """

    __tablename__ = "institutional_momentum"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    quarter: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    previous_quarter: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    promoter_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fii_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dii_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mutual_fund_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    retail_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    insurance_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    promoter_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fii_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dii_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mutual_fund_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    retail_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pledged_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pledged_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fii_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dii_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    promoter_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    retail_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    institutional_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    smoothed_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    accumulation_signal: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    signals_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class FeatureStore(Base):
    __tablename__ = "feature_store"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    feature_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    frequency: Mapped[str] = mapped_column(String(20), nullable=False, default="daily", index=True)
    feature_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "symbol", "feature_date", "frequency", "feature_name", name="uq_feature_value"
        ),
    )


class KpiBasketCacheSnapshot(Base):
    """Precomputed KPI basket vs benchmark curves for Analyze (one row per refresh)."""

    __tablename__ = "kpi_basket_cache_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    range_key: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    top_n: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # Reshuffle cadence: "W" weekly, "2W" bi-weekly, "M" monthly.
    cadence: Mapped[str] = mapped_column(String(4), nullable=False, default="W", index=True)
    cached_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    warnings_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    series_meta_json: Mapped[str] = mapped_column(Text, nullable=False)


class KpiBasketCachePoint(Base):
    """Time series points for one snapshot + series_id (momentum, nifty50, …)."""

    __tablename__ = "kpi_basket_cache_points"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("kpi_basket_cache_snapshots.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    series_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    index_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    __table_args__ = (
        UniqueConstraint("snapshot_id", "series_id", "trade_date", name="uq_kpi_basket_point"),
    )


class KpiBasketHolding(Base):
    """Reshuffle membership timeline for one cache snapshot + KPI series.

    One row per (snapshot, series_id, rebalance_date); `symbols_json` holds the
    equal-weight basket held from that rebalance date until the next one. Lets the
    UI show how each KPI basket reshuffled over time. Regenerated with the cache.
    """

    __tablename__ = "kpi_basket_holdings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("kpi_basket_cache_snapshots.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    series_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    rebalance_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    symbols_json: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "series_id", "rebalance_date", name="uq_kpi_basket_holding"
        ),
    )


class KpiBasketMembershipLog(Base):
    """Append-only record of each KPI's top-N as it was on a given day.

    Written once per refresh per (series_id, top_n). Unlike the regenerated cache,
    this accumulates over time so the *actual* going-forward reshuffle history is
    preserved — the only truthful source for the fundamental basket, whose past
    rankings cannot be reconstructed from prices.
    """

    __tablename__ = "kpi_basket_membership_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    log_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    series_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    top_n: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    symbols_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "log_date", "series_id", "top_n", name="uq_kpi_basket_membership_log"
        ),
    )


class KpiBasketIndexDaily(Base):
    """Durable daily KPI basket index levels for analytics.

    Upserted whenever a basket cache snapshot is stored. ``index_value`` matches the
    normalized KPI basket series in ``kpi_basket_cache_points`` for the same
    ``range_key`` / ``top_n`` / ``cadence`` window (momentum, trend, fundamental only).
    """

    __tablename__ = "kpi_basket_index_daily"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    series_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    top_n: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    cadence: Mapped[str] = mapped_column(String(4), nullable=False, index=True)
    range_key: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    index_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "trade_date",
            "series_id",
            "top_n",
            "cadence",
            "range_key",
            name="uq_kpi_basket_index_daily",
        ),
    )


class MultibaggerResearch(Base):
    """User-curated multibagger research list with qualitative notes and manual scores."""

    __tablename__ = "multibagger_research"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, unique=True, index=True)
    name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    sector: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    theme: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    notes_moat: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes_mgmt: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes_order_book: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes_capex: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes_risks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes_industry_runway: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes_customer_concentration: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    export_revenue_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    score_mgmt_execution: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    score_order_book: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    score_capex: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    score_moat: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    score_industry_tailwind: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    quarterly_scores: Mapped[list["MultibaggerQuarterlyScore"]] = relationship(
        "MultibaggerQuarterlyScore",
        back_populates="research",
        cascade="all, delete-orphan",
        order_by="MultibaggerQuarterlyScore.snapshot_date.desc()",
    )


class MultibaggerQuarterlyScore(Base):
    """Frozen quarterly multibagger score snapshot for a researched company."""

    __tablename__ = "multibagger_quarterly_scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    research_id: Mapped[int] = mapped_column(
        ForeignKey("multibagger_research.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    quarter_label: Mapped[str] = mapped_column(String(20), nullable=False)
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    score_revenue_scalability: Mapped[float] = mapped_column(Float, nullable=False)
    score_earnings_visibility: Mapped[float] = mapped_column(Float, nullable=False)
    score_margin_expansion: Mapped[float] = mapped_column(Float, nullable=False)
    score_institutional_conviction: Mapped[float] = mapped_column(Float, nullable=False)
    score_valuation_comfort: Mapped[float] = mapped_column(Float, nullable=False)
    score_mgmt_execution: Mapped[float] = mapped_column(Float, nullable=False)
    score_order_book: Mapped[float] = mapped_column(Float, nullable=False)
    score_capex: Mapped[float] = mapped_column(Float, nullable=False)
    score_moat: Mapped[float] = mapped_column(Float, nullable=False)
    score_industry_tailwind: Mapped[float] = mapped_column(Float, nullable=False)
    multibagger_score: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    tier: Mapped[str] = mapped_column(String(20), nullable=False)
    auto_data_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    research: Mapped["MultibaggerResearch"] = relationship(
        "MultibaggerResearch", back_populates="quarterly_scores"
    )

    __table_args__ = (
        UniqueConstraint("research_id", "quarter_label", name="uq_multibagger_q_research_label"),
    )


class TradePlan(Base):
    """Saved position/exit plan — sizing for new trades or stop/target on holdings.

    ``kind``: "new" (planned entry, not held yet) | "holding" (exit plan for an
    existing position). Prices are absolute ₹; risk_pct is % of capital_base
    risked if the stop is hit.
    """

    __tablename__ = "trade_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="new")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active", index=True)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_price: Mapped[float] = mapped_column(Float, nullable=False)
    target_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    planned_qty: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    risk_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    capital_base: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class PortfolioOptimizerSettings(Base):
    """User target portfolio size for the Portfolio Optimizer (Analyze)."""

    __tablename__ = "portfolio_optimizer_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_scope: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    target_holdings: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    # Personal single-stock cap (% of portfolio). NULL = use the pie_config default.
    max_position_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class PortfolioScoreSnapshot(Base):
    """Daily score history per holding for Portfolio Optimizer analytics."""

    __tablename__ = "portfolio_score_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_scope: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    score_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    growth_visibility: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    nms_mb_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    capital_allocation_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sub_scores_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    as_of: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "account_scope", "symbol", "score_date", name="uq_portfolio_score_day"
        ),
    )


class StockResultsCalendar(Base):
    """Tracks the latest quarterly/annual results date per stock.

    When a company publishes new results (Q1/Q2/Q3/Q4/Annual), this table
    is updated with the results_date and quarter_label. The fundamentals
    refresh job checks: if results_date > stock_fundamentals.updated_at,
    the stock is dirty and should be re-fetched.

    This implements the event-driven refresh pattern — only refresh a stock
    when it has new results, not on a fixed schedule for all stocks.

    Population: NSE/BSE corporate actions, manual entry, or by comparing
    quarter labels from scraped data.
    """

    __tablename__ = "stock_results_calendar"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    latest_quarter: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # e.g. "Q1FY27"
    results_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    results_type: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # quarterly | annual
    needs_refresh: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ScreenerCache(Base):
    """Raw Screener.in fundamentals per symbol — separate from the reconciled stock_fundamentals.

    Architecture: Screener data is stored HERE with its own TTL (default 7 days).
    When get_fundamentals() runs, it checks this table first if SCREENER_API_ENABLED=true.
    This decouples Screener availability from the rest of the system — even when
    Screener is blocked, the last known values are served from this cache.

    Refresh: POST /api/screener/refresh (manual) or weekly Sunday 08:30 IST (auto).
    """

    __tablename__ = "screener_cache"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    pe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roce: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    eps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    book_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    market_cap: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dividend_yield: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    debt_to_equity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    operating_margin: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    net_profit_margin: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sales_growth: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    profit_growth: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    fetch_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="ok"
    )  # ok | not_found | error


class StockUnifiedSnapshot(Base):
    """Downstream unified table — one row per symbol, refreshed nightly.

    ARCHITECTURE
    ============
    This is the single source of truth for all feature consumption.
    Built by merging all source tables with best-wins logic:

        screener_cache (Tier 1 fundamentals, weekly TTL)
            ↓
        stock_fundamentals (blended Yahoo/Tickertape, daily TTL)
            ↓
        price_cache (live prices, hourly)
            ↓
        stock_momentum (computed ranks/scores)
            ↓
        rerating_kpi (NMS/EGR/FRGS/Phase/Risk)
            ↓
        institutional_momentum (FII/DII/promoter)
            ↓
    stock_unified_snapshot  ← ALL features read from here

    Refresh:
        - Nightly 17:45 IST (after rerating refresh at 17:30)
        - POST /api/stock/unified/refresh (manual)
        - Automatically after screener_cache refresh

    When a source is unavailable:
        - Screener missing → use stock_fundamentals values
        - stock_momentum missing → score fields = None
        - price_cache missing → last known price from ohlcv_daily
    """

    __tablename__ = "stock_unified_snapshot"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)

    # ── Price (best available) ─────────────────────────────────────────────
    last_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    previous_close: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    day_change_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    price_source: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    # ── Fundamentals (Screener first, Yahoo fallback) ──────────────────────
    pe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    peg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    roce: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    beta: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    eps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    book_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    market_cap: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    debt_to_equity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    operating_margin: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    net_profit_margin: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sales_growth: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    profit_growth: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sector: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    fundamentals_source: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)

    # ── Momentum / Trend scores ────────────────────────────────────────────
    momentum_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    trend_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fundamental_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_1m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_3m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_6m: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    return_1y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    relative_volume: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rank_52w: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ema_alignment: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # ── Rerating KPIs (NMS / EGR / FRGS / Phase / Risk) ───────────────────
    nms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    nms_band: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    egr_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    egr_label: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    frgs: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    phase_label: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    risk_label: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)

    # ── Institutional ──────────────────────────────────────────────────────
    promoter_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fii_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dii_holding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fii_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dii_change: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    institutional_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # ── Portfolio Intelligence scores (for holdings only) ──────────────────
    growth_visibility: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    nms_mb_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    conviction_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # ── Freshness metadata ─────────────────────────────────────────────────
    price_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    fundamentals_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    scores_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    snapshot_built_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class HoldingThesisState(Base):
    """Latest thesis health + conviction per holding per account scope."""

    __tablename__ = "holding_thesis_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_scope: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    thesis_health: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    thesis_label: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    conviction_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    capital_allocation_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    recommendation: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    slot_efficiency: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    score_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    as_of: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "account_scope", "symbol", name="uq_thesis_state_symbol"
        ),
    )


class ReratingKpi(Base):
    """B1/B2/B3 — Narrative Momentum Score, EGR, FRGS, Phase, Risk per symbol.

    Computed nightly from StockMomentum + StockFundamentals + InstitutionalMomentum
    using yfinance-derived ranks. No OHLC raw bars required (uses already-computed
    rank_* and return_* fields from stock_momentum).
    """

    __tablename__ = "rerating_kpi"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)

    # B2 — NMS composite (0–100)
    nms: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    nms_band: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # weak/emerging/recognition/late_momentum/euphoric_risk

    # B1 sub-components (all 0–100)
    price_regime: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    earnings_acceleration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    narrative_crowding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mcs: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # Management Confidence — stub 50
    historical_similarity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # stub 50

    # B1 — FRGS (0–100)
    frgs: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    frgs_confidence: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)

    # B1 — EGR
    egr_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # raw ratio
    egr_norm: Mapped[Optional[float]] = mapped_column(Float, nullable=True)   # 0–100
    egr_label: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # strong/healthy/fair/expensive/dangerous
    expected_growth_index: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    price_rerating_index: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # B3 — Phase
    phase_label: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    phase_confidence: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)

    # B3 — Risk
    risk_label: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # Low/Medium/High/Severe

    # Lifecycle scatter coordinates (B4 — optional panel)
    lifecycle_x: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lifecycle_y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Confidence + freshness
    confidence: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class StateTransition(Base):
    """Recorded HOLD→ACCUMULATE / CORE→CONSOLIDATE / EXIT WATCH events per holding."""

    __tablename__ = "state_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_scope: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    transition_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    from_state: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    to_state: Mapped[str] = mapped_column(String(20), nullable=False)
    reasons_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    gv_before: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gv_after: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mps_before: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mps_after: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    alloc_before: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    alloc_after: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StockMetricChange(Base):
    """D12 — What's Changed: before/after deltas recorded when a stock's unified snapshot
    moves materially (typically after a new quarterly result is ingested)."""

    __tablename__ = "stock_metric_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    change_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    quarter_label: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    changes_json: Mapped[str] = mapped_column(Text, nullable=False)  # {metric: {before, after, delta}}
    headline: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
