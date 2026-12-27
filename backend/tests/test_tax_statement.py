"""Console Tax P&L statement parsing (CSV + minimal XLSX) and FY detection."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.services.tax_statement import StatementError, parse_statement


CSV = """Client ID,AB1234
P&L Statement for Equity from 2026-04-01 to 2027-03-31
Summary
Intraday/Speculative turnover,12345.00
Intraday/Speculative profit,-1234.50
Short Term profit,"25,310.12"
Long Term profit,0
Charges,999
"""


def test_parse_csv_summary_rows_and_fy_from_dates():
    r = parse_statement(CSV.encode(), "taxpnl.csv")
    assert r["intraday"] == -1234.5        # turnover row skipped
    assert r["short_term"] == 25310.12
    assert r["long_term"] == 0
    assert r["fy"] == "2026-27"


def test_fy_from_filename_wins():
    r = parse_statement(CSV.encode(), "taxpnl-AB1234-2025_2026.csv")
    assert r["fy"] == "2025-26"


def _xlsx(rows: list[list[str]]) -> bytes:
    strings: list[str] = []
    sheet_rows = []
    for ri, row in enumerate(rows, 1):
        cells = []
        for ci, v in enumerate(row):
            ref = f"{chr(65 + ci)}{ri}"
            try:
                float(v)
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            except ValueError:
                strings.append(v)
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
        sheet_rows.append(f'<row r="{ri}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    return buf.getvalue()


def test_parse_xlsx_with_label_not_in_first_column():
    data = _xlsx([["", "Intraday/Speculative profit", "-22598.01"],
                  ["", "Short Term profit", "-25310.12"],
                  ["", "Long Term profit", "150"]])
    r = parse_statement(data, "taxpnl-2026_2027.xlsx")
    assert (r["intraday"], r["short_term"], r["long_term"]) == (-22598.01, -25310.12, 150.0)


def test_unrecognised_file_raises():
    with pytest.raises(StatementError):
        parse_statement(b"a,b\n1,2\n", "x.csv")
