"""NSE XBRL shareholding adapter (KPI §12.2 Stage 2).

Locates the latest shareholding-pattern XBRL filing via NSE's corporate
share-holdings master API, downloads the XML, and extracts numeric bucket
percentages (promoter / FII / DII / public / pledged) from the SEBI SHP
taxonomy.

This adapter is intentionally **not** registered in ``service.py`` yet —
the lead wires it after accuracy is proven.  Interface matches peer
adapters: ``name``, ``enabled``, ``fetch(symbol) -> list[QuarterRow]``.

``parse_shareholding_xbrl`` is a pure, offline-testable function.
"""

from __future__ import annotations

import io
import logging
import zipfile
from datetime import date, datetime
from typing import Any, Optional
from xml.etree import ElementTree as ET

import httpx

from .models import QuarterRow
from .normalizer import parse_quarter_label

logger = logging.getLogger(__name__)

try:  # prefer lxml when available (namespace-tolerant); ElementTree fallback
    from lxml import etree as _lxml_etree  # type: ignore

    _HAS_LXML = True
except Exception:  # noqa: BLE001
    _lxml_etree = None  # type: ignore
    _HAS_LXML = False


_NSE_HOME = "https://www.nseindia.com"
_NSE_SHP_PAGE = (
    "https://www.nseindia.com/companies-listing/corporate-filings-shareholding-pattern"
)
_NSE_MASTER_URL = "https://www.nseindia.com/api/corporate-share-holdings-master"
# Legacy / rotated spellings kept as fallbacks.
_NSE_MASTER_FALLBACKS = (
    "https://www.nseindia.com/api/corporate-shareholdings-master",
    "https://www.nseindia.com/api/corporate-shareholdings-pattern-recent",
)

_TIMEOUT = 10.0
_MAX_ATTEMPTS = 3
_BLOCK_STATUSES = frozenset({403, 429})

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    # Avoid brotli: some httpx builds leave `br` undecoded → garbage JSON.
    "Accept-Encoding": "gzip, deflate",
    "Referer": _NSE_SHP_PAGE,
    "X-Requested-With": "XMLHttpRequest",
}

# CategoryOfShareholdersAxis member local-name → QuarterRow field.
# First match wins per field when multiple members map to the same field.
_CATEGORY_FIELD_MAP: dict[str, str] = {
    "ShareholdingOfPromoterAndPromoterGroupMember": "promoter_holding",
    "PromoterAndPromoterGroupMember": "promoter_holding",
    "InstitutionsForeignMember": "fii_holding",
    "ForeignPortfolioInvestorsMember": "fii_holding",
    "ForeignInstitutionalInvestorsMember": "fii_holding",
    "InstitutionsForeignPortfolioInvestorCategoryOneMember": "fii_holding",  # fallback only
    "InstitutionsDomesticMember": "dii_holding",
    "DomesticInstitutionalInvestorsMember": "dii_holding",
    "MutualFundsOrUTIMember": "mutual_fund_holding",
    "InsuranceCompaniesMember": "insurance_holding",
    "GovernmentsMember": "government_holding",
    "CentralGovernmentOrPresidentOfIndiaMember": "government_holding",
    "StateGovernmentsOrGovernorsMember": "government_holding",
    # Non-institutional public ≈ Screener "Public" / retail; full PublicShareholding
    # includes FII+DII and would break sum-to-100 with those buckets.
    "NonInstitutionsMember": "retail_holding",
    "PublicShareholdingMember": "retail_holding",  # fallback if NonInstitutions absent
    "IndianPublicMember": "retail_holding",
}

# Prefer more-specific category members when both map to the same field.
_FIELD_PREFERENCE: dict[str, tuple[str, ...]] = {
    "promoter_holding": (
        "ShareholdingOfPromoterAndPromoterGroupMember",
        "PromoterAndPromoterGroupMember",
    ),
    "fii_holding": (
        "InstitutionsForeignMember",
        "ForeignPortfolioInvestorsMember",
        "ForeignInstitutionalInvestorsMember",
        "InstitutionsForeignPortfolioInvestorCategoryOneMember",
    ),
    "dii_holding": (
        "InstitutionsDomesticMember",
        "DomesticInstitutionalInvestorsMember",
    ),
    "retail_holding": (
        "NonInstitutionsMember",
        "IndianPublicMember",
        "PublicShareholdingMember",
    ),
    "government_holding": (
        "GovernmentsMember",
        "CentralGovernmentOrPresidentOfIndiaMember",
        "StateGovernmentsOrGovernorsMember",
    ),
}

