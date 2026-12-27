"""Unit tests for similar_stocks (no pytest — plain test_* functions).

Run:
  cd backend && .venv/bin/python -c "import tests.test_similar_stocks as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — register ORM tables
from app.db import Base
from app.models import StockMomentum, StockUnifiedSnapshot, WatchlistItem, WatchlistList
from app.routers import similar_stocks as similar_stocks_router
from app.services.similar_stocks import (
    FEATURE_WEIGHTS,
    MIN_FEATURE_OVERLAP,
    SECTOR_WIDE_MIN_PEERS,
    SECTOR_WIDE_SHARE,
    _cosine_to_similarity,
    _market_cap_band,
    _signal_scope_flag,
    _weighted_cosine,
    find_similar_stocks,
)


def _mem_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    return Session()


def _add_wl(db, symbol: str, list_id: int = 1) -> None:
    if db.get(WatchlistList, list_id) is None:
        db.add(WatchlistList(id=list_id, name="Test List", position=0))
        db.flush()
    db.add(WatchlistItem(list_id=list_id, symbol=symbol, position=0))

def _unified(
    symbol: str,
    *,
    sector: str = "Technology",
    phase: str = "Dormant",
    momentum_score: float = 50.0,
    trend_score: float = 5000.0,
    fundamental_score: float = 50.0,
    growth_visibility: float = 50.0,
    mps: float = 50.0,
    nms: float = 50.0,
    frgs: float = 50.0,
    egr_ratio: float = 1.0,
    pe: float = 40.0,
    roe: float = 20.0,
    sales_growth: float = 15.0,
    profit_growth: float = 15.0,
    market_cap: float = 25_000.0,
) -> StockUnifiedSnapshot:
    return StockUnifiedSnapshot(
        symbol=symbol,
        sector=sector,
        phase_label=phase,
        momentum_score=momentum_score,
        trend_score=trend_score,
        fundamental_score=fundamental_score,
        growth_visibility=growth_visibility,
        mps=mps,
        nms=nms,
        frgs=frgs,
        egr_ratio=egr_ratio,
        pe=pe,
        roe=roe,
        sales_growth=sales_growth,
        profit_growth=profit_growth,
        market_cap=market_cap,
        snapshot_built_at=datetime.now(timezone.utc),
    )


def _mom(
    symbol: str,
    *,
    classification: str = "Neutral",
    sector: str = "Technology",
    rank: float = 50.0,
) -> StockMomentum:
    return StockMomentum(
        symbol=symbol,
        classification=classification,
        sector=sector,
        momentum_score=rank,
        rank_1m=rank,
        rank_3m=rank,
        rank_6m=rank,
        rank_1y=rank,
        rank_52w=rank,
        rank_ema=rank,
        updated_at=datetime.now(timezone.utc),
    )


def test_router_import() -> None:
    assert similar_stocks_router.router is not None
    paths = {getattr(r, "path", None) for r in similar_stocks_router.router.routes}
    assert any(p and "{symbol}" in p for p in paths)


def test_feature_weights_present() -> None:
    assert "momentum_score" in FEATURE_WEIGHTS
    assert "nms" in FEATURE_WEIGHTS
    assert "market_cap_band" in FEATURE_WEIGHTS
    assert MIN_FEATURE_OVERLAP >= 3


def test_market_cap_band() -> None:
    label, ord_ = _market_cap_band(80_000.0)
    assert label == "large"
    assert ord_ == 3
    label2, ord2 = _market_cap_band(300.0)
    assert label2 == "micro"
    assert ord2 == 0
    assert _market_cap_band(None) == (None, None)


def test_identical_vectors_high_similarity() -> None:
    db = _mem_db()
    try:
        feats = dict(
            sector="Technology",
            phase="Breakout",
            momentum_score=55.0,
            trend_score=5100.0,
            fundamental_score=60.0,
            growth_visibility=45.0,
            mps=48.0,
            nms=52.0,
            frgs=50.0,
            egr_ratio=1.1,
            pe=35.0,
            roe=22.0,
            sales_growth=18.0,
            profit_growth=20.0,
            market_cap=30_000.0,
        )
        for sym in ("AAA", "BBB", "CCC"):
            _add_wl(db, sym)
            db.add(_unified(sym, **feats))
            db.add(_mom(sym, classification="Bullish", sector="Technology", rank=60.0))
        db.commit()

        out = find_similar_stocks(db, "AAA", n=5, scope="watchlist")
        assert out["symbol"] == "AAA"
        assert len(out["peers"]) >= 2
        top = out["peers"][0]
        assert top["similarity"] >= 95.0
        assert "methodology" in out
        assert out["methodology"]["weights"]["momentum_score"] == FEATURE_WEIGHTS["momentum_score"]
        assert out["methodology"]["no_ai"] is True
    finally:
        db.close()


def test_missing_data_sparse_vector() -> None:
    db = _mem_db()
    try:
        _add_wl(db, "SPARSE")
        _add_wl(db, "RICH")
        # Query has almost no features
        db.add(
            StockUnifiedSnapshot(
                symbol="SPARSE",
                pe=20.0,
                snapshot_built_at=datetime.now(timezone.utc),
            )
        )
        db.add(_unified("RICH"))
        db.add(_mom("RICH"))
        db.commit()

        out = find_similar_stocks(db, "SPARSE", n=5, scope="watchlist")
        assert out["symbol"] == "SPARSE"
        assert out["peers"] == []
        assert any("sparse" in g for g in out["data_gaps"])
    finally:
        db.close()


def test_missing_query_symbol_never_raises() -> None:
    db = _mem_db()
    try:
        out = find_similar_stocks(db, "ZZZZNOTEXIST999", n=3, scope="all")
        assert out["symbol"] == "ZZZZNOTEXIST999"
        assert isinstance(out["peers"], list)
        assert isinstance(out["data_gaps"], list)
        assert len(out["data_gaps"]) > 0
    finally:
        db.close()


def test_sector_flag_sector_wide() -> None:
    """Majority of same-sector peers share momentum classification → sector-wide."""
    query = {
        "symbol": "Q",
        "sector": "Tech",
        "classification": "Bullish",
    }
    universe = {
        "Q": query,
        "A": {"symbol": "A", "sector": "Tech", "classification": "Bullish"},
        "B": {"symbol": "B", "sector": "Tech", "classification": "Bullish"},
        "C": {"symbol": "C", "sector": "Tech", "classification": "Neutral"},
        "D": {"symbol": "D", "sector": "Energy", "classification": "Bullish"},
    }
    flag = _signal_scope_flag(query, universe)
    assert flag["same_sector_peer_count"] == 3
    assert flag["same_classification_count"] == 2
    assert flag["share"] is not None
    assert flag["share"] >= SECTOR_WIDE_SHARE
    assert flag["label"] == "sector-wide"


def test_sector_flag_stock_specific() -> None:
    query = {
        "symbol": "Q",
        "sector": "Tech",
        "classification": "Bearish",
    }
    universe = {
        "Q": query,
        "A": {"symbol": "A", "sector": "Tech", "classification": "Bullish"},
        "B": {"symbol": "B", "sector": "Tech", "classification": "Neutral"},
        "C": {"symbol": "C", "sector": "Tech", "classification": "Weak"},
    }
    flag = _signal_scope_flag(query, universe)
    assert flag["same_sector_peer_count"] >= SECTOR_WIDE_MIN_PEERS
    assert flag["label"] == "stock-specific"
    assert flag["share"] is not None
    assert flag["share"] < SECTOR_WIDE_SHARE


def test_weighted_cosine_identical() -> None:
    a = {f: 1.0 for f in FEATURE_WEIGHTS}
    cos, keys = _weighted_cosine(a, a)
    assert cos is not None
    assert abs(cos - 1.0) < 1e-9
    assert len(keys) >= MIN_FEATURE_OVERLAP
    sim = _cosine_to_similarity(1.0, True, True)
    assert sim >= 99.0


def test_end_to_end_differentiated_peers() -> None:
    db = _mem_db()
    try:
        # Query
        _add_wl(db, "FOCUS")
        db.add(
            _unified(
                "FOCUS",
                sector="Chemicals",
                momentum_score=70.0,
                nms=65.0,
                pe=30.0,
                roe=25.0,
            )
        )
        db.add(_mom("FOCUS", classification="Bullish", sector="Chemicals", rank=70.0))

        # Close peer — same sector, similar scores
        _add_wl(db, "NEAR")
        db.add(
            _unified(
                "NEAR",
                sector="Chemicals",
                momentum_score=68.0,
                nms=63.0,
                pe=32.0,
                roe=24.0,
            )
        )
        db.add(_mom("NEAR", classification="Bullish", sector="Chemicals", rank=68.0))

        # Far peer — different sector, different scores
        _add_wl(db, "FAR")
        db.add(
            _unified(
                "FAR",
                sector="Banks",
                phase="Euphoria",
                momentum_score=20.0,
                trend_score=1000.0,
                fundamental_score=20.0,
                growth_visibility=10.0,
                mps=15.0,
                nms=18.0,
                frgs=15.0,
                egr_ratio=0.2,
                pe=8.0,
                roe=5.0,
                sales_growth=-5.0,
                profit_growth=-10.0,
                market_cap=200_000.0,
            )
        )
        db.add(_mom("FAR", classification="Bearish", sector="Banks", rank=10.0))
        db.commit()

        out = find_similar_stocks(db, "FOCUS", n=5, scope="watchlist")
        assert len(out["peers"]) == 2
        assert out["peers"][0]["symbol"] == "NEAR"
        assert out["peers"][0]["similarity"] > out["peers"][1]["similarity"]
        assert out["peers"][0]["same_sector"] is True
        assert isinstance(out["peers"][0]["similar_features"], list)
        assert isinstance(out["peers"][0]["different_features"], list)
        assert out["signal_scope"]["label"] in (
            "sector-wide",
            "stock-specific",
            "unknown",
        )
    finally:
        db.close()
