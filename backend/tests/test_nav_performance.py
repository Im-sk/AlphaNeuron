"""EOD NAV chain (nav_daily) + session return math (performance).

In-memory SQLite; price fetching is stubbed — nothing touches the network.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
from sqlalchemy import select

from app.models import PortfolioNavDaily
from app.services.nav_daily import MAX_SANE_DAILY_RETURN_PCT, nav_rows_sane, write_nav_for_scope
from app.services.performance import _quantity_by_day, _weighted_price_return
from tests.fixtures_pie import make_account, make_holding, make_session

MON, TUE, WED, FRI, NEXT_MON = (date(2026, 12, d) for d in (7, 8, 9, 11, 14))


# ── session return math ──────────────────────────────────────────────────────

def _closes(rows: dict[date, dict[str, float]]) -> pd.DataFrame:
    return pd.DataFrame.from_dict({pd.Timestamp(d): v for d, v in rows.items()}, orient="index")


def test_weighted_price_return_is_value_weighted():
    closes = _closes({MON: {"A.NS": 100.0, "B.NS": 50.0}, TUE: {"A.NS": 110.0, "B.NS": 45.0}})
    # A: 10 × 100 = 1000 → +10% ; B: 20 × 50 = 1000 → −10% → net 0
    r = _weighted_price_return({"A": 10, "B": 20}, {"A": "A.NS", "B": "B.NS"}, closes, MON, TUE)
    assert abs(r) < 1e-12
    # Double A's weight → (2000·0.10 − 1000·0.10) / 3000
    r2 = _weighted_price_return({"A": 20, "B": 20}, {"A": "A.NS", "B": "B.NS"}, closes, MON, TUE)
    assert abs(r2 - 100.0 / 3000.0) < 1e-12


def test_weighted_price_return_skips_missing_prices_and_dates():
    closes = _closes({MON: {"A.NS": 100.0, "B.NS": float("nan")}, TUE: {"A.NS": 105.0, "B.NS": 40.0}})
    r = _weighted_price_return({"A": 1, "B": 1}, {"A": "A.NS", "B": "B.NS"}, closes, MON, TUE)
    assert abs(r - 0.05) < 1e-12  # B ignored (no prior close)
    assert _weighted_price_return({"A": 1}, {"A": "A.NS"}, closes, MON, WED) is None


def test_quantity_by_day_replays_trades():
    t = lambda i, d, side, q: SimpleNamespace(id=i, trade_date=d, side=side, quantity=q, symbol="X")
    trades = [t(1, MON, "BUY", 10), t(2, WED, "SELL", 4), t(3, WED, "BUY", 1)]
    tl = _quantity_by_day(trades, {"X": 7}, TUE, WED)
    assert tl[TUE]["X"] == 10  # Monday buy carried in
    assert tl[WED]["X"] == 7   # −4 +1 on Wednesday


# ── NAV chain ────────────────────────────────────────────────────────────────

def _write(db, acc_ids, d, port_r, nifty_r=0.0, mtm=1000.0):
    with patch("app.services.nav_daily.compute_session_price_return",
               return_value=(port_r, nifty_r, mtm, "price_chain")):
        return write_nav_for_scope(db, acc_ids, "all", d, gap_fill=False)


def _rows(db):
    return db.scalars(select(PortfolioNavDaily).order_by(PortfolioNavDaily.nav_date)).all()


def test_nav_chain_compounds_from_100():
    db = make_session()
    try:
        acc = make_account(db)
        make_holding(db, acc.id, "A")
        assert _write(db, [acc.id], MON, 0.10, 0.01)
        assert _write(db, [acc.id], TUE, -0.05, 0.02)
        rows = _rows(db)
        assert [r.portfolio_nav for r in rows] == [110.0, round(110.0 * 0.95, 6)]
        assert [r.nifty_nav for r in rows] == [101.0, round(101.0 * 1.02, 6)]
        assert rows[1].daily_return_pct == -5.0
        assert nav_rows_sane(rows)
    finally:
        db.close()


def test_nav_chain_bridges_weekend_and_gaps():
    db = make_session()
    try:
        acc = make_account(db)
        make_holding(db, acc.id, "A")
        _write(db, [acc.id], FRI, 0.02)
        _write(db, [acc.id], NEXT_MON, 0.01)  # previous session = Friday
        rows = _rows(db)
        assert rows[-1].portfolio_nav == round(102.0 * 1.01, 6)
    finally:
        db.close()


def test_nav_rewrite_same_day_is_idempotent():
    db = make_session()
    try:
        acc = make_account(db)
        make_holding(db, acc.id, "A")
        _write(db, [acc.id], MON, 0.03)
        _write(db, [acc.id], MON, 0.03)
        rows = _rows(db)
        assert len(rows) == 1 and rows[0].portfolio_nav == 103.0
    finally:
        db.close()


def test_nav_rejects_insane_daily_return():
    db = make_session()
    try:
        acc = make_account(db)
        make_holding(db, acc.id, "A")
        bad = (MAX_SANE_DAILY_RETURN_PCT + 1) / 100.0
        assert _write(db, [acc.id], MON, bad) is False
        assert _rows(db) == []
    finally:
        db.close()


def test_nav_rows_sane_detects_broken_chain():
    ok = [SimpleNamespace(portfolio_nav=100.0, daily_return_pct=0.0),
          SimpleNamespace(portfolio_nav=101.0, daily_return_pct=1.0)]
    broken = [SimpleNamespace(portfolio_nav=100.0, daily_return_pct=0.0),
              SimpleNamespace(portfolio_nav=105.0, daily_return_pct=1.0)]
    assert nav_rows_sane(ok)
    assert not nav_rows_sane(broken)
    assert not nav_rows_sane([])


def test_nav_row_stores_invested_from_snapshot_and_carries_it_forward():
    from app.services.holdings_snapshot import write_holdings_snapshot_for_account

    db = make_session()
    try:
        acc = make_account(db)
        make_holding(db, acc.id, "A", quantity=10, avg_price=100)
        make_holding(db, acc.id, "B", quantity=5, avg_price=40)
        db.commit()
        write_holdings_snapshot_for_account(db, acc.id, MON)  # basket cost 1000 + 200
        _write(db, [acc.id], MON, 0.0)
        _write(db, [acc.id], TUE, 0.01)  # no snapshot for TUE → carry MON's cost
        rows = _rows(db)
        assert [r.invested for r in rows] == [1200.0, 1200.0]
    finally:
        db.close()
