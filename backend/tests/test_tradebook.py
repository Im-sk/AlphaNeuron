from datetime import date
from types import SimpleNamespace

from app.services.tradebook import (
    _CAEvent,
    _Lot,
    _apply_ca_to_lot,
    fifo_realized,
    parse_tradebook_csv,
    tradebook_summary,
    xirr_presentation,
    xirr,
)

CSV = """symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time
INFY,X,2024-01-10,NSE,EQ,EQ,buy,false,10,1000,1,11,2024-01-10T09:30:00
INFY,X,2024-06-10,NSE,EQ,EQ,sell,false,4,1200,2,12,2024-06-10T09:30:00
BAD,X,notadate,NSE,EQ,EQ,buy,false,1,1,3,13,
"""


def _t(i, sym, d, side, q, p, account_id=1):
    return SimpleNamespace(id=i, symbol=sym, trade_date=d, side=side, quantity=q, price=p, account_id=account_id)


def test_parse_reports_bad_rows():
    rows, errs = parse_tradebook_csv(CSV)
    assert len(rows) == 2 and len(errs) == 1
    assert rows[0]["side"] == "BUY" and rows[0]["symbol"] == "INFY"


def test_fifo_realized_and_open_lots():
    tr = [_t(1, "A", date(2024, 1, 1), "BUY", 10, 100), _t(2, "A", date(2024, 2, 1), "BUY", 10, 200),
          _t(3, "A", date(2024, 3, 1), "SELL", 15, 300)]
    stats, lots = fifo_realized(tr)
    # 10*(300-100) + 5*(300-200) = 2500
    assert stats["A"]["realized_pnl"] == 2500
    assert sum(l.qty for l in lots["A"]) == 5


def test_unmatched_sell_flagged():
    stats, _ = fifo_realized([_t(1, "B", date(2024, 1, 1), "SELL", 5, 100)])
    assert stats["B"]["oversold_qty"] == 5


def test_xirr_one_year_10pct():
    r = xirr([(date(2023, 1, 1), -1000), (date(2024, 1, 1), 1100)])
    assert abs(r - 0.10) < 0.005


def test_xirr_none_when_one_sided():
    assert xirr([(date(2023, 1, 1), -1000)]) is None


def test_apply_ca_to_lot_split():
    lot = _Lot(qty=10, price=100, date=date(2024, 1, 1))
    _apply_ca_to_lot(lot, [_CAEvent(date(2024, 6, 1), 2.0)], date(2024, 7, 1))
    assert abs(lot.qty - 20) < 1e-9
    assert abs(lot.price - 50) < 1e-9
    # Idempotent for same action
    _apply_ca_to_lot(lot, [_CAEvent(date(2024, 6, 1), 2.0)], date(2024, 7, 1))
    assert abs(lot.qty - 20) < 1e-9


def test_fifo_with_split_before_sell():
    # Buy 10 @ 100; 2-for-1 split on Jun 1; sell 20 @ 60 → cost basis 50 → pnl 200
    tr = [
        _t(1, "SPL", date(2024, 1, 10), "BUY", 10, 100),
        _t(2, "SPL", date(2024, 7, 1), "SELL", 20, 60),
    ]
    actions = {"SPL": [_CAEvent(date(2024, 6, 1), 2.0)]}
    stats, lots = fifo_realized(tr, actions)
    assert abs(stats["SPL"]["realized_pnl"] - 200.0) < 1e-6
    assert stats["SPL"]["oversold_qty"] == 0
    assert sum(l.qty for l in lots.get("SPL", [])) < 1e-9


def test_fifo_with_bonus_open_lot():
    # Buy 10 @ 200; 1:1 bonus (ratio 2) → open 20 @ 100, total cost unchanged
    tr = [_t(1, "BON", date(2024, 1, 1), "BUY", 10, 200)]
    actions = {"BON": [_CAEvent(date(2024, 3, 1), 2.0)]}
    stats, lots = fifo_realized(tr, actions)
    assert stats["BON"]["realized_pnl"] == 0
    open_lots = list(lots["BON"])
    assert len(open_lots) == 1
    assert abs(open_lots[0].qty - 20) < 1e-9
    assert abs(open_lots[0].price - 100) < 1e-9
    assert abs(open_lots[0].qty * open_lots[0].price - 2000) < 1e-6


