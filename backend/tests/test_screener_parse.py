"""Screener page-text parser tests (no network).

Run:
  cd backend && .venv/bin/python -c "
import tests.test_screener_parse as t
[getattr(t,n)() for n in dir(t) if n.startswith('test_')]
print('ok')
"
"""

from __future__ import annotations

from app.services.screener_refresh import parse_screener_page_text, _parse_compounded_growth


# Synthetic flattened text matching Screener.in structure after BeautifulSoup.get_text.
# Bug: naive "Compounded Sales Growth" + next number captured "10" from "10 Years".
_FIXTURE = """
Dixon Technologies (India) Ltd
Market Cap ₹ 50,000 Cr.
Stock P/E 75.2
ROCE 25.4%
ROE 24.1%
Book Value ₹ 412
Dividend Yield 0.12%
Debt to equity 0.18
OPM 8.5%
EPS ₹ 85.2
Compounded Sales Growth
10 Years 32%
5 Years 28%
3 Years 41%
TTM 18%
Compounded Profit Growth
10 Years 40%
5 Years 35%
3 Years 52%
TTM 22%
Stock Price CAGR
10 Years 45%
"""


def test_compounded_sales_prefers_3_years_not_10() -> None:
    data = parse_screener_page_text(_FIXTURE)
    # Stored as RATIO (is_pct=True): 41% → 0.41 — NOT 0.10 from "10 Years"
    assert data["sales_growth"] is not None
    assert abs(data["sales_growth"] - 0.41) < 1e-9
    assert abs(data["sales_growth"] - 0.10) > 1e-6


def test_compounded_profit_prefers_3_years() -> None:
    data = parse_screener_page_text(_FIXTURE)
    assert data["profit_growth"] is not None
    assert abs(data["profit_growth"] - 0.52) < 1e-9


def test_ttm_fallback_when_3y_missing() -> None:
    text = (
        "Compounded Sales Growth 10 Years 32% 5 Years 28% TTM 15% "
        "Compounded Profit Growth 10 Years 40% TTM 9%"
    )
    assert abs((_parse_compounded_growth(text, ("Compounded Sales Growth",)) or 0) - 0.15) < 1e-9
    assert abs((_parse_compounded_growth(text, ("Compounded Profit Growth",)) or 0) - 0.09) < 1e-9


def test_top_card_metrics_still_parse() -> None:
    data = parse_screener_page_text(_FIXTURE)
    assert data["pe"] == 75.2
    assert abs((data["roe"] or 0) - 0.241) < 1e-9
    assert abs((data["roce"] or 0) - 0.254) < 1e-9
    assert abs((data["debt_to_equity"] or 0) - 0.18) < 1e-9
    assert abs((data["operating_margin"] or 0) - 0.085) < 1e-9


def test_does_not_match_decade_label_alone() -> None:
    """Regression: label + first number must not yield 0.1 for all symbols."""
    bogus = "Compounded Sales Growth 10 Years: 25.5% 3 Years: 12.0%"
    v = _parse_compounded_growth(bogus, ("Compounded Sales Growth",))
    assert v is not None
    assert abs(v - 0.12) < 1e-9
