"""Tests for the earnings thesis tracker (no pytest — call test_* directly).

In-memory SQLite only; never touches real DB files.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from app.models import (
    OhlcvDaily,
    StockFundamentals,
    StockResultsCalendar,
)
from app.models_financials import FinancialStatementYear
from app.services import earnings_thesis as svc
from tests.fixtures_pie import make_account, make_holding, make_session

TODAY = date(2026, 10, 1)


def _raises(fn, *a, **k) -> bool:
    try:
        fn(*a, **k)
    except ValueError:
        return True
    return False


# ---- grading boundaries -----------------------------------------------------

def test_grade_pp_boundaries():
    g = lambda a: svc.grade_value("revenue_growth_pct", a, 15.0)["status"]  # noqa: E731
    assert g(15.0) == "green" and g(20.0) == "green"
    assert g(14.0) == "green"      # shortfall == green_tol (1.0)
    assert g(13.9) == "yellow"
    assert g(9.0) == "yellow"      # shortfall 6.0 == 1+5
    assert g(8.9) == "red"


def test_grade_rel_and_lower_direction():
    assert svc.grade_value("order_book_value", 96, 100)["status"] == "green"
    assert svc.grade_value("order_book_value", 80, 100)["status"] == "yellow"
    assert svc.grade_value("order_book_value", 70, 100)["status"] == "red"
    # lower-better: D/E
    assert svc.grade_value("debt_to_equity", 0.5, 0.5)["status"] == "green"
    assert svc.grade_value("debt_to_equity", 0.7, 0.5)["status"] == "yellow"
    assert svc.grade_value("debt_to_equity", 1.0, 0.5)["status"] == "red"
    assert svc.grade_value("debt_to_equity", 0.3, 0.5)["status"] == "green"


def test_grade_range_band_override_contradiction_unknown_stale():
    # lower-better uses high end of range
    assert svc.grade_value("debt_to_equity", 0.8, 0.4, 0.8)["status"] == "green"
    # miss_band override widens yellow
    assert svc.grade_value("revenue_growth_pct", 5.0, 15.0)["status"] == "red"
    assert svc.grade_value("revenue_growth_pct", 5.0, 15.0, miss_band=10.0)["status"] == "yellow"
    # contradicted
    assert svc.grade_value("pat_growth_pct", -1.0, 3.0, miss_band=100.0)["status"] == "red"
    # unknown
    assert svc.grade_value("pat_growth_pct", None, 10.0)["status"] == "unknown"
    # stale caps green
    assert svc.grade_value("pat_growth_pct", 20.0, 10.0, stale=True)["status"] == "yellow"
    assert svc.grade_value("pat_growth_pct", -30.0, 10.0, stale=True)["status"] == "red"


# ---- rollup -----------------------------------------------------------------

def _it(status, weight=1):
    return {"status": status, "weight": weight}


def test_rollup():
    assert svc.rollup([])["thesis_status"] == "none"
    assert svc.rollup([_it("unknown")])["thesis_status"] == "unknown"
    assert svc.rollup([_it("green"), _it("green")])["thesis_status"] == "intact"
    assert svc.rollup([_it("green"), _it("green"), _it("red")])["thesis_status"] == "watch"
    assert svc.rollup([_it("green", 1), _it("red", 3)])["thesis_status"] == "at_risk"
    assert svc.rollup([_it("red"), _it("red"), _it("green")])["thesis_status"] == "at_risk"
    assert svc.rollup([_it("yellow"), _it("yellow"), _it("green")])["thesis_status"] == "watch"
    # low coverage -> watch
    assert svc.rollup([_it("green"), _it("unknown"), _it("unknown")])["thesis_status"] == "watch"
    assert svc.rollup([_it("green"), _it("unknown")])["thesis_status"] == "intact"


# ---- CRUD & validation -------------------------------------------------------

def test_crud_and_validation():
    db = make_session()
    it = svc.add_guidance(db, "reliance.ns", metric="revenue_growth_pct", period="fy27",
                          target_value=15, weight=2, source_note="Q1 call")
    assert it.symbol == "RELIANCE" and it.period == "FY27" and it.weight == 2
    up = svc.update_guidance(db, it.id, target_value=18, target_high=20)
    assert up.target_value == 18 and up.target_high == 20
    assert _raises(svc.update_guidance, db, it.id, target_high=10)
    assert svc.update_guidance(db, 9999, weight=1) is None
    a = svc.set_actual(db, it.id, 12.5, date(2026, 9, 1), "mgmt")
    assert a.actual_value == 12.5 and a.actual_note == "mgmt"
    c = svc.set_actual(db, it.id, None)
    assert c.actual_value is None and c.actual_asof is None
    assert svc.delete_guidance(db, it.id) is True
    assert svc.delete_guidance(db, it.id) is False
    # validation
    assert _raises(svc.add_guidance, db, "TCS", metric="bogus", period="FY27", target_value=1)
    assert _raises(svc.add_guidance, db, "TCS", metric="capex", period="2027", target_value=1)
    assert _raises(svc.add_guidance, db, "TCS", metric="capex", period="Q5FY27", target_value=1)
    assert _raises(svc.add_guidance, db, "TCS", metric="capex", period="FY27", target_value=float("nan"))
    assert _raises(svc.add_guidance, db, "TCS", metric="capex", period="FY27", target_value=1, weight=9)
    assert _raises(svc.add_guidance, db, "TCS", metric="capex", period="FY27", target_value=1,
                   source_note="x" * 501)
    assert _raises(svc.add_guidance, db, "bad sym!", metric="capex", period="FY27", target_value=1)
    assert _raises(svc.add_guidance, db, "TCS", metric="capex", period="FY27")


# ---- actuals derivation ------------------------------------------------------

def _fs(db, sym, fy, revenue, net_income, ebit=None):
    db.add(FinancialStatementYear(symbol=sym, fiscal_year=fy, revenue=revenue,
                                  net_income=net_income, ebit=ebit))
    db.commit()


def test_fy_actual_from_statements():
    db = make_session()
    _fs(db, "ABC", 2025, 1000, 100, 150)
    _fs(db, "ABC", 2026, 1200, 150, 240)
    r = svc.add_guidance(db, "ABC", metric="revenue_growth_pct", period="FY26", target_value=20)
    p = svc.add_guidance(db, "ABC", metric="pat_growth_pct", period="FY26", target_value=65)
    e = svc.add_guidance(db, "ABC", metric="ebitda_margin_pct", period="FY26", target_value=20)
    er = svc.evaluate_item(db, r, TODAY)
    assert abs(er["actual"]["value"] - 20.0) < 1e-6 and er["status"] == "green"
    assert er["actual"]["basis"] == "annual_statement" and er["actual"]["confidence"] == "high"
    ep = svc.evaluate_item(db, p, TODAY)
    assert abs(ep["actual"]["value"] - 50.0) < 1e-6 and ep["status"] == "red"  # 10pp short
    ee = svc.evaluate_item(db, e, TODAY)
    assert ee["actual"]["basis"] == "ebit_margin_proxy" and ee["status"] == "green"


def test_snapshot_normalisation_quarter_gating_and_stale():
    db = make_session()
    db.add(StockFundamentals(symbol="XYZ", sales_growth=12.0, operating_margin=18.0,
                             source="yahoo", updated_at=datetime(2026, 9, 25)))
    db.add(StockResultsCalendar(symbol="XYZ", latest_quarter="Q1FY27", needs_refresh=False))
    db.commit()
    q1 = svc.add_guidance(db, "XYZ", metric="revenue_growth_pct", period="Q1FY27", target_value=12)
    q2 = svc.add_guidance(db, "XYZ", metric="revenue_growth_pct", period="Q2FY27", target_value=12)
    a = svc.evaluate_item(db, q1, TODAY)
    assert a["actual"]["value"] == 12.0 and a["status"] == "green" and a["actual"]["confidence"] == "low"
    b = svc.evaluate_item(db, q2, TODAY)
    assert b["status"] == "unknown" and "Q1FY27" in b["reason"]
    # order_book has no derivation -> unknown until manual
    ob = svc.add_guidance(db, "XYZ", metric="order_book_value", period="FY27", target_value=500)
    assert svc.evaluate_item(db, ob, TODAY)["status"] == "unknown"
    svc.set_actual(db, ob.id, 520, TODAY)
    assert svc.evaluate_item(db, ob, TODAY)["status"] == "green"
    # stale snapshot caps green at yellow
    row = db.get(StockFundamentals, "XYZ")
    row.updated_at = datetime(2026, 6, 1)
    db.commit()
    assert svc.evaluate_item(db, q1, TODAY)["status"] == "yellow"
    # stale manual actual
    svc.set_actual(db, ob.id, 520, TODAY - timedelta(days=400))
    st = svc.evaluate_item(db, ob, TODAY)
    assert st["status"] == "yellow" and st["actual"]["stale"] is True


def test_ratio_source_normalised():
    db = make_session()
    db.add(StockFundamentals(symbol="SCR", operating_margin=0.22, source="screener",
                             updated_at=datetime(2026, 9, 30)))
    db.add(StockResultsCalendar(symbol="SCR", latest_quarter="Q1FY27", needs_refresh=False))
    db.commit()
    it = svc.add_guidance(db, "SCR", metric="ebitda_margin_pct", period="Q1FY27", target_value=20)
    ev = svc.evaluate_item(db, it, TODAY)
    assert abs(ev["actual"]["value"] - 22.0) < 1e-6 and ev["status"] == "green"


# ---- price overlay & company/overview ---------------------------------------

def _bars(db, sym, n, start=100.0, step=0.5, end=TODAY):
    for i in range(n):
        d = end - timedelta(days=n - 1 - i)
        px = start + step * i
        db.add(OhlcvDaily(symbol=sym, trade_date=d, close=px, adjusted_close=px, high=px * 1.01))
    db.commit()


def test_price_structure():
    db = make_session()
    assert svc.price_structure(db, "NONE", TODAY)["available"] is False
    _bars(db, "UP", 260)
    ps = svc.price_structure(db, "UP", TODAY)
    assert ps["available"] and ps["above_50"] and ps["above_200"]
    assert ps["dma_50"] and ps["dma_200"] and ps["stale"] is False
    assert -2.0 < ps["pct_from_52w_high"] <= 0
    _bars(db, "SHORT", 30)
    s = svc.price_structure(db, "SHORT", TODAY)
    assert s["dma_50"] is None and s["dma_200"] is None


def test_company_and_overview_holdings_first():
    db = make_session()
    acc = make_account(db)
    make_holding(db, acc.id, "HELD")
    make_holding(db, acc.id, "BARE")
    db.commit()
    h = svc.add_guidance(db, "HELD", metric="order_book_value", period="FY27", target_value=100)
    svc.set_actual(db, h.id, 40, TODAY)                       # red
    svc.add_guidance(db, "WATCHED", metric="capex", period="FY27", target_value=10)  # unknown
    co = svc.evaluate_company(db, "held", TODAY)
    assert co["rollup"]["thesis_status"] == "at_risk" or co["rollup"]["thesis_status"] == "watch"
    assert "rules" in co and co["price_structure"]["available"] is False
    ov = svc.portfolio_overview(db, "all", TODAY)
    syms = [r["symbol"] for r in ov["companies"]]
    assert set(syms) == {"HELD", "BARE", "WATCHED"}
    assert syms[-1] == "WATCHED"            # non-holding last
    assert syms[0] == "HELD"                # worst held first
    assert ov["companies"][1]["thesis_status"] == "none"
    assert ov["rules"]["metrics"]["capex"]["tol_kind"] == "rel"
    # unknown account selection => no holdings, only guided
    ov2 = svc.portfolio_overview(db, "999", TODAY)
    assert all(not r["held"] for r in ov2["companies"])


def test_router_imports():
    from app.routers import earnings_thesis as r
    paths = [x.path for x in r.router.routes]
    assert paths.index("/api/earnings-thesis/overview") < paths.index("/api/earnings-thesis/{symbol}")