_PLEDGED_PCT_LOCALS = (
    "PercentageOfSharesPledgedOrOtherwiseEncumbered",
    "PercentageOfSharesPledged",
    "ShareholdingAsAPercentageOfPledgedShares",
    "NumberOfSharesPledgedOrOtherwiseEncumberedAsAPercentageOfTotalSharesHeld",
)
# Current SEBI field. The same filing states it per person and for the whole
# company too, so only the promoter group's figure (share of their own holding) counts.
_PROMOTER_PLEDGE_LOCAL = "EncumberedShareUnderPledgedAsPercentageOfTotalNumberOfShares"
_PROMOTER_GROUP_MEMBERS = (
    "ShareholdingOfPromoterAndPromoterGroupMember",
    "PromoterAndPromoterGroupMember",
)

_SOURCE = "nse_xbrl"
_CONFIDENCE = 0.92


def _unavailable(**extra: Any) -> dict[str, Any]:
    """Canonical not-available payload for ``parse_shareholding_xbrl``."""
    out: dict[str, Any] = {
        "available": False,
        "as_of": None,
        "quarter": None,
        "quarter_label": None,
        "quarter_end": None,
        "promoter_holding": None,
        "fii_holding": None,
        "dii_holding": None,
        "mutual_fund_holding": None,
        "insurance_holding": None,
        "government_holding": None,
        "retail_holding": None,
        "others_holding": None,
        "pledged_pct": None,
        "source": _SOURCE,
        "confidence": 0.0,
        "error": None,
        "categories": {},
    }
    out.update(extra)
    out["available"] = False
    out["source"] = _SOURCE
    return out


def parse_shareholding_xbrl(xml_text: str) -> dict[str, Any]:
    """Parse a SEBI Reg-31 shareholding-pattern XBRL instance document.

    Returns a dict (never raises).  On success ``available`` is True and
    percent fields are on a 0–100 scale.  XBRL stores these as pure fractions
    (0.2855 → 28.55); we scale them.

    Category routing uses ``CategoryOfShareholdersAxis`` explicit members
    attached to ``ShareholdingAsAPercentageOfTotalNumberOfShares`` facts.
    """
    if not xml_text or not str(xml_text).strip():
        return _unavailable(error="empty_xml")

    try:
        root = _parse_xml_root(str(xml_text))
    except Exception as exc:  # noqa: BLE001
        return _unavailable(error=f"parse_error:{exc.__class__.__name__}")

    try:
        ctx_members = _context_members(root)
        as_of = _extract_as_of(root, ctx_members)
        category_pcts = _extract_category_percentages(root, ctx_members)
        if not category_pcts:
            return _unavailable(error="no_category_percentages", as_of=as_of)

        fields = _map_categories_to_fields(category_pcts)
        if not any(fields.get(k) is not None for k in (
            "promoter_holding", "fii_holding", "dii_holding", "retail_holding",
        )):
            return _unavailable(
                error="missing_core_buckets",
                as_of=as_of,
                categories=category_pcts,
            )

        pledged = _extract_pledged_pct(root, ctx_members, category_pcts)
        quarter, quarter_end, quarter_label = _quarter_from_as_of(as_of)

        return {
            "available": True,
            "as_of": as_of,
            "quarter": quarter,
            "quarter_label": quarter_label,
            "quarter_end": quarter_end.isoformat() if quarter_end else None,
            "promoter_holding": fields.get("promoter_holding"),
            "fii_holding": fields.get("fii_holding"),
            "dii_holding": fields.get("dii_holding"),
            "mutual_fund_holding": fields.get("mutual_fund_holding"),
            "insurance_holding": fields.get("insurance_holding"),
            "government_holding": fields.get("government_holding"),
            "retail_holding": fields.get("retail_holding"),
            "others_holding": fields.get("others_holding"),
            "pledged_pct": pledged,
            "source": _SOURCE,
            "confidence": _CONFIDENCE,
            "error": None,
            "categories": category_pcts,
        }
    except Exception as exc:  # noqa: BLE001 - never raise to callers
        return _unavailable(error=f"extract_error:{exc.__class__.__name__}:{exc}")


def _parse_xml_root(xml_text: str) -> Any:
    raw = xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text
    if _HAS_LXML and _lxml_etree is not None:
        return _lxml_etree.fromstring(raw)
    return ET.fromstring(raw)


