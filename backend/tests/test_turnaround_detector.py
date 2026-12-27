"""Unit tests for turnaround / re-rating detector (no pytest — plain test_*).

Run:
  cd backend && .venv/bin/python -c \\
    "import tests.test_turnaround_detector as t; \\
     [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import (
    Base,
    InstitutionalMomentum,
    OhlcvDaily,
    StockUnifiedSnapshot,
    WatchlistItem,
    WatchlistList,
)
from app.models_financials import FinancialStatementYear, ensure_table
from app.routers import turnaround as turnaround_router
from app.services.turnaround_detector import (
    DEFAULT_MIN_SCORE,
    RANK_52W_EARLY,
    RULES_DOC,
    STAGES,
    evaluate_symbol,
    get_turnaround_symbol,
    scan_turnaround,
)


def _mem() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    ensure_table(db)
    return db


def _watch(db: Session, symbol: str, list_id: int | None = None) -> int:
    if list_id is None:
        wl = WatchlistList(name="test", position=0)
        db.add(wl)
        db.flush()
        list_id = wl.id
    db.add(WatchlistItem(list_id=list_id, symbol=symbol, position=0))
    db.commit()
    return list_id


def _ohlcv(db: Session, symbol: str, closes: list[float], *, tip: date | None = None) -> None:
    tip = tip or date(2026, 9, 30)
    for i, c in enumerate(reversed(closes)):
        d = tip - timedelta(days=i)
        # high slightly above close so 52w high is max
        h = c * 1.02
        db.add(
            OhlcvDaily(
                symbol=symbol,
                trade_date=d,
                open=c,
                high=h,
                low=c * 0.98,
                close=c,
                volume=100_000.0,
                source="test",
            )
        )
    db.commit()


def _stmts(
    db: Session,
    symbol: str,
    *,
    improving: bool = True,
    debt_cut: bool = True,
) -> None:
    # Two (or three) fiscal years — newest first conceptually
    if improving:
        rows = [
            # FY2025 — recovered
            dict(
                fy=2025,
                ni=80.0,
                ta=1000.0,
                ocf=100.0,
                ltd=100.0 if debt_cut else 250.0,
                ca=400.0,
                cl=200.0,
                shares=100.0,
                rev=800.0,
                gp=240.0,
                ebit=120.0,
            ),
            # FY2024 — weak
            dict(
                fy=2024,
                ni=-20.0,
                ta=950.0,
                ocf=-10.0,
                ltd=200.0,
                ca=350.0,
                cl=220.0,
                shares=100.0,
                rev=700.0,
                gp=140.0,
                ebit=40.0,
            ),
            # FY2023 — worse growth baseline
            dict(
                fy=2023,
                ni=-40.0,
                ta=900.0,
                ocf=-30.0,
                ltd=220.0,
                ca=320.0,
                cl=230.0,
                shares=100.0,
                rev=680.0,
                gp=120.0,
                ebit=20.0,
            ),
        ]
    else:
        rows = [
            dict(
                fy=2025,
                ni=-50.0,
                ta=1000.0,
                ocf=-40.0,
                ltd=300.0,
                ca=300.0,
                cl=280.0,
                shares=120.0,
                rev=500.0,
                gp=50.0,
                ebit=-10.0,
            ),
            dict(
                fy=2024,
                ni=10.0,
                ta=980.0,
                ocf=15.0,
                ltd=200.0,
                ca=320.0,
                cl=250.0,
                shares=100.0,
                rev=600.0,
                gp=120.0,
                ebit=40.0,
            ),
        ]
    for r in rows:
        db.add(
            FinancialStatementYear(
                symbol=symbol,
                fiscal_year=r["fy"],
                net_income=r["ni"],
                total_assets=r["ta"],
                operating_cash_flow=r["ocf"],
                long_term_debt=r["ltd"],
                current_assets=r["ca"],
                current_liabilities=r["cl"],
                shares_outstanding=r["shares"],
                revenue=r["rev"],
                gross_profit=r["gp"],
                retained_earnings=50.0,
                ebit=r["ebit"],
                total_liabilities=400.0,
            )
        )
    db.commit()


def _seed_early(db: Session, symbol: str = "EARLY1") -> None:
    """Fundamentals improving, price still well below 52w high → Early / Confirming."""
    _watch(db, symbol)
    db.add(
        StockUnifiedSnapshot(
            symbol=symbol,
            last_price=70.0,
            pe=18.0,
            peg=1.0,
            sales_growth=15.0,
            profit_growth=35.0,
            operating_margin=12.0,
            net_profit_margin=8.0,
            debt_to_equity=0.4,
            sector="Capital Goods",
            fundamentals_source="unified",
            ema_alignment=0.0,
            return_3m=2.0,
            return_1y=8.0,
            relative_volume=1.0,
            rank_52w=0.45,
            phase_label="emerging",
            nms_band="emerging",
            egr_label="strong",
            egr_ratio=2.0,
            frgs=65.0,
        )
    )
    db.add(
        InstitutionalMomentum(
            symbol=symbol,
            promoter_change=1.2,
            fii_change=0.8,
            dii_change=0.4,
            institutional_score=72.0,
            pledged_pct=2.0,
            pledged_change=-1.0,
            promoter_holding=45.0,
        )
    )
    db.commit()
    _stmts(db, symbol, improving=True, debt_cut=True)
    # Price path: high ~100, now 70 → ~30% below high
    closes = [60.0] * 20 + [100.0] + [95.0, 90.0, 85.0, 80.0, 75.0, 72.0, 70.0]
    # pad to >200 sessions with mid prices
    closes = [65.0] * 200 + closes
    _ohlcv(db, symbol, closes)


def _seed_confirming(db: Session, symbol: str = "CONF1") -> None:
    _watch(db, symbol)
    db.add(
        StockUnifiedSnapshot(
            symbol=symbol,
            last_price=80.0,
            pe=20.0,
            peg=1.1,
            sales_growth=18.0,
            profit_growth=40.0,
            operating_margin=14.0,
            net_profit_margin=9.0,
            debt_to_equity=0.3,
            sector="Defence",
            fundamentals_source="unified",
            ema_alignment=0.5,
            return_3m=12.0,
            return_1y=15.0,
            relative_volume=1.4,
            rank_52w=0.55,
            phase_label="recognition",
            nms_band="recognition",
            egr_label="healthy",
            egr_ratio=1.5,
            frgs=70.0,
        )
    )
    db.add(
        InstitutionalMomentum(
            symbol=symbol,
            promoter_change=0.8,
            fii_change=1.0,
            dii_change=0.6,
            institutional_score=80.0,
            pledged_pct=1.0,
            pledged_change=-0.5,
            promoter_holding=50.0,
        )
    )
    db.commit()
    _stmts(db, symbol, improving=True, debt_cut=True)
    closes = [70.0] * 200 + [100.0] + [95, 90, 88, 85, 82, 80]
    _ohlcv(db, symbol, [float(x) for x in closes])


def _seed_rerating(db: Session, symbol: str = "RERATE1") -> None:
    _watch(db, symbol)
    db.add(
        StockUnifiedSnapshot(
            symbol=symbol,
            last_price=85.0,
            pe=22.0,
            peg=1.2,
            sales_growth=20.0,
            profit_growth=45.0,
            operating_margin=15.0,
            net_profit_margin=10.0,
            debt_to_equity=0.25,
            sector="Power",
            fundamentals_source="unified",
            ema_alignment=1.0,
            return_3m=18.0,
            return_1y=25.0,
            relative_volume=1.5,
            rank_52w=0.65,
            phase_label="recognition",
            nms_band="recognition",
            egr_label="strong",
            egr_ratio=1.9,
            frgs=75.0,
        )
    )
    db.add(
        InstitutionalMomentum(
            symbol=symbol,
            promoter_change=1.5,
            fii_change=1.2,
            dii_change=0.8,
            institutional_score=85.0,
            pledged_pct=0.0,
            pledged_change=0.0,
            promoter_holding=55.0,
        )
    )
    db.commit()
    _stmts(db, symbol, improving=True, debt_cut=True)
    closes = [70.0] * 200 + [100.0] + [96, 92, 90, 88, 86, 85]
    _ohlcv(db, symbol, [float(x) for x in closes])


def _seed_nosignal(db: Session, symbol: str = "DEAD1") -> None:
    _watch(db, symbol)
    db.add(
        StockUnifiedSnapshot(
            symbol=symbol,
            last_price=40.0,
            pe=45.0,
            sales_growth=-10.0,
            profit_growth=-20.0,
            operating_margin=2.0,
            net_profit_margin=0.5,
            debt_to_equity=2.5,
            sector="Textiles",
            fundamentals_source="unified",
            ema_alignment=-1.0,
            return_3m=-15.0,
            relative_volume=0.6,
            rank_52w=0.2,
            phase_label="weak",
            nms_band="weak",
            egr_label="expensive",
        )
    )
    db.add(
        InstitutionalMomentum(
            symbol=symbol,
            promoter_change=-2.0,
            fii_change=-1.5,
            dii_change=-0.5,
            institutional_score=20.0,
            pledged_pct=45.0,
            pledged_change=5.0,
            promoter_holding=30.0,
        )
    )
    db.commit()
    _stmts(db, symbol, improving=False, debt_cut=False)
    closes = [80.0] * 100 + [60.0] * 50 + [40.0] * 50
    _ohlcv(db, symbol, closes)


def test_router_import():
    assert turnaround_router.router is not None
    assert DEFAULT_MIN_SCORE == 60
    paths = {getattr(r, "path", None) for r in turnaround_router.router.routes}
    assert "/scan" in paths or any(p and "scan" in p for p in paths)
    assert RULES_DOC.get("weights")
    assert set(STAGES) == {
        "No signal",
        "Early turnaround",
        "Confirming",
        "Re-rating underway",
        "Late / priced in",
    }


def test_stage_early_or_confirming():
    db = _mem()
    _seed_early(db)
    row = evaluate_symbol(db, "EARLY1")
    assert row["score"] >= 40
    assert row["stage"] in {"Early turnaround", "Confirming", "Re-rating underway"}
    keys = {c["key"] for c in row["triggered_criteria"]}
    assert "promoter_buying" in keys or "institutional_buying" in keys
    assert "debt_reduction" in keys or "margin_inflection" in keys or "pat_recovery" in keys
    assert row["confidence"] in {"High", "Medium", "Low"}
    assert "rules" not in row  # rules only on API envelope


def test_stage_confirming():
    db = _mem()
    _seed_confirming(db)
    row = evaluate_symbol(db, "CONF1")
    assert row["score"] >= 55
    assert row["stage"] in {"Confirming", "Re-rating underway", "Early turnaround"}
    assert len(row["triggered_criteria"]) >= 3


def test_stage_rerating_underway():
    db = _mem()
    _seed_rerating(db)
    row = evaluate_symbol(db, "RERATE1")
    assert row["score"] >= 70
    assert row["stage"] == "Re-rating underway"
    assert any(c["key"] == "momentum_confirm" for c in row["triggered_criteria"])


def test_stage_late_priced_in():
    db = _mem()
    _watch(db, "LATE1")
    db.add(
        StockUnifiedSnapshot(
            symbol="LATE1",
            last_price=98.0,
            pe=55.0,
            peg=3.0,
            sales_growth=25.0,
            profit_growth=30.0,
            operating_margin=18.0,
            net_profit_margin=12.0,
            debt_to_equity=0.2,
            sector="Power",
            fundamentals_source="unified",
            ema_alignment=1.0,
            return_3m=40.0,
            return_1y=120.0,
            relative_volume=2.0,
            rank_52w=0.98,
            phase_label="euphoric_risk",
            nms_band="euphoric_risk",
            egr_label="dangerous",
            egr_ratio=0.5,
            frgs=40.0,
            risk_label="high",
        )
    )
    db.add(
        InstitutionalMomentum(
            symbol="LATE1",
            promoter_change=0.1,
            fii_change=0.2,
            dii_change=0.1,
            institutional_score=55.0,
            pledged_pct=0.0,
            promoter_holding=40.0,
        )
    )
    db.commit()
    _stmts(db, "LATE1", improving=True, debt_cut=True)
    closes = [50.0] * 200 + [100.0] * 5 + [99.0, 98.5, 98.0]
    _ohlcv(db, "LATE1", closes)
    row = evaluate_symbol(db, "LATE1")
    assert row["stage"] == "Late / priced in"
    assert any(f["key"] == "late_priced_flag" for f in row["risk_flags"])


def test_stage_no_signal():
    db = _mem()
    _seed_nosignal(db)
    row = evaluate_symbol(db, "DEAD1")
    assert row["stage"] == "No signal"
    assert row["score"] < 55


def test_scan_filters_and_rules():
    db = _mem()
    _seed_early(db, "EARLY1")
    _seed_confirming(db, "CONF1")
    _seed_rerating(db, "RERATE1")
    _seed_nosignal(db, "DEAD1")
    # Explicit min_score=40 keeps the legacy threshold reachable
    out = scan_turnaround(db, min_score=40, limit=50)
    assert out["rules"]["weights"]["governance"] == 0.25
    assert out["params"]["min_score"] == 40
    assert out["universe_count"] >= 4
    assert "by_stage" in out
    for s in STAGES:
        assert s in out["by_stage"]
    # DEAD1 should typically be filtered by min_score / No signal
    syms = {c["symbol"] for c in out["candidates"]}
    assert "RERATE1" in syms or "CONF1" in syms or "EARLY1" in syms
    assert all(c["score"] >= 40 for c in out["candidates"])

    # Default DEFAULT_MIN_SCORE=60 filters more aggressively than 40
    out60 = scan_turnaround(db, limit=50)
    assert out60["params"]["min_score"] == DEFAULT_MIN_SCORE == 60
    assert all(c["score"] >= 60 for c in out60["candidates"])
    assert len(out60["candidates"]) <= len(out["candidates"])


def test_get_symbol_detail():
    db = _mem()
    _seed_rerating(db)
    payload = get_turnaround_symbol(db, "RERATE1")
    assert payload["rules"]["stages"]
    assert payload["result"]["symbol"] == "RERATE1"
    assert "all_criteria" in payload["result"]


def test_explicit_symbols_override():
    db = _mem()
    _seed_rerating(db, "RERATE1")
    _seed_nosignal(db, "DEAD1")
    out = scan_turnaround(db, symbols=["RERATE1"], min_score=0, limit=10, include_no_signal=True)
    assert out["universe_count"] == 1
    assert out["candidates"][0]["symbol"] == "RERATE1"


def _trig_keys(rank_52w=None, ema=None) -> set[str]:
    db = _mem()
    sym = "SCALE1"
    _watch(db, sym)
    db.add(
        StockUnifiedSnapshot(
            symbol=sym,
            sector="Capital Goods",
            fundamentals_source="unified",
            ema_alignment=ema,
            return_3m=0.0,
            rank_52w=rank_52w,
        )
    )
    db.commit()
    row = evaluate_symbol(db, sym)
    return {c["key"] for c in row["triggered_criteria"]}


def test_rank_52w_early_is_percentile_scale():
    assert RANK_52W_EARLY == 70.0
    assert "price_early" not in _trig_keys(rank_52w=71.0)
    assert "price_early" in _trig_keys(rank_52w=70.0)
    assert "price_early" in _trig_keys(rank_52w=69.0)
    assert "price_early" in _trig_keys(rank_52w=10.0)


def test_momentum_confirm_requires_strong_ema_alignment():
    assert "momentum_confirm" not in _trig_keys(rank_52w=90.0, ema=0.0)
    assert "momentum_confirm" not in _trig_keys(rank_52w=90.0, ema=0.3)
    assert "momentum_confirm" in _trig_keys(rank_52w=90.0, ema=0.7)
    assert "momentum_confirm" in _trig_keys(rank_52w=90.0, ema=1.0)


def test_screener_labelled_snapshot_is_not_rescaled():
    """Regression: unified snapshot stores canonical percent even when
    fundamentals_source == "screener"; it must not be multiplied by 100 again."""
    db = _mem()
    _seed_rerating(db, "SCR1")
    snap = db.get(StockUnifiedSnapshot, "SCR1")
    snap.fundamentals_source = "screener"
    db.commit()
    res = get_turnaround_symbol(db, "SCR1")["result"]
    ev = {}
    for c in res["all_criteria"]:
        ev.update(c.get("evidence") or {})
    assert ev["operating_margin_pct"] == snap.operating_margin
    assert ev["profit_growth_pct"] == snap.profit_growth