def test_fifo_split_does_not_adjust_post_split_buy():
    # Buy after split date — lot stays as-traded; sell matches 1:1
    tr = [
        _t(1, "X", date(2024, 7, 1), "BUY", 10, 50),
        _t(2, "X", date(2024, 8, 1), "SELL", 10, 60),
    ]
    actions = {"X": [_CAEvent(date(2024, 6, 1), 2.0)]}
    stats, _ = fifo_realized(tr, actions)
    assert abs(stats["X"]["realized_pnl"] - 100.0) < 1e-6


def test_fifo_never_matches_across_accounts():
    tr = [
        _t(1, "XYZ", date(2024, 1, 1), "BUY", 10, 100, account_id=1),
        _t(2, "XYZ", date(2024, 2, 1), "SELL", 10, 150, account_id=2),
    ]
    stats, lots = fifo_realized(tr)
    assert stats["XYZ"]["realized_pnl"] == 0          # no 500 phantom gain
    assert stats["XYZ"]["oversold_qty"] == 10          # unmatched in account 2
    assert stats["XYZ"]["unmatched_sell_count"] == 1
    assert sum(l.qty for l in lots["XYZ"]) == 10       # account 1 keeps its lot


def test_multi_account_fifo_independent():
    tr = [
        _t(1, "A", date(2024, 1, 1), "BUY", 10, 100, account_id=1),
        _t(2, "A", date(2024, 1, 2), "BUY", 10, 200, account_id=2),
        _t(3, "A", date(2024, 2, 1), "SELL", 10, 300, account_id=2),  # matches acct-2 lot @200
        _t(4, "A", date(2024, 2, 2), "SELL", 10, 300, account_id=1),  # matches acct-1 lot @100
    ]
    stats, lots = fifo_realized(tr)
    assert stats["A"]["realized_pnl"] == 1000 + 2000
    assert stats["A"]["oversold_qty"] == 0


def test_xirr_presentation_spans():
    f = lambda span: xirr_presentation(3.0, span, 1000.0, 10000.0)
    a = f(30)
    assert a["period_return_pct"] == 10.0 and a["span_days"] == 30
    assert a["xirr_pct"] is None and a["xirr_reliable"] is False and a["xirr_short_period"] is True
    b = f(89)
    assert b["xirr_pct"] is None and b["xirr_reliable"] is False
    c = f(90)
    assert c["xirr_pct"] == 300.0 and c["xirr_reliable"] is True and c["xirr_short_period"] is True
    d = f(159)
    assert d["xirr_reliable"] is True and d["period_return_pct"] == 10.0
    e = f(365)
    assert e["xirr_reliable"] is True and e["xirr_short_period"] is False
    assert xirr_presentation(None, 200, 0.0, 0.0)["period_return_pct"] is None
    assert xirr_presentation(None, 200, 5.0, 100.0)["xirr_reliable"] is False


def test_summary_unmatched_and_period_return():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Account, Base, Trade

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    db = sessionmaker(bind=eng)()
    db.add_all([Account(id=1, name="a"), Account(id=2, name="b")])
    db.flush()
    db.add_all([
        Trade(account_id=1, symbol="Q", trade_date=date(2024, 1, 1), side="BUY", quantity=10, price=100, trade_id="1"),
        Trade(account_id=2, symbol="Q", trade_date=date(2024, 1, 5), side="SELL", quantity=10, price=150, trade_id="2"),
    ])
    db.commit()
    s = tradebook_summary(db, [1, 2])
    assert s["realized_pnl"] == 0
    assert s["unmatched_sell_count"] == 1 and s["unmatched_sell_qty"] == 10
    assert s["unmatched_sell_value"] == 1500
    assert s["has_unmatched_sells"] is True
    assert "1 sells (value" in s["incomplete_ledger_warning"] and "incomplete" in s["incomplete_ledger_warning"]
    assert "period_return_pct" in s and "xirr_reliable" in s
