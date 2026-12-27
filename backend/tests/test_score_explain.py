"""Score explainability unit tests (no pytest — run via python -c import).

Run:
  cd backend && .venv/bin/python -c "import tests.test_score_explain as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

from app.services.score_explain import (
    SCORE_TYPES,
    _freshness_from_days,
    _pillar_row,
    _what_changed_from_groups,
    explain_all_scores,
    explain_score,
)
from app.services.growth_pillars import MPS_WEIGHTS, GROWTH_VISIBILITY_WEIGHTS


def test_score_types_complete() -> None:
    assert "growth_visibility" in SCORE_TYPES
    assert "mps" in SCORE_TYPES
    assert "nms" in SCORE_TYPES
    assert "conviction" in SCORE_TYPES
    assert "capital_allocation" in SCORE_TYPES
    assert "fundamental_score" in SCORE_TYPES
    assert "momentum_score" in SCORE_TYPES
    assert len(SCORE_TYPES) == 7


def test_pillar_row_weighted_points() -> None:
    # group 0–100 = 92 → 23/25 for growth_runway
    row = _pillar_row("growth_runway", 92.0, 25)
    assert row["name"] == "Growth runway"
    assert row["score"] == 23.0
    assert row["max"] == 25


def test_freshness_bands() -> None:
    assert _freshness_from_days(0)[0] == "fresh"
    assert _freshness_from_days(3)[0] == "fresh"
    assert _freshness_from_days(7)[0] == "aging"
    assert _freshness_from_days(30)[0] == "stale"
    assert _freshness_from_days(None)[0] == "stale"


def test_what_changed_net() -> None:
    cur = {
        "growth_runway": 92.0,  # 23/25
        "earnings_scalability": 90.0,  # 18/20
        "capacity": 60.0,
    }
    prior = {
        "growth_runway": 68.0,  # 17/25 → +6
        "earnings_scalability": 70.0,  # 14/20 → +4
        "capacity": 40.0,
    }
    # Use MPS weights for runway/scalability; capacity not in MPS — skip via weights filter
    weights = {"growth_runway": 25, "earnings_scalability": 20}
    wc = _what_changed_from_groups(
        cur,
        prior,
        since_date=date(2026, 8, 12),
        prior_score=80.0,
        weights=weights,
        min_abs=0.1,
    )
    assert wc is not None
    assert wc["prior_score"] == 80.0
    assert wc["since_date"] == "2026-08-12"
    labels = {i["label"]: i["delta"] for i in wc["items"]}
    assert labels["Growth runway"] == 6.0
    assert labels["Earnings scalability"] == 4.0
    assert wc["net"] == 10.0


def test_explain_unknown_type_never_raises() -> None:
    db = MagicMock()
    out = explain_score(db, "RELIANCE", "not_a_real_score")
    assert out["score"] is None
    assert any("unknown_score_type" in g for g in out["data_gaps"])


def test_explain_missing_symbol_never_raises() -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        out = explain_score(db, "ZZZZNOTEXIST999", "mps")
    assert out["symbol"] == "ZZZZNOTEXIST999"
    assert out["score_type"] == "mps"
    assert "confidence" in out
    assert "freshness" in out
    assert isinstance(out["pillars"], list)
    assert isinstance(out["data_gaps"], list)


def test_explain_all_shape() -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        out = explain_all_scores(db, "ZZZZNOTEXIST999")
    assert out["symbol"] == "ZZZZNOTEXIST999"
    assert "scores" in out
    assert set(out["scores"].keys()) == set(SCORE_TYPES)


def test_explain_real_holding_has_pillars() -> None:
    """Pick a symbol that has unified GV/MPS in the local DB (if any)."""
    from app.db import SessionLocal
    from app.models import StockUnifiedSnapshot
    from sqlalchemy import select

    with SessionLocal() as db:
        row = db.scalars(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.mps.isnot(None)).limit(1)
        ).first()
        if row is None:
            return  # empty DB — skip soft
        out = explain_score(db, row.symbol, "mps")
    assert out["score"] is not None
    assert out["confidence"]["level"] in ("High", "Medium", "Low")
    assert out["freshness"]["status"] in ("fresh", "aging", "stale")
    # Prefer live pillar breakdown when fundamentals exist
    if out["pillars"]:
        assert all("name" in p and "max" in p for p in out["pillars"])
        assert len(out["pillars"]) == len(MPS_WEIGHTS)


def test_gv_weights_align() -> None:
    assert sum(GROWTH_VISIBILITY_WEIGHTS.values()) == 100
    assert sum(MPS_WEIGHTS.values()) == 100


def test_router_importable() -> None:
    from app.routers import explain as explain_router_mod

    assert explain_router_mod.router.prefix == "/api/explain"
