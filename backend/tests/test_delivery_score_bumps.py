"""momentum._delivery_score label bumps: a stricter label must never score below the looser one it contains."""

from types import SimpleNamespace

from app.services.delivery import _ai_delivery_signal
from app.services.momentum import DELIVERY_LABEL_BUMPS, _delivery_score


def _row(signal, avg=60.0):
    return SimpleNamespace(avg_delivery_1m=avg, ai_delivery_signal=signal)


def test_strong_breakout_is_not_below_accumulation():
    assert _delivery_score(_row("Strong Breakout")) >= _delivery_score(_row("Accumulation"))


def test_bumps_direction_and_unmapped_labels():
    neutral = _delivery_score(_row("Neutral"))
    assert _delivery_score(_row("Strong Breakout")) == neutral + 10.0
    assert _delivery_score(_row("Accumulation")) == neutral + 10.0
    assert _delivery_score(_row("Distribution")) == neutral - 10.0
    assert _delivery_score(_row("Weak Rally")) == neutral  # no evidence either way -> no bump
    assert _delivery_score(_row("Base Formation")) == neutral


def test_bump_is_clamped_and_needs_a_base():
    assert _delivery_score(_row("Strong Breakout", avg=95.0)) == 100.0
    assert _delivery_score(_row("Distribution", avg=20.0)) == 0.0
    assert _delivery_score(_row("Strong Breakout", avg=None)) is None


def test_every_bump_label_can_actually_be_produced():
    """Dead keys (labels delivery.py never emits) once sat in this table unnoticed."""
    emitted = {
        _ai_delivery_signal(price_1m_pct=p, avg_1m=a, trend=t)
        for p in (-10.0, 0.0, 10.0, None)
        for a in (20.0, 60.0, None)
        for t in ("increasing", "decreasing", "stable")
    }
    assert set(DELIVERY_LABEL_BUMPS) <= emitted
