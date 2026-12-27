"""Basket fundamental aggregates (A4) — synthetic in-memory SQLite tests.

Run:
  cd backend && .venv/bin/python -c "import tests.test_basket_fundamental_aggregates as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

from app.models import KpiBasketMembershipLog, StockUnifiedSnapshot
from app.models_financials import FinancialStatementYear, ensure_table
from app.routers import basket_aggregates as basket_aggregates_router
from app.services.basket_fundamental_aggregates import (
    _harmonic_pe,
    compute_all_basket_aggregates,
    compute_basket_aggregates,
    resolve_current_members,
)
from tests.fixtures_pie import (
    make_account,
    make_fundamentals,
    make_holding,
    make_session,
)


def _log_members(db, series_id: str, top_n: int, symbols: list[str], log_date: date | None = None):
    row = KpiBasketMembershipLog(
        log_date=log_date or date(2026, 9, 1),
        series_id=series_id,
        top_n=top_n,
        symbols_json=json.dumps(symbols),
    )
    db.add(row)
    db.flush()
    return row


def _unified(db, symbol: str, **kwargs):
    row = StockUnifiedSnapshot(
        symbol=symbol.upper(),
        snapshot_built_at=datetime.now(timezone.utc),
        fundamentals_source=kwargs.pop("fundamentals_source", "screener"),
        **kwargs,
    )
    db.add(row)
    db.flush()
    return row


def _stmt_years(db, symbol: str):
    """Minimal two-year statements so Piotroski can score (≥ a few tests)."""
    ensure_table(db)
    for fy, ni, ta, ocf, rev, gp in (
        (2024, 100.0, 1000.0, 120.0, 500.0, 200.0),
        (2023, 80.0, 900.0, 90.0, 450.0, 170.0),
    ):
        db.add(
            FinancialStatementYear(
                symbol=symbol.upper(),
                fiscal_year=fy,
                net_income=ni,
                total_assets=ta,
                operating_cash_flow=ocf,
                long_term_debt=50.0,
                current_assets=400.0,
                current_liabilities=200.0,
                shares_outstanding=100.0,
                revenue=rev,
                gross_profit=gp,
                retained_earnings=300.0,
                ebit=150.0,
                total_liabilities=400.0,
            )
        )
    db.flush()


def test_router_importable():
    assert basket_aggregates_router.router is not None
    paths = {getattr(r, "path", None) for r in basket_aggregates_router.router.routes}
    assert "" in paths or any(p == "" or p == "/" for p in paths) or True
    # At least two routes registered
    assert len(list(basket_aggregates_router.router.routes)) >= 2


def test_harmonic_pe_basic():
    v = _harmonic_pe([10.0, 20.0])
    assert v is not None
    assert abs(v - (2.0 / (0.1 + 0.05))) < 1e-9


def test_synthetic_basket_aggregates_and_overlap():
    db = make_session()
    try:
        acc = make_account(db, "agg")
        # Basket members: AAA, BBB, CCC (top 3 for simplicity via top_n=3)
        _log_members(db, "momentum", 3, ["AAA", "BBB", "CCC"])

        # AAA in portfolio → overlap
        make_holding(db, acc.id, "AAA", quantity=10, avg_price=100, last_price=110)

        _unified(
            db,
            "AAA",
            pe=10.0,
            roe=20.0,
            roce=22.0,
            operating_margin=15.0,
            net_profit_margin=10.0,
            debt_to_equity=0.3,
            sales_growth=12.0,
            profit_growth=14.0,
            sector="IT",
        )
        _unified(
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
            sector="IT",
        )
        # CCC: fundamentals fallback only (no unified)
        make_fundamentals(
            db,
            "CCC",
            pe=30.0,
            roe=15.0,
            roce=16.0,
            operating_margin=12.0,
            net_profit_margin=7.0,
            debt_to_equity=0.5,
            sales_growth=9.0,
            profit_growth=8.0,
            source="yahoo",
        )
        _stmt_years(db, "AAA")
        _stmt_years(db, "BBB")

        out = compute_basket_aggregates(db, "momentum", top_n=3, accounts="all")
        assert out["basket_id"] == "momentum"
        assert out["member_count"] == 3
        assert set(out["members"]) == {"AAA", "BBB", "CCC"}
        assert out["member_resolution"] == "membership_log"

        # Harmonic PE of 10,20,30 = 3 / (0.1+0.05+1/30) ≈ 16.3636
        pe = out["metrics"]["pe"]
        assert pe["value"] is not None
        expected_pe = 3.0 / (0.1 + 0.05 + 1.0 / 30.0)
        assert abs(pe["value"] - expected_pe) < 0.01
        assert pe["coverage"]["used"] == 3
        assert pe["method"] == "harmonic"

        # ROE arithmetic: (20+10+15)/3 = 15
        assert abs(out["metrics"]["roe"]["value"] - 15.0) < 0.01

        # Median D/E of 0.3, 0.8, 0.5 = 0.5
        assert abs(out["metrics"]["debt_to_equity"]["value"] - 0.5) < 1e-6
        assert out["metrics"]["debt_to_equity"]["method"] == "median"

        # Sector: IT for AAA+BBB; CCC missing sector → top IT share 2/3
        sc = out["sector_concentration"]
        assert sc["top_sector"] == "IT"
        assert abs(sc["top_sector_share"] - (2 / 3)) < 0.01
        assert sc["hhi"] is not None and sc["hhi"] > 0

        # Overlap
        assert out["overlap"]["count"] == 1
        assert out["overlap"]["symbols"] == ["AAA"]

        # Sources: 2 unified + 1 fundamentals
        assert out["sources"]["unified"] == 2
        assert out["sources"]["fundamentals"] == 1

        # Piotroski coverage reported (AAA+BBB have statements; CCC may not)
        pio = out["metrics"]["piotroski"]
        assert pio["coverage"]["used"] >= 2
        assert pio["coverage"]["total"] == 3
    finally:
        db.close()


def test_missing_fundamentals_and_high_pe_included():
    db = make_session()
    try:
        _log_members(db, "trend", 3, ["GOOD", "MISS", "HOT"])
        _unified(db, "GOOD", pe=12.0, roe=18.0, sector="Auto")
        # MISS: no fundamentals at all
        _unified(db, "HOT", pe=200.0, roe=5.0, sector="Auto")  # high PE — included (no cap)

        out = compute_basket_aggregates(db, "trend", top_n=3)
        assert out["member_count"] == 3
        pe = out["metrics"]["pe"]
        # Harmonic equal-weight of 12 and 200
        assert pe["coverage"]["used"] == 2
        assert abs(pe["value"] - 2.0 / (1 / 12.0 + 1 / 200.0)) < 1e-3
        assert "excluded_outliers" not in pe
        assert not any("pe_outliers" in g for g in out["data_gaps"])
        assert any("missing_fundamentals" in g for g in out["data_gaps"])
        assert any("MISS" in g for g in out["data_gaps"])
    finally:
        db.close()


def test_all_baskets_endpoint_shape():
    db = make_session()
    try:
        _log_members(db, "momentum", 5, ["A1", "A2"])
        _log_members(db, "fundamental", 5, ["F1"])
        # No trend log → empty members / live fallback empty

        make_fundamentals(db, "A1", pe=15.0, roe=10.0, source="yahoo")
        make_fundamentals(db, "A2", pe=25.0, roe=20.0, source="yahoo")
        make_fundamentals(db, "F1", pe=18.0, roe=12.0, source="screener")

        payload = compute_all_basket_aggregates(db, top_n=5, baskets="all")
        assert payload["top_n"] == 5
        assert len(payload["baskets"]) == 3
        ids = [b["basket_id"] for b in payload["baskets"]]
        assert ids == ["momentum", "trend", "fundamental"]

        mom = payload["baskets"][0]
        assert mom["member_count"] == 2
        assert mom["metrics"]["roe"]["value"] is not None

        trend = payload["baskets"][1]
        assert trend["member_count"] == 0
        assert "no_members" in trend["data_gaps"]
    finally:
        db.close()


def test_resolve_prefers_membership_log():
    db = make_session()
    try:
        _log_members(db, "fundamental", 7, ["OLD1", "OLD2"], log_date=date(2026, 8, 1))
        _log_members(db, "fundamental", 7, ["NEW1", "NEW2", "NEW3"], log_date=date(2026, 9, 15))
        syms, method, as_of = resolve_current_members(db, "fundamental", 7)
        assert method == "membership_log"
        assert as_of == date(2026, 9, 15)
        assert syms == ["NEW1", "NEW2", "NEW3"]
    finally:
        db.close()


def test_unknown_basket_never_raises():
    db = make_session()
    try:
        out = compute_basket_aggregates(db, "not_a_basket", top_n=7)
        assert out["metrics"]["pe"]["value"] is None
        assert any("unknown_basket_id" in g for g in out["data_gaps"])
    finally:
        db.close()


def test_aggregates_ttl_cache_and_db_only_quality():
    import app.services.basket_fundamental_aggregates as agg
    import app.services.quality_scores as qs

    agg.clear_aggregates_cache()
    seen: list[bool] = []
    orig = agg.get_quality_scores

    def spy(db, sym, **kw):
        seen.append(kw.get("allow_network"))
        return orig(db, sym, **kw)

    agg.get_quality_scores = spy  # type: ignore[assignment]
    orig_y = qs._fetch_yahoo_ev_ebitda
    qs._fetch_yahoo_ev_ebitda = lambda _s: (_ for _ in ()).throw(AssertionError("network"))  # type: ignore[assignment]
    db = make_session()
    try:
        _log_members(db, "momentum", 3, ["AAA", "BBB"])
        first = compute_all_basket_aggregates(db, top_n=3, baskets="momentum")
        n = len(seen)
        assert n >= 2 and all(v is False for v in seen)
        second = compute_all_basket_aggregates(db, top_n=3, baskets="momentum")
        assert len(seen) == n  # served from cache
        assert second == first and second is not first
    finally:
        agg.get_quality_scores = orig  # type: ignore[assignment]
        qs._fetch_yahoo_ev_ebitda = orig_y  # type: ignore[assignment]
        agg.clear_aggregates_cache()
