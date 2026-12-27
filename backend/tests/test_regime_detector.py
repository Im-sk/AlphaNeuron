"""Unit tests for regime_detector (no pytest — run via import + test_* call)."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional

from app.services.regime_detector import (
    ALIAS,
    STALE_AFTER_DAYS,
    STALE_CONFIDENCE_FLOOR,
    STALE_GAP_AFTER_DAYS,
    STALE_PENALTY_PER_BLOCK,
    TILT_BY_REGIME,
    _drawdown_from_high,
    _nifty_signals,
    _pct_return,
    _sma,
    _staleness_penalty,
    _vote_compare,
    detect_regime,
)


class _FakeScalars:
    def __init__(self, rows: list[Any]):
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


class FakeSession:
    """Minimal Session stand-in keyed off SQLAlchemy statement table names."""

    def __init__(
        self,
        *,
        history_rows: Optional[list[Any]] = None,
        momentum_rows: Optional[list[Any]] = None,
        mmi_row: Any = None,
        index_cache: Any = None,
    ):
        self.history_rows = history_rows if history_rows is not None else []
        self.momentum = momentum_rows if momentum_rows is not None else []
        self.mmi_row = mmi_row
        self.index_cache = index_cache

    def scalars(self, stmt: Any) -> _FakeScalars:
        blob = str(stmt).lower()
        if "index_history_cache" in blob:
            return _FakeScalars(self.history_rows)
        if "stock_momentum" in blob:
            return _FakeScalars(self.momentum)
        return _FakeScalars([])

    def scalar(self, stmt: Any) -> Any:
        blob = str(stmt).lower()
        if "mmi_cache" in blob:
            return self.mmi_row
        if "index_cache" in blob and "index_history_cache" not in blob:
            return self.index_cache
        return None


def _hist_payload(closes: list[float], tip: date) -> list[dict]:
    """Build ascending history ending on ``tip`` (one calendar day per bar)."""
    start = tip - timedelta(days=len(closes) - 1)
    return [
        {"date": (start + timedelta(days=i)).isoformat(), "close": c}
        for i, c in enumerate(closes)
    ]


def test_sma_and_returns():
    closes = list(range(1, 101))
    assert _sma(closes, 50) == sum(closes[-50:]) / 50
    assert _sma(closes, 200) is None
    assert _pct_return([100.0, 110.0], 1) == 0.1
    assert _pct_return([100.0], 21) is None


def test_drawdown_and_vote():
    closes = [100.0] * 10 + [90.0]
    dd = _drawdown_from_high(closes, 252)
    assert dd is not None and abs(dd - (-0.1)) < 1e-9
    assert _vote_compare(0.03, bull_gt=0.02, bear_lt=-0.02) == 1
    assert _vote_compare(-0.03, bull_gt=0.02, bear_lt=-0.02) == -1
    assert _vote_compare(0.0, bull_gt=0.02, bear_lt=-0.02) == 0
    assert _vote_compare(None, bull_gt=0.02, bear_lt=-0.02) is None


def test_staleness_penalty_steps():
    assert _staleness_penalty(0) == 0.0
    assert _staleness_penalty(STALE_AFTER_DAYS) == 0.0
    assert _staleness_penalty(STALE_AFTER_DAYS + 1) == STALE_PENALTY_PER_BLOCK
    assert _staleness_penalty(STALE_AFTER_DAYS + 3) == STALE_PENALTY_PER_BLOCK
    assert _staleness_penalty(STALE_AFTER_DAYS + 4) == 2 * STALE_PENALTY_PER_BLOCK
    age = 30
    expect = STALE_PENALTY_PER_BLOCK * math.ceil((age - STALE_AFTER_DAYS) / STALE_AFTER_DAYS)
    assert _staleness_penalty(age) == expect


def test_nifty_bull_votes():
    base = [100.0 + i * 0.5 for i in range(260)]
    sig, gaps, votes = _nifty_signals(base)
    assert not gaps
    assert sum(votes) >= 3
    assert sig["price_vs_50dma"]["vote"] == 1
    assert sig["price_vs_200dma"]["vote"] == 1


def test_nifty_bear_votes():
    base = [200.0 - i * 0.4 for i in range(260)]
    sig, gaps, votes = _nifty_signals(base)
    assert not gaps
    assert sum(votes) <= -3
    assert sig["price_vs_50dma"]["vote"] == -1
    assert sig["drawdown_from_52w_high"]["vote"] == -1


def test_detect_regime_missing_nifty_blocker():
    db = FakeSession(history_rows=[], momentum_rows=[], mmi_row=None)
    out = detect_regime(db)  # type: ignore[arg-type]
    assert out["regime"] in ("Risk-On", "Neutral", "Risk-Off")
    assert (
        "nifty_history_unavailable" in out["blockers"]
        or "nifty_index_history_missing" in out["data_gaps"]
    )
    assert out["confidence"] < 1.0
    assert out["basket_weight_tilt"]["equity_multiplier"] in (0.85, 1.0, 1.10)
    assert "rules" in out and "signals" in out
    assert "staleness" in out["rules"]
    assert out["regime_alias"] == ALIAS[out["regime"]]
    assert out["meta"]["advisory_only"] is True
    assert out["meta"]["stale"] is False
    assert out["meta"]["nifty_age_days"] is None


def test_detect_regime_with_synthetic_history():
    closes = [100.0 + i * 0.3 for i in range(260)]
    tip = date.today()
    hist = [
        SimpleNamespace(
            symbol="^NSEI",
            range_key="1Y",
            data_json=json.dumps(_hist_payload(closes, tip)),
            fetched_at=None,
        )
    ]
    moms = [
        SimpleNamespace(ema_alignment=1.0, return_1m=0.05, rank_52w=80.0),
        SimpleNamespace(ema_alignment=0.7, return_1m=0.02, rank_52w=75.0),
        SimpleNamespace(ema_alignment=0.3, return_1m=-0.01, rank_52w=40.0),
    ]
    mmi = SimpleNamespace(value=75.0, zone="Extreme Greed", fetched_at=None)
    db = FakeSession(history_rows=hist, momentum_rows=moms, mmi_row=mmi)
    out = detect_regime(db)  # type: ignore[arg-type]
    assert out["regime"] == "Risk-On"
    assert out["regime_alias"] == "Bull"
    assert out["basket_weight_tilt"] == TILT_BY_REGIME["Risk-On"]
    assert out["vote_sum"] >= 2
    assert "nifty_history_unavailable" not in out["blockers"]
    assert out["meta"]["nifty_age_days"] == 0
    assert out["meta"]["stale"] is False
    assert out["confidence"] == 1.0


def test_detect_regime_stale_history_penalises_confidence():
    closes = [100.0 + i * 0.3 for i in range(260)]
    tip = date.today() - timedelta(days=28)
    hist = [
        SimpleNamespace(
            symbol="^NSEI",
            range_key="1Y",
            data_json=json.dumps(_hist_payload(closes, tip)),
            fetched_at=None,
        )
    ]
    # Live tip must NOT mask history staleness.
    live = SimpleNamespace(last_price=25000.0, fetched_at=datetime.now(timezone.utc))
    moms = [
        SimpleNamespace(ema_alignment=1.0, return_1m=0.05, rank_52w=80.0),
        SimpleNamespace(ema_alignment=0.8, return_1m=0.02, rank_52w=75.0),
    ]
    mmi = SimpleNamespace(value=75.0, zone="Extreme Greed", fetched_at=None)
    db = FakeSession(history_rows=hist, momentum_rows=moms, mmi_row=mmi, index_cache=live)
    out = detect_regime(db)  # type: ignore[arg-type]
    age = 28
    assert out["meta"]["nifty_age_days"] == age
    assert out["meta"]["stale"] is True
    assert f"nifty_history_stale_{age}d" in out["data_gaps"]
    assert age > STALE_GAP_AFTER_DAYS
    # Full signals → base 1.0, then staleness penalty floored at 0.2
    expected = max(STALE_CONFIDENCE_FLOOR, 1.0 - _staleness_penalty(age))
    assert out["confidence"] == round(expected, 3)
    assert out["confidence"] < 1.0
    assert "staleness" in out["rules"]


def test_tilt_table_complete():
    for k in ("Risk-On", "Neutral", "Risk-Off"):
        t = TILT_BY_REGIME[k]
        assert "aggressive_basket_tilt_pct" in t
        assert "defensive_basket_tilt_pct" in t
        assert "equity_multiplier" in t
