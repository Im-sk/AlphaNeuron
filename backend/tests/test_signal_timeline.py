"""Tests for signal timeline + daily delta (in-memory SQLite only)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models import Holding, MomentumScoreHistory, SignalHistory
from app.services.signal_timeline import get_daily_delta, get_signal_timeline
from tests.fixtures_pie import make_account, make_session


def _hist(
    db,
    symbol: str,
    *,
    score: float,
    classification: str,
    when: datetime,
    raw: float | None = None,
) -> MomentumScoreHistory:
    row = MomentumScoreHistory(
        symbol=symbol,
        raw_score=raw if raw is not None else score + 2,
        smoothed_score=score,
        penalty_total=1.0,
        classification=classification,
        created_at=when,
    )
    db.add(row)
    return row


def test_timeline_points_and_flips():
    db = make_session()
    try:
        # Relative to today: get_signal_timeline filters with a rolling cutoff.
        now = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
        _hist(db, "DIXON", score=40.0, classification="Neutral", when=now - timedelta(days=3))
        _hist(db, "DIXON", score=42.0, classification="Neutral", when=now - timedelta(days=2))
        # two intra-day rows — latest wins
        _hist(db, "DIXON", score=50.0, classification="Bullish", when=now - timedelta(days=1, hours=2))
        _hist(db, "DIXON", score=55.0, classification="Bullish", when=now - timedelta(days=1))
        _hist(db, "DIXON", score=60.0, classification="Strong Bullish", when=now)
        db.add(
            SignalHistory(
                symbol="DIXON",
                signal_name="momentum_class",
                signal_value="Strong Bullish",
                explanation="test",
                created_at=now,
            )
        )
        db.commit()

        out = get_signal_timeline(db, "dixON", days=30)
        assert out["symbol"] == "DIXON"
        assert len(out["points"]) == 4
        assert out["points"][-1]["momentum_score"] == 60.0
        assert out["points"][-2]["momentum_score"] == 55.0  # latest that day
        assert len(out["flips"]) == 2
        assert out["flips"][0]["from"] == "Neutral"
        assert out["flips"][0]["to"] == "Bullish"
        assert out["flips"][1]["to"] == "Strong Bullish"
        assert len(out["signal_events"]) == 1
        assert out["meta"]["trend_score_available"] is False
    finally:
        db.close()


def test_timeline_empty_symbol():
    db = make_session()
    try:
        out = get_signal_timeline(db, "NOSYM", days=7)
        assert out["points"] == []
        assert out["flips"] == []
        assert out["meta"]["point_count"] == 0
    finally:
        db.close()


def test_daily_delta_top_movers_and_missing():
    db = make_session()
    try:
        acc = make_account(db)
        db.add(Holding(account_id=acc.id, symbol="MOVE", quantity=10, avg_price=100))
        db.add(Holding(account_id=acc.id, symbol="FLAT", quantity=5, avg_price=50))
        db.add(Holding(account_id=acc.id, symbol="NEW", quantity=1, avg_price=10))

        now = datetime(2026, 9, 30, 18, 0, tzinfo=timezone.utc)
        _hist(db, "MOVE", score=40.0, classification="Weak", when=now - timedelta(days=1))
        _hist(db, "MOVE", score=55.0, classification="Neutral", when=now)  # +15 flip
        _hist(db, "FLAT", score=50.0, classification="Neutral", when=now - timedelta(days=1))
        _hist(db, "FLAT", score=51.0, classification="Neutral", when=now)  # +1 < min_abs
        # NEW has only one day
        _hist(db, "NEW", score=30.0, classification="Bearish", when=now)
        db.commit()

        out = get_daily_delta(db, scope="holdings", min_abs=5.0, limit=50)
        assert out["scope"] == "holdings"
        syms = {i["symbol"] for i in out["items"]}
        assert "MOVE" in syms
        assert "FLAT" not in syms
        move = next(i for i in out["items"] if i["symbol"] == "MOVE")
        assert move["delta"] == 15.0
        assert move["flipped"] is True
        assert move["classification_before"] == "Weak"
        assert move["classification_after"] == "Neutral"
        assert "NEW" in out["symbols_without_history"]
    finally:
        db.close()


def test_daily_delta_includes_flip_below_min_abs():
    db = make_session()
    try:
        acc = make_account(db)
        db.add(Holding(account_id=acc.id, symbol="FLIP", quantity=1, avg_price=10))
        now = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)
        _hist(db, "FLIP", score=49.0, classification="Neutral", when=now - timedelta(days=1))
        _hist(db, "FLIP", score=51.0, classification="Bullish", when=now)  # delta 2, but flip
        db.commit()

        out = get_daily_delta(db, scope="holdings", min_abs=5.0, limit=10)
        assert len(out["items"]) == 1
        assert out["items"][0]["flipped"] is True
        assert out["items"][0]["delta"] == 2.0
    finally:
        db.close()


def test_daily_delta_all_scope_empty_universe():
    db = make_session()
    try:
        out = get_daily_delta(db, scope="all", min_abs=5.0, limit=10)
        assert out["items"] == []
        assert out["meta"]["symbols_requested"] == 0
    finally:
        db.close()


def test_router_importable():
    from app.routers.signal_timeline import router

    paths = {getattr(r, "path", None) for r in router.routes}
    assert "/api/signal-timeline/daily-delta" in paths or any(
        "daily-delta" in (getattr(r, "path", "") or "") for r in router.routes
    )
    assert any("{symbol}" in (getattr(r, "path", "") or "") for r in router.routes)
