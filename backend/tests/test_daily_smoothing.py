"""Momentum and institutional scores take one smoothing step per trading session."""

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

from app.services import market_calendar as mc


def test_session_is_the_last_trading_day_outside_market_days_and_before_open() -> None:
    real = mc.holidays
    mc.holidays = lambda refresh=False: {"2026-12-25"}
    try:
        at = lambda d, h: mc.current_session_date(datetime(2026, 12, d, h, 0, tzinfo=mc.IST))
        assert at(24, 12).day == 24
        assert at(24, 8).day == 23   # before the open
        assert at(25, 12).day == 24  # holiday
        assert at(27, 12).day == 24  # Sunday
    finally:
        mc.holidays = real


def test_recalculating_in_the_same_session_starts_from_the_same_base() -> None:
    from app.services.institutional_momentum import _smoothing_base

    base, session = _smoothing_base(SimpleNamespace(signals_json=None, smoothed_score=40.0))
    assert base == 40.0
    again = SimpleNamespace(signals_json=json.dumps({"smoothing": {"session": session, "base": 40.0}}), smoothed_score=46.0)
    assert _smoothing_base(again)[0] == 40.0
    later = SimpleNamespace(signals_json=json.dumps({"smoothing": {"session": "2000-01-03", "base": 40.0}}), smoothed_score=46.0)
    assert _smoothing_base(later)[0] == 46.0
