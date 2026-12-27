"""Recommendation log — one row per (log_date, account_scope, symbol).

Separate from models.py (lane ownership). Uses the shared Base so
``Base.metadata.create_all`` creates ``recommendation_log`` once imported
(via ``db.init_db`` / ``services.recommendation_log``). Intended for forward
return calibration of the ACCUMULATE gates and vetoes.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, Float, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base


class RecommendationLog(Base):
    __tablename__ = "recommendation_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    log_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    account_scope: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    score_version: Mapped[str] = mapped_column(String(24), nullable=False)
    growth_visibility: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gv_coverage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mps_coverage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    observed_channels: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON list
    conviction: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    thesis_health: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    allocation_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gap_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    weight_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    target_low: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    target_high: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rec_raw: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # before vetoes
    rec_after_vetoes: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    rec_final: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # after clamp
    veto_reasons: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON list
    momentum_classification: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    market_validation: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    exit_state: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    drawdown_52w_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    close_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    benchmark_close: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sector: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("log_date", "account_scope", "symbol", name="uq_reco_log_day_scope_symbol"),
    )
