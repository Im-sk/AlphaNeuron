"""Public re-exports for the shareholding sub-package.

Every other module in the codebase imports from `app.services.shareholding`
(treating it as one module). The package layout is internal — keep the same
import surface so existing call-sites continue to work.
"""

from .models import QuarterRow, ShareholdingSnapshot
from .normalizer import compute_changes, parse_quarter_label, validate_row
from .official_filings import FilingMeta, OfficialFilingsResult, get_filings
from .service import get_shareholding, refresh_stale_shareholding

__all__ = [
    "QuarterRow",
    "ShareholdingSnapshot",
    "FilingMeta",
    "OfficialFilingsResult",
    "compute_changes",
    "parse_quarter_label",
    "validate_row",
    "get_shareholding",
    "get_filings",
    "refresh_stale_shareholding",
]
