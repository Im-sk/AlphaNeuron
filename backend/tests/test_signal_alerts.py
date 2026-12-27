"""Lane F2 — signal change alerts (in-memory SQLite only)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
import app.models_alerts  # noqa: F401
import app.models_decisions  # noqa: F401
from app.db import Base
from app.models import (
    MomentumScoreHistory,
    StateTransition,
    StockMetricChange,
    StockMomentum,
)
from app.models_alerts import SignalAlert
from app.services.signal_alerts import (
    MOMENTUM_CROSS_LEVELS,
    SCORE_JUMP_MOMENTUM,
    ensure_table,
    list_alerts,
    mark_read,
    scan_for_alerts,
    unread_count,
)


def _session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)()


def test_base_metadata_contains_signal_alerts():
    assert "signal_alerts" in Base.metadata.tables


def test_ensure_table_standalone():
    from sqlalchemy import inspect as sa_inspect

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    # Intentionally do NOT create_all — ensure_table must create SignalAlert alone.
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    db = SessionLocal()
    ensure_table(db)
    assert "signal_alerts" in sa_inspect(engine).get_table_names()
    db.close()


def test_momentum_cross_alert_but_score_jump_is_suppressed():
    db = _session()
    now = datetime.now(timezone.utc)
    db.add(
        StockMomentum(
            symbol="ACME",
            momentum_score=72.0,
            previous_score=60.0,  # crosses 65
            classification="Bullish",
            updated_at=now,
        )
    )
    db.commit()
    result = scan_for_alerts(db, since_hours=24)
    assert result["errors"] == 0
    assert result["created"] >= 1
    types = {a["alert_type"] for a in list_alerts(db)}
    assert "momentum_cross" in types
    # A 12 pt move also exceeds SCORE_JUMP_MOMENTUM, but score_jump is noisy chatter and is deliberately
    # not surfaced (IMPORTANT_ALERT_TYPES) - only the actionable momentum_cross is.
    assert abs(72.0 - 60.0) >= SCORE_JUMP_MOMENTUM
    assert "score_jump" not in types
    db.close()


def test_classification_flip_from_history():
    db = _session()
    now = datetime.now(timezone.utc)
    db.add(
        MomentumScoreHistory(
            symbol="FLIPCO",
            smoothed_score=48.0,
            classification="Weak",
            created_at=now - timedelta(hours=2),
        )
    )
    db.add(
        MomentumScoreHistory(
            symbol="FLIPCO",
            smoothed_score=55.0,
            classification="Neutral",
            created_at=now,
        )
    )
    db.commit()
    result = scan_for_alerts(db, since_hours=24)
    assert result["created"] >= 1
    flips = [a for a in list_alerts(db) if a["alert_type"] == "classification_flip"]
    assert len(flips) == 1
    assert "Weak" in flips[0]["title"] and "Neutral" in flips[0]["title"]
    db.close()


def test_phase_flip_and_score_jump_from_metric_changes_are_suppressed():
    db = _session()
    now = datetime.now(timezone.utc)
    changes = {
        "phase_label": {"before": "Momentum", "after": "Euphoric", "delta": None},
        "nms": {"before": 50.0, "after": 62.0, "delta": 12.0},
    }
    db.add(
        StockMetricChange(
            symbol="PHASECO",
            change_date=date.today(),
            changes_json=json.dumps(changes),
            headline="Phase Momentum→Euphoric",
            created_at=now,
        )
    )
    db.commit()
    result = scan_for_alerts(db, since_hours=24)
    # Phase flips and NMS score jumps are not in IMPORTANT_ALERT_TYPES, so nothing is raised.
    assert result["errors"] == 0
    assert result["created"] == 0
    types = {a["alert_type"] for a in list_alerts(db)}
    assert "phase_flip" not in types
    assert "score_jump" not in types
    db.close()


def test_state_transition_alert():
    db = _session()
    now = datetime.now(timezone.utc)
    db.add(
        StateTransition(
            account_scope="all",
            symbol="EXITCO",
            transition_date=date.today(),
            from_state="HOLD",
            to_state="EXIT WATCH",
            created_at=now,
        )
    )
    db.commit()
    result = scan_for_alerts(db, since_hours=24)
    assert result["created"] >= 1
    items = [a for a in list_alerts(db) if a["alert_type"] == "state_transition"]
    assert len(items) == 1
    assert items[0]["severity"] == "high"
    db.close()


def test_old_state_transitions_skipped_on_first_scan():
    """Backfilled / historical transition_date must not alert even if created_at is fresh.

    First scan (empty signal_alerts) still respects since_hours via transition_date.
    """
    db = _session()
    now = datetime.now(timezone.utc)
    old_day = date.today() - timedelta(days=30)
    db.add(
        StateTransition(
            account_scope="all",
            symbol="OLDCO",
            transition_date=old_day,
            from_state="HOLD",
            to_state="EXIT WATCH",
            created_at=now,  # backfill stamp — must be ignored
        )
    )
    db.add(
        StateTransition(
            account_scope="all",
            symbol="NEWCO",
            transition_date=date.today(),
            from_state="HOLD",
            to_state="CORE HOLD",
            created_at=now,
        )
    )
    db.commit()
    assert unread_count(db) == 0  # first-ever scan
    result = scan_for_alerts(db, since_hours=24)
    assert result["errors"] == 0
    items = [a for a in list_alerts(db) if a["alert_type"] == "state_transition"]
    symbols = {a["symbol"] for a in items}
    assert "OLDCO" not in symbols
    assert "NEWCO" in symbols
    assert result["created"] >= 1
    db.close()


def test_dedupe_and_dry_run():
    db = _session()
    now = datetime.now(timezone.utc)
    db.add(
        StockMomentum(
            symbol="DEDUP",
            momentum_score=40.0,
            previous_score=30.0,  # crosses 35
            classification="Weak",
            updated_at=now,
        )
    )
    db.commit()
    dry = scan_for_alerts(db, since_hours=24, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["would_create"] >= 1
    assert unread_count(db) == 0  # nothing written

    first = scan_for_alerts(db, since_hours=24, dry_run=False)
    second = scan_for_alerts(db, since_hours=24, dry_run=False)
    assert first["created"] >= 1
    assert second["created"] == 0
    assert second["skipped"] >= 1
    db.close()


def test_mark_read_and_unread_count():
    db = _session()
    now = datetime.now(timezone.utc)
    db.add(
        SignalAlert(
            symbol="README",
            alert_type="momentum_cross",
            severity="warn",
            title="README test",
            detail_json="{}",
            dedupe_key="README|momentum_cross|2099-01-01",
            created_at=now,
        )
    )
    db.commit()
    assert unread_count(db) == 1
    unread = list_alerts(db, unread_only=True)
    assert len(unread) == 1
    mark_read(db, [unread[0]["id"]])
    assert unread_count(db) == 0
    assert list_alerts(db, unread_only=True) == []
    db.close()


def test_thresholds_documented():
    assert MOMENTUM_CROSS_LEVELS == (35.0, 50.0, 65.0, 80.0, 90.0)
    assert SCORE_JUMP_MOMENTUM == 8.0


def test_scan_never_raises_on_empty():
    db = _session()
    result = scan_for_alerts(db, since_hours=24)
    assert result["created"] == 0
    assert result.get("errors", 0) == 0
    db.close()
