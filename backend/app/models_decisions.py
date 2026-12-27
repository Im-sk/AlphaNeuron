"""Decision History (§28) — persistent record per thesis state change.

Separate from models.py (lane ownership). Uses the shared Base so
``Base.metadata.create_all`` creates ``decision_history`` once this module
is imported (via ``services.decision_history`` / portfolio_optimizer hook).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, Float, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base


class DecisionHistory(Base):
    """One row per StateTransition — enriched with trigger, reason, score deltas."""

    __tablename__ = "decision_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    state_transition_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    account_scope: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    previous_state: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    new_state: Mapped[str] = mapped_column(String(20), nullable=False)
    decision_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    trigger: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    score_changes_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    thesis_changes_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    gv_before: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    gv_after: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mps_before: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mps_after: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    alloc_before: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    alloc_after: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "account_scope",
            "symbol",
            "decision_date",
            "previous_state",
            "new_state",
            name="uq_decision_history_day_states",
        ),
    )
