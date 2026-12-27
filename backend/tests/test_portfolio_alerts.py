"""Tests for portfolio alerts (no pytest — plain test_* runners)."""

from __future__ import annotations

from datetime import date, timedelta

from app.models import OhlcvDaily, TradePlan
from app.routers import portfolio_alerts as router_mod
from app.services import portfolio_alerts as svc
from tests.fixtures_pie import make_account, make_holding, make_price, make_session


def _types(result: dict) -> set[str]:
    return {a["type"] for a in result.get("alerts", [])}


def test_router_importable():
    assert router_mod.router is not None
    assert router_mod.router.prefix == "/api/portfolio-alerts"


def test_empty_portfolio_safe():
    db = make_session()
    try:
        out = svc.compute_portfolio_alerts(db, "all")
        assert out["count"] == 0
        assert isinstance(out["alerts"], list)
        assert "rules" in out
        assert out["rules"]["max_position_pct"] == 20.0
        assert out["rules"]["min_position_pct"] == 5.0
        assert out["rules"]["alloc_below_tolerance_pp"] == svc.ALLOC_BELOW_TOLERANCE_PP == 3.0
    finally:
        db.close()


def test_concentrated_equal_weight_7_stocks_no_false_over_max():
    """A balanced 7-stock concentrated portfolio (~14.3% each) must NOT fire Over max."""
    db = make_session()
    try:
        acc = make_account(db, "a1")
        for i in range(7):
            make_holding(
                db, acc.id, f"STK{i}", quantity=10, avg_price=100, last_price=100, sector=f"Sec{i}"
            )
        db.commit()
        out = svc.compute_portfolio_alerts(db, "all")
        assert "allocation_over_max" not in _types(out)
        assert "top_n_concentration" not in _types(out)
    finally:
        db.close()


def test_trend_growth_leader_gets_higher_target_than_laggard():
    """Stronger trend + growth leader earns a higher target band than a weak-trend holding."""
    from app.models import StockUnifiedSnapshot

    db = make_session()
    try:
        acc = make_account(db, "a1")
        # 6 holdings: LEADER has 22% (strong trend/growth), LAGGARD has 22% (weak trend/growth)
        for sym, qty in [("LEADER", 22), ("LAGGARD", 22), ("M1", 14), ("M2", 14), ("M3", 14), ("M4", 14)]:
            make_holding(db, acc.id, sym, quantity=qty, avg_price=100, last_price=100, sector=f"S_{sym}")
        db.add(StockUnifiedSnapshot(symbol="LEADER", trend_score=90.0, momentum_score=85.0, growth_visibility=85.0, fundamental_score=82.0))
        db.add(StockUnifiedSnapshot(symbol="LAGGARD", trend_score=25.0, momentum_score=22.0, growth_visibility=30.0, fundamental_score=35.0))
        for sym in ("M1", "M2", "M3", "M4"):
            db.add(StockUnifiedSnapshot(symbol=sym, trend_score=55.0, momentum_score=55.0, growth_visibility=55.0, fundamental_score=55.0))
        db.commit()

        targets = svc._compute_trend_growth_targets(
            db, ["LEADER", "LAGGARD", "M1", "M2", "M3", "M4"], min_pct=5.5, max_pct=27.5
        )
        assert targets["LEADER"]["target_high_pct"] > targets["LAGGARD"]["target_high_pct"] + 4.0
        out = svc.compute_portfolio_alerts(db, "all")
        # LAGGARD at 22% should be flagged overweight; LEADER at 22% should NOT be flagged over max
        assert any(a["symbol"] == "LAGGARD" and a["type"] == "allocation_above_target" for a in out["alerts"])
        assert not any(a["symbol"] == "LEADER" and a["type"] == "allocation_over_max" for a in out["alerts"])
    finally:
        db.close()


def test_allocation_over_max_and_concentration():
    """One oversized name + sector pile-up triggers allocation alerts."""
    db = make_session()
    try:
        acc = make_account(db, "a1")
        # BIG dominates (~80%), SMALL under min, same sector → sector concentration
        make_holding(
            db, acc.id, "BIG", quantity=80, avg_price=100, last_price=100, sector="Tech"
        )
        make_holding(
            db, acc.id, "SMALL", quantity=5, avg_price=100, last_price=100, sector="Tech"
        )
        make_holding(
            db, acc.id, "MID", quantity=15, avg_price=100, last_price=100, sector="Tech"
        )
        db.commit()

        out = svc.compute_portfolio_alerts(
            db,
            "all",
            rules_override={
                "top_n_weight_pct": 50.0,
                "sector_concentration_pct": 40.0,
                "range_tolerance_pct": 0.0,
            },
        )
        types = _types(out)
        assert "allocation_over_max" in types
        assert "top_n_concentration" in types
        assert "sector_concentration" in types
        assert any(a["symbol"] == "BIG" and a["type"] == "allocation_over_max" for a in out["alerts"])
    finally:
        db.close()


