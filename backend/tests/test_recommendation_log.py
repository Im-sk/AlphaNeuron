"""recommendation_log table, upsert, endpoint-facing reader (Lane L1). In-memory only."""

from __future__ import annotations

import json
from datetime import date, timedelta

from sqlalchemy.exc import IntegrityError

from app.models import IndexHistoryCache
from app.models_reco_log import RecommendationLog
from app.services.pie_config import SCORE_VERSION
from app.services.recommendation_log import ensure_table, get_recent_log, log_recommendations
from tests.fixtures_pie import make_session

FULL = {
    "symbol": "DIXON", "growth_visibility": 70.0, "mps": 65.0, "gv_coverage": 0.2,
    "mps_coverage": 0.4, "observed_channels": ["revenue_scalability"], "conviction": 66.0,
    "thesis_health": 71.0, "allocation_score": 60.0, "gap_pct": -3.0, "weight_pct": 2.0,
    "target_low": 4.0, "target_high": 6.0, "rec_raw": "ACCUMULATE", "rec_after_vetoes": "HOLD",
    "rec_final": "HOLD", "veto_reasons": ["drawdown"], "momentum_classification": "Bearish",
    "market_validation": "Diverging", "exit_state": "Healthy", "drawdown_52w_pct": 25.2,
    "close_price": 12000.0, "sector": "Electronics",
}


def test_columns_populated_and_benchmark() -> None:
    db = make_session()
    today = date.today()
    db.add(IndexHistoryCache(symbol="^NSEI", range_key="1y", data_json=json.dumps(
        [{"date": today.isoformat(), "close": 24500.5}])))
    db.commit()
    assert log_recommendations(db, "all", [FULL]) == 1
    r = db.query(RecommendationLog).one()
    assert r.score_version == SCORE_VERSION and r.log_date == today
    for k, v in FULL.items():
        if k in ("observed_channels", "veto_reasons"):
            assert json.loads(getattr(r, k)) == v
        else:
            assert getattr(r, k) == v, k
    assert r.benchmark_close == 24500.5 and r.created_at is not None


def test_benchmark_null_when_missing() -> None:
    db = make_session()
    log_recommendations(db, "all", [FULL])
    assert db.query(RecommendationLog).one().benchmark_close is None


def test_upsert_latest_run_wins() -> None:
    db = make_session()
    log_recommendations(db, "all", [FULL])
    log_recommendations(db, "all", [dict(FULL, rec_final="ACCUMULATE", mps=80.0)])
    rows = db.query(RecommendationLog).all()
    assert len(rows) == 1 and rows[0].rec_final == "ACCUMULATE" and rows[0].mps == 80.0
    log_recommendations(db, "all", [FULL], log_date=date.today() - timedelta(days=1))
    assert db.query(RecommendationLog).count() == 2
    log_recommendations(db, "99", [FULL])
    assert db.query(RecommendationLog).count() == 3


def test_unique_key_enforced() -> None:
    db = make_session()
    d = date.today()
    mk = lambda: RecommendationLog(log_date=d, account_scope="all", symbol="A", score_version="k3_v1")
    db.add(mk()); db.commit()
    db.add(mk())
    try:
        db.commit()
        raise AssertionError("expected IntegrityError")
    except IntegrityError:
        db.rollback()


def test_never_raises_and_reader() -> None:
    db = make_session()
    assert log_recommendations(db, "all", [{"symbol": "A", "growth_visibility": object()}]) == 1  # bad num -> None
    assert log_recommendations(db, "all", None) == 0  # type error swallowed
    log_recommendations(db, "all", [FULL])
    items = get_recent_log(db, "all", symbol="dixon", days=30)
    assert len(items) == 1 and items[0]["veto_reasons"] == ["drawdown"]
    assert get_recent_log(db, "all", symbol="NOPE") == []


def test_ensure_table_standalone() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    db = sessionmaker(bind=eng)()
    ensure_table(db)
    ensure_table(db)
    assert db.query(RecommendationLog).count() == 0


def test_analysis_logs_and_survives_log_failure() -> None:
    import app.services.recommendation_log as rl
    from app.services.portfolio_optimizer import analyze_portfolio
    from tests.fixtures_pie import seed_n_holdings

    db = make_session()
    seed_n_holdings(db, 4, target_holdings=5)
    res = analyze_portfolio(db, persist=True)
    rows = db.query(RecommendationLog).all()
    assert len(rows) == len(res.holdings) == 4
    by = {r.symbol: r for r in rows}
    for h in res.holdings:
        r = by[h.symbol]
        assert r.rec_final == h.recommendation and r.rec_raw and r.rec_after_vetoes
        assert r.gv_coverage is not None and r.observed_channels is not None
    analyze_portfolio(db, persist=True)  # same day -> upsert, no duplicates
    assert db.query(RecommendationLog).count() == 4

    orig = rl.log_recommendations
    def boom(*a, **k):
        raise RuntimeError("log down")
    rl.log_recommendations = boom
    try:
        res2 = analyze_portfolio(db, persist=True)  # analysis must still succeed
        assert len(res2.holdings) == 4
    finally:
        rl.log_recommendations = orig
