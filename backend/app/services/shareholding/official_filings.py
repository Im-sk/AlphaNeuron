"""Stage-2 shareholding pipeline: official NSE/BSE filings.

This is a *parallel* pipeline to the working Tickertape/Screener stack.
The goal is verification-grade access to the actual quarterly filings — the
authoritative source — so the user can cross-check the reconciled view
against the regulator's record.

Capabilities (current):
- List recent NSE shareholding filings via the corporate-shareholdings
  master endpoint.  Returns submission date, period, and an optional XBRL/
  PDF download link.
- List recent BSE shareholding filings via BSE's corporate filings API.
- Best-effort numeric extraction from filings:
  - XBRL (NSE): parse standard SEBI taxonomy elements.
  - PDF (BSE/NSE fallback): pdfplumber table extraction with bucket-keyword
    matching against the same normaliser used by Screener/Tickertape.

Limitations (honestly):
- NSE filings increasingly arrive as PDFs (not XBRL).  PDF extraction works
  on the standardised SEBI Reg 31 layout but not all custom variants.
- BSE filings are heterogeneous PDFs; coverage will be < 100%.
- Both endpoints have anti-bot challenges; we warm cookies but rate-limit.

Where this lives in the pipeline:
- The orchestrator (`service.py`) does NOT yet pull from these adapters by
  default — they're surfaced through the `get_filings()` function so the
  frontend can render them in a side-by-side panel for verification.
- Once accuracy is validated end-to-end, flip `enabled = True` in the
  orchestrator and let them feed the canonical reconciliation.
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional
from xml.etree import ElementTree

import httpx

from .models import QuarterRow
from .normalizer import match_bucket, parse_pct, parse_quarter_label, validate_row

logger = logging.getLogger(__name__)


_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (AlphaNeuron official-filings)",
    "Accept": "application/json, text/html, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


# ── Public types ──────────────────────────────────────────────────────


@dataclass
class FilingMeta:
    """One filing as listed by an exchange."""

    exchange: str                       # "nse" / "bse"
    symbol: str
    period: Optional[str]               # human label, e.g. "Sep 2024"
    quarter: Optional[str]              # canonical, e.g. "2024Q3"
    quarter_end: Optional[date]
    submission_date: Optional[date]
    submission_link: Optional[str]      # XBRL ZIP / PDF
    file_type: Optional[str]            # "xbrl" / "pdf" / "html" / None
    raw: dict | None = None             # original payload row, for debugging


@dataclass
class OfficialFilingsResult:
    """What the orchestrator and the frontend consume."""

    nse: list[FilingMeta]
    bse: list[FilingMeta]
    parsed_rows: list[QuarterRow]       # numeric rows extracted (best-effort)
    notes: list[str]                    # human-readable status messages


# ── NSE corporate shareholdings master ────────────────────────────────


def _list_nse(symbol: str) -> tuple[list[FilingMeta], list[str]]:
    """Try a series of NSE shareholding endpoints — NSE rotates these.

    The order below reflects what was working most recently; we accept the
    first endpoint that returns a JSON list of filings.
    """
    notes: list[str] = []
    endpoints: list[tuple[str, dict]] = [
        # Modern path — corporate filings index for a specific scrip:
        ("https://www.nseindia.com/api/corporate-shareholdings-pattern-recent",
         {"index": "equities", "symbol": symbol}),
        # Legacy master path — still occasionally responds:
        ("https://www.nseindia.com/api/corporate-shareholdings-master",
         {"index": "equities", "symbol": symbol}),
        # Companies-corporate filings, filtered to shareholding announcements:
        ("https://www.nseindia.com/api/corporate-announcements",
         {"index": "equities", "symbol": symbol, "subject": "Shareholding Pattern"}),
    ]

    payload = None
    last_status = None
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True, headers=_BROWSER_HEADERS) as client:
            client.get("https://www.nseindia.com/")  # warm cookies
            for url, params in endpoints:
                try:
                    resp = client.get(url, params=params)
                except Exception as exc:  # noqa: BLE001 - try next endpoint
                    notes.append(f"NSE {url.split('/')[-1]} failed: {exc.__class__.__name__}")
                    continue
                last_status = resp.status_code
                if resp.status_code == 200 and resp.text.strip().startswith(("{", "[")):
                    try:
                        payload = resp.json()
                        break
                    except ValueError:
                        notes.append(f"NSE {url.split('/')[-1]} returned non-JSON")
                else:
                    notes.append(f"NSE {url.split('/')[-1]} -> {resp.status_code}")
    except Exception as exc:  # noqa: BLE001
        notes.append(f"NSE fetch chain failed: {exc}")
        return [], notes

    if payload is None:
        notes.append(
            f"All NSE endpoints unavailable (last status {last_status}). "
            "NSE rotates these endpoints aggressively — open the Shareholding "
            f"page on nseindia.com directly to verify: "
            f"https://www.nseindia.com/get-quotes/equity?symbol={symbol}"
        )
        return [], notes

    items = payload if isinstance(payload, list) else (payload.get("data") or [])
    out: list[FilingMeta] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        period = it.get("submissionPeriod") or it.get("period") or it.get("date")
        token, qend = parse_quarter_label(str(period or ""))
        sub_date_raw = it.get("submissionDate") or it.get("date")
        sub_date = _parse_iso_date(str(sub_date_raw or ""))
        link = it.get("submissionLink") or it.get("xbrlSubmissionLink")
        out.append(
            FilingMeta(
                exchange="nse",
                symbol=symbol,
                period=str(period) if period else None,
                quarter=token,
                quarter_end=qend,
                submission_date=sub_date,
                submission_link=str(link) if link else None,
                file_type=_infer_file_type(link),
                raw=it,
            )
        )
    out.sort(key=lambda m: (m.quarter or "", m.submission_date or date.min), reverse=True)
    return out, notes


# ── BSE shareholding pattern ──────────────────────────────────────────


def _bse_scrip_code(symbol: str) -> Optional[str]:
    """BSE indexes by numeric scrip code, not NSE ticker.  We resolve via the
    BSE quote-type-search endpoint."""
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True, headers=_BROWSER_HEADERS) as client:
            resp = client.get(
                "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w",
                params={"Group": "A", "Scripcode": "", "industry": "", "segment": "Equity", "status": "Active"},
            )
        if resp.status_code != 200:
            return None
        # The list is large; iterate and find a ticker match.
        data = resp.json()
        if isinstance(data, list):
            for it in data:
                if isinstance(it, dict) and (it.get("scrip_id") or "").upper() == symbol.upper():
                    return str(it.get("scrip_code") or "")
    except Exception as exc:  # noqa: BLE001
        logger.info("BSE scripcode lookup failed for %s: %s", symbol, exc)
    return None


def _list_bse(symbol: str) -> tuple[list[FilingMeta], list[str]]:
    notes: list[str] = []
    scrip = _bse_scrip_code(symbol)
    if not scrip:
        notes.append("BSE scrip code not found (fallback uses NSE ticker only)")
        return [], notes
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True, headers=_BROWSER_HEADERS) as client:
            resp = client.get(
                "https://api.bseindia.com/BseIndiaAPI/api/CorpannData/w",
                params={"scripcode": scrip, "category": "Shareholding"},
            )
        if resp.status_code != 200:
            notes.append(f"BSE corpann returned {resp.status_code}")
            return [], notes
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        notes.append(f"BSE corpann fetch failed: {exc}")
        return [], notes

    items = data.get("Table") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return [], notes

    out: list[FilingMeta] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        period = it.get("ANNOUNCEMENT_TYPE") or it.get("HEADLINE") or it.get("PERIOD")
        token, qend = parse_quarter_label(str(period or ""))
        sub_date = _parse_iso_date(str(it.get("DT_TM") or it.get("NEWS_DT") or ""))
        link = it.get("ATTACHMENTNAME") or it.get("ATTACHMENT")
        if isinstance(link, str) and link and not link.startswith("http"):
            link = f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{link}"
        out.append(
            FilingMeta(
                exchange="bse",
                symbol=symbol,
                period=str(period) if period else None,
                quarter=token,
                quarter_end=qend,
                submission_date=sub_date,
                submission_link=link,
                file_type=_infer_file_type(link),
                raw=it,
            )
        )
    out.sort(key=lambda m: (m.submission_date or date.min), reverse=True)
    return out, notes


# ── Numeric extraction ────────────────────────────────────────────────


def _try_parse_filing(filing: FilingMeta) -> Optional[QuarterRow]:
    """Best-effort: download the filing and extract a numeric QuarterRow.

    Honest about failure modes.  Returns None if the file cannot be fetched
    or parsed; the caller logs and surfaces this in the `notes` list so the
    frontend can show "filing on record but numbers not extracted".
    """
    if not filing.submission_link or not filing.quarter:
        return None
    try:
        with httpx.Client(timeout=20.0, follow_redirects=True, headers=_BROWSER_HEADERS) as client:
            if filing.exchange == "nse":
                client.get("https://www.nseindia.com/")
            resp = client.get(filing.submission_link)
        if resp.status_code != 200 or not resp.content:
            return None
    except Exception as exc:  # noqa: BLE001
        logger.info("Filing download failed (%s): %s", filing.submission_link, exc)
        return None

    body = resp.content
    ftype = filing.file_type or _infer_file_type(filing.submission_link)
    row: Optional[QuarterRow] = None
    if ftype == "xbrl":
        row = _parse_xbrl_zip(body, filing)
    if row is None and ftype == "pdf":
        row = _parse_pdf(body, filing)
    if row is None:
        # Try both paths if file_type was unclear.
        try:
            row = _parse_xbrl_zip(body, filing)
        except Exception:  # noqa: BLE001
            row = None
        if row is None:
            try:
                row = _parse_pdf(body, filing)
            except Exception:  # noqa: BLE001
                row = None
    if row is not None:
        validate_row(row)
    return row


def _parse_xbrl_zip(body: bytes, filing: FilingMeta) -> Optional[QuarterRow]:
    """Parse the SEBI Reg 31 XBRL document.  The taxonomy is *huge* but the
    elements we need are predictable; the parser extracts by local-name
    keyword match (case-insensitive)."""
    try:
        z = zipfile.ZipFile(io.BytesIO(body))
        xml_bytes: Optional[bytes] = None
        for name in z.namelist():
            if name.lower().endswith((".xml", ".xbrl")):
                xml_bytes = z.read(name)
                break
        if xml_bytes is None:
            return None
    except zipfile.BadZipFile:
        # Maybe the link served the XML directly.
        xml_bytes = body
    try:
        root = ElementTree.fromstring(xml_bytes)
    except ElementTree.ParseError:
        return None

    # Map of XBRL element local-name → QuarterRow field.
    element_map: list[tuple[str, str]] = [
        ("PromoterAndPromoterGroup", "promoter_holding"),
        ("PromoterPromoterGroup", "promoter_holding"),
        ("ForeignPortfolioInvestor", "fii_holding"),
        ("ForeignInstitutionalInvestor", "fii_holding"),
        ("ForeignInvestor", "fii_holding"),
        ("MutualFund", "mutual_fund_holding"),
        ("DomesticInstitutionalInvestor", "dii_holding"),
        ("InsuranceCompan", "insurance_holding"),
        ("CentralGovernment", "government_holding"),
        ("StateGovernment", "government_holding"),
        ("IndianPublic", "retail_holding"),
        ("PublicShareholding", "retail_holding"),
        ("PledgedShares", "pledged_pct"),
        ("PercentageOfPledged", "pledged_pct"),
    ]
    field_values: dict[str, list[float]] = {}
    for elt in root.iter():
        local = elt.tag.split("}")[-1]
        for keyword, field_name in element_map:
            if keyword.lower() in local.lower():
                v = parse_pct(elt.text or "")
                if v is not None:
                    field_values.setdefault(field_name, []).append(v)
                break
    if not field_values:
        return None
    row = QuarterRow(
        quarter=filing.quarter or "",
        quarter_label=filing.period,
        quarter_end=filing.quarter_end,
        source=f"{filing.exchange}_xbrl",
        confidence_score=0.95 if filing.exchange == "nse" else 0.85,
        payload={"submission_link": filing.submission_link},
    )
    # Multiple matches per field — take the percent (largest, but bounded to
    # 100) since XBRL filings sometimes carry sub-category shares too.
    for field_name, values in field_values.items():
        within = [v for v in values if 0 <= v <= 100]
        if within:
            setattr(row, field_name, max(within))
    return row


def _parse_pdf(body: bytes, filing: FilingMeta) -> Optional[QuarterRow]:
    """Extract bucket percentages from a SEBI Reg 31 PDF using pdfplumber.

    We scan the entire text for known bucket keywords and pick the first
    plausible % near each.  Heterogeneous formats limit accuracy — this is
    explicitly best-effort, not authoritative.
    """
    try:
        import pdfplumber
    except ImportError:
        return None
    try:
        with pdfplumber.open(io.BytesIO(body)) as pdf:
            text = "\n".join((p.extract_text() or "") for p in pdf.pages[:6])
    except Exception:  # noqa: BLE001 - pdfplumber raises a variety of decode errors
        return None
    if not text:
        return None

    # Heuristic: find bucket keyword on a line, take the first percentage on
    # that line or the next 2 lines.
    lines = text.splitlines()
    extracted: dict[str, float] = {}
    pct_re = re.compile(r"([-+]?\d{1,3}(?:\.\d+)?)\s*%")
    for i, line in enumerate(lines):
        field_name = match_bucket(line)
        if not field_name or field_name in extracted:
            continue
        window = " ".join(lines[i : i + 3])
        m = pct_re.search(window)
        if not m:
            continue
        v = parse_pct(m.group(1))
        if v is None or v < 0 or v > 100:
            continue
        extracted[field_name] = v
    if not extracted:
        return None

    row = QuarterRow(
        quarter=filing.quarter or "",
        quarter_label=filing.period,
        quarter_end=filing.quarter_end,
        source=f"{filing.exchange}_pdf",
        confidence_score=0.65,
        payload={"submission_link": filing.submission_link},
    )
    for field_name, v in extracted.items():
        setattr(row, field_name, v)
    return row


# ── Helpers ───────────────────────────────────────────────────────────


def _parse_iso_date(s: str) -> Optional[date]:
    if not s:
        return None
    s = s.strip().replace("/", "-")
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s.split("T")[0] if "T" in s and "%T" not in fmt else s, fmt).date()
        except ValueError:
            continue
    return None


def _infer_file_type(link: Optional[str]) -> Optional[str]:
    if not link:
        return None
    s = link.lower()
    if s.endswith(".xml") or s.endswith(".xbrl") or "xbrl" in s:
        return "xbrl"
    if s.endswith(".zip"):
        return "xbrl"  # NSE bundles XBRL inside ZIPs
    if s.endswith(".pdf"):
        return "pdf"
    return None


# ── Public entry point ────────────────────────────────────────────────


def get_filings(symbol: str, *, parse_latest: bool = True, max_filings: int = 8) -> OfficialFilingsResult:
    """Fetch the official-filings view for one symbol.

    `parse_latest=True` will download and attempt to parse the most recent
    filing per exchange, returning numeric rows when extraction succeeds.
    With `parse_latest=False` we only return the metadata list (faster, no
    PDF parsing dependency hit).
    """
    symbol_u = symbol.strip().upper()
    nse_filings, nse_notes = _list_nse(symbol_u)
    bse_filings, bse_notes = _list_bse(symbol_u)
    notes = [f"NSE: {n}" for n in nse_notes] + [f"BSE: {n}" for n in bse_notes]
    if not nse_filings and not bse_filings:
        notes.append("No public filings found on either exchange for this symbol.")

    parsed_rows: list[QuarterRow] = []
    if parse_latest:
        for filings in (nse_filings[:1], bse_filings[:1]):
            if not filings:
                continue
            row = _try_parse_filing(filings[0])
            if row is not None:
                parsed_rows.append(row)
            else:
                notes.append(
                    f"{filings[0].exchange.upper()} filing for {filings[0].quarter or filings[0].period}"
                    " could not be parsed automatically (download or layout issue)."
                )

    return OfficialFilingsResult(
        nse=nse_filings[:max_filings],
        bse=bse_filings[:max_filings],
        parsed_rows=parsed_rows,
        notes=notes,
    )