def test_allocation_under_min_and_range():
    db = make_session()
    try:
        acc = make_account(db, "a1")
        # Equal-ish weights but one tiny sleeve
        make_holding(db, acc.id, "A", quantity=49, avg_price=100, last_price=100, sector="A")
        make_holding(db, acc.id, "B", quantity=49, avg_price=100, last_price=100, sector="B")
        make_holding(db, acc.id, "TINY", quantity=2, avg_price=100, last_price=100, sector="C")
        db.commit()
        out = svc.compute_portfolio_alerts(db, "all")
        types = _types(out)
        assert "allocation_under_min" in types
        assert any(a["symbol"] == "TINY" for a in out["alerts"] if a["type"] == "allocation_under_min")
    finally:
        db.close()


def test_allocation_below_target_requires_3pp():
    """allocation_below_target only when weight is >3pp below target_low."""
    db = make_session()
    try:
        acc = make_account(db, "a1")
        make_holding(db, acc.id, "NEAR", quantity=13, avg_price=100, last_price=100, sector="X")
        make_holding(db, acc.id, "FAR", quantity=10, avg_price=100, last_price=100, sector="Y")
        for i in range(4):
            make_holding(db, acc.id, f"O{i}", quantity=19, avg_price=100, last_price=100, sector=f"S{i}")
        db.commit()

        def fake_targets(_db, syms, **_kw):
            out = {}
            for s in syms:
                if s == "NEAR":
                    # NEAR weight ~13.1% vs target_low 15.0% -> gap ~1.9pp (< 3pp tol: no alert)
                    out[s] = {"target_center_pct": 18.0, "target_low_pct": 15.0, "target_high_pct": 21.0, "leader_score": 60.0}
                elif s == "FAR":
                    # FAR weight ~10.1% vs target_low 15.0% -> gap ~4.9pp (> 3pp tol: alert!)
                    out[s] = {"target_center_pct": 18.0, "target_low_pct": 15.0, "target_high_pct": 21.0, "leader_score": 72.0}
                else:
                    out[s] = {"target_center_pct": 18.0, "target_low_pct": 15.0, "target_high_pct": 22.0, "leader_score": 55.0}
            return out

        original = svc._compute_trend_growth_targets
        svc._compute_trend_growth_targets = fake_targets  # type: ignore[assignment]
        try:
            out = svc.compute_portfolio_alerts(db, "all")
            below = [a for a in out["alerts"] if a["type"] == "allocation_below_target"]
            syms = {a["symbol"] for a in below}
            assert "FAR" in syms
            assert "NEAR" not in syms
            assert out["rules"]["alloc_below_tolerance_pp"] == 3.0
        finally:
            svc._compute_trend_growth_targets = original  # type: ignore[assignment]
    finally:
        db.close()

def test_drawdown_day_move_and_trailing_stop():
    db = make_session()
    try:
        acc = make_account(db, "a1")
        # Cost 100 → live 70 = -30% drawdown; day move -8% vs close 76
        make_holding(
            db,
            acc.id,
            "DD",
            quantity=10,
            avg_price=100,
            last_price=70,
            close_price=76,
            sector="Misc",
        )
        # 52w high 200 → live 70 is 65% below
        for i in range(5):
            db.add(
                OhlcvDaily(
                    symbol="DD",
                    trade_date=date.today() - timedelta(days=i + 1),
                    open=190,
                    high=200 if i == 0 else 180,
                    low=170,
                    close=180,
                    source="test",
                )
            )
        # Quiet name for portfolio balance
        make_holding(
            db,
            acc.id,
            "OK",
            quantity=10,
            avg_price=100,
            last_price=101,
            close_price=100,
            sector="Misc",
        )
        db.commit()

        out = svc.compute_portfolio_alerts(
            db,
            "all",
            rules_override={
                "day_move_holding_pct": 5.0,
                "trailing_stop_below_52w_pct": 15.0,
                "portfolio_day_pnl_pct": 0.5,
            },
        )
        types = _types(out)
        assert "drawdown_from_cost" in types
        assert "day_move_holding" in types
        assert "trailing_stop_52w" in types
        assert "portfolio_day_pnl" in types
        dd = [a for a in out["alerts"] if a["type"] == "drawdown_from_cost" and a["symbol"] == "DD"]
        assert dd
        assert dd[0]["severity"] in ("warn", "high")
    finally:
        db.close()


