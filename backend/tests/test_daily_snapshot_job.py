"""16:00 snapshot job must still write holdings snapshots when the Kite sync step blows up."""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

from sqlalchemy import select

from app.models import HoldingsSnapshotDaily
from app.services import snapshot_job as sj
from tests.fixtures_pie import make_account, make_holding, make_session


class _NoClose:
    """Wrap the test session so the job's `with SessionLocal() as db` doesn't close it."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self.db

    def __exit__(self, *exc):
        return False


def test_snapshot_written_even_if_kite_sync_raises():
    db = make_session()
    acc = make_account(db)
    make_holding(db, acc.id, "AAA", quantity=10, avg_price=100, last_price=120, close_price=110)
    db.commit()

    def boom():
        raise ConnectionError("kite down")

    with patch.object(sj, "SessionLocal", lambda: _NoClose(db)), \
         patch.object(sj, "run_eod_kite_sync", boom), \
         patch.object(sj, "write_nav_snapshots_for_today", lambda: 0), \
         patch.object(sj, "reconcile_missed_eod", lambda: {}), \
         patch("threading.Thread.start", lambda self: None):
        result = sj.write_snapshots_for_today()

    assert result is not None and result["snapshots_written"] == 1
    assert "error" in result["kite_sync"]
    rows = db.scalars(select(HoldingsSnapshotDaily).where(HoldingsSnapshotDaily.snapshot_date == date.today())).all()
    assert [(r.symbol, r.quantity, r.avg_price) for r in rows] == [("AAA", 10.0, 100.0)]
