"""Earnings thesis tracker tables (guidance_items, thesis_notes).

Separate from models.py (lane ownership). Shares ``Base`` so
``Base.metadata.create_all`` creates them once this module is imported in
``db.init_db`` (lead adds ``from . import models_thesis_tracker``).

Standalone: call ``ensure_table(db)`` before use without touching init_db.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from .models import Base


class GuidanceItem(Base):
    """One guided metric for one company/period (e.g. RELIANCE FY27 revenue growth 15%)."""

    __tablename__ = "guidance_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    metric: Mapped[str] = mapped_column(String(40), nullable=False)
    period: Mapped[str] = mapped_column(String(10), nullable=False)  # FY27 | Q2FY27
    target_value: Mapped[float] = mapped_column(Float, nullable=False)
    target_high: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # range upper
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Optional per-item override of the yellow (miss) band; same unit as rule (pp or fraction).
    miss_band: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source_note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    source_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    thesis_note: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    # Manual actual (overrides derived actual when set)
    actual_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    actual_asof: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    actual_note: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ThesisNote(Base):
    """Free-text thesis per symbol (one row per symbol)."""

    __tablename__ = "thesis_notes"

    symbol: Mapped[str] = mapped_column(String(30), primary_key=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def ensure_table(db: Session) -> None:
    """Create both tables if missing (standalone / real-run use)."""
    bind = db.get_bind()
    GuidanceItem.__table__.create(bind=bind, checkfirst=True)
    ThesisNote.__table__.create(bind=bind, checkfirst=True)
