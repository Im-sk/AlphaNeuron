"""Scrape Tickertape's Market Mood Index.

The page is a client-rendered React app, but the MMI value and zone are
embedded in the HTML (pre-hydration script JSON / meta tags / visible text).
We try multiple strategies and fall back gracefully. Cached in DB for 30min.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Optional

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import MmiCache

logger = logging.getLogger(__name__)

MMI_URL = "https://www.tickertape.in/market-mood-index"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def _classify_zone(value: float) -> str:
    # Standard Tickertape bands
    if value <= 30:
        return "Extreme Fear"
    if value <= 50:
        return "Fear"
    if value <= 70:
        return "Greed"
    return "Extreme Greed"


def _extract_from_html(html: str) -> tuple[Optional[float], Optional[str]]:
    # Strategy 1: Next.js __NEXT_DATA__ JSON
    soup = BeautifulSoup(html, "html.parser")
    script = soup.find("script", id="__NEXT_DATA__")
    if script and script.string:
        try:
            data = json.loads(script.string)

            def _walk(obj):
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if isinstance(k, str) and k.lower() in (
                            "currentvalue",
                            "nowvalue",
                            "mmi",
                            "value",
                        ) and isinstance(v, (int, float)):
                            yield float(v), obj.get("zone") or obj.get("status")
                        yield from _walk(v)
                elif isinstance(obj, list):
                    for it in obj:
                        yield from _walk(it)

            # Prefer the top-level 'now' / 'currentValue' if present
            for val, zone in _walk(data):
                if 0 <= val <= 100:
                    z = zone if isinstance(zone, str) else _classify_zone(val)
                    return val, z
        except Exception as e:
            logger.debug("MMI __NEXT_DATA__ parse failed: %s", e)

    # Strategy 2: Regex for a number followed by zone keyword
    text = soup.get_text(" ", strip=True)
    m = re.search(
        r"\b(\d{1,3}(?:\.\d+)?)\s*(Extreme Fear|Fear|Neutral|Greed|Extreme Greed)\b",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        try:
            v = float(m.group(1))
            if 0 <= v <= 100:
                return v, m.group(2).title()
        except ValueError:
            pass

    return None, None


def fetch_mmi(db: Session, force_refresh: bool = False) -> MmiCache:
    """Return current MMI, refreshing from web if cache is stale."""
    latest = db.scalar(select(MmiCache).order_by(MmiCache.fetched_at.desc()))
    if not force_refresh and latest is not None:
        age = (
            datetime.now(timezone.utc)
            - (latest.fetched_at if latest.fetched_at.tzinfo else latest.fetched_at.replace(tzinfo=timezone.utc))
        ).total_seconds()
        if age < settings.mmi_cache_ttl_seconds:
            # If latest cached row has a valid value, serve it directly.
            # If it's None (failed fetch), fall through to re-fetch OR return last valid.
            if latest.value is not None:
                return latest

    value: Optional[float] = None
    zone: Optional[str] = None
    html_for_debug: str = ""

    try:
        with httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
            timeout=15.0,
            follow_redirects=True,
        ) as client:
            resp = client.get(MMI_URL)
            if resp.status_code == 200:
                html_for_debug = resp.text
                value, zone = _extract_from_html(resp.text)
                if value is None:
                    # Strategy 3: look for any number 0–100 near "mmi" or "mood" text
                    soup = BeautifulSoup(resp.text, "html.parser")
                    text = soup.get_text(" ", strip=True)
                    # Try to find standalone number between 0–100 near fear/greed/mood
                    m = re.search(
                        r"(?:mmi|mood|index)[^\d]{0,40}(\d{1,2}(?:\.\d+)?)\b",
                        text,
                        flags=re.IGNORECASE,
                    )
                    if m:
                        try:
                            v = float(m.group(1))
                            if 0 <= v <= 100:
                                value, zone = v, _classify_zone(v)
                        except ValueError:
                            pass
            else:
                logger.warning("MMI fetch non-200: %s", resp.status_code)
    except Exception as e:
        logger.warning("MMI fetch failed: %s", e)

    if value is not None:
        # Successful parse — write new row
        row = MmiCache(value=value, zone=zone, fetched_at=datetime.now(timezone.utc))
        db.add(row)
        db.commit()
        db.refresh(row)
        return row
    else:
        # Parse failed — return last valid row rather than writing a None row
        # (prevents hiding the last good value behind a failed fetch)
        last_valid = db.scalar(
            select(MmiCache)
            .where(MmiCache.value.isnot(None))
            .order_by(MmiCache.fetched_at.desc())
        )
        if last_valid is not None:
            logger.info(
                "MMI parse failed — serving last valid value %.1f (%s) from %s",
                last_valid.value,
                last_valid.zone,
                last_valid.fetched_at,
            )
            return last_valid
        # Truly no data at all — write the None row so cache TTL logic keeps working
        row = MmiCache(value=None, zone=None, fetched_at=datetime.now(timezone.utc))
        db.add(row)
        db.commit()
        db.refresh(row)
        return row
