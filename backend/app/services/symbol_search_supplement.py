"""Fallback symbol search: NSE equity master (CSV) then Screener.in API.

Used when Yahoo Finance search returns no India-listed hits.  Keeps logic out
of ``yfinance_client`` to avoid circular imports with ``to_yf_symbol``.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from datetime import datetime, timezone
from typing import Optional

import httpx

from ..config import settings
from ..schemas.common import SymbolSearchResult
from .background_refresh import BackgroundRefresh

logger = logging.getLogger(__name__)

NSE_EQUITY_L_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
SCREENER_SEARCH_URL = "https://www.screener.in/api/company/search/"

_NOISE_TOKENS = frozenset(
    {
        "ltd",
        "limited",
        "plc",
        "inc",
        "corp",
        "corporation",
        "private",
        "pvt",
        "the",
        "and",
    }
)

# In-process cache for NSE master (large file; refresh daily).
_equity_rows: list[tuple[str, str]] | None = None
_equity_loaded_at: datetime | None = None
_EQUITY_CACHE_TTL_SEC = 24 * 3600
_EQUITY_FILE = settings.data_dir / "nse_equity_master.csv"

_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (AlphaNeuron symbol search)",
    "Accept": "text/csv,application/json,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


def _parse_equity_csv(text: str) -> list[tuple[str, str]]:
    """EQUITY_L: comma-separated, symbol then company name."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header or (header[0] or "").strip() != "SYMBOL":
        logger.warning("NSE EQUITY_L.csv unexpected header: %r", (header or [])[:3])
        return []
    rows = [((p[0] or "").strip().upper(), (p[1] or "").strip()) for p in reader if len(p) > 1]
    return [(sym, name) for sym, name in rows if sym and sym != "SYMBOL"]


def _download_equity_master(_keys: list[str] | None = None) -> None:
    global _equity_rows, _equity_loaded_at
    try:
        with httpx.Client(timeout=30.0, follow_redirects=True, headers=_BROWSER_HEADERS) as client:
            resp = client.get(NSE_EQUITY_L_URL)
            resp.raise_for_status()
        rows = _parse_equity_csv(resp.text)
    except Exception as exc:  # noqa: BLE001
        logger.info("NSE equity master fetch failed: %s", exc)
        return
    if not rows:
        return  # keep the list we have
    _equity_rows, _equity_loaded_at = rows, datetime.now(timezone.utc)
    logger.info("Loaded NSE equity master: %d rows", len(rows))
    try:
        _EQUITY_FILE.write_text(resp.text)
    except OSError as exc:
        logger.info("NSE equity master not saved: %s", exc)


_equity_refresh = BackgroundRefresh("nse-list-refresh", _download_equity_master, wait_seconds=10 * 60)


def _load_nse_equity_master() -> list[tuple[str, str]]:
    """NSE's list as [(SYMBOL, company_name), ...]: the saved copy at once, a newer one fetched behind it.
    Only the very first time, with nothing saved, does the caller wait for the download."""
    global _equity_rows, _equity_loaded_at
    if _equity_rows is None:
        try:
            _equity_rows = _parse_equity_csv(_EQUITY_FILE.read_text()) or None
            _equity_loaded_at = datetime.fromtimestamp(_EQUITY_FILE.stat().st_mtime, timezone.utc)
        except OSError:
            pass
    if _equity_rows is None:
        _download_equity_master()
    elif (datetime.now(timezone.utc) - _equity_loaded_at).total_seconds() >= _EQUITY_CACHE_TTL_SEC:
        _equity_refresh.add(["nse"])
    return _equity_rows or []


def search_nse_equity_master(
    query: str,
    *,
    limit: int,
    exclude_symbols: set[str],
) -> list[SymbolSearchResult]:
    """Substring / token match over NSE SYMBOL + company name (EQUITY_L)."""
    q = (query or "").strip()
    if len(q) < 2:
        return []
    master = _load_nse_equity_master()
    if not master:
        return []

    q_upper = q.strip().upper()
    if re.fullmatch(r"[A-Z0-9&]{2,20}", q_upper):
        for sym, name in master:
            if sym == q_upper and sym not in exclude_symbols:
                return [
                    SymbolSearchResult(
                        symbol=sym,
                        yahoo_symbol=f"{sym}.NS",
                        name=name or sym,
                        exchange="NSE",
                        quote_type="EQUITY",
                    )
                ]

    raw_tokens = [t.lower() for t in re.split(r"\s+", q) if len(t) >= 2]
    tokens: list[str] = []
    for t in raw_tokens:
        t2 = re.sub(r"^[^\w]+|[^\w]+$", "", t)
        if len(t2) < 2:
            continue
        core = re.sub(r"[^\w]", "", t2)
        if core in _NOISE_TOKENS:
            continue
        if t2 not in tokens:
            tokens.append(t2)
    if not tokens:
        qbase = re.sub(
            r"\s*,?\s*\b(ltd|limited|plc|inc|corp|corporation|pvt\.?\s*ltd|private\s+limited)\s*\.?\s*$",
            "",
            q,
            flags=re.I,
        ).strip()
        tokens = [
            t.lower()
            for t in re.split(r"\s+", qbase)
            if len(t) >= 2 and re.sub(r"[^\w]", "", t.lower()) not in _NOISE_TOKENS
        ]
    if not tokens:
        return []

    scored: list[tuple[int, int, str, str]] = []
    for sym, name in master:
        if sym in exclude_symbols:
            continue
        hay = f"{sym} {name}".lower()
        if not all(tok in hay for tok in tokens):
            continue
        # Prefer symbol prefix, then shorter symbol, then name match position.
        pref = 0 if sym.lower().startswith(tokens[0]) else 1
        pos = hay.find(tokens[0])
        pos = pos if pos >= 0 else 9999
        scored.append((pref, pos, len(sym), sym, name))

    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    out: list[SymbolSearchResult] = []
    seen: set[str] = set()
    for _, _, _, sym, name in scored:
        if sym in seen:
            continue
        seen.add(sym)
        out.append(
            SymbolSearchResult(
                symbol=sym,
                yahoo_symbol=f"{sym}.NS",
                name=name or sym,
                exchange="NSE",
                quote_type="EQUITY",
            )
        )
        if len(out) >= limit:
            break
    return out


def _screener_slug(url: str) -> Optional[str]:
    if not isinstance(url, str) or not url.startswith("/company/"):
        return None
    rest = url[len("/company/") :].strip("/").split("/", 1)[0]
    if not rest or rest.isdigit() or rest.lower() == "id":
        return None
    return rest.upper()


def search_screener(
    query: str,
    *,
    limit: int,
    exclude_symbols: set[str],
) -> list[SymbolSearchResult]:
    """Screener.in JSON search — good for full legal names Yahoo misses."""
    q = (query or "").strip()
    if len(q) < 2:
        return []
    limit = max(1, min(limit, 25))
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True, headers=_BROWSER_HEADERS) as client:
            resp = client.get(
                SCREENER_SEARCH_URL,
                params={"q": q},
            )
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.info("Screener company search failed for %r: %s", q, exc)
        return []

    if not isinstance(payload, list):
        return []

    out: list[SymbolSearchResult] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("url") or "")
        slug = _screener_slug(url)
        if not slug or slug in exclude_symbols:
            continue
        out.append(
            SymbolSearchResult(
                symbol=slug,
                yahoo_symbol=f"{slug}.NS",
                name=name or slug,
                exchange="NSE",
                quote_type="EQUITY",
            )
        )
        if len(out) >= limit:
            break
    return out
