"""Portfolio Fundamentals §12.12d unit tests (no pytest — run via python -c).

Run:
  cd backend && .venv/bin/python -c "import tests.test_portfolio_fundamentals as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.models import StockUnifiedSnapshot
from app.services.portfolio_fundamentals import (
    _arith_weighted,
    _harmonic_pe,
    compute_portfolio_fundamentals,
)
from app.services.units import normalize_pct
from tests.fixtures_pie import make_account, make_fundamentals, make_holding, make_session


def test_harmonic_pe_two_equal_weights() -> None:
    # Equal weights, PE 10 and 20 → harmonic = 2 / (1/10 + 1/20) = 13.333…
    v = _harmonic_pe([(10.0, 1.0), (20.0, 1.0)])
    assert v is not None
    assert abs(v - (2.0 / (0.1 + 0.05))) < 1e-9


def test_harmonic_pe_value_weighted() -> None:
    # w=3 @ PE 10, w=1 @ PE 30 → Σw/Σ(w/PE) = 4 / (3/10 + 1/30) = 4 / 0.333… = 12
    v = _harmonic_pe([(10.0, 3.0), (30.0, 1.0)])
    assert v is not None
    assert abs(v - 12.0) < 1e-9


def test_arith_weighted() -> None:
    v = _arith_weighted([(10.0, 1.0), (20.0, 3.0)])
    assert v is not None
    assert abs(v - 17.5) < 1e-9


def test_normalize_pct_passthrough_for_unified() -> None:
    assert normalize_pct(24.0, "roe", "unified") == 24.0
    assert normalize_pct(0.5, "debt_to_equity", "unified") == 0.5


def test_compute_two_symbols_manual() -> None:
    """Sanity: 2 symbols with known qty/price/PE/ROE vs hand computation."""
    db = make_session()
    try:
        acc = make_account(db, "f3")
        # A: qty 10 × 100 = 1000, PE 10, ROE 20
        make_holding(db, acc.id, "AAA", quantity=10, avg_price=90, last_price=100, sector="IT")
        # B: qty 10 × 200 = 2000, PE 20, ROE 10
        make_holding(db, acc.id, "BBB", quantity=10, avg_price=180, last_price=200, sector="Bank")
        make_fundamentals(
            db,
            "AAA",
            pe=10.0,
            roe=20.0,
            roce=22.0,
            operating_margin=15.0,
            net_profit_margin=10.0,
            debt_to_equity=0.2,
            sales_growth=12.0,
            profit_growth=14.0,
            source="yahoo",
        )
        make_fundamentals(
            db,
            "BBB",
            pe=20.0,
            roe=10.0,
            roce=11.0,
            operating_margin=8.0,
            net_profit_margin=5.0,
            debt_to_equity=0.8,
            sales_growth=6.0,
            profit_growth=4.0,
            source="yahoo",
        )
        db.commit()

        out = compute_portfolio_fundamentals(db, "all")
        assert out["total_value"] == 3000.0

        # Harmonic PE: Σw / Σ(w/PE) = 3000 / (1000/10 + 2000/20) = 3000 / 200 = 15
        pe = out["weighted"]["pe"]["value"]
        assert pe is not None
        assert abs(pe - 15.0) < 1e-6
        assert out["weighted"]["pe"]["method"] == "harmonic"
        assert out["weighted"]["pe"]["coverage_pct"] == 100.0

        # Arithmetic ROE: (20*1000 + 10*2000) / 3000 ≈ 13.3333 (API rounds to 4 dp)
        roe = out["weighted"]["roe"]["value"]
        assert roe is not None
        assert abs(roe - round(40000.0 / 3000.0, 4)) < 1e-9
        assert out["weighted"]["roe"]["method"] == "arithmetic"

        # Weights (API rounds weight_pct to 4 dp)
        by_sym = {h["symbol"]: h for h in out["holdings"]}
        assert abs(by_sym["AAA"]["weight_pct"] - round(1000.0 / 30.0, 4)) < 1e-9
        assert abs(by_sym["BBB"]["weight_pct"] - round(2000.0 / 30.0, 4)) < 1e-9

        assert "roe" in out["contributors"]
        assert len(out["sectors"]) == 2
    finally:
        db.close()


def test_high_pe_included_loss_maker_skipped() -> None:
    """Shared rule (portfolio_math): no outlier cap; only PE <= 0 is skipped."""
    db = make_session()
    try:
        acc = make_account(db, "f3o")
        make_holding(db, acc.id, "NORM", quantity=10, last_price=100, sector="IT")
        make_holding(db, acc.id, "HOT", quantity=10, last_price=100, sector="IT")
        make_holding(db, acc.id, "LOSS", quantity=10, last_price=100, sector="IT")
        make_fundamentals(db, "NORM", pe=20.0, roe=15.0, source="yahoo")
        make_fundamentals(db, "HOT", pe=200.0, roe=15.0, source="yahoo")
        make_fundamentals(db, "LOSS", pe=-5.0, roe=15.0, source="yahoo")
        db.commit()

        out = compute_portfolio_fundamentals(db, "all")
        # Equal value: harmonic of 20 and 200 = 2 / (1/20 + 1/200) = 36.3636…
        assert abs(out["weighted"]["pe"]["value"] - 2.0 / (0.05 + 0.005)) < 1e-3
        assert "excluded_outliers" not in out["weighted"]["pe"]
        assert "pe_outliers" not in out["flags"]
        assert abs(out["weighted"]["pe"]["coverage_pct"] - 66.67) < 0.01
        # ROE still includes all three (arithmetic)
        assert out["weighted"]["roe"]["coverage_pct"] == 100.0
    finally:
        db.close()


def test_unified_snapshot_preferred() -> None:
    db = make_session()
    try:
        acc = make_account(db, "f3u")
        make_holding(db, acc.id, "UNI", quantity=5, last_price=200, sector="Pharma")
        # Fallback fundamentals — should be ignored when unified present
        make_fundamentals(db, "UNI", pe=99.0, roe=1.0, source="yahoo")
        db.add(
            StockUnifiedSnapshot(
                symbol="UNI",
                pe=25.0,
                roe=18.0,
                roce=20.0,
                operating_margin=12.0,
                net_profit_margin=8.0,
                debt_to_equity=0.3,
                sales_growth=15.0,
                profit_growth=16.0,
                sector="Pharma",
                fundamentals_source="screener",
                fundamentals_updated_at=datetime.now(timezone.utc),
                snapshot_built_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

        out = compute_portfolio_fundamentals(db, "all")
        h = out["holdings"][0]
        assert h["pe"] == 25.0
        assert h["roe"] == 18.0
        assert h["data_source"] == "unified"
        assert out["weighted"]["pe"]["value"] == 25.0
    finally:
        db.close()


def test_negative_earnings_flagged() -> None:
    db = make_session()
    try:
        acc = make_account(db, "f3n")
        make_holding(db, acc.id, "LOSS", quantity=10, last_price=50, sector="Misc")
        make_fundamentals(
            db,
            "LOSS",
            pe=None,
            eps=-2.0,
            roe=-5.0,
            source="yahoo",
        )
        db.commit()
        out = compute_portfolio_fundamentals(db, "all")
        assert "LOSS" in out["flags"]["negative_earnings"]
        assert out["weighted"]["pe"]["value"] is None
        assert out["weighted"]["roe"]["value"] == -5.0
    finally:
        db.close()


def test_empty_accounts() -> None:
    db = make_session()
    try:
        out = compute_portfolio_fundamentals(db, "all")
        assert out["total_value"] == 0.0
        assert out["holdings"] == []
    finally:
        db.close()


def test_router_importable() -> None:
    from app.routers.portfolio_fundamentals import router

    assert router.prefix == "/api/portfolio-fundamentals"
    paths = {getattr(r, "path", None) for r in router.routes}
    assert "/api/portfolio-fundamentals" in paths or "" in paths or "/" in paths
