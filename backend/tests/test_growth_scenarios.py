"""Growth scenarios unit tests (no pytest — run via python -c import).

Run:
  cd backend && .venv/bin/python -c "import tests.test_growth_scenarios as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from app.services.growth_scenarios import (
    BULL_CAGR_CAP,
    DEFAULT_MULT,
    PE_DEFAULT,
    PE_FACTOR,
    REVENUE_INDEX_TODAY,
    _project_one,
    _scenario_multipliers,
    build_growth_scenarios,
    compute_scenarios,
)


def test_scenario_multipliers_default() -> None:
    assert _scenario_multipliers(None) == DEFAULT_MULT
    assert _scenario_multipliers(55.0) == DEFAULT_MULT


def test_scenario_multipliers_gv_bands() -> None:
    high = _scenario_multipliers(75.0)
    low = _scenario_multipliers(30.0)
    assert high["bull"] > DEFAULT_MULT["bull"]
    assert low["bear"] < DEFAULT_MULT["bear"]


def test_project_one_happy_path() -> None:
    row = _project_one(
        years=5,
        scenario="base",
        rev_cagr=0.10,
        eps_cagr=0.10,
        eps0=10.0,
        terminal_pe=20.0,
        last_price=200.0,
    )
    assert row["revenue_index"] == round(REVENUE_INDEX_TODAY * (1.1**5), 2)
    assert row["eps"] is not None
    assert row["price_implied"] is not None
    assert row["upside_pct"] is not None


def test_project_one_missing_eps() -> None:
    row = _project_one(
        years=5,
        scenario="bear",
        rev_cagr=0.05,
        eps_cagr=0.05,
        eps0=None,
        terminal_pe=18.0,
        last_price=100.0,
    )
    assert row["revenue_index"] is not None
    assert row["eps"] is None
    assert row["price_implied"] is None


def test_constants_sane() -> None:
    assert BULL_CAGR_CAP == 0.40
    assert PE_FACTOR["bear"] < PE_FACTOR["base"] < PE_FACTOR["bull"]
    assert PE_DEFAULT["base"] == 22.0


def test_forward_blend_and_scenario_separation_high_grower() -> None:
    """High-growth compounder (like ACUTAAS) separates Bear < Base < Bull cleanly."""
    inp = {
        "symbol": "ACUTAAS",
        "sales_growth": 30.0,
        "profit_growth": 62.0,
        "eps": 54.0,
        "pe": 70.0,
        "forward_eps": 80.57,
        "trailing_eps": 53.42,
        "forward_pe": 56.35,
        "consensus_eps_growth_0y": 0.4357,
        "consensus_eps_growth_1y": 0.2939,
        "consensus_rev_growth_0y": 0.396,
        "consensus_rev_growth_1y": 0.304,
        "payout_ratio": 0.047,
        "roe": 26.1,
        "last_price": 4356.1,
        "growth_visibility": 84.0,
        "forward_source": "yahoo_consensus",
    }
    gaps: list[str] = []
    horizons, flat, _mult, pe_mode, pillars, base_g, anchor = compute_scenarios(inp, gaps)
    assert pe_mode == "scaled_forward_pe"
    assert anchor == 30.0
    assert pillars["consensus_haircut_pct"] is not None
    assert pillars["sustainable_pct"] is not None
    assert base_g is not None and 0.22 <= base_g <= 0.34

    bear5 = flat["bear"]["5y"]["price_implied"]
    base5 = flat["base"]["5y"]["price_implied"]
    bull5 = flat["bull"]["5y"]["price_implied"]
    assert bear5 < base5 < bull5
    # Bull must be meaningfully above Base (no more collapsed ₹5034 vs ₹5128!)
    assert (bull5 - base5) / base5 > 0.20


def test_mature_stock_realistic_growth() -> None:
    """Mature IT stock (like INFY) stays realistically low single-digit growth."""
    inp = {
        "symbol": "INFY",
        "sales_growth": 3.0,
        "profit_growth": 4.0,
        "eps": 75.1,
        "pe": 14.4,
        "forward_eps": 79.66,
        "trailing_eps": 75.1,
        "forward_pe": 13.6,
        "consensus_eps_growth_0y": 0.034,
        "consensus_eps_growth_1y": 0.045,
        "payout_ratio": 0.678,
        "roe": 30.0,
        "last_price": 1084.0,
        "growth_visibility": 55.0,
        "forward_source": "yahoo_consensus",
    }
    gaps: list[str] = []
    _h, _flat, _m, _pm, _pil, base_g, _a = compute_scenarios(inp, gaps)
    assert base_g is not None and 0.04 <= base_g <= 0.10


def test_fallback_without_consensus() -> None:
    """Micro-cap without analyst coverage falls back smoothly to ROE×Retention + trailing."""
    inp = {
        "symbol": "MICROCAP",
        "sales_growth": 22.0,
        "profit_growth": 28.0,
        "eps": 20.0,
        "pe": 25.0,
        "roe": 20.0,
        "last_price": 500.0,
        "growth_visibility": 60.0,
    }
    gaps: list[str] = []
    _h, flat, _m, pe_mode, pillars, base_g, _a = compute_scenarios(inp, gaps)
    assert pe_mode == "scaled_current"
    assert pillars["consensus_haircut_pct"] is None
    assert pillars["sustainable_pct"] is not None
    assert base_g is not None and base_g > 0.14
    assert flat["bear"]["5y"]["price_implied"] < flat["base"]["5y"]["price_implied"] < flat["bull"]["5y"]["price_implied"]


def test_build_never_raises_unknown_symbol() -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        out = build_growth_scenarios(db, "ZZZZNOTEXIST999")
    assert out["symbol"] == "ZZZZNOTEXIST999"
    assert "assumptions" in out
    assert isinstance(out["data_gaps"], list)
    assert len(out["data_gaps"]) > 0


def test_build_real_symbol_if_present() -> None:
    from app.db import SessionLocal
    from app.models import WatchlistItem
    from sqlalchemy import select

    with SessionLocal() as db:
        sym = db.scalars(select(WatchlistItem.symbol).limit(1)).first()
        if not sym:
            return
        out = build_growth_scenarios(db, sym)
    assert out["symbol"]
    assert "assumptions" in out
    assert "scenario_multipliers" in out["assumptions"]
    assert "5y" in out["horizons"]
    assert "10y" in out["horizons"]
    assert set(out["scenarios"].keys()) >= {"bear", "base", "bull"}
    assert set(out.keys()) >= {"symbol", "current", "horizons", "scenarios", "assumptions", "data_gaps"}
    if out["current"] is not None:
        assert set(out["current"].keys()) >= {
            "sales_growth", "profit_growth", "eps", "pe", "roe", "last_price", "growth_visibility",
        }


def test_load_inputs_prefers_unified() -> None:
    """When unified has a field, sources mark it as unified (snapshot-first)."""
    from app.db import SessionLocal
    from app.models import StockUnifiedSnapshot
    from app.services.growth_scenarios import _load_inputs
    from sqlalchemy import select

    with SessionLocal() as db:
        row = db.scalars(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.pe.isnot(None)).limit(1)
        ).first()
        if not row:
            return
        inp, _gaps = _load_inputs(db, row.symbol, allow_live_forward=False)
    assert inp["sources"].get("pe") == "unified"
