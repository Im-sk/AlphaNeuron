"""Repeated-bounce support (momentum._support_features) — the Downtrend "Multiple bottoms" zone."""
import pandas as pd

from app.services.momentum import _support_features


def _wave(lows, top=110.0, leg=10):
    """Closes that fall to each low and bounce back up to `top` (one V per low)."""
    out = []
    for lo in lows:
        out += [top - (top - lo) * i / leg for i in range(leg)] + [lo + (top - lo) * i / leg for i in range(leg)]
    return pd.Series(out)


def test_three_bounces_at_same_level():
    s = _wave([100.0, 101.0, 99.5, 100.5]).iloc[:-8]   # 4th leg still rising toward the top
    level, touches, pct, age = _support_features(s, float(s.iloc[-1]))
    assert touches >= 3 and abs(level - 100.2) < 1.5 and pct is not None and age is not None


def test_broken_support_is_ignored():
    s = _wave([100.0, 100.5, 88.0, 92.0])     # third low sliced 12 % through the 100 level
    level, touches, _pct, _age = _support_features(s, float(s.iloc[-1]))
    assert level is None or level < 95


def test_short_history_returns_none():
    assert _support_features(pd.Series([100.0] * 20), 100.0) == (None, None, None, None)
