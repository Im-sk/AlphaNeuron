"""Domain types shared across the shareholding sub-services.

`QuarterRow` is the canonical "one quarter of shareholding for one symbol from
one source" record.  It is what every adapter must produce, what the
normalizer validates, and what the orchestrator persists into
`shareholding_history`.

`ShareholdingSnapshot` is the public, source-reconciled view returned by the
service to API consumers and to the institutional momentum engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional


@dataclass
class QuarterRow:
    """One quarter of shareholding from one source. Percent fields are 0–100."""

    quarter: str                                # canonical token, e.g. "2024Q3"
    quarter_label: Optional[str] = None         # source label, e.g. "Sep 2024"
    quarter_end: Optional[date] = None          # last calendar day of the quarter

    promoter_holding: Optional[float] = None
    fii_holding: Optional[float] = None
    dii_holding: Optional[float] = None
    mutual_fund_holding: Optional[float] = None
    insurance_holding: Optional[float] = None
    government_holding: Optional[float] = None
    retail_holding: Optional[float] = None
    others_holding: Optional[float] = None
    pledged_pct: Optional[float] = None         # % of promoter holding pledged

    source: str = "unknown"
    confidence_score: float = 0.0
    payload: dict | None = None

    # Validation flags populated by the normalizer.
    anomalies: list[str] = field(default_factory=list)
    sum_check_pct: Optional[float] = None       # total of all buckets (~100 expected)


@dataclass
class ShareholdingSnapshot:
    """Aggregated, source-reconciled shareholding view for one symbol."""

    symbol: str
    history: list[QuarterRow] = field(default_factory=list)
    source: str = "missing"
    confidence_score: float = 0.0

    @property
    def current(self) -> Optional[QuarterRow]:
        return self.history[-1] if self.history else None

    @property
    def previous(self) -> Optional[QuarterRow]:
        return self.history[-2] if len(self.history) >= 2 else None
