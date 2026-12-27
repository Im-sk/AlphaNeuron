"""Company filings (NSE corporate announcements) of followed stocks, with their AI key points."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class CorporateFiling(Base):
    __tablename__ = "corporate_filings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    seq_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)  # NSE's own id
    symbol: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    company: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    filed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)  # IST, as NSE gives it
    category: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    headline: Mapped[str] = mapped_column(Text, default="", nullable=False)
    url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    # new = not summarised yet | summarised | nothing = AI found nothing that matters | unreadable
    status: Mapped[str] = mapped_column(String(16), default="new", nullable=False)
    points_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # "good" / "bad" / empty. verdict is the dot shown; the two readings are kept to check it later.
    verdict: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    ai_verdict: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    rule_verdict: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    big: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)  # AI: large for this company
    falling: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)  # price downtrend before the news
    rising: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)  # price uptrend before the news
    short: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)  # AI: what happened, in a few words
    # What the market did (services/filing_outcome), filled in as it becomes known.
    delivery_x: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    day1_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    week_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
