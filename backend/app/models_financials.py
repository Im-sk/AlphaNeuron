"""Annual & quarterly financial statement rows for Quality Scores and Stock Deep Dive.

Separate from models.py (lane ownership). Uses the shared Base so
``Base.metadata.create_all`` creates ``financial_statement_year`` and
``financial_statement_quarter`` once this module is imported in ``db.init_db``.

Standalone: call ``ensure_table(db)`` before ingest/query without touching init_db.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Float, Integer, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from .models import Base


class FinancialStatementYear(Base):
    """One fiscal-year statement snapshot per symbol (Yahoo annual statements)."""

    __tablename__ = "financial_statement_year"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    fiscal_year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    net_income: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total_assets: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    operating_cash_flow: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    long_term_debt: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total_debt: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    current_assets: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    current_liabilities: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    shares_outstanding: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    revenue: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gross_profit: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    retained_earnings: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ebit: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total_liabilities: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "symbol",
            "fiscal_year",
            name="uq_financial_statement_symbol_year",
        ),
    )


class FinancialStatementQuarter(Base):
    """One quarterly statement snapshot per symbol (Yahoo quarterly statements)."""

    __tablename__ = "financial_statement_quarter"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    period_end: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    period_label: Mapped[str] = mapped_column(String(24), nullable=False)
    revenue: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    ebit: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    net_income: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total_debt: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    long_term_debt: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    eps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "symbol",
            "period_end",
            name="uq_financial_statement_symbol_quarter",
        ),
    )


class ForwardEstimateCache(Base):
    """Cached analyst forward EPS/revenue estimates & payout ratio (7-day TTL)."""

    __tablename__ = "forward_estimate_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, unique=True, index=True)
    forward_eps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    trailing_eps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    forward_pe: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    consensus_eps_growth_0y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    consensus_eps_growth_1y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    consensus_rev_growth_0y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    consensus_rev_growth_1y: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    payout_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    target_mean_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    analyst_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # None = not looked up yet
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="yahoo")
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


def ensure_table(db: Session) -> None:
    """Create financial statement & forward estimate tables & backfill columns if missing."""
    bind = db.get_bind()
    FinancialStatementYear.__table__.create(bind=bind, checkfirst=True)
    FinancialStatementQuarter.__table__.create(bind=bind, checkfirst=True)
    ForwardEstimateCache.__table__.create(bind=bind, checkfirst=True)
    # Safe SQLite migration for existing databases lacking `total_debt` on annual table.
    try:
        cols = [
            row[1]
            for row in db.execute(text("PRAGMA table_info(financial_statement_year)")).fetchall()
        ]
        if cols and "total_debt" not in cols:
            db.execute(text("ALTER TABLE financial_statement_year ADD COLUMN total_debt FLOAT"))
            db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
