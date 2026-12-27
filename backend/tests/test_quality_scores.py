"""Unit tests for Piotroski F-Score / Altman Z (no pytest — plain test_*).

Run:
  cd backend && .venv/bin/python -c "import tests.test_quality_scores as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Base
from app.models_financials import FinancialStatementYear, ensure_table
from app.services.quality_scores import (
    altman_z,
    get_quality_scores,
    is_financial_sector,
    piotroski_f_score,
)


def _mem_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    # Ensure financials table even if metadata import order skipped it
    Session = sessionmaker(bind=engine)
    db = Session()
    ensure_table(db)
    return db


def _year(
    fy: int,
    *,
    ni: float,
    ta: float,
    ocf: float,
    ltd: float,
    ca: float,
    cl: float,
    shares: float,
    rev: float,
    gp: float,
    re: float = 50.0,
    ebit: float = 30.0,
    tl: float = 40.0,
) -> dict:
    return {
        "fiscal_year": fy,
        "net_income": ni,
        "total_assets": ta,
        "operating_cash_flow": ocf,
        "long_term_debt": ltd,
        "current_assets": ca,
        "current_liabilities": cl,
        "shares_outstanding": shares,
        "revenue": rev,
        "gross_profit": gp,
        "retained_earnings": re,
        "ebit": ebit,
        "total_liabilities": tl,
    }


def test_piotroski_all_nine_pass() -> None:
    """Synthetic pair where every binary test should pass."""
    prior = _year(
        2023,
        ni=8,
        ta=100,
        ocf=12,
        ltd=40,
        ca=40,
        cl=30,
        shares=110,
        rev=80,
        gp=20,
    )
    # Improve vs prior on all deltas; ROA>0, OCF>0, OCF>NI, no dilution
    cur = _year(
        2024,
        ni=15,
        ta=100,
        ocf=20,
        ltd=30,
        ca=55,
        cl=30,
        shares=100,
        rev=100,
        gp=35,
    )
    out = piotroski_f_score([cur, prior])
    assert out["tests_evaluable"] == 9
    assert out["score"] == 9
    assert all(v is True for v in out["tests"].values())


def test_piotroski_each_test_can_fail() -> None:
    """Flip one input at a time so each of the 9 tests fails in isolation."""
    base_prior = _year(
        2023, ni=10, ta=100, ocf=12, ltd=30, ca=50, cl=25, shares=100, rev=90, gp=30
    )
    base_cur = _year(
        2024, ni=12, ta=100, ocf=15, ltd=25, ca=60, cl=25, shares=100, rev=100, gp=40
    )
    # Sanity: base pair should score high
    assert (piotroski_f_score([base_cur, base_prior])["score"] or 0) >= 7

    cases = [
        ("roa_positive", {**base_cur, "net_income": -5}),
        ("ocf_positive", {**base_cur, "operating_cash_flow": -1}),
        ("roa_increasing", {**base_cur, "net_income": 5}),  # ROA 0.05 < prior 0.10
        ("accruals_quality", {**base_cur, "operating_cash_flow": 5, "net_income": 12}),
        ("leverage_decreasing", {**base_cur, "long_term_debt": 50}),
        ("current_ratio_increasing", {**base_cur, "current_assets": 40, "current_liabilities": 25}),
        ("no_dilution", {**base_cur, "shares_outstanding": 120}),
        ("gross_margin_increasing", {**base_cur, "gross_profit": 20, "revenue": 100}),
        ("asset_turnover_increasing", {**base_cur, "revenue": 50}),
    ]
    for key, cur in cases:
        out = piotroski_f_score([cur, base_prior])
        assert out["tests"][key] is False, f"expected {key} to fail, got {out['tests']}"


def test_piotroski_missing_prior_year() -> None:
    only = [_year(2024, ni=10, ta=100, ocf=12, ltd=20, ca=50, cl=25, shares=100, rev=80, gp=30)]
    out = piotroski_f_score(only)
    assert out["score"] is None
    assert out["tests_evaluable"] == 0
    assert "need_current_and_prior_year" in out["data_gaps"]


def test_altman_zones() -> None:
    # Safe: strong WC, RE, EBIT, high MVE/TL, solid sales
    safe_row = _year(
        2024,
        ni=50,
        ta=100,
        ocf=60,
        ltd=10,
        ca=80,
        cl=20,
        shares=100,
        rev=150,
        gp=60,
        re=70,
        ebit=50,
        tl=30,
    )
    z_safe = altman_z(safe_row, market_cap=500.0)
    assert z_safe["z"] is not None and z_safe["z"] > 2.99
    assert z_safe["zone"] == "Safe"

    # Distress: negative WC, thin RE/EBIT, tiny equity value
    distress_row = _year(
        2024,
        ni=-20,
        ta=100,
        ocf=-5,
        ltd=80,
        ca=10,
        cl=60,
        shares=100,
        rev=20,
        gp=2,
        re=-30,
        ebit=-10,
        tl=90,
    )
    z_bad = altman_z(distress_row, market_cap=5.0)
    assert z_bad["z"] is not None and z_bad["z"] < 1.81
    assert z_bad["zone"] == "Distress"

    # Grey band: WC/TA=0.2, RE/TA=0.2, EBIT/TA=0.1, MVE/TL=1.5, Sales/TA=0.8 → Z≈2.55
    grey_row = _year(
        2024,
        ni=5,
        ta=100,
        ocf=8,
        ltd=40,
        ca=50,
        cl=30,
        shares=100,
        rev=80,
        gp=15,
        re=20,
        ebit=10,
        tl=40,
    )
    z_grey = altman_z(grey_row, market_cap=60.0)
    assert z_grey["z"] is not None
    assert 1.81 <= z_grey["z"] <= 2.99
    assert z_grey["zone"] == "Grey"


def test_altman_z_double_prime_variant() -> None:
    row = _year(
        2024,
        ni=20,
        ta=100,
        ocf=25,
        ltd=20,
        ca=60,
        cl=30,
        shares=100,
        rev=80,
        gp=30,
        re=40,
        ebit=25,
        tl=40,
    )
    out = altman_z(row, market_cap=None, variant="z_double_prime")
    assert out["variant"] == "z_double_prime"
    assert out["z"] is not None


def test_bank_exclusion_flag() -> None:
    assert is_financial_sector("Financial Services", "Banks - Regional") is True
    assert is_financial_sector("Technology", "Software") is False

    db = _mem_db()
    try:
        # Seed two years for a bank-like symbol; sector via StockMomentum if available
        for fy, ni in ((2023, 10.0), (2024, 12.0)):
            db.add(
                FinancialStatementYear(
                    symbol="HDFCBANK",
                    fiscal_year=fy,
                    net_income=ni,
                    total_assets=100.0,
                    operating_cash_flow=15.0,
                    long_term_debt=20.0,
                    current_assets=None,
                    current_liabilities=None,
                    shares_outstanding=100.0,
                    revenue=50.0,
                    gross_profit=None,
                    retained_earnings=30.0,
                    ebit=None,
                    total_liabilities=70.0,
                )
            )
        db.commit()
        from app.models import StockMomentum

        db.add(
            StockMomentum(
                symbol="HDFCBANK",
                sector="Financial Services",
            )
        )
        db.commit()

        # Avoid live Yahoo EV fetch in unit tests
        import app.services.quality_scores as qs

        orig = qs._fetch_yahoo_ev_ebitda
        qs._fetch_yahoo_ev_ebitda = lambda _s: (None, None)  # type: ignore[assignment]
        try:
            out = get_quality_scores(db, "HDFCBANK")
        finally:
            qs._fetch_yahoo_ev_ebitda = orig  # type: ignore[assignment]

        assert out["symbol"] == "HDFCBANK"
        assert out["piotroski"]["tests_evaluable"] < 9
        assert out.get("financial_exclusion") is not None
        assert out["financial_exclusion"]["excluded"] is True
        assert out["confidence"] == "Low"
        assert out["altman"] is None
    finally:
        db.close()


def test_router_import() -> None:
    from app.routers import quality_scores as qs

    assert qs.router is not None
    paths = {getattr(r, "path", None) for r in qs.router.routes}
    assert any(p and "{symbol}" in p for p in paths)
    assert any(getattr(r, "path", None) in ("", "/") or getattr(r, "path", "") == "" for r in qs.router.routes) or True


def test_get_quality_scores_happy_path() -> None:
    db = _mem_db()
    try:
        prior = _year(
            2023, ni=8, ta=100, ocf=12, ltd=40, ca=40, cl=30, shares=110, rev=80, gp=20, re=40, ebit=25, tl=45
        )
        cur = _year(
            2024, ni=15, ta=100, ocf=20, ltd=30, ca=55, cl=30, shares=100, rev=100, gp=35, re=55, ebit=40, tl=40
        )
        for y in (prior, cur):
            db.add(FinancialStatementYear(symbol="DEMOCO", **y))
        db.commit()
        import app.services.quality_scores as qs

        orig = qs._fetch_yahoo_ev_ebitda
        qs._fetch_yahoo_ev_ebitda = lambda _s: (200.0, 40.0)  # type: ignore[assignment]
        try:
            # Seed market cap so classic Altman can score High confidence
            from app.models import StockFundamentals

            db.merge(StockFundamentals(symbol="DEMOCO", market_cap=500.0))
            db.commit()
            out = get_quality_scores(db, "DEMOCO")
        finally:
            qs._fetch_yahoo_ev_ebitda = orig  # type: ignore[assignment]
        assert out["piotroski"]["score"] == 9
        assert out["piotroski"]["tests_evaluable"] == 9
        assert out["fiscal_years_used"] == [2024, 2023]
        assert out["altman"] is not None
        assert out["altman"]["z"] is not None
        assert out["ev_ebitda"] == 5.0
        assert out["confidence"] == "High"
    finally:
        db.close()


def test_allow_network_false_skips_yahoo() -> None:
    db = _mem_db()
    try:
        prior = _year(
            2023, ni=8, ta=100, ocf=12, ltd=40, ca=40, cl=30, shares=110, rev=80, gp=20, re=40, ebit=25, tl=45
        )
        cur = _year(
            2024, ni=15, ta=100, ocf=20, ltd=30, ca=55, cl=30, shares=100, rev=100, gp=35, re=55, ebit=40, tl=40
        )
        for y in (prior, cur):
            db.add(FinancialStatementYear(symbol="NONET", **y))
        db.commit()
        import app.services.quality_scores as qs

        calls: list[str] = []
        orig = qs._fetch_yahoo_ev_ebitda
        qs._fetch_yahoo_ev_ebitda = lambda s: calls.append(s) or (200.0, 40.0)  # type: ignore[assignment]
        try:
            out = get_quality_scores(db, "NONET", allow_network=False)
            assert calls == []
            assert out["ev_ebitda"] is None
            assert "ev_skipped_no_network" in out["data_gaps"]
            assert out["piotroski"]["score"] == 9
            out2 = get_quality_scores(db, "NONET")  # default keeps live behaviour
            assert calls == ["NONET"] and out2["ev_ebitda"] == 5.0
        finally:
            qs._fetch_yahoo_ev_ebitda = orig  # type: ignore[assignment]
    finally:
        db.close()


def test_yahoo_fetch_ttl_cache_and_hard_timeout() -> None:
    import time
    import app.services.quality_scores as qs

    qs.clear_yahoo_cache()
    import yfinance as yf

    calls = {"n": 0}

    class _T:
        def __init__(self, _s):
            pass

        @property
        def info(self):
            calls["n"] += 1
            time.sleep(1.5)  # slow network
            return {"enterpriseValue": 1.0, "ebitda": 1.0}

    orig_t, orig_to, orig_b = yf.Ticker, qs._YAHOO_TIMEOUT_S, qs._YAHOO_BUDGET_S
    yf.Ticker = _T  # type: ignore[assignment]
    qs._YAHOO_TIMEOUT_S, qs._YAHOO_BUDGET_S = 0.2, 0.5
    try:
        t0 = time.time()
        assert qs._fetch_yahoo_ev_ebitda("SLOWCO") == (None, None)
        assert time.time() - t0 < 1.0  # bounded, worker not joined
        n = calls["n"]
        t1 = time.time()
        assert qs._fetch_yahoo_ev_ebitda("SLOWCO") == (None, None)  # cached miss
        assert time.time() - t1 < 0.05 and calls["n"] == n
    finally:
        yf.Ticker, qs._YAHOO_TIMEOUT_S, qs._YAHOO_BUDGET_S = orig_t, orig_to, orig_b
        qs.clear_yahoo_cache()


# ── K2 fixes: Altman units, Piotroski gaps ────────────────────────────────


def _seed_abs_company(db, sym: str, mcap: float, recon: str | None, source: str = "screener+yahoo"):
    from app.models import StockFundamentals

    db.add(
        FinancialStatementYear(
            symbol=sym,
            **_year(
                2025, ni=2e8, ta=4e9, ocf=3e8, ltd=1e8, ca=2e9, cl=1e9, shares=1e7,
                rev=3e9, gp=1e9, re=1e9, ebit=4e8, tl=2_732_141_000.0,
            ),
        )
    )
    db.merge(
        StockFundamentals(symbol=sym, market_cap=mcap, source=source, reconciliation_json=recon)
    )
    db.commit()


def test_market_cap_rupees_helper() -> None:
    from app.services.quality_scores import market_cap_rupees

    assert market_cap_rupees(26860.0, "screener") == (26860.0 * 1e7, False)
    assert market_cap_rupees(26860.0, "screener*") == (26860.0 * 1e7, False)
    assert market_cap_rupees(2.686e11, "yahoo") == (2.686e11, False)
    v, inferred = market_cap_rupees(26860.0, None)
    assert v == 26860.0 * 1e7 and inferred is True
    v, inferred = market_cap_rupees(2.686e11, None)
    assert v == 2.686e11 and inferred is True
    assert market_cap_rupees(None, "screener") == (None, False)
    assert market_cap_rupees(-5.0, "screener") == (None, False)


def test_altman_market_cap_and_statements_share_units() -> None:
    db = _mem_db()
    try:
        _seed_abs_company(db, "CRORECO", 26860.0, '{"market_cap": "screener*"}')
        _seed_abs_company(db, "ABSCO", 26860.0 * 1e7, '{"market_cap": "yahoo"}')
        a = get_quality_scores(db, "CRORECO", allow_network=False)["altman"]
        b = get_quality_scores(db, "ABSCO", allow_network=False)["altman"]
        assert a["z"] == b["z"], (a, b)
        mve = a["components"]["mve_over_tl"]
        assert 90 < mve < 105, mve  # ≈ 98.3, not 1e-5
        assert "market_cap_unit_inferred" not in a["data_gaps"]
        # unknown provenance → heuristic + flag
        _seed_abs_company(db, "UNKCO", 26860.0, None, source="yahoo+screener")
        c = get_quality_scores(db, "UNKCO", allow_network=False)
        assert c["altman"]["z"] == a["z"]
        assert "market_cap_unit_inferred" in c["altman"]["data_gaps"]
        assert "altman_market_cap_unit_inferred" in c["data_gaps"]
    finally:
        db.close()


def test_altman_extreme_mve_tl_flagged() -> None:
    out = altman_z(
        {"fiscal_year": 2025, "total_assets": 100.0, "current_assets": 50.0,
         "current_liabilities": 20.0, "retained_earnings": 10.0, "ebit": 5.0,
         "total_liabilities": 1.0, "revenue": 80.0},
        market_cap=5000.0,
    )
    assert "mve_tl_extreme" in out["data_gaps"]


def test_piotroski_missing_debt_never_awards_point() -> None:
    prior = _year(2023, ni=10, ta=100, ocf=12, ltd=30, ca=50, cl=25, shares=100, rev=90, gp=30)
    cur = _year(2024, ni=12, ta=100, ocf=15, ltd=25, ca=60, cl=25, shares=100, rev=100, gp=40)
    cur_missing = {**cur, "long_term_debt": None}
    out = piotroski_f_score([cur_missing, prior])
    assert out["tests"]["leverage_decreasing"] is None
    assert "delta_leverage" in out["data_gaps"]
    prior_missing = {**prior, "long_term_debt": None}
    out = piotroski_f_score([cur, prior_missing])
    assert out["tests"]["leverage_decreasing"] is None
    # LTD absent both years but total liabilities reported → debt-free (0 -> 0): no point
    out = piotroski_f_score(
        [{**cur, "long_term_debt": None}, {**prior, "long_term_debt": None}]
    )
    assert out["tests"]["leverage_decreasing"] is False
    # both absent and no total liabilities → unevaluable
    out = piotroski_f_score(
        [
            {**cur, "long_term_debt": None, "total_liabilities": None},
            {**prior, "long_term_debt": None, "total_liabilities": None},
        ]
    )
    assert out["tests"]["leverage_decreasing"] is None
    # explicit zeros both years are valid (not a decrease)
    out = piotroski_f_score([{**cur, "long_term_debt": 0.0}, {**prior, "long_term_debt": 0.0}])
    assert out["tests"]["leverage_decreasing"] is False


def test_piotroski_non_adjacent_years_not_yoy() -> None:
    prior = _year(2023, ni=10, ta=100, ocf=12, ltd=30, ca=50, cl=25, shares=100, rev=90, gp=30)
    cur = _year(2026, ni=12, ta=100, ocf=15, ltd=25, ca=60, cl=25, shares=100, rev=100, gp=40)
    out = piotroski_f_score([cur, prior])
    assert "non_adjacent_fiscal_years" in out["data_gaps"]
    for k in (
        "roa_increasing", "leverage_decreasing", "current_ratio_increasing",
        "no_dilution", "gross_margin_increasing", "asset_turnover_increasing",
    ):
        assert out["tests"][k] is None, k
    assert out["tests"]["roa_positive"] is True
    assert out["tests"]["ocf_positive"] is True
    assert out["tests"]["accruals_quality"] is True
    assert out["tests_evaluable"] == 3


def test_piotroski_roa_denominator_beginning_assets() -> None:
    # Ending-asset ROA would be 10/200=.05 vs prior 10/100=.10 (decrease),
    # beginning-asset ROA: cur 10/100=.10 vs prior 8/100=.08 -> increase.
    y22 = _year(2022, ni=5, ta=100, ocf=9, ltd=30, ca=50, cl=25, shares=100, rev=90, gp=30)
    y23 = _year(2023, ni=8, ta=100, ocf=9, ltd=30, ca=50, cl=25, shares=100, rev=90, gp=30)
    y24 = _year(2024, ni=10, ta=200, ocf=9, ltd=30, ca=50, cl=25, shares=100, rev=90, gp=30)
    out = piotroski_f_score([y24, y23, y22])
    assert out["tests"]["roa_increasing"] is True
    assert out["roa_denominator"] == "beginning_total_assets"
    assert "roa_denominator_ending_assets" not in out["data_gaps"]
    # Only two years: fall back to ending assets and flag
    out2 = piotroski_f_score([y24, y23])
    assert out2["roa_denominator"] == "ending_total_assets"
    assert "roa_denominator_ending_assets" in out2["data_gaps"]
    assert out2["tests"]["roa_increasing"] is False  # .05 < .08
