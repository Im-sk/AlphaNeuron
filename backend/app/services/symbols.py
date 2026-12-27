"""Single source for NSE / Yahoo symbol conventions.

The app stores most per-stock rows under the *plain* NSE symbol (``RELIANCE``),
while Yahoo-facing caches use the suffixed form (``RELIANCE.NS``). Use these
helpers instead of inline ``.replace(".NS", "")`` chains.
"""

from __future__ import annotations

from typing import Optional

_SUFFIXES = (".NS", ".BO")


def plain_symbol(symbol: Optional[str]) -> str:
    """``" reliance.ns "`` -> ``"RELIANCE"``. Strips only a trailing .NS/.BO suffix."""
    s = (symbol or "").strip().upper()
    for suffix in _SUFFIXES:
        if s.endswith(suffix):
            return s[: -len(suffix)]
    return s


def yf_symbol(symbol: str, exchange: Optional[str] = "NSE") -> str:
    """``"RELIANCE"`` -> ``"RELIANCE.NS"`` (``.BO`` for BSE). Indices (``^NSEI``) and
    already-suffixed symbols are returned unchanged (upper-cased)."""
    s = symbol.strip().upper()
    if s.startswith("^") or "." in s:
        return s
    if exchange and exchange.upper() == "BSE":
        return f"{s}.BO"
    return f"{s}.NS"
