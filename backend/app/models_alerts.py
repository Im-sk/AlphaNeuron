"""Signal change alerts — separate from models.py (lane ownership).

Lead must import this module in ``init_db`` so ``Base.metadata.create_all``
creates ``signal_alerts``:

    from . import models_alerts  # noqa: F401
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base


class SignalAlert(Base):
    """Persisted notification when a score/signal flips after a refresh."""

    __tablename__ = "signal_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    # momentum_cross | classification_flip | phase_flip | score_jump | state_transition
    alert_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    # info | warn | high
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="info")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    detail_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    read_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dedupe_key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)

    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_signal_alerts_dedupe"),
    )
