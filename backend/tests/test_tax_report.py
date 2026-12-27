"""Tests for STCG/LTCG tax report (no pytest — import + call test_*)."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any, Optional

from app.services.tax_report import (
    TAX_RULES,
    build_tax_report,
    _apply_setoff_and_tax,
    fifo_closed_lots,
    fy_bounds,
    fy_label,
    rule_for_date,
    trades_csv,
)
from app.services.tradebook import _add_one_year, fifo_realized, is_long_term


def _t(i, sym, d, side, q, p, account_id=1, trade_id=None):
    return SimpleNamespace(
        id=i,
        symbol=sym,
        trade_date=d,
        side=side,
        quantity=q,
        price=p,
        account_id=account_id,
        trade_id=trade_id or str(i),
    )


class _FakeScalars:
    def __init__(self, rows: list[Any]):
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


class FakeSession:
    def __init__(self, trades: list[Any], holdings: Optional[list[Any]] = None, accounts: Optional[list[Any]] = None):
        self.trades = trades
        self.holdings = holdings or []
        self.accounts = accounts or [SimpleNamespace(id=1)]

    def scalars(self, stmt):  # noqa: ANN001
        text = str(stmt).lower()
        if "from accounts" in text or "accounts.id" in text and "trades" not in text and "holdings" not in text:
            # Account resolve
            if "accounts" in text and "trades" not in text and "holdings" not in text:
                return _FakeScalars(self.accounts)
        if "from trades" in text or ".trades" in text:
            return _FakeScalars(self.trades)
        if "from holdings" in text or "holdings" in text:
            return _FakeScalars(self.holdings)
        if "corporate_actions" in text:
            return _FakeScalars([])
        # Fallback: try to infer
        if "account" in text and "holding" not in text and "trade" not in text:
            return _FakeScalars(self.accounts)
        return _FakeScalars([])


# ── Unit helpers ─────────────────────────────────────────────────────────────

def test_fy_label_and_bounds():
    assert fy_label(date(2025, 3, 31)) == "2024-25"
    assert fy_label(date(2025, 4, 1)) == "2025-26"
    assert fy_bounds("2025-26") == (date(2025, 4, 1), date(2026, 3, 31))


def test_holding_period_365_vs_366():
    buy = date(2023, 1, 1)  # no leap day in the span
    assert is_long_term(buy, buy + timedelta(days=365)) is False  # exactly 365 → STCG
    assert is_long_term(buy, buy + timedelta(days=366)) is True   # 366 → LTCG


def test_calendar_long_term_leap_years_and_anniversaries():
    # Exact anniversary is NOT long-term; day after is.
    assert is_long_term(date(2023, 3, 10), date(2024, 3, 10)) is False
    assert is_long_term(date(2023, 3, 10), date(2024, 3, 11)) is True
    # Span containing 29-Feb-2024: 366 days, but the anniversary is 1-Mar... buy 2023-03-01 -> 2024-03-01
    assert is_long_term(date(2023, 3, 1), date(2024, 3, 1)) is False   # 366 days, still not > 12 months
    assert is_long_term(date(2023, 3, 1), date(2024, 3, 2)) is True
    # Leap-day purchase: anniversary falls on 28-Feb (2025 non-leap) per helper convention
    assert _add_one_year(date(2024, 2, 29)) == date(2025, 2, 28)
    assert is_long_term(date(2024, 2, 29), date(2025, 2, 28)) is False
    assert is_long_term(date(2024, 2, 29), date(2025, 3, 1)) is True
    assert _add_one_year(date(2023, 2, 28)) == date(2024, 2, 28)
    # Year before leap day: 365 days buy 2023-02-28 -> 2024-02-28 is not long term; 2024-02-29 is
    assert is_long_term(date(2023, 2, 28), date(2024, 2, 28)) is False
    assert is_long_term(date(2023, 2, 28), date(2024, 2, 29)) is True


def test_fy_boundary_31_mar_1_apr():
    buy = date(2023, 4, 1)
    sell_mar = date(2024, 3, 31)
    sell_apr = date(2024, 4, 1)
    # Both still STCG (< 366 days from Apr 1 2023)
    assert is_long_term(buy, sell_mar) is False
    assert fy_label(sell_mar) == "2023-24"
    assert fy_label(sell_apr) == "2024-25"


def test_rate_switch_23_jul_2024():
    pre = rule_for_date(date(2024, 7, 22))
    post = rule_for_date(date(2024, 7, 23))
    assert pre["stcg_rate"] == 0.15 and pre["ltcg_rate"] == 0.10
    assert pre["ltcg_exemption"] == 100_000.0
    assert post["stcg_rate"] == 0.20 and post["ltcg_rate"] == 0.125
    assert post["ltcg_exemption"] == 125_000.0
    assert TAX_RULES[0]["effective_from"] < TAX_RULES[1]["effective_from"]


def test_fifo_matches_tradebook_realized():
    tr = [
        _t(1, "A", date(2024, 1, 1), "BUY", 10, 100),
        _t(2, "A", date(2024, 2, 1), "BUY", 10, 200),
        _t(3, "A", date(2024, 3, 1), "SELL", 15, 300),
    ]
    closed, unmatched, matched = fifo_closed_lots(tr)
    stats, _ = fifo_realized(tr)
    assert abs(matched - stats["A"]["realized_pnl"]) < 1e-6
    assert abs(matched - 2500.0) < 1e-6
    assert not unmatched
    assert len(closed) == 2  # 10 from first lot + 5 from second


def test_unmatched_sells_excluded():
    tr = [
        _t(1, "B", date(2024, 6, 1), "BUY", 5, 100),
        _t(2, "B", date(2024, 7, 1), "SELL", 8, 150),  # 3 unmatched
    ]
    closed, unmatched, matched = fifo_closed_lots(tr)
    assert len(closed) == 1
    assert abs(closed[0].gain - 250.0) < 1e-6  # 5*(150-100)
    assert len(unmatched) == 1
    assert abs(unmatched[0].qty - 3.0) < 1e-9
    # Unmatched must not inflate matched P&L
    stats, _ = fifo_realized(tr)
    assert abs(matched - stats["B"]["realized_pnl"]) < 1e-6


def test_exemption_and_estimated_tax_post_jul2024():
    # Buy long ago, sell after rate switch with LTCG just above exemption
    buy = date(2022, 1, 1)
    sell = date(2024, 8, 1)  # post Jul 23
    tr = [
        _t(1, "X", buy, "BUY", 10, 100),       # cost 1000
        _t(2, "X", sell, "SELL", 10, 14000),   # sale 140000, gain 139000
    ]
    # Patch FakeSession: build_tax_report needs DB. Use direct setoff via build with fake.
    db = FakeSession(tr)
    # Monkeypatch scalars more carefully — Trade select
    report = _build_with_trades(tr, fy="2024-25")
    s = report["summary"]
    assert s["ltcg_total"] == 139000.0
    assert s["ltcg_exemption_applied"] == 125000.0
    assert s["taxable_ltcg"] == 14000.0
    # 12.5% of 14000 = 1750; cess 4% → 1820
    assert abs(s["estimated_tax"] - 1820.0) < 0.5


def test_loss_setoff_stcg_against_ltcg():
    # Same FY: STCG loss 10k, LTCG gain 50k → LTCG after set-off 40k; exemption 1.25L → taxable 0
    tr = [
        _t(1, "S", date(2024, 8, 1), "BUY", 10, 200),
        _t(2, "S", date(2024, 9, 1), "SELL", 10, 100),   # STCG -1000
        _t(3, "L", date(2022, 1, 1), "BUY", 10, 100),
        _t(4, "L", date(2024, 10, 1), "SELL", 10, 5100),  # LTCG +50000? 10*(5100-100)=50000
    ]
    # Fix STCG loss to 10k: buy 100 sell ... wait qty*price
    tr = [
        _t(1, "S", date(2024, 8, 1), "BUY", 100, 200),
        _t(2, "S", date(2024, 9, 1), "SELL", 100, 100),  # STCG -10000
        _t(3, "L", date(2022, 1, 1), "BUY", 10, 100),
        _t(4, "L", date(2024, 10, 1), "SELL", 10, 5100),  # LTCG 50000
    ]
    report = _build_with_trades(tr, fy="2024-25")
    s = report["summary"]
    assert s["stcg_total"] == -10000.0
    assert s["ltcg_total"] == 50000.0
    assert s["stcg_loss_set_off_against_ltcg"] == 10000.0
    # LTCG after set-off 40000 < 125000 exemption
    assert s["taxable_ltcg"] == 0.0
    assert s["taxable_stcg"] == 0.0
    assert s["estimated_tax"] == 0.0


def test_ltcg_loss_cannot_offset_stcg():
    tr = [
        _t(1, "L", date(2022, 1, 1), "BUY", 10, 1000),
        _t(2, "L", date(2024, 8, 1), "SELL", 10, 500),   # LTCG -5000
        _t(3, "S", date(2024, 8, 1), "BUY", 10, 100),
        _t(4, "S", date(2024, 9, 1), "SELL", 10, 300),   # STCG +2000
    ]
    report = _build_with_trades(tr, fy="2024-25")
    s = report["summary"]
    assert s["ltcg_total"] == -5000.0
    assert s["stcg_total"] == 2000.0
    assert s["taxable_stcg"] == 2000.0  # LTCG loss must NOT wipe STCG
    assert s["taxable_ltcg"] == 0.0
    # Carry-forward should show LTCG loss
    assert any(c["ltcg_loss"] == 5000.0 for c in s["carry_forward"])


def test_pre_jul2024_rates_on_sell():
    tr = [
        _t(1, "P", date(2024, 1, 10), "BUY", 10, 100),
        _t(2, "P", date(2024, 6, 1), "SELL", 10, 200),  # STCG, pre switch
    ]
    closed, _, _ = fifo_closed_lots(tr)
    assert closed[0].term == "STCG"
    assert closed[0].stcg_rate == 0.15
    report = _build_with_trades(tr, fy="2024-25")
    s = report["summary"]
    # taxable 1000 * 15% = 150 + 4% cess = 156
    assert s["taxable_stcg"] == 1000.0
    assert abs(s["estimated_tax"] - 156.0) < 0.5


def test_override_rates():
    tr = [
        _t(1, "P", date(2024, 8, 1), "BUY", 10, 100),
        _t(2, "P", date(2024, 9, 1), "SELL", 10, 200),
    ]
    report = _build_with_trades(tr, fy="2024-25", stcg_rate=0.10, exemption=0)
    s = report["summary"]
    assert s["stcg_rate"] == 0.10
    # 1000 * 10% = 100 + 4% = 104
    assert abs(s["estimated_tax"] - 104.0) < 0.5


def test_trades_csv_includes_unmatched_marker():
    tr = [_t(1, "U", date(2024, 8, 1), "SELL", 5, 100)]
    report = _build_with_trades(tr, fy="2024-25", include_trades=True)
    csv_text = trades_csv(report)
    assert "UNMATCHED" in csv_text
    assert report["summary"]["warning"]


def test_all_fy_summary_mode():
    tr = [
        _t(1, "A", date(2023, 5, 1), "BUY", 10, 100),
        _t(2, "A", date(2023, 6, 1), "SELL", 10, 150),  # FY 2023-24 STCG
        _t(3, "B", date(2024, 8, 1), "BUY", 10, 100),
        _t(4, "B", date(2024, 9, 1), "SELL", 10, 150),  # FY 2024-25 STCG
    ]
    report = _build_with_trades(tr, fy=None)
    assert report["summary"] is None
    assert report["by_fy"] is not None
    fys = [r["fy"] for r in report["by_fy"]]
    assert "2023-24" in fys and "2024-25" in fys


# ── Fake DB wiring for build_tax_report ──────────────────────────────────────

def _build_with_trades(
    trades: list[Any],
    fy: Optional[str] = "2024-25",
    *,
    stcg_rate: Optional[float] = None,
    ltcg_rate: Optional[float] = None,
    exemption: Optional[float] = None,
    include_trades: bool = False,
) -> dict:
    """Call build_tax_report with a FakeSession that returns our trades.

    ``_resolve_account_ids`` and ``load_corporate_actions`` hit ``db.scalars``.
    We patch the select path by overriding key service calls when FakeSession
    is too brittle — instead inject via monkeypatch of portfolio resolve and
    CA loader.
    """
    import app.services.tax_report as mod

    db = FakeSession(trades)
    orig_resolve = mod._resolve_account_ids
    orig_ca = mod.load_corporate_actions_for_symbols
    orig_isin = mod._isin_map

    mod._resolve_account_ids = lambda _db, _a: [1]  # type: ignore[assignment]
    mod.load_corporate_actions_for_symbols = lambda _db, _s: {}  # type: ignore[assignment]
    mod._isin_map = lambda _db, _ids, _s: {}  # type: ignore[assignment]

    # build_tax_report does: db.scalars(select(Trade)...)
    # FakeSession returns trades for any "trades" statement.
    def scalars(stmt):  # noqa: ANN001
        return _FakeScalars(trades)

    db.scalars = scalars  # type: ignore[method-assign]

    try:
        return build_tax_report(
            db,
            accounts="all",
            fy=fy,
            stcg_rate=stcg_rate,
            ltcg_rate=ltcg_rate,
            exemption=exemption,
            include_trades=include_trades,
        )
    finally:
        mod._resolve_account_ids = orig_resolve
        mod.load_corporate_actions_for_symbols = orig_ca
        mod._isin_map = orig_isin


def test_fifo_never_matches_across_accounts():
    tr = [
        _t(1, "XYZ", date(2024, 8, 1), "BUY", 10, 100, account_id=1),
        _t(2, "XYZ", date(2024, 9, 1), "SELL", 10, 150, account_id=2),
    ]
    closed, unmatched, matched = fifo_closed_lots(tr)
    assert closed == [] and matched == 0
    assert len(unmatched) == 1 and unmatched[0].account_id == 2 and unmatched[0].qty == 10
    report = _build_with_trades(tr, fy="2024-25")
    assert report["summary"]["stcg_total"] == 0
    assert report["summary"]["unmatched_sell_count"] == 1


def test_multi_account_parity_with_tradebook():
    tr = [
        _t(1, "A", date(2024, 8, 1), "BUY", 10, 100, account_id=1),
        _t(2, "A", date(2024, 8, 2), "BUY", 10, 200, account_id=2),
        _t(3, "A", date(2024, 9, 1), "SELL", 15, 300, account_id=2),
        _t(4, "A", date(2024, 9, 2), "SELL", 4, 300, account_id=1),
    ]
    closed, unmatched, matched = fifo_closed_lots(tr)
    stats, _ = fifo_realized(tr)
    assert abs(matched - stats["A"]["realized_pnl"]) < 1e-9
    assert abs(matched - 1800) < 1e-9
    assert sum(u.qty for u in unmatched) == stats["A"]["oversold_qty"] == 5


def test_mixed_rate_fy_2024_25_explicit_and_flagged():
    # Two LTCG sells in FY24-25: one before 23-Jul-2024 (10%), one after (12.5%).
    tr = [
        _t(1, "P", date(2021, 1, 1), "BUY", 10, 100),
        _t(2, "P", date(2024, 6, 1), "SELL", 10, 20100),   # gain 200000 @10%
        _t(3, "Q", date(2021, 1, 1), "BUY", 10, 100),
        _t(4, "Q", date(2024, 8, 1), "SELL", 10, 20100),   # gain 200000 @12.5%
    ]
    s = _build_with_trades(tr, fy="2024-25")["summary"]
    assert s["needs_professional_review"] is True
    assert s["mixed_rate_fy"] is True and s["assumptions"]
    # Exemption 1.25L (FY-level limit) used against the HIGHER-rate (post) gains first:
    # pre: 200000*10% = 20000 ; post: (200000-125000)*12.5% = 9375 ; total 29375 *1.04
    assert abs(s["tax_before_cess"] - 29375.0) < 0.5
    assert abs(s["estimated_tax"] - 29375.0 * 1.04) < 0.5
    assert s["ltcg_exemption_applied"] == 125000.0


def test_single_rate_fy_not_flagged_mixed():
    tr = [
        _t(1, "P", date(2024, 8, 1), "BUY", 10, 100),
        _t(2, "P", date(2024, 9, 1), "SELL", 10, 200),
    ]
    rep = _build_with_trades(tr, fy="2024-25")
    assert rep["summary"]["mixed_rate_fy"] is False
    assert rep["needs_professional_review"] is True
    assert rep["assumptions"]
    text = " ".join(rep["caveats"]).lower()
    for kw in ("surcharge", "basic exemption", "rebate", "grandfather", "transaction cost", "stt", "carry-forward"):
        assert kw in text, kw


def test_incomplete_ledger_warning_in_report():
    tr = [_t(1, "U", date(2024, 8, 1), "SELL", 5, 100)]
    rep = _build_with_trades(tr, fy=None)
    assert "incomplete" in rep["incomplete_ledger_warning"]
    assert "1 sells (value 500" in rep["incomplete_ledger_warning"]


# ── Same-day (intraday) handling ─────────────────────────────────────────────

def test_intraday_sell_before_buy_in_id_order():
    """Sell recorded before the same-day buy must still pair with that buy, not stay unmatched."""
    d = date(2026, 6, 10)
    trades = [
        _t(1, "ABC", d, "SELL", 10, 110),
        _t(2, "ABC", d, "BUY", 10, 100),
    ]
    closed, unmatched, pnl = fifo_closed_lots(trades)
    assert not unmatched
    assert len(closed) == 1 and closed[0].term == "INTRADAY"
    assert round(pnl, 2) == 100.0
    _, lots = fifo_realized(trades)
    assert sum(l.qty for l in lots.get("ABC", [])) == 0


def test_intraday_pairs_with_same_day_buy_not_oldest_lot():
    old, d = date(2026, 4, 2), date(2026, 6, 10)
    trades = [
        _t(1, "ABC", old, "BUY", 10, 50),   # delivery lot
        _t(2, "ABC", d, "BUY", 5, 100),     # intraday buy
        _t(3, "ABC", d, "SELL", 5, 104),    # intraday sell
    ]
    closed, unmatched, _ = fifo_closed_lots(trades)
    assert not unmatched
    assert [(c.term, c.qty, round(c.gain, 2)) for c in closed] == [("INTRADAY", 5, 20.0)]
    _, lots = fifo_realized(trades)
    assert [(l.qty, l.price) for l in lots["ABC"]] == [(10, 50)]  # old lot untouched


def test_net_delivery_sell_after_intraday_uses_old_lots():
    old, d = date(2026, 4, 2), date(2026, 6, 10)
    trades = [
        _t(1, "ABC", old, "BUY", 10, 50),
        _t(2, "ABC", d, "SELL", 8, 100),
        _t(3, "ABC", d, "BUY", 3, 90),
    ]
    closed, _, _ = fifo_closed_lots(trades)
    by = {c.term: c for c in closed}
    assert by["INTRADAY"].qty == 3 and round(by["INTRADAY"].gain, 2) == 30.0
    assert by["STCG"].qty == 5 and round(by["STCG"].gain, 2) == 250.0
    _, lots = fifo_realized(trades)
    assert sum(l.qty for l in lots["ABC"]) == 5


def test_net_buy_day_becomes_one_lot_at_average_price():
    d = date(2026, 6, 10)
    trades = [
        _t(1, "ABC", d, "BUY", 10, 100),
        _t(2, "ABC", d, "BUY", 10, 110),
        _t(3, "ABC", d, "SELL", 5, 120),
    ]
    closed, _, _ = fifo_closed_lots(trades)
    assert closed[0].term == "INTRADAY" and round(closed[0].gain, 2) == 75.0  # 5 × (120 − 105)
    _, lots = fifo_realized(trades)
    assert [(l.qty, round(l.price, 2)) for l in lots["ABC"]] == [(15, 105.0)]


def test_intraday_excluded_from_capital_gains_totals():
    d = date(2026, 6, 10)
    trades = [_t(1, "ABC", d, "BUY", 10, 100), _t(2, "ABC", d, "SELL", 10, 90)]
    closed, _, _ = fifo_closed_lots(trades)
    summary, _ = _apply_setoff_and_tax("2026-27", closed, [], stcg_rate_override=None,
                                       ltcg_rate_override=None, exemption_override=None)
    assert summary["intraday_total"] == -100.0
    assert summary["stcg_total"] == 0 and summary["estimated_tax"] == 0
