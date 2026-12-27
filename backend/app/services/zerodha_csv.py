"""Zerodha symbol normalisation for Kite API responses (shared with portfolio logic)."""

from __future__ import annotations

import re


def _clean_symbol(raw: str) -> str:
    if raw is None:
        return ""
    s = str(raw).strip().upper()
    if ":" in s:
        s = s.split(":", 1)[1]
    s = re.sub(r"-(EQ|BE|BZ|SM|ST|BL)$", "", s)
    return s


def normalize_trading_symbol(raw: str) -> str:
    """Normalise a trading symbol from Kite/Console-style strings."""
    return _clean_symbol(raw)