def _local_name(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    if ":" in tag:
        return tag.split(":")[-1]
    return tag


def _iter_elements(root: Any):
    if _HAS_LXML and hasattr(root, "iter"):
        yield from root.iter()
    else:
        yield from root.iter()


def _context_members(root: Any) -> dict[str, list[str]]:
    """Map context id → list of explicitMember local names (stripped of prefix)."""
    out: dict[str, list[str]] = {}
    for elt in _iter_elements(root):
        if _local_name(elt.tag) != "context":
            continue
        cid = elt.get("id")
        if not cid:
            continue
        members: list[str] = []
        for child in elt.iter():
            if _local_name(child.tag) == "explicitMember" and child.text:
                members.append(child.text.strip().split(":")[-1])
        out[cid] = members
    return out


def _extract_as_of(root: Any, ctx_members: dict[str, list[str]]) -> Optional[str]:
    for elt in _iter_elements(root):
        if _local_name(elt.tag) == "DateOfReport" and elt.text and elt.text.strip():
            return elt.text.strip()[:10]
    # Fall back to MainI / first instant period.
    instants: list[str] = []
    for elt in _iter_elements(root):
        if _local_name(elt.tag) != "context":
            continue
        cid = elt.get("id") or ""
        for child in elt.iter():
            if _local_name(child.tag) == "instant" and child.text:
                val = child.text.strip()[:10]
                if cid in ("MainI", "OneD", "OneI") or not ctx_members.get(cid):
                    return val
                instants.append(val)
    return instants[0] if instants else None


def _to_pct(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "").replace("%", "")
    if not s or s in {"-", "—", "NA", "N/A", "******"}:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    # SEBI SHP taxonomy uses pure fractions (0–1). Values already on 0–100
    # (rare exports / hand fixtures) pass through.
    if 0.0 <= v <= 1.0:
        v *= 100.0
    if v < 0.0 or v > 100.0:
        return None
    return round(v, 4)


def _extract_category_percentages(
    root: Any, ctx_members: dict[str, list[str]]
) -> dict[str, float]:
    """Collect ShareholdingAsAPercentageOfTotalNumberOfShares by category member."""
    out: dict[str, float] = {}
    for elt in _iter_elements(root):
        if _local_name(elt.tag) != "ShareholdingAsAPercentageOfTotalNumberOfShares":
            continue
        ctx = elt.get("contextRef") or ""
        members = ctx_members.get(ctx) or []
        # Top-level category rows have exactly one CategoryOfShareholders member.
        if len(members) != 1:
            continue
        pct = _to_pct(elt.text)
        if pct is None:
            continue
        out[members[0]] = pct
    return out


def _map_categories_to_fields(category_pcts: dict[str, float]) -> dict[str, Optional[float]]:
    fields: dict[str, Optional[float]] = {}
    # Collect candidates per field, then pick by preference order.
    candidates: dict[str, dict[str, float]] = {}
    for member, pct in category_pcts.items():
        field = _CATEGORY_FIELD_MAP.get(member)
        if not field:
            continue
        candidates.setdefault(field, {})[member] = pct

    for field, by_member in candidates.items():
        prefs = _FIELD_PREFERENCE.get(field)
        if prefs:
            for pref in prefs:
                if pref in by_member:
                    fields[field] = by_member[pref]
                    break
            else:
                fields[field] = next(iter(by_member.values()))
        else:
            fields[field] = next(iter(by_member.values()))
    return fields


def _extract_pledged_pct(
    root: Any,
    ctx_members: dict[str, list[str]],
    category_pcts: dict[str, float],
) -> Optional[float]:
    for elt in _iter_elements(root):
        if _local_name(elt.tag) != _PROMOTER_PLEDGE_LOCAL:
            continue
        members = ctx_members.get(elt.get("contextRef") or "") or []
        if len(members) == 1 and members[0] in _PROMOTER_GROUP_MEMBERS:
            pct = _to_pct(elt.text)
            if pct is not None:
                return pct

    # Explicit percentage facts (any context; prefer promoter category).
    found: list[tuple[str, float]] = []
    for elt in _iter_elements(root):
        local = _local_name(elt.tag)
        if local not in _PLEDGED_PCT_LOCALS:
            continue
        pct = _to_pct(elt.text)
        if pct is None:
            continue
        ctx = elt.get("contextRef") or ""
        members = ctx_members.get(ctx) or []
        found.append((members[0] if members else "", pct))
    if found:
        for pref in _PROMOTER_GROUP_MEMBERS:
            for mem, pct in found:
                if mem == pref:
                    return pct
        return found[0][1]

    # Boolean flags: when explicitly false → 0.0 pledged.
    for elt in _iter_elements(root):
        local = _local_name(elt.tag)
        if "EncumberedUnderPledged" not in local and "SharesPledged" not in local:
            continue
        if "Whether" not in local:
            continue
        text = (elt.text or "").strip().lower()
        if text == "false":
            return 0.0
        if text == "true":
            # Flag true but no percentage fact — unknown.
            return None
    return None


def _quarter_from_as_of(
    as_of: Optional[str],
) -> tuple[Optional[str], Optional[date], Optional[str]]:
    if not as_of:
        return None, None, None
    try:
        d = datetime.strptime(as_of[:10], "%Y-%m-%d").date()
    except ValueError:
        token, qend = parse_quarter_label(as_of)
        return token, qend, as_of
    month_abbr = d.strftime("%b")
    label = f"{month_abbr} {d.year}"
    token, qend = parse_quarter_label(label)
    if token is None:
        # A filing dated between quarter ends (after a share issue, say) is still the
        # newest holding pattern: file it under the calendar quarter it falls in.
        return f"{d.year}Q{(d.month - 1) // 3 + 1}", d, label
    return token, qend or d, label


def _dict_to_quarter_row(parsed: dict[str, Any], *, payload: dict | None = None) -> Optional[QuarterRow]:
    if not parsed.get("available"):
        return None
    qend = None
    if parsed.get("quarter_end"):
        try:
            qend = date.fromisoformat(str(parsed["quarter_end"])[:10])
        except ValueError:
            qend = None
    return QuarterRow(
        quarter=str(parsed.get("quarter") or ""),
        quarter_label=parsed.get("quarter_label"),
        quarter_end=qend,
        promoter_holding=parsed.get("promoter_holding"),
        fii_holding=parsed.get("fii_holding"),
        dii_holding=parsed.get("dii_holding"),
        mutual_fund_holding=parsed.get("mutual_fund_holding"),
        insurance_holding=parsed.get("insurance_holding"),
        government_holding=parsed.get("government_holding"),
        retail_holding=parsed.get("retail_holding"),
        others_holding=parsed.get("others_holding"),
        pledged_pct=parsed.get("pledged_pct"),
        source=_SOURCE,
        confidence_score=float(parsed.get("confidence") or _CONFIDENCE),
        payload=payload,
    )


class NseXbrlAdapter:
    """Fetch + parse latest NSE shareholding XBRL for one symbol.

    Never raises from ``fetch`` — returns ``[]`` on any failure (timeouts,
    403/429, malformed XML, missing categories).
    """

    name = _SOURCE
    enabled = True  # registration into service._ADAPTERS is a separate step

    def fetch(self, symbol: str) -> list[QuarterRow]:
        symbol_u = (symbol or "").strip().upper()
        if not symbol_u:
            return []
        try:
            filing = self._latest_filing(symbol_u)
            if not filing:
                return []
            xml_text = self._download_xbrl(filing.get("xbrl") or "")
            if not xml_text:
                return []
            parsed = parse_shareholding_xbrl(xml_text)
            row = _dict_to_quarter_row(
                parsed,
                payload={
                    "as_of": parsed.get("as_of"),
                    "submission_date": filing.get("submissionDate"),
                    "xbrl": filing.get("xbrl"),
                    "pr_and_prgrp": filing.get("pr_and_prgrp"),
                    "public_val": filing.get("public_val"),
                    "error": parsed.get("error"),
                },
            )
            if row is None or not row.quarter:
                logger.info(
                    "NSE XBRL: parse unavailable for %s (%s)",
                    symbol_u,
                    parsed.get("error"),
                )
                return []
            return [row]
        except Exception as exc:  # noqa: BLE001
            logger.info("NSE XBRL adapter failed for %s: %s", symbol_u, exc)
            return []

    # ── HTTP ──────────────────────────────────────────────────────────

    def _latest_filing(self, symbol: str) -> Optional[dict]:
        try:
            with httpx.Client(
                timeout=_TIMEOUT,
                follow_redirects=True,
                headers={
                    **_BROWSER_HEADERS,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                },
            ) as client:
                if not self._warm_session(client):
                    return None
                payload = self._get_master_json(client, symbol)
        except Exception as exc:  # noqa: BLE001
            logger.info("NSE XBRL master fetch failed for %s: %s", symbol, exc)
            return None
        if payload is None:
            return None
        items = payload if isinstance(payload, list) else (
            payload.get("data") if isinstance(payload, dict) else None
        )
        if not isinstance(items, list):
            if isinstance(payload, dict):
                for v in payload.values():
                    if isinstance(v, list):
                        items = v
                        break
        if not isinstance(items, list) or not items:
            return None
        # Prefer rows that carry an XBRL link; API returns newest first.
        for it in items:
            # A revised entry can be listed with no file: its link ends in "/-".
            if isinstance(it, dict) and str(it.get("xbrl") or "").lower().endswith((".xml", ".zip")):
                return it
        return items[0] if isinstance(items[0], dict) else None

    def _warm_session(self, client: httpx.Client) -> bool:
        """Warm Akamai cookies. Homepage often 403; SHP page is reliable."""
        for url in (_NSE_SHP_PAGE, _NSE_HOME):
            resp = self._get_with_retries(client, url, accept_html=True)
            if resp is not None and resp.status_code == 200:
                return True
            if resp is not None and resp.status_code in _BLOCK_STATUSES:
                return False
        return False

    def _get_master_json(self, client: httpx.Client, symbol: str) -> Any:
        urls = (_NSE_MASTER_URL,) + _NSE_MASTER_FALLBACKS
        for url in urls:
            resp = self._get_with_retries(
                client,
                url,
                params={"index": "equities", "symbol": symbol},
            )
            if resp is None:
                return None  # hard block
            if resp.status_code != 200:
                continue
            text = (resp.text or "").strip()
            if not text or text[0] not in "{[":
                continue
            try:
                return resp.json()
            except Exception:  # noqa: BLE001
                continue
        return None

    def _download_xbrl(self, link: str) -> Optional[str]:
        if not link:
            return None
        url = link if link.startswith("http") else f"https://nsearchives.nseindia.com/{link.lstrip('/')}"
        try:
            with httpx.Client(
                timeout=_TIMEOUT,
                follow_redirects=True,
                headers={
                    **_BROWSER_HEADERS,
                    "Accept": "application/xml,text/xml,*/*",
                    "Referer": _NSE_HOME + "/",
                },
            ) as client:
                # Archives host is often cookie-free; warm SHP page anyway.
                self._warm_session(client)
                resp = self._get_with_retries(client, url, accept_html=False)
        except Exception as exc:  # noqa: BLE001
            logger.info("NSE XBRL download failed (%s): %s", url, exc)
            return None
        if resp is None or resp.status_code != 200 or not resp.content:
            return None
        return _bytes_to_xml_text(resp.content)

    def _get_with_retries(
        self,
        client: httpx.Client,
        url: str,
        *,
        params: dict | None = None,
        accept_html: bool = False,
    ) -> Optional[httpx.Response]:
        headers = dict(_BROWSER_HEADERS)
        if accept_html:
            headers["Accept"] = (
                "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
            )
        last: Optional[httpx.Response] = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                resp = client.get(url, params=params, headers=headers, timeout=_TIMEOUT)
            except Exception as exc:  # noqa: BLE001
                logger.debug("NSE XBRL GET attempt %d %s: %s", attempt, url, exc)
                continue
            last = resp
            if resp.status_code in _BLOCK_STATUSES:
                logger.info("NSE XBRL blocked (%s) on %s — stopping", resp.status_code, url)
                return resp
            if resp.status_code == 200:
                return resp
            # 404 / 5xx: retry then move on
        return last


def _bytes_to_xml_text(body: bytes) -> Optional[str]:
    if not body:
        return None
    # ZIP bundle (older filings)
    if body[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as zf:
                for name in zf.namelist():
                    if name.lower().endswith((".xml", ".xbrl")):
                        return zf.read(name).decode("utf-8", errors="replace")
        except zipfile.BadZipFile:
            return None
        return None
    # Raw XML
    if body.lstrip()[:1] in (b"<", b"\xef"):  # '<' or UTF-8 BOM-ish
        return body.decode("utf-8", errors="replace")
    # Sometimes UTF-8 XML without leading whitespace check
    text = body.decode("utf-8", errors="replace")
    if "<" in text[:200]:
        return text
    return None
