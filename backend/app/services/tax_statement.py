"""Zerodha Console **Tax P&L** statement upload → reconcile with the app's FIFO tax report.

The user uploads the statement (Console → Reports → Tax P&L → Equity, XLSX or CSV) from
the Tax report panel; we pull the three headline numbers (Intraday/Speculative, Short
Term, Long Term profit) and compare them with ``build_tax_report`` for that FY.

Parsing is label-based (no fixed cell positions), so small layout changes in Console's
export keep working. XLSX is read with the standard library (zip + XML) — no openpyxl.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from xml.etree import ElementTree as ET

from sqlalchemy.orm import Session

from .tax_report import build_tax_report, fy_label

STATEMENT_DIR = Path(__file__).resolve().parents[2] / "data" / "tax_statements"
TOLERANCE_RS = 1.0  # rounding / charges noise allowed per head

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_HEADS = {
    "intraday": re.compile(r"intraday|speculat", re.I),
    "short_term": re.compile(r"short[\s_-]*term", re.I),
    "long_term": re.compile(r"long[\s_-]*term", re.I),
}
_SKIP = re.compile(r"turnover|charge|tax\b|stt|brokerage|buy value|sell value|quantity|count", re.I)
_NUM = re.compile(r"^\(?-?[₹\s]*[\d,]+(\.\d+)?\)?$")


class StatementError(ValueError):
    pass


def _xlsx_rows(content: bytes) -> list[list[str]]:
    rows: list[list[str]] = []
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")))
        sheets = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        for name in sheets:
            root = ET.fromstring(z.read(name))
            for row in root.iter(f"{{{_NS['m']}}}row"):
                vals: list[str] = []
                for c in row.findall("m:c", _NS):
                    t = c.get("t")
                    v = c.find("m:v", _NS)
                    if t == "s" and v is not None:
                        vals.append(shared[int(v.text)])
                    elif t == "inlineStr":
                        vals.append("".join(x.text or "" for x in c.iter(f"{{{_NS['m']}}}t")))
                    else:
                        vals.append(v.text if v is not None and v.text is not None else "")
                if any(x.strip() for x in vals):
                    rows.append(vals)
    return rows


def _csv_rows(content: bytes) -> list[list[str]]:
    text = content.decode("utf-8-sig", errors="replace")
    return [r for r in csv.reader(io.StringIO(text)) if any(x.strip() for x in r)]


def _to_num(s: str) -> Optional[float]:
    s = (s or "").strip()
    if not s or not _NUM.match(s):
        return None
    neg = s.startswith("(") and s.endswith(")")
    v = float(re.sub(r"[^\d.\-]", "", s) or "nan")
    return -abs(v) if neg else v


def _detect_fy(filename: str, rows: list[list[str]]) -> Optional[str]:
    m = re.search(r"(20\d{2})[_\-](20\d{2}|\d{2})(?!\d)", filename or "")
    if m:
        return f"{m.group(1)}-{m.group(2)[-2:]}"
    for r in rows[:40]:
        for cell in r:
            d = re.search(r"(20\d{2})-(\d{2})-(\d{2})|(\d{2})[-/](\d{2})[-/](20\d{2})", cell or "")
            if d:
                try:
                    dt = (datetime(int(d.group(1)), int(d.group(2)), int(d.group(3))) if d.group(1)
                          else datetime(int(d.group(6)), int(d.group(5)), int(d.group(4))))
                    return fy_label(dt.date())
                except ValueError:
                    continue
    return None


def parse_statement(content: bytes, filename: str = "") -> dict[str, Any]:
    """Return {fy, intraday, short_term, long_term, matched_labels}. Missing heads are None."""
    is_xlsx = content[:2] == b"PK"
    try:
        rows = _xlsx_rows(content) if is_xlsx else _csv_rows(content)
    except (zipfile.BadZipFile, ET.ParseError, KeyError) as e:
        raise StatementError(f"Could not read the file: {e}") from e
    found: dict[str, Optional[float]] = {k: None for k in _HEADS}
    labels: dict[str, str] = {}
    for r in rows:
        for i, cell in enumerate(r):
            text = (cell or "").strip()
            if not text or _to_num(text) is not None:
                continue
            if _SKIP.search(text):
                break
            for head, rx in _HEADS.items():
                if found[head] is None and rx.search(text):
                    num = next((n for n in (_to_num(x) for x in r[i + 1:]) if n is not None), None)
                    if num is not None:
                        found[head] = num
                        labels[head] = text
            break  # only the first text cell of a row is treated as its label
    if all(v is None for v in found.values()):
        raise StatementError(
            "No Intraday / Short Term / Long Term profit rows found — upload the Console "
            "Tax P&L statement (Equity), XLSX or CSV."
        )
    return {"fy": _detect_fy(filename, rows), **found, "matched_labels": labels}


def save_statement(parsed: dict[str, Any], fy: str, filename: str) -> dict[str, Any]:
    STATEMENT_DIR.mkdir(parents=True, exist_ok=True)
    rec = {**parsed, "fy": fy, "filename": filename, "uploaded_at": datetime.now().isoformat(timespec="seconds")}
    (STATEMENT_DIR / f"{fy}.json").write_text(json.dumps(rec, indent=2))
    return rec


def load_statement(fy: str) -> Optional[dict[str, Any]]:
    p = STATEMENT_DIR / f"{fy}.json"
    return json.loads(p.read_text()) if p.exists() else None


def reconcile(db: Session, fy: str, accounts: str = "all") -> dict[str, Any]:
    """Compare the stored Console statement for ``fy`` with the app's FIFO numbers."""
    stmt = load_statement(fy)
    if stmt is None:
        return {"fy": fy, "has_statement": False}
    rep = build_tax_report(db, accounts=accounts, fy=fy)
    s = rep.get("summary") or {}
    ours = {"intraday": s.get("intraday_total"), "short_term": s.get("stcg_total"), "long_term": s.get("ltcg_total")}
    rows = []
    for head, label in (("intraday", "Intraday (speculative)"), ("short_term", "Short term (STCG)"),
                        ("long_term", "Long term (LTCG)")):
        theirs, mine = stmt.get(head), ours.get(head)
        diff = None if theirs is None or mine is None else round(mine - theirs, 2)
        rows.append({
            "head": head, "label": label,
            "console": theirs, "app": mine, "diff": diff,
            "match": None if diff is None else abs(diff) <= TOLERANCE_RS,
        })
    checked = [r for r in rows if r["match"] is not None]
    return {
        "fy": fy, "has_statement": True,
        "filename": stmt.get("filename"), "uploaded_at": stmt.get("uploaded_at"),
        "rows": rows,
        "all_match": bool(checked) and all(r["match"] for r in checked),
        "unmatched_sells": s.get("unmatched_sell_count", 0),
        "hint": (
            None if not checked or all(r["match"] for r in checked)
            else "Differences usually mean trades missing from the app (upload the full tradebook for this FY, "
                 "including sells of shares bought earlier) or a corporate action (split/bonus) not recorded."
        ),
    }
