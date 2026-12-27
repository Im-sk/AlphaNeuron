"""compute_summary — the Home KPI numbers (value, P&L, day P&L, PE, sectors).

Isolated in-memory SQLite; Yahoo, fundamentals refresh and NIFTY risk metrics are
stubbed so nothing touches the network.
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import select

from app.models import StockFundamentals
from app.services.portfolio import compute_summary
from app.services.portfolio_fundamentals import compute_portfolio_fundamentals
from app.services.yfinance_client import QuoteInfo
from tests.fixtures_pie import clear_caches, make_account, make_fundamentals, make_holding, make_session


def _quote(symbol: str, sector: str) -> QuoteInfo:
    return QuoteInfo(symbol=symbol, price=None, previous_close=None, pe=None, peg=None, beta=None,
                     roe=None, roce=None, sector=sector, industry=None, market_cap=None, long_name=symbol)


@contextmanager
def _offline(db, sectors: dict[str, str]):
    def fake_quotes(_db, symbols, **_kw):
        return {s: _quote(s, sectors.get(s.replace(".NS", ""), "Misc")) for s in symbols}

    def fake_fundamentals(_db, symbols, **_kw):
        rows = db.scalars(select(StockFundamentals).where(StockFundamentals.symbol.in_(list(symbols)))).all()
        return {r.symbol: r for r in rows}

    empty_risk = SimpleNamespace(as_dict=lambda: {})
    with patch("app.services.portfolio.get_quotes", side_effect=fake_quotes), \
         patch("app.services.portfolio.get_fundamentals", side_effect=fake_fundamentals), \
         patch("app.services.portfolio_risk_metrics.compute_portfolio_risk_metrics", return_value=empty_risk):
        clear_caches()
        yield


def test_totals_and_day_pnl():
    db = make_session()
    try:
        acc = make_account(db)
        # A: 10 @ 100 → last 120, prev close 110 ; B: 5 @ 200 → last 180, prev 200
        make_holding(db, acc.id, "AAA", quantity=10, avg_price=100, last_price=120, close_price=110)
        make_holding(db, acc.id, "BBB", quantity=5, avg_price=200, last_price=180, close_price=200)
        db.commit()
        with _offline(db, {"AAA": "IT", "BBB": "Auto"}):
            s = compute_summary(db, "all")
        assert s.invested == 2000.0
        assert s.current_value == 1200.0 + 900.0
        assert s.total_pnl == 100.0
        assert abs(s.total_pnl_pct - 5.0) < 1e-9
        assert s.day_pnl == (120 - 110) * 10 + (180 - 200) * 5  # 100 - 100 = 0
        assert abs(s.day_pnl_pct - 0.0) < 1e-9
        sectors = {x.sector: round(x.pct, 4) for x in s.sector_breakdown}
        assert sectors == {"IT": round(1200 / 2100 * 100, 4), "Auto": round(900 / 2100 * 100, 4)}
    finally:
        db.close()


def test_quantities_combined_across_accounts():
    db = make_session()
    try:
        a1, a2 = make_account(db, "one"), make_account(db, "two")
        make_holding(db, a1.id, "SAME", quantity=10, avg_price=100, last_price=150)
        make_holding(db, a2.id, "SAME", quantity=10, avg_price=200, last_price=150, ensure_price_cache=False)
        db.commit()
        with _offline(db, {}):
            s = compute_summary(db, "all")
        assert len(s.holdings) == 1
        h = s.holdings[0]
        assert h.quantity == 20 and h.avg_price == 150.0  # (1000 + 2000) / 20
        assert s.current_value == 3000.0 and s.total_pnl == 0.0
    finally:
        db.close()


def test_weighted_pe_is_harmonic_and_matches_fundamentals_panel():
    db = make_session()
    try:
        acc = make_account(db)
        make_holding(db, acc.id, "CHEAP", quantity=10, avg_price=100, last_price=100)
        make_holding(db, acc.id, "RICH", quantity=10, avg_price=100, last_price=100)
        make_holding(db, acc.id, "LOSS", quantity=10, avg_price=100, last_price=100)
        make_fundamentals(db, "CHEAP", pe=10.0)
        make_fundamentals(db, "RICH", pe=200.0)  # high PE stays in (no outlier cap)
        make_fundamentals(db, "LOSS", pe=-4.0)  # loss-maker skipped
        db.commit()
        with _offline(db, {}):
            s = compute_summary(db, "all")
            panel = compute_portfolio_fundamentals(db, "all")
        expected = 2.0 / (1 / 10.0 + 1 / 200.0)  # equal weights → 19.05
        assert abs(s.weighted_pe - expected) < 1e-6
        assert abs(panel["weighted"]["pe"]["value"] - round(expected, 4)) < 1e-4
    finally:
        db.close()


def test_missing_price_is_reported_not_counted():
    db = make_session()
    try:
        acc = make_account(db)
        make_holding(db, acc.id, "OK", quantity=1, avg_price=100, last_price=110)
        h = make_holding(db, acc.id, "NOPX", quantity=1, avg_price=100, last_price=100, ensure_price_cache=False)
        h.kite_last_price = None
        h.kite_close_price = None
        db.commit()
        with _offline(db, {}):
            s = compute_summary(db, "all")
        assert "NOPX" in s.unmatched_symbols
        assert s.current_value == 110.0
        assert s.invested == 200.0  # cost basis still counted
    finally:
        db.close()