def test_trade_plan_stop_and_target():
    db = make_session()
    try:
        acc = make_account(db, "a1")
        make_holding(
            db, acc.id, "PLAN", quantity=10, avg_price=100, last_price=100, sector="Misc"
        )
        make_holding(
            db, acc.id, "NEAR", quantity=10, avg_price=100, last_price=100, sector="Misc"
        )
        db.add(
            TradePlan(
                symbol="PLAN",
                kind="holding",
                status="active",
                entry_price=110,
                stop_price=105,  # live 100 <= stop → touched
                target_price=95,  # not relevant for stop test
            )
        )
        db.add(
            TradePlan(
                symbol="NEAR",
                kind="holding",
                status="active",
                entry_price=90,
                stop_price=50,
                target_price=101.5,  # within 2% of 100
            )
        )
        db.commit()

        out = svc.compute_portfolio_alerts(db, "all")
        types = _types(out)
        assert "trade_plan_stop" in types
        assert "trade_plan_target" in types
        stop = [a for a in out["alerts"] if a["type"] == "trade_plan_stop" and a["symbol"] == "PLAN"]
        assert stop and stop[0]["severity"] == "high"
        tgt = [a for a in out["alerts"] if a["type"] == "trade_plan_target" and a["symbol"] == "NEAR"]
        assert tgt
    finally:
        db.close()


def test_min_severity_filter_and_rules_echo():
    db = make_session()
    try:
        acc = make_account(db, "a1")
        make_holding(
            db, acc.id, "X", quantity=10, avg_price=100, last_price=95, close_price=100, sector="S"
        )
        make_holding(
            db, acc.id, "Y", quantity=90, avg_price=100, last_price=100, close_price=100, sector="S"
        )
        db.commit()
        all_info = svc.compute_portfolio_alerts(db, "all", min_severity="info")
        only_high = svc.compute_portfolio_alerts(db, "all", min_severity="high")
        assert all_info["count"] >= only_high["count"]
        for a in only_high["alerts"]:
            assert a["severity"] == "high"
        assert "day_move_holding_pct" in all_info["rules"]
        assert all_info["rules"]["max_position_pct"] == 20.0
    finally:
        db.close()


def test_query_param_override():
    db = make_session()
    try:
        acc = make_account(db, "a1")
        make_holding(
            db,
            acc.id,
            "MOVE",
            quantity=10,
            avg_price=100,
            last_price=103,
            close_price=100,
            sector="Misc",
        )
        make_holding(
            db,
            acc.id,
            "FLAT",
            quantity=10,
            avg_price=100,
            last_price=100,
            close_price=100,
            sector="Misc",
        )
        db.commit()
        loose = svc.compute_portfolio_alerts(
            db, "all", rules_override={"day_move_holding_pct": 10.0}
        )
        tight = svc.compute_portfolio_alerts(
            db, "all", rules_override={"day_move_holding_pct": 2.0}
        )
        assert "day_move_holding" not in _types(loose)
        assert "day_move_holding" in _types(tight)
        assert tight["rules"]["day_move_holding_pct"] == 2.0
    finally:
        db.close()


def test_never_raises_on_bad_accounts():
    db = make_session()
    try:
        out = svc.compute_portfolio_alerts(db, "not-a-number,99999")
        assert isinstance(out, dict)
        assert "alerts" in out
    finally:
        db.close()


def test_suggested_note_has_no_trade_advice():
    db = make_session()
    try:
        acc = make_account(db, "a1")
        make_holding(
            db, acc.id, "Z", quantity=100, avg_price=100, last_price=100, sector="Tech"
        )
        db.commit()
        out = svc.compute_portfolio_alerts(
            db, "all", rules_override={"top_n_weight_pct": 10.0, "sector_concentration_pct": 10.0}
        )
        banned = ("buy", "sell", "accumulate", "trim", "exit")
        for a in out["alerts"]:
            note = (a.get("suggested_note") or "").lower()
            for w in banned:
                assert w not in note, f"found '{w}' in note: {note}"
    finally:
        db.close()


def test_personal_cap_flows_into_alert_rules():
    from app.services import portfolio_optimizer as po
    db = make_session()
    try:
        assert svc.compute_portfolio_alerts(db, "all")["rules"]["max_position_pct"] == 20.0
        po.update_settings(db, accounts_param="all", max_position_pct=12)
        assert svc.compute_portfolio_alerts(db, "all")["rules"]["max_position_pct"] == 12.0
        # an explicit caller override still wins
        out = svc.compute_portfolio_alerts(db, "all", rules_override={"max_position_pct": 40})
        assert out["rules"]["max_position_pct"] == 40.0
        po.update_settings(db, accounts_param="all", reset_max_position_pct=True)
        assert svc.compute_portfolio_alerts(db, "all")["rules"]["max_position_pct"] == 20.0
    finally:
        db.close()
