"""Unit tests for Canon library score Phase 1 (no pytest — plain test_*).

Run:
  cd backend && .venv/bin/python -c "import tests.test_canon_score as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import (
    Account,
    Base,
    CorporateAction,
    Holding,
    OhlcvDaily,
    StockFundamentals,
    StockUnifiedSnapshot,
    WatchlistItem,
    WatchlistList,
)
from app.models_financials import FinancialStatementYear, ensure_table
from app.routers import canon_score as canon_router
from app.services import canon_score as cs
from app.services.canon_score import (
    RULES,
    WEIGHT_BREAKOUT_BASE,
    WEIGHT_GROWTH_MOMENTUM,
    WEIGHT_PIOTROSKI,
    WEIGHT_STAGE_TREND,
    WEIGHT_VALUE_QUALITY,
    compute_canon_score,
    list_canon_scores,
)


def _mem_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    ensure_table(db)
    return db


def _seed_ohlcv(
    db,
    symbol: str,
    *,
    n: int = 260,
    start: float = 100.0,
    trend: float = 0.002,
    vol: float = 1_000_000.0,
) -> None:
    """Synthetic uptrend with late dry-up + tip expansion and tight range."""
    d0 = date.today() - timedelta(days=n + 5)
    price = start
    for i in range(n):
        # Mild uptrend; late bars tighten and expand volume
        price = price * (1.0 + trend)
        noise = 1.0 + (0.002 if i % 7 else -0.001)
        close = price * noise
        spread = 0.01 if i >= n - 15 else 0.04
        high = close * (1.0 + spread / 2)
        low = close * (1.0 - spread / 2)
        if i < n - 20:
            v = vol
        elif i < n - 5:
            v = vol * 0.5  # dry-up
        else:
            v = vol * 1.8  # expansion
        db.add(
            OhlcvDaily(
                symbol=symbol,
                trade_date=d0 + timedelta(days=i),
                open=close,
                high=high,
                low=low,
                close=close,
                adjusted_close=close,
                volume=v,
                source="test",
            )
        )
    db.commit()


def _seed_statements(db, symbol: str) -> None:
    # Improving NI / margins for Piotroski-ish pass rate
    years = [
        (2022, 8, 100, 10, 40, 40, 30, 110, 80, 20),
        (2023, 10, 105, 14, 35, 45, 30, 105, 90, 28),
        (2024, 15, 110, 20, 28, 55, 30, 100, 110, 40),
    ]
    for fy, ni, ta, ocf, ltd, ca, cl, shares, rev, gp in years:
        db.add(
            FinancialStatementYear(
                symbol=symbol,
                fiscal_year=fy,
                net_income=ni,
                total_assets=ta,
                operating_cash_flow=ocf,
                long_term_debt=ltd,
                current_assets=ca,
                current_liabilities=cl,
                shares_outstanding=shares,
                revenue=rev,
                gross_profit=gp,
                retained_earnings=50,
                ebit=30,
                total_liabilities=40,
            )
        )
    db.commit()


def _seed_symbol(db, symbol: str = "TESTCO") -> None:
    db.add(
        StockUnifiedSnapshot(
            symbol=symbol,
            last_price=120.0,
            pe=14.0,
            roe=18.0,
            debt_to_equity=0.4,
            book_value=80.0,
            profit_growth=12.0,
            momentum_score=72.0,
            growth_visibility=65.0,
            fundamentals_source="unified",
        )
    )
    db.add(
        StockFundamentals(
            symbol=symbol,
            pe=14.0,
            roe=18.0,
            debt_to_equity=0.4,
            book_value=80.0,
            dividend_yield=1.5,
            profit_growth=12.0,
            source="yahoo",
        )
    )
    for i, days_ago in enumerate([30, 200, 400, 600]):
        db.add(
            CorporateAction(
                symbol=symbol,
                action_date=date.today() - timedelta(days=days_ago),
                action_type="dividend",
                ratio=1.0 + i * 0.1,
                source="test",
            )
        )
    _seed_statements(db, symbol)
    _seed_ohlcv(db, symbol)
    db.commit()


def test_weights_sum_to_one() -> None:
    total = (
        WEIGHT_VALUE_QUALITY
        + WEIGHT_PIOTROSKI
        + WEIGHT_STAGE_TREND
        + WEIGHT_BREAKOUT_BASE
        + WEIGHT_GROWTH_MOMENTUM
    )
    assert abs(total - 1.0) < 1e-9
    assert RULES["version"] == "canon_score_v1"
    assert "weights" in RULES


def test_router_importable() -> None:
    assert canon_router.router is not None
    paths = {getattr(r, "path", None) for r in canon_router.router.routes}
    assert "/api/canon-score" in paths
    assert any(p and "{symbol}" in p for p in paths)


def test_compute_rich_symbol() -> None:
    db = _mem_db()
    _seed_symbol(db, "TESTCO")
    out = compute_canon_score(db, "TESTCO")
    assert out["symbol"] == "TESTCO"
    assert out["overall"] is not None
    assert 0 <= out["overall"] <= 100
    assert out["band"] in ("Strong", "Good", "Mixed", "Weak", "Insufficient")
    assert len(out["sub_scores"]) == 5
    keys = {s["key"] for s in out["sub_scores"]}
    assert keys == {
        "value_quality",
        "piotroski",
        "stage_trend",
        "breakout_base",
        "growth_momentum",
    }
    for s in out["sub_scores"]:
        assert "framework" in s
        assert "evidence" in s
        assert "weight" in s
    assert "rules" in out
    assert out["rules"]["weights"]["value_quality"] == WEIGHT_VALUE_QUALITY
    # Graham-ish with PE 14 + solid checklist should often tag
    assert isinstance(out["presets"], list)
    assert out["confidence"] in ("High", "Medium", "Low")


def test_missing_symbol_never_raises() -> None:
    db = _mem_db()
    out = compute_canon_score(db, "NOSUCH")
    assert out["symbol"] == "NOSUCH"
    assert out["band"] in ("Insufficient", "Weak", "Mixed", "Good", "Strong")
    assert isinstance(out["data_gaps"], list)
    assert out["overall"] is None or 0 <= out["overall"] <= 100


def test_list_scope_watchlist_and_preset() -> None:
    db = _mem_db()
    _seed_symbol(db, "AAA")
    _seed_symbol(db, "BBB")
    # BBB: wreck value so Graham unlikely
    u = db.get(StockUnifiedSnapshot, "BBB")
    assert u is not None
    u.pe = 80.0
    u.roe = 3.0
    u.debt_to_equity = 3.0
    u.momentum_score = 20.0
    u.growth_visibility = 10.0
    db.commit()

    wl = WatchlistList(name="L1", position=0)
    db.add(wl)
    db.flush()
    db.add(WatchlistItem(list_id=wl.id, symbol="AAA", position=0))
    db.add(WatchlistItem(list_id=wl.id, symbol="BBB", position=1))
    acc = Account(name="Test Acc")
    db.add(acc)
    db.flush()
    db.add(Holding(account_id=acc.id, symbol="AAA", quantity=1, avg_price=10))
    db.commit()

    listed = list_canon_scores(db, scope="watchlist", limit=10)
    assert listed["scope"] == "watchlist"
    assert listed["total_scanned"] == 2
    assert listed["count"] >= 1
    syms = {i["symbol"] for i in listed["items"]}
    assert "AAA" in syms

    filtered = list_canon_scores(db, scope="watchlist", min_score=0, limit=10)
    assert filtered["count"] >= 1

    # preset filter — if AAA got Graham tag, filter works; else empty is ok
    graham = list_canon_scores(
        db, scope="watchlist", preset="Graham-style value", limit=10
    )
    assert graham["count"] <= graham["total_scanned"]
    for it in graham["items"]:
        assert "Graham-style value" in (it.get("presets") or [])


def test_pe_pb_checklist_scoring() -> None:
    """Unit-level value checks via compute with controlled fundamentals."""
    db = _mem_db()
    db.add(
        StockUnifiedSnapshot(
            symbol="VALUE",
            last_price=100.0,
            pe=12.0,
            roe=22.0,
            debt_to_equity=0.3,
            book_value=90.0,  # PB ~ 1.11
            profit_growth=8.0,
            momentum_score=50.0,
            fundamentals_source="unified",
        )
    )
    db.add(
        StockFundamentals(
            symbol="VALUE",
            dividend_yield=2.0,
            source="yahoo",
        )
    )
    _seed_statements(db, "VALUE")
    db.commit()
    out = compute_canon_score(db, "VALUE")
    vq = next(s for s in out["sub_scores"] if s["key"] == "value_quality")
    assert vq["score"] is not None
    assert vq["score"] >= 50
    assert vq["framework"] == "Graham / Buffett"
    ev = vq["evidence"]
    assert ev.get("pe") == 12.0
    assert ev.get("pb") is not None


def test_stage_scores_with_uptrend_bars() -> None:
    db = _mem_db()
    _seed_ohlcv(db, "TREND", n=260, start=50.0, trend=0.003)
    bars = cs._load_ohlcv(db, "TREND")
    st = cs._score_stage_trend(bars)
    assert st["score"] is not None
    assert st["evidence"].get("price_above_sma150") is True
    bo = cs._score_breakout_base(bars)
    assert bo["score"] is not None


def test_growth_blend() -> None:
    fund = {"momentum_score": 80.0, "growth_visibility": 50.0}
    gm = cs._score_growth_momentum(fund)
    # 0.6*80 + 0.4*50 = 68
    assert gm["score"] == 68.0
    fund2 = {"momentum_score": 80.0, "growth_visibility": None}
    gm2 = cs._score_growth_momentum(fund2)
    assert gm2["score"] == 80.0
    assert "missing_growth_visibility" in gm2["data_gaps"]


def test_piotroski_uses_allow_network_false_no_global_patch():
    import app.services.canon_score as cs
    import app.services.quality_scores as qs

    assert not hasattr(cs, "_QS_LOCK")
    seen: dict = {}
    orig = cs.get_quality_scores
    orig_y = qs._fetch_yahoo_ev_ebitda
    marker = orig_y

    def spy(db, sym, **kw):
        seen.update(kw)
        assert qs._fetch_yahoo_ev_ebitda is marker  # not monkeypatched
        return {"piotroski": {"score": 7, "tests_evaluable": 9}, "data_gaps": []}

    cs.get_quality_scores = spy  # type: ignore[assignment]
    try:
        out = cs._score_piotroski(None, "XYZ")  # type: ignore[arg-type]
    finally:
        cs.get_quality_scores = orig  # type: ignore[assignment]
    assert seen == {"allow_network": False}
    assert out["score"] == round(7 / 9 * 100, 1)


def test_partial_piotroski_weight_scaled_by_evaluable_tests():
    import app.services.canon_score as cs

    orig = cs.get_quality_scores

    def fake(n_eval, raw):
        def f(db, sym, **kw):
            return {"piotroski": {"score": raw, "tests_evaluable": n_eval}, "data_gaps": []}
        return f

    try:
        cs.get_quality_scores = fake(9, 9)  # type: ignore[assignment]
        full = cs._score_piotroski(None, "X")  # type: ignore[arg-type]
        cs.get_quality_scores = fake(3, 3)  # type: ignore[assignment]
        part = cs._score_piotroski(None, "X")  # type: ignore[arg-type]
        cs.get_quality_scores = fake(5, 5)  # type: ignore[assignment]
        five = cs._score_piotroski(None, "X")  # type: ignore[arg-type]
    finally:
        cs.get_quality_scores = orig  # type: ignore[assignment]
    assert full["weight"] == cs.WEIGHT_PIOTROSKI
    assert abs(part["weight"] - cs.WEIGHT_PIOTROSKI * 3 / 9) < 1e-9
    assert "piotroski_partial_tests" in part["data_gaps"]
    assert abs(five["weight"] - cs.WEIGHT_PIOTROSKI * 5 / 9) < 1e-9
    assert part["weight"] < five["weight"] < full["weight"]


def test_screener_labelled_unified_not_rescaled() -> None:
    """Regression: ROE/profit growth from a "screener"-labelled snapshot stay percent."""
    from app.services.canon_score import _load_fundamentals_bundle

    db = _mem_db()
    row = StockUnifiedSnapshot(symbol="SCR", last_price=100.0, pe=20.0, roe=18.0,
                               debt_to_equity=0.2, profit_growth=25.0, fundamentals_source="screener")
    db.add(row)
    db.commit()
    b = _load_fundamentals_bundle(db, "SCR", row)
    assert b["roe"] == 18.0 and b["profit_growth"] == 25.0 and b["debt_to_equity"] == 0.2
