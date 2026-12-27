"""Latest-bar Close fallback when Yahoo returns Close=NaN (market_data._with_fallback_close)."""

from datetime import datetime, timezone

import pandas as pd

from app.services.market_data import _with_fallback_close

D17, D18 = pd.Timestamp("2026-12-17"), pd.Timestamp("2026-12-18")
HIGH = pd.Series([1924.8, 1950.0], index=[D17, D18])
LOW = pd.Series([1870.7, 1905.7], index=[D17, D18])
CLOSE_MISSING_18 = pd.Series([1916.1], index=[D17])
AFTER_CLOSE = datetime(2026, 12, 18, 19, 1)  # 00:31 IST next day (naive UTC, as stored)


def test_fills_latest_bar_from_quote_after_close():
    out = _with_fallback_close(CLOSE_MISSING_18, HIGH, LOW, (1929.4, AFTER_CLOSE))
    assert out[D18] == 1929.4 and out[D17] == 1916.1


def test_tz_aware_quote_time():
    aware = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
    assert D18 in _with_fallback_close(CLOSE_MISSING_18, HIGH, LOW, (1929.4, aware))


def test_no_fill_for_intraday_quote_out_of_range_or_missing():
    intraday = datetime(2026, 12, 18, 6, 0)  # 11:30 IST, mid-session
    assert D18 not in _with_fallback_close(CLOSE_MISSING_18, HIGH, LOW, (1929.4, intraday))
    assert D18 not in _with_fallback_close(CLOSE_MISSING_18, HIGH, LOW, (2100.0, AFTER_CLOSE))
    assert D18 not in _with_fallback_close(CLOSE_MISSING_18, HIGH, LOW, None)
    assert D18 not in _with_fallback_close(CLOSE_MISSING_18, HIGH, LOW, (None, AFTER_CLOSE))


def test_untouched_when_close_present():
    full = pd.Series([1916.1, 1931.0], index=[D17, D18])
    assert _with_fallback_close(full, HIGH, LOW, (1929.4, AFTER_CLOSE))[D18] == 1931.0


def test_price_equal_to_high_with_float_noise():
    high = pd.Series([904.0, 909.549988], index=[D17, D18])
    low = pd.Series([880.0, 890.0], index=[D17, D18])
    close = pd.Series([894.7], index=[D17])
    assert _with_fallback_close(close, high, low, (909.55, AFTER_CLOSE))[D18] == 909.55
