"""Unit normalization tests (no pytest — run via python -c import).

Run:
  cd backend && .venv/bin/python -c "import tests.test_units as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from app.services.fundamentals import (
    _ratio_pct,
    _yahoo_debt_to_equity_ratio,
    _yahoo_dividend_yield_pct,
)
from app.services.units import PERCENT_FIELDS, normalize_pct


def test_screener_ratio_to_percent() -> None:
    assert normalize_pct(0.24, "roe", "screener") == 24.0
    assert normalize_pct(0.1, "sales_growth", "screener_cache") == 10.0
    assert abs(normalize_pct(0.0014, "dividend_yield", "screener") - 0.14) < 1e-9


def test_fundamentals_already_percent() -> None:
    assert normalize_pct(24.0, "roe", "fundamentals") == 24.0
    assert normalize_pct(10.0, "sales_growth", "yahoo") == 10.0
    assert normalize_pct(0.5, "operating_margin", "stock_fundamentals") == 0.5


def test_unified_passthrough() -> None:
    assert normalize_pct(18.2, "roe", "unified") == 18.2
    assert normalize_pct(10.0, "profit_growth", "unified") == 10.0


def test_unknown_source_heuristic_ratio() -> None:
    assert normalize_pct(0.18, "roe", None) == 18.0
    assert normalize_pct(0.18, "roe", "mystery") == 18.0


def test_unknown_source_heuristic_percent_left() -> None:
    assert normalize_pct(18.0, "roe", None) == 18.0


def test_debt_to_equity_yahoo_percent_style() -> None:
    assert abs(normalize_pct(82.332, "debt_to_equity", "yahoo") - 0.82332) < 1e-9
    assert abs(normalize_pct(20.09, "debt_to_equity", "screener+yahoo") - 0.2009) < 1e-9


def test_debt_to_equity_plain_ratio() -> None:
    assert normalize_pct(0.405, "debt_to_equity", "yahoo") == 0.405
    assert normalize_pct(1.446, "debt_to_equity", "fundamentals") == 1.446
    assert normalize_pct(0.3, "debt_to_equity", "screener") == 0.3


def test_none_and_unknown_field() -> None:
    assert normalize_pct(None, "roe", "screener") is None
    assert normalize_pct(12.0, "pe", "screener") == 12.0


def test_percent_fields_set() -> None:
    assert "roe" in PERCENT_FIELDS
    assert "debt_to_equity" not in PERCENT_FIELDS


def test_ratio_pct_yahoo_always_x100() -> None:
    # Yahoo ratio fields must always ×100 (even abs>1 growth).
    assert _ratio_pct(0.24, scale="ratio") == 24.0
    assert abs(_ratio_pct(1.24, scale="ratio") - 124.0) < 1e-9
    assert abs(_ratio_pct(-0.0071, scale="ratio") - -0.71) < 1e-9


def test_ratio_pct_percent_preserves_small() -> None:
    # EASEMYTRIP / STLTECH: already-percent tiny values must not inflate.
    assert _ratio_pct(-0.71, scale="percent") == -0.71
    assert _ratio_pct(1.24, scale="percent") == 1.24
    # auto must not treat abs in [1,2] as ratio
    assert _ratio_pct(1.24, scale="auto") == 1.24
    assert abs(_ratio_pct(-0.71, scale="auto") - -71.0) < 1e-9  # abs<1 → still ×100


def test_yahoo_dte_and_div_yield() -> None:
    assert abs((_yahoo_debt_to_equity_ratio(48.3) or 0) - 0.483) < 1e-9
    assert abs((_yahoo_dividend_yield_pct(0.015) or 0) - 1.5) < 1e-9
    assert abs((_yahoo_dividend_yield_pct(1.5) or 0) - 1.5) < 1e-9


def test_screener_source_growth_uses_period_aware_parser() -> None:
    # Regression: ScreenerSource used to read "10" from "10 Years" -> constant 10% growth.
    from app.services.fundamentals import _screener_growth_pct

    text = (
        "Compounded Sales Growth 10 Years: 18% 5 Years: 25% 3 Years: 59% TTM: 40% "
        "Compounded Profit Growth 10 Years: 12% 5 Years: 30% 3 Years: 41% TTM: 35%"
    )
    sg = _screener_growth_pct(text, "sales_growth")
    pg = _screener_growth_pct(text, "profit_growth")
    assert sg == 59.0 and pg == 41.0
    assert _screener_growth_pct("no growth here", "sales_growth") is None
