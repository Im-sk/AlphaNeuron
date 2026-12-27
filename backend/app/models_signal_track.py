"""Signal episodes — what the app told the user, and when (AI4 track record).

One row per *episode*: a stock entering a scanner list, a setup being sent, or a holding's recommendation
changing. Outcomes are NOT stored; ``services/signal_track.py`` computes them from candles on read, so a later
split re-adjustment can never leave a stale number behind.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import Date, DateTime, Float, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base


class SignalEpisode(Base):
    __tablename__ = "signal_episode"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(12), nullable=False, index=True)  # scanner | holding
    signal_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    signal_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)  # session whose close produced it
    last_seen: Mapped[date] = mapped_column(Date, nullable=False)
    entry_trigger: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # setups: "buy above"
    stop: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    score_version: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    meta_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("source", "signal_type", "symbol", "signal_date", name="uq_signal_episode"),
    )
