"""Portfolio summary PDF — built from `PortfolioSummary` (same inputs as dashboard).

Uses ReportLab so deployment stays pip-only. For HTML/CSS fidelity (WeasyPrint-style),
replace `build_portfolio_summary_pdf` with a template renderer + WeasyPrint once system
deps (cairo/pango) are acceptable in your environment.
"""

from __future__ import annotations

from io import BytesIO

from ..schemas.common import HoldingDetail, PortfolioSummary


class ReportlabUnavailableError(RuntimeError):
    """Raised when the optional `reportlab` dependency is not installed."""


def _import_reportlab():
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as e:
        raise ReportlabUnavailableError(
            "The `reportlab` package is not installed. From the `backend` folder run: "
            "pip install reportlab  (or: pip install -r requirements.txt using a PyPI index that has it.)"
        ) from e
    return (
        A4,
        ParagraphStyle,
        getSampleStyleSheet,
        colors,
        mm,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )


def _fmt_inr(v: float | None) -> str:
    if v is None:
        return "—"
    if abs(v) >= 1e7:
        return f"₹{v / 1e7:.2f} Cr"
    if abs(v) >= 1e5:
        return f"₹{v / 1e5:.2f} L"
    return f"₹{v:,.2f}"


def _fmt_pct(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:.2f}%"


def build_portfolio_summary_pdf(summary: PortfolioSummary) -> bytes:
    """Generate a multi-section PDF from aggregated portfolio JSON."""
    (
        A4,
        ParagraphStyle,
        getSampleStyleSheet,
        colors,
        mm,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    ) = _import_reportlab()

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="Portfolio report",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        name="TitleCustom",
        parent=styles["Heading1"],
        fontSize=16,
        spaceAfter=8,
    )
    body = ParagraphStyle(
        name="BodySmall",
        parent=styles["Normal"],
        fontSize=9,
        leading=11,
    )

    story: list = []
    story.append(Paragraph("AlphaNeuron — Portfolio report", title_style))
    story.append(
        Paragraph(
            f"As of {summary.as_of.strftime('%Y-%m-%d %H:%M UTC')} · "
            f"Accounts: {', '.join(str(a) for a in summary.accounts) or '—'}",
            body,
        )
    )
    story.append(Spacer(1, 6))

    kpi_data = [
        ["Metric", "Value"],
        ["Invested", _fmt_inr(summary.invested)],
        ["Current value", _fmt_inr(summary.current_value)],
        ["Day P&L", f"{_fmt_inr(summary.day_pnl)} ({_fmt_pct(summary.day_pnl_pct)})"],
        [
            "Unrealized P&L",
            f"{_fmt_inr(summary.total_pnl)} ({_fmt_pct(summary.total_pnl_pct)})",
        ],
        [
            "Weighted PE",
            f"{summary.weighted_pe:.2f}" if summary.weighted_pe is not None else "—",
        ],
        [
            "Weighted Beta",
            f"{summary.weighted_beta:.3f}" if summary.weighted_beta is not None else "—",
        ],
    ]
    t_kpi = Table(kpi_data, colWidths=[55 * mm, 105 * mm])
    t_kpi.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4f6bed")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f6fa")]),
            ]
        )
    )
    story.append(t_kpi)
    story.append(Spacer(1, 10))

    story.append(Paragraph("Holdings", title_style))
    h_rows: list[list[str]] = [
        [
            "Symbol",
            "Qty",
            "Invested",
            "Current",
            "Unrl %",
        ]
    ]
    for h in sorted(
        summary.holdings,
        key=lambda x: (x.current_value or 0),
        reverse=True,
    )[:40]:
        row = _holding_row(h)
        h_rows.append(row)
    if len(summary.holdings) > 40:
        h_rows.append(["…", "…", "(truncated)", "…", "…"])

    col_w = [28 * mm, 22 * mm, 32 * mm, 32 * mm, 22 * mm]
    t_h = Table(h_rows, repeatRows=1, colWidths=col_w)
    t_h.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ]
        )
    )
    story.append(t_h)

    if summary.unmatched_symbols:
        story.append(Spacer(1, 8))
        story.append(
            Paragraph(
                "<b>No Yahoo quote:</b> "
                + ", ".join(summary.unmatched_symbols[:20]),
                body,
            )
        )

    doc.build(story)
    out = buf.getvalue()
    buf.close()
    return out


def _holding_row(h: HoldingDetail) -> list[str]:
    return [
        h.symbol[:12],
        f"{h.quantity:.0f}" if h.quantity == int(h.quantity) else f"{h.quantity:.2f}",
        _fmt_inr(h.invested),
        _fmt_inr(h.current_value),
        _fmt_pct(h.total_pnl_pct),
    ]
