"""Unit tests for index_history_refresh (no pytest — import + test_* call)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional
from unittest.mock import patch

from app.services.index_history_refresh import refresh_nifty_history


class _FakeScalars:
    def __init__(self, rows: list[Any]):
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


class FakeSession:
    def __init__(self, rows: Optional[list[Any]] = None):
        self.rows = list(rows or [])
        self.committed = False
        self.rolled_back = False
        self.added: list[Any] = []

    def scalars(self, stmt: Any) -> _FakeScalars:
        return _FakeScalars(self.rows)

    def add(self, obj: Any) -> None:
        self.added.append(obj)
        self.rows.append(obj)

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True


def _row(range_key: str, tip: date, n: int = 5, close: float = 100.0):
    payload = [
        {"date": (tip - timedelta(days=n - 1 - i)).isoformat(), "close": close + i}
        for i in range(n)
    ]
    return SimpleNamespace(
        symbol="^NSEI",
        range_key=range_key,
        data_json=json.dumps(payload),
        fetched_at=datetime.now(timezone.utc),
    )


def test_refresh_noop_when_tip_current():
    tip = date.today()
    db = FakeSession([_row("1Y", tip), _row("3M", tip)])
    with patch("app.services.index_history_refresh._fetch_missing_daily") as fetch:
        out = refresh_nifty_history(db)
        fetch.assert_not_called()
    assert out["status"] == "ok"
    assert out["rows_added"] == 0
    assert out["latest_bar"] == tip.isoformat()
    assert not db.committed


def test_refresh_merges_missing_bars():
    tip = date.today() - timedelta(days=10)
    db = FakeSession([_row("1Y", tip, n=3, close=200.0)])
    new_pts = [
        {"date": (tip + timedelta(days=i)).isoformat(), "close": 210.0 + i}
        for i in range(0, 11)
    ]
    with patch(
        "app.services.index_history_refresh._fetch_missing_daily",
        return_value=new_pts,
    ):
        out = refresh_nifty_history(db)
    assert out["status"] == "ok"
    assert out["rows_added"] == 10  # tip day overlap not counted as new
    assert out["latest_bar"] == date.today().isoformat()
    assert db.committed
    data = json.loads(db.rows[0].data_json)
    dates = [p["date"] for p in data]
    assert tip.isoformat() in dates
    assert date.today().isoformat() in dates


def test_refresh_never_raises_on_yahoo_failure():
    tip = date.today() - timedelta(days=20)
    db = FakeSession([_row("1Y", tip)])
    with patch(
        "app.services.index_history_refresh._fetch_missing_daily",
        return_value=[],
    ):
        out = refresh_nifty_history(db)
    assert out["status"] == "error"
    assert out["rows_added"] == 0
    assert out.get("error") == "yahoo_returned_no_points"
    assert out["latest_bar"] == tip.isoformat()


def test_refresh_exception_path_returns_error():
    tip = date.today() - timedelta(days=20)
    db = FakeSession([_row("1Y", tip)])

    def boom(*_a, **_k):
        raise RuntimeError("network down")

    with patch("app.services.index_history_refresh._fetch_missing_daily", side_effect=boom):
        out = refresh_nifty_history(db)
    assert out["status"] == "error"
    assert out["rows_added"] == 0
    assert "RuntimeError" in (out.get("error") or "")
    assert db.rolled_back


def test_refresh_idempotent_second_pass():
    tip = date.today() - timedelta(days=5)
    db = FakeSession([_row("1Y", tip, n=2)])
    new_pts = [
        {"date": (tip + timedelta(days=i)).isoformat(), "close": 300.0 + i}
        for i in range(0, 6)
    ]
    with patch(
        "app.services.index_history_refresh._fetch_missing_daily",
        return_value=new_pts,
    ):
        first = refresh_nifty_history(db)
    assert first["rows_added"] == 5
    # Second call: tip is today → noop without fetch
    with patch("app.services.index_history_refresh._fetch_missing_daily") as fetch:
        second = refresh_nifty_history(db)
        fetch.assert_not_called()
    assert second["rows_added"] == 0
    assert second["latest_bar"] == first["latest_bar"]
