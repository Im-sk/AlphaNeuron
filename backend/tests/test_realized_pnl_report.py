"""Unit tests for realized_pnl_report (no pytest — plain test_*).

Run:
  cd backend && .venv/bin/python -c \\
    "import tests.test_realized_pnl_report as t; \\
     [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Account, Base, Holding, Trade
from app.services.realized_pnl_report import (
    compute_report,
    fifo_closed_lots,
    ledger_page,
    series_payload,
    summary_payload,
)
from app.services.tradebook import _CAEvent, fifo_realized, tradebook_summary
from app.routers import realized_pnl as realized_pnl_router_mod


def _mem_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    return Session()


def _t(i, sym, d, side, q, p, account_id=1):
    return SimpleNamespace(
        id=i, symbol=sym, trade_date=d, side=side, quantity=q, price=p, account_id=account_id
    )


def test_router_importable():
    assert realized_pnl_router_mod.router.prefix == "/api/realized-pnl"
    paths = {r.path for r in realized_pnl_router_mod.router.routes}
    assert "/api/realized-pnl/ledger" in paths
    assert "/api/realized-pnl/series" in paths
    assert "/api/realized-pnl/summary" in paths


def test_fifo_closed_lots_basic():
    tr = [
        _t(1, "A", date(2024, 1, 1), "BUY", 10, 100),
        _t(2, "A", date(2024, 2, 1), "BUY", 10, 200),
        _t(3, "A", date(2024, 3, 1), "SELL", 15, 300),
    ]
    state = fifo_closed_lots(tr)
    # 10*(300-100) + 5*(300-200) = 2000 + 500 = 2500
    assert abs(sum(c.realized_pnl for c in state.closed) - 2500) < 1e-6
    assert len(state.closed) == 2
    assert abs(sum(l.qty for l in state.open_lots["A"]) - 5) < 1e-9
    assert state.closed[0].term == "short"
    assert state.closed[0].holding_days == (date(2024, 3, 1) - date(2024, 1, 1)).days


def test_parity_with_tradebook_fifo():
    tr = [
        _t(1, "X", date(2023, 1, 10), "BUY", 20, 50),
        _t(2, "X", date(2023, 6, 10), "SELL", 8, 70),
        _t(3, "Y", date(2023, 2, 1), "BUY", 5, 200),
        _t(4, "Y", date(2024, 3, 1), "SELL", 5, 180),
        _t(5, "Z", date(2024, 1, 1), "SELL", 3, 100),  # unmatched
    ]
    actions = {"X": [_CAEvent(date(2023, 4, 1), 2.0)]}  # 2-for-1 before sell
    # After split: buy 20@50 → 40@25; sell 8@70 → pnl = 8*(70-25)=360
    state = fifo_closed_lots(tr, actions)
    tb_stats, _ = fifo_realized(tr, actions)
    our = sum(c.realized_pnl for c in state.closed)
    theirs = sum(s["realized_pnl"] for s in tb_stats.values())
    assert abs(our - theirs) < 1e-6
    assert any(u.symbol == "Z" for u in state.unmatched)
    # Unmatched excluded from closed
    assert all(c.symbol != "Z" or c.qty > 0 for c in state.closed)
    assert not any(c.symbol == "Z" for c in state.closed)


def test_long_term_flag_matches_tax_rule():
    """Realized report uses the same Indian rule as the tax report: long iff > 12 months."""
    from app.services.tax_report import fifo_closed_lots as tax_lots

    tr = [
        _t(1, "LT", date(2023, 1, 1), "BUY", 2, 100),
        _t(2, "LT", date(2024, 1, 1), "SELL", 1, 150),  # exact anniversary (365 days) → short
        _t(3, "LT", date(2024, 1, 2), "SELL", 1, 150),  # > 12 months → long
    ]
    state = fifo_closed_lots(tr)
    assert [c.holding_days for c in state.closed] == [365, 366]
    assert [c.term for c in state.closed] == ["short", "long"]
    closed, _, _ = tax_lots(tr)
    assert [c.term for c in closed] == ["STCG", "LTCG"]


def test_unmatched_excluded_from_stats():
    db = _mem_db()
    db.add(Account(id=1, name="A1"))
    db.flush()
    db.add_all(
        [
            Trade(
                account_id=1, symbol="OK", trade_date=date(2024, 1, 1),
                side="BUY", quantity=10, price=100, trade_id="t1",
            ),
            Trade(
                account_id=1, symbol="OK", trade_date=date(2024, 2, 1),
                side="SELL", quantity=10, price=120, trade_id="t2",
            ),
            Trade(
                account_id=1, symbol="PRE", trade_date=date(2024, 3, 1),
                side="SELL", quantity=5, price=50, trade_id="t3",
            ),
        ]
    )
    db.commit()
    report = compute_report(db, "1")
    assert report["stats"]["closed_trade_count"] == 1
    assert report["stats"]["total_realized_pnl"] == 200.0
    assert report["stats"]["win_rate_pct"] == 100.0
    assert len(report["unmatched_sells"]) == 1
    assert report["unmatched_sells"][0]["symbol"] == "PRE"
    assert report["unmatched_note"]
    assert report["parity"]["ok"] is True


def test_summary_series_ledger_endpoints_shape():
    db = _mem_db()
    db.add(Account(id=1, name="A1"))
    db.flush()
    db.add_all(
        [
            Trade(
                account_id=1, symbol="INFY", trade_date=date(2024, 1, 10),
                side="BUY", quantity=10, price=1000, trade_id="a",
            ),
            Trade(
                account_id=1, symbol="INFY", trade_date=date(2024, 6, 10),
                side="SELL", quantity=4, price=1200, trade_id="b",
            ),
            Trade(
                account_id=1, symbol="TCS", trade_date=date(2024, 2, 1),
                side="BUY", quantity=2, price=3000, trade_id="c",
            ),
            Trade(
                account_id=1, symbol="TCS", trade_date=date(2024, 7, 1),
                side="SELL", quantity=2, price=2800, trade_id="d",
            ),
        ]
    )
    db.add(
        Holding(
            account_id=1, symbol="INFY", quantity=6, avg_price=1000,
            kite_last_price=1100,
        )
    )
    db.commit()

    s = summary_payload(db, "all")
    assert s["has_trades"] is True
    assert s["stats"]["closed_trade_count"] == 2
    # INFY: 4*(1200-1000)=800; TCS: 2*(2800-3000)=-400 → net 400
    assert abs(s["lifetime"]["realized_pnl"] - 400.0) < 0.02
    assert s["parity"]["ok"] is True
    tb = tradebook_summary(db, [1])
    assert abs(s["lifetime"]["realized_pnl"] - tb["realized_pnl"]) < 0.02
    assert len(s["top_winners"]) >= 1
    assert s["top_winners"][0]["symbol"] == "INFY"

    ser = series_payload(db, "all")
    assert len(ser["series"]) >= 1
    assert ser["series"][-1]["cumulative_realized"] == 400.0
    assert len(ser["monthly"]) >= 1

    led = ledger_page(db, "all", limit=1, offset=0, sort="realized_pnl", order="desc")
    assert led["total"] == 2
    assert len(led["items"]) == 1
    assert led["items"][0]["symbol"] == "INFY"
    assert led["items"][0]["realized_pnl"] == 800.0


def test_profit_factor_and_avg_holding():
    tr = [
        _t(1, "W", date(2024, 1, 1), "BUY", 1, 100),
        _t(2, "W", date(2024, 1, 11), "SELL", 1, 200),  # +100, 10d
        _t(3, "L", date(2024, 1, 1), "BUY", 1, 100),
        _t(4, "L", date(2024, 1, 21), "SELL", 1, 50),   # -50, 20d
    ]
    state = fifo_closed_lots(tr)
    from app.services.realized_pnl_report import _stats

    st = _stats(state.closed)
    assert st["profit_factor"] == 2.0  # 100 / 50
    assert st["avg_holding_days"] == 15.0
    assert st["win_rate_pct"] == 50.0


def test_fifo_never_matches_across_accounts():
    tr = [
        _t(1, "XYZ", date(2024, 1, 1), "BUY", 10, 100, account_id=1),
        _t(2, "XYZ", date(2024, 2, 1), "SELL", 10, 150, account_id=2),
    ]
    state = fifo_closed_lots(tr)
    assert state.closed == []
    assert len(state.unmatched) == 1 and state.unmatched[0].account_id == 2
    assert sum(l.qty for l in state.open_lots["XYZ"]) == 10


def test_multi_account_parity_with_tradebook():
    tr = [
        _t(1, "A", date(2024, 1, 1), "BUY", 10, 100, account_id=1),
        _t(2, "A", date(2024, 1, 2), "BUY", 10, 200, account_id=2),
        _t(3, "A", date(2024, 2, 1), "SELL", 15, 300, account_id=2),  # 10 matched, 5 unmatched
        _t(4, "A", date(2024, 2, 2), "SELL", 4, 300, account_id=1),
        _t(5, "B", date(2024, 2, 3), "SELL", 3, 10, account_id=1),
    ]
    state = fifo_closed_lots(tr)
    stats, _ = fifo_realized(tr)
    ours = sum(c.realized_pnl for c in state.closed)
    assert abs(ours - sum(s["realized_pnl"] for s in stats.values())) < 1e-9
    assert abs(ours - (10 * 100 + 4 * 200)) < 1e-9
    assert sorted((u.account_id, u.symbol, u.qty) for u in state.unmatched) == [(1, "B", 3), (2, "A", 5)]
    assert sum(s["oversold_qty"] for s in stats.values()) == 8


def test_compute_report_incomplete_warning_and_period_return():
    db = _mem_db()
    db.add_all([Account(id=1, name="A1"), Account(id=2, name="A2")])
    db.flush()
    db.add_all([
        Trade(account_id=1, symbol="Q", trade_date=date(2024, 1, 1), side="BUY", quantity=10, price=100, trade_id="1"),
        Trade(account_id=2, symbol="Q", trade_date=date(2024, 1, 5), side="SELL", quantity=10, price=150, trade_id="2"),
    ])
    db.commit()
    r = compute_report(db, "all")
    lt = r["lifetime"]
    assert lt["realized_pnl"] == 0
    assert "period_return_pct" in lt and "xirr_reliable" in lt and "span_days" in lt
    assert r["incomplete_ledger_warning"] and "incomplete" in r["incomplete_ledger_warning"]
    assert r["unmatched_totals"]["count"] == 1 and r["unmatched_totals"]["value"] == 1500
