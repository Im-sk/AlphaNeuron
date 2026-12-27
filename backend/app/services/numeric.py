"""Shared tiny numeric helpers (one copy instead of one per module)."""
from __future__ import annotations

import math
from typing import Any, Optional


def safe_float(v: Any, *, reject_nan: bool = True, reject_inf: bool = True) -> Optional[float]:
    """``float(v)`` or None when v is None / not numeric (and, by default, NaN or ±inf)."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if reject_nan and f != f:
        return None
    if reject_inf and math.isinf(f):
        return None
    return f


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def safe_div(num: Optional[float], den: Optional[float]) -> Optional[float]:
    """num / den, or None when either side is missing or den is zero."""
    if num is None or den is None or den == 0:
        return None
    try:
        return float(num) / float(den)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
