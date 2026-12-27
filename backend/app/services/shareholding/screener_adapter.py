"""Screener.in shareholding adapter — the proven, working source.

Parses the *Shareholding Pattern – Quarterly* table on
``https://www.screener.in/company/<symbol>/[consolidated/]``.  Screener
exposes a clean HTML table with quarter labels in the header row and bucket
labels in the first column, which lets us extract 8–12 quarters of history
deterministically without an authenticated API.

This adapter is the ``fallback_adapter`` in the user's preferred priority
ordering (NSE > Tickertape > fallback) but in practice it remains the most
reliable: NSE filings are XBRL/PDF and Tickertape's internal endpoints can
silently change.  We keep Screener enabled by default until a more
authoritative source is wired and validated end-to-end.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

import httpx
from bs4 import BeautifulSoup

from .models import QuarterRow
from .normalizer import match_bucket, parse_pct, parse_quarter_label

logger = logging.getLogger(__name__)


_PLEDGE_SENTENCE = re.compile(r"Promoters have pledged(?: or encumbered)?\s+([\d.]+)\s*%", re.I)


class ScreenerShareholdingAdapter:
    name = "screener"

    @property
    def enabled(self) -> bool:  # type: ignore[override]
        """Gate on SCREENER_API_ENABLED — same as fundamentals Screener source."""
        try:
            from ...config import settings
            return settings.screener_api_enabled
        except Exception:
            return False

    def fetch(self, symbol: str) -> list[QuarterRow]:
        for path in (f"/company/{symbol}/consolidated/", f"/company/{symbol}/"):
            url = f"https://www.screener.in{path}"
            try:
                with httpx.Client(
                    timeout=12.0,
                    follow_redirects=True,
                    headers={"User-Agent": "Mozilla/5.0 (AlphaNeuron shareholding)"},
                ) as client:
                    resp = client.get(url)
                if resp.status_code == 404:
                    continue
                resp.raise_for_status()
            except Exception as exc:  # noqa: BLE001 - never break the batch
                logger.debug("Screener shareholding fetch for %s: %s", symbol, str(exc)[:80])
                continue

            rows = self._parse(resp.text)
            if rows:
                return rows
        return []

    # ── Parsing ──────────────────────────────────────────────────────

    def _parse(self, html: str) -> list[QuarterRow]:
        soup = BeautifulSoup(html, "html.parser")
        section = (
            soup.find(id="shareholding")
            or soup.find(id="quarterly-shareholding")
            or soup.find(attrs={"data-section": "shareholding"})
        )
        candidates = []
        if section is not None:
            candidates.extend(section.find_all("table"))
        # Fall back to scanning every table — the section anchor is sometimes
        # missing on legacy / consolidated pages.
        candidates.extend(soup.find_all("table"))

        seen: set[int] = set()
        for table in candidates:
            if id(table) in seen:
                continue
            seen.add(id(table))
            parsed = self._parse_table(table)
            if parsed:
                # Try to also extract the pledged % which sits in a sibling
                # table on some pages; non-fatal if absent.
                self._merge_pledged(soup, parsed)
                return parsed
        return []

    def _parse_table(self, table) -> list[QuarterRow]:  # type: ignore[no-untyped-def]
        header_cells = table.find_all("th")
        if not header_cells:
            first = table.find("tr")
            header_cells = first.find_all(["th", "td"]) if first else []
        if not header_cells:
            return []

        # Skip the leading category-label cell.
        quarter_labels = [c.get_text(" ", strip=True) for c in header_cells[1:]]
        quarter_tokens: list[tuple[str, Optional[str], Optional[object]]] = []
        for label in quarter_labels:
            tok, qend = parse_quarter_label(label)
            quarter_tokens.append((label, tok, qend))
        if not any(tok for _, tok, _ in quarter_tokens):
            return []

        per_field: dict[str, list[Optional[float]]] = {}
        for tr in table.find_all("tr"):
            cells = tr.find_all(["th", "td"])
            if len(cells) < 2:
                continue
            label = cells[0].get_text(" ", strip=True)
            field_name = match_bucket(label)
            if field_name is None:
                continue
            values = [parse_pct(c.get_text(" ", strip=True)) for c in cells[1 : 1 + len(quarter_tokens)]]
            while len(values) < len(quarter_tokens):
                values.append(None)
            per_field[field_name] = values

        if not per_field:
            return []

        out: list[QuarterRow] = []
        for idx, (label, token, qend) in enumerate(quarter_tokens):
            if token is None:
                continue
            row = QuarterRow(
                quarter=token,
                quarter_label=label,
                quarter_end=qend,
                source=self.name,
                confidence_score=0.85,
                payload={"label": label},
            )
            for field_name, values in per_field.items():
                if idx < len(values):
                    setattr(row, field_name, values[idx])
            out.append(row)

        out.sort(key=lambda r: r.quarter)
        return out

    def _merge_pledged(self, soup: BeautifulSoup, history: list[QuarterRow]) -> None:
        """Try to find the 'Pledged percentage' row on Screener and fold it in.

        Screener exposes pledged % in a sibling table whose first column is
        usually 'Pledged percentage'. Layout varies; this is best-effort.
        """
        # Usually there is no such row, only a sentence under "Cons". It is today's figure.
        said = _PLEDGE_SENTENCE.search(soup.get_text(" ", strip=True))
        if said and history:
            history[-1].pledged_pct = float(said.group(1))
        for table in soup.find_all("table"):
            for tr in table.find_all("tr"):
                cells = tr.find_all(["th", "td"])
                if len(cells) < 2:
                    continue
                label = cells[0].get_text(" ", strip=True).lower()
                if "pledg" not in label:
                    continue
                values = [parse_pct(c.get_text(" ", strip=True)) for c in cells[1:]]
                # Align by index against the most recent N quarters in history.
                aligned = values[-len(history):] if len(values) >= len(history) else values
                offset = len(history) - len(aligned)
                for i, v in enumerate(aligned):
                    if v is not None:
                        history[offset + i].pledged_pct = v
                return
