"""Central PIE scoring / decision / portfolio constraint configuration (§37–§40).

Defaults mirror current hardcoded values in growth_pillars.py and
portfolio_optimizer.py so behaviour is unchanged until callers migrate to
get_config(). Optional override via backend/data/pie_config.json:

  - missing file → defaults
  - invalid file → defaults + warning (never raises)
  - get_config() cached with mtime-based reload
"""

from __future__ import annotations

import json
from datetime import date
import logging
from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Mapping, Optional

logger = logging.getLogger(__name__)

_CONFIG_FILE = Path(__file__).resolve().parents[2] / "data" / "pie_config.json"

_cache: Optional["PieConfig"] = None
_cache_mtime: Optional[float] = None
_cache_source: str = "defaults"  # "defaults" | "file" | "defaults_invalid_file"


# ── Defaults = CURRENT hardcoded values ───────────────────────────────────────


@dataclass
class PieConfig:
    """Typed portfolio-intelligence configuration."""

    # §37 portfolio constraints (concentrated 5–10 stock book default)
    target_holdings: int = 10
    max_position_pct: float = 20.0
    min_position_pct: float = 5.0

    # Tiered capital pools (portfolio_optimizer.py §15) — % of portfolio
    tier1_pool_pct: float = 40.0
    tier2_pool_pct: float = 35.0
    tier3_pool_pct: float = 25.0

    # Position range half-width around tier center (±pct points)
    range_half_width_pct: float = 1.0
    # Extra upside room for high-conviction names (still capped by max_position_pct)
    high_conviction_extra_pct: float = 0.5
    high_conviction_mps: float = 75.0
    high_conviction_score: float = 70.0

    # Pillar / display default for missing manual scores
    default_manual_score: float = 5.0

    # Legacy multibagger pillar weights (sum 100)
    legacy_multibagger_weights: dict[str, int] = field(
        default_factory=lambda: {
            "revenue_scalability": 12,
            "earnings_visibility": 12,
            "margin_expansion": 10,
            "institutional_conviction": 8,
            "valuation_comfort": 10,
            "mgmt_execution": 12,
            "order_book": 8,
            "capex": 8,
            "moat": 12,
            "industry_tailwind": 8,
        }
    )

    # NMS-MB pillar weights (sum 100)
    nms_mb_weights: dict[str, int] = field(
        default_factory=lambda: {
            "earnings_visibility": 18,
            "revenue_scalability": 15,
            "order_book": 12,
            "mgmt_execution": 10,
            "industry_tailwind": 10,
            "capex": 10,
            "margin_expansion": 8,
            "institutional_conviction": 7,
            "valuation_comfort": 5,
            "promoter_quality": 5,
        }
    )

    # Growth Visibility group weights (sum 100)
    growth_visibility_weights: dict[str, int] = field(
        default_factory=lambda: {
            "revenue_earnings": 20,
            "industry_tam": 15,
            "capacity": 15,
            "order_book_visibility": 15,
            "new_products": 10,
            "customer_export": 10,
            "mgmt_execution": 10,
            "competitive_advantage": 5,
        }
    )

    # MPS group weights (sum 100)
    mps_weights: dict[str, int] = field(
        default_factory=lambda: {
            "growth_runway": 25,
            "earnings_scalability": 20,
            "future_revenue_visibility": 20,
            "competitive_advantage": 15,
            "balance_sheet": 10,
            "valuation_vs_growth": 10,
        }
    )

    # Conviction composite weights (sum 1.0)
    conviction_w_biz_quality: float = 0.25
    conviction_w_growth_visibility: float = 0.25
    conviction_w_mps: float = 0.20
    conviction_w_valuation: float = 0.10
    conviction_w_execution: float = 0.10
    conviction_w_market_validation: float = 0.05
    conviction_w_market_engine: float = 0.05

    # Thesis health composite weights (sum 1.0)
    thesis_w_conviction: float = 0.30
    thesis_w_growth_visibility: float = 0.25
    thesis_w_mps: float = 0.20
    thesis_w_balance_sheet: float = 0.10
    thesis_w_market_validation: float = 0.15

    # Thesis health label thresholds
    thesis_label_strong: float = 72.0
    thesis_label_stable: float = 57.0
    thesis_label_weakening: float = 42.0

    # Capital allocation score weights (sum 1.0 before penalty)
    alloc_w_conviction: float = 0.25
    alloc_w_growth_visibility: float = 0.20
    alloc_w_mps: float = 0.20
    alloc_w_thesis_health: float = 0.15
    alloc_w_gap: float = 0.15
    alloc_w_valuation: float = 0.05

    # Overweight penalties
    overweight_mult_soft: float = 1.5
    overweight_mult_hard: float = 2.0
    overweight_penalty_soft: float = 10.0
    overweight_penalty_hard: float = 20.0
    valuation_boost_scale: float = 3.0

    # Decision matrix — strong ACCUMULATE gate
    accumulate_mps: float = 75.0
    accumulate_growth_visibility: float = 70.0
    accumulate_gap_pct: float = 1.0
    # ACCUMULATE hard gates (strict AND score paths) — PROVISIONAL, to be
    # calibrated by forward returns. growth_visibility / mps are 0–100.
    accumulate_min_gv: float = 60.0
    accumulate_min_mps: float = 60.0
    # ACCUMULATE / CORE HOLD need at least this weighted share (0–1) of observed
    # (real, non-default) pillar channels in BOTH growth visibility and MPS;
    # below it the recommendation is capped at HOLD ("low coverage").
    # Default 0.20 (user decision 2026-10-01): GV coverage is ~20% from automatic data alone;
    # raise toward 0.5 as manual research inputs (order book, capex, moat...) are filled in.
    min_coverage_for_accumulate: float = 0.2
    # Core hold gate
    core_hold_mps: float = 72.0
    # Score-based ACCUMULATE / HOLD floors
    accumulate_gap_score_pct: float = 0.5
    hold_score_floor: float = 48.0
    # Market signal adjustments
    market_boost: float = 5.0
    market_engine_threshold_shift: float = 5.0

    # Per-tier decision thresholds (allocation_tier 1/2/3)
    tier_accumulate_thesis: dict[int, float] = field(
        default_factory=lambda: {1: 60.0, 2: 70.0, 3: 75.0}
    )
    tier_consolidate_thesis: dict[int, float] = field(
        default_factory=lambda: {1: 38.0, 2: 48.0, 3: 55.0}
    )
    tier_exit_threshold: dict[int, float] = field(
        default_factory=lambda: {1: 38.0, 2: 45.0, 3: 50.0}
    )
    # ADVISORY / ranking display only (user decision 2026-10-01): the allocation-score
    # floor is NO LONGER an ACCUMULATE gate. A holding that passes the hard gates is
    # ACCUMULATE even below this value; the reasons list just notes it. The allocation
    # score still ranks eligible names ('Next Rs.1' queue).
    tier_score_accumulate: dict[int, float] = field(
        default_factory=lambda: {1: 55.0, 2: 62.0, 3: 65.0}
    )

    # ACCUMULATE vetoes (applied after gates, before the promotion clamp): each caps
    # an otherwise-ACCUMULATE holding at HOLD with a reason. Vetoes never upgrade.
    # (i) exit_logic state is 'Watch' or 'Approaching Exit'
    veto_on_exit_state: bool = True
    # (ii) exit_logic governance_concern signal (promoter selling / pledge) triggered
    veto_on_governance: bool = True
    # (iii) market validation 'Diverging' AND drawdown from 52w high > veto_drawdown_pct
    veto_on_divergence_drawdown: bool = True
    veto_drawdown_pct: float = 20.0

    # Lite capital allocation (compute_capital_allocation_lite)
    lite_w_growth_visibility: float = 0.45
    lite_w_mps: float = 0.35
    lite_w_opportunity: float = 0.20
    lite_accumulate_score: float = 75.0
    lite_hold_score: float = 60.0
    lite_accumulate_gap_pct: float = 1.0

    # NMS-MB letter tiers (tier_from_score)
    tier_a_min: float = 90.0
    tier_b_min: float = 80.0
    tier_c_min: float = 70.0

    # Position-range action mapping thresholds
    reduce_overweight_mult: float = 2.0  # current > high * this → REDUCE
    trim_gap_pct: float = 0.5  # current > high by this → TRIM

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Version tag stamped on every recommendation_log row and holding track-record signal (bump when scoring logic changes).
#   k3_v2 (2026-12-25): earnings-misses exit signal now fed, Strong Breakout delivery bump, config-driven position limits.
SCORE_VERSION = "k3_v2"

# Dates on which the Growth Visibility definition/calibration changed: GV (and the allocation score built on it)
# before such a date is NOT comparable with values on/after it. Append the first score_date of the new logic.
#   2026-08-20  scoring recalibration (GV -25..-30 on several names)
#   2026-10-01  Screener growth/units fix + D/E normalisation (GV +13 mean)
SCORE_RECALIBRATION_BOUNDARIES: list[date] = [date(2026, 8, 20), date(2026, 10, 1)]
# ACCUMULATE with min(GV, MPS) coverage below this carries an 'automatic data only' note.
COVERAGE_NOTE_BELOW = 0.5


def default_config() -> PieConfig:
    return PieConfig()


def validate_config(cfg: PieConfig) -> list[str]:
    """Return list of validation problems (empty = ok). Never raises."""
    problems: list[str] = []
    if cfg.target_holdings < 1 or cfg.target_holdings > 200:
        problems.append(f"target_holdings={cfg.target_holdings} out of 1–200")
    if cfg.max_position_pct <= 0 or cfg.max_position_pct > 100:
        problems.append(f"max_position_pct={cfg.max_position_pct} invalid")
    if cfg.min_position_pct < 0 or cfg.min_position_pct >= cfg.max_position_pct:
        problems.append(
            f"min_position_pct={cfg.min_position_pct} must be < max_position_pct={cfg.max_position_pct}"
        )
    pool = cfg.tier1_pool_pct + cfg.tier2_pool_pct + cfg.tier3_pool_pct
    if abs(pool - 100.0) > 0.5:
        problems.append(f"tier pools sum to {pool}, expected ~100")
    if cfg.range_half_width_pct < 0:
        problems.append("range_half_width_pct must be >= 0")

    for name, weights in (
        ("legacy_multibagger_weights", cfg.legacy_multibagger_weights),
        ("nms_mb_weights", cfg.nms_mb_weights),
        ("growth_visibility_weights", cfg.growth_visibility_weights),
        ("mps_weights", cfg.mps_weights),
    ):
        if not weights:
            problems.append(f"{name} empty")
            continue
        s = sum(int(v) for v in weights.values())
        if abs(s - 100) > 1:
            problems.append(f"{name} sum={s}, expected ~100")

    conv = (
        cfg.conviction_w_biz_quality
        + cfg.conviction_w_growth_visibility
        + cfg.conviction_w_mps
        + cfg.conviction_w_valuation
        + cfg.conviction_w_execution
        + cfg.conviction_w_market_validation
        + cfg.conviction_w_market_engine
    )
    if abs(conv - 1.0) > 0.02:
        problems.append(f"conviction weights sum={conv}, expected ~1.0")

    thesis = (
        cfg.thesis_w_conviction
        + cfg.thesis_w_growth_visibility
        + cfg.thesis_w_mps
        + cfg.thesis_w_balance_sheet
        + cfg.thesis_w_market_validation
    )
    if abs(thesis - 1.0) > 0.02:
        problems.append(f"thesis weights sum={thesis}, expected ~1.0")

    alloc = (
        cfg.alloc_w_conviction
        + cfg.alloc_w_growth_visibility
        + cfg.alloc_w_mps
        + cfg.alloc_w_thesis_health
        + cfg.alloc_w_gap
        + cfg.alloc_w_valuation
    )
    if abs(alloc - 1.0) > 0.02:
        problems.append(f"alloc weights sum={alloc}, expected ~1.0")

    for label, mapping in (
        ("tier_accumulate_thesis", cfg.tier_accumulate_thesis),
        ("tier_consolidate_thesis", cfg.tier_consolidate_thesis),
        ("tier_exit_threshold", cfg.tier_exit_threshold),
        ("tier_score_accumulate", cfg.tier_score_accumulate),
    ):
        for t in (1, 2, 3):
            if t not in mapping and str(t) not in mapping:
                problems.append(f"{label} missing tier {t}")

    return problems


def _coerce_tier_map(raw: Any, fallback: Mapping[int, float]) -> dict[int, float]:
    out = {int(k): float(v) for k, v in fallback.items()}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        try:
            out[int(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return out


def _coerce_int_weights(raw: Any, fallback: Mapping[str, int]) -> dict[str, int]:
    if not isinstance(raw, dict):
        return dict(fallback)
    out: dict[str, int] = {}
    for k, v in raw.items():
        try:
            out[str(k)] = int(v)
        except (TypeError, ValueError):
            continue
    return out if out else dict(fallback)


def _merge_from_dict(base: PieConfig, data: Mapping[str, Any]) -> PieConfig:
    """Apply known keys from a JSON dict onto a PieConfig copy."""
    known = {f.name for f in fields(PieConfig)}
    kwargs: dict[str, Any] = asdict(base)
    for key, val in data.items():
        if key not in known:
            continue
        if key in (
            "tier_accumulate_thesis",
            "tier_consolidate_thesis",
            "tier_exit_threshold",
            "tier_score_accumulate",
        ):
            kwargs[key] = _coerce_tier_map(val, getattr(base, key))
        elif key in (
            "legacy_multibagger_weights",
            "nms_mb_weights",
            "growth_visibility_weights",
            "mps_weights",
        ):
            kwargs[key] = _coerce_int_weights(val, getattr(base, key))
        else:
            try:
                field_type = next(f.type for f in fields(PieConfig) if f.name == key)
            except StopIteration:
                continue
            try:
                if field_type in (int, "int"):
                    kwargs[key] = int(val)
                elif field_type in (float, "float"):
                    kwargs[key] = float(val)
                else:
                    kwargs[key] = val
            except (TypeError, ValueError):
                continue
    return PieConfig(**kwargs)


def config_path() -> Path:
    return _CONFIG_FILE


def _load_from_disk() -> tuple[PieConfig, str, Optional[float]]:
    """Load config; never raises. Returns (config, source, mtime)."""
    path = _CONFIG_FILE
    mtime: Optional[float] = None
    if not path.exists():
        return default_config(), "defaults", None
    try:
        mtime = path.stat().st_mtime
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        if not isinstance(data, dict):
            logger.warning("pie_config.json root is not an object — using defaults")
            return default_config(), "defaults_invalid_file", mtime
        cfg = _merge_from_dict(default_config(), data)
        problems = validate_config(cfg)
        if problems:
            logger.warning(
                "pie_config.json failed validation (%s) — using defaults",
                "; ".join(problems),
            )
            return default_config(), "defaults_invalid_file", mtime
        return cfg, "file", mtime
    except Exception as exc:  # noqa: BLE001 — never raise from config load
        logger.warning("pie_config.json unreadable (%s) — using defaults", exc)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = None
        return default_config(), "defaults_invalid_file", mtime


def get_config(*, force_reload: bool = False) -> PieConfig:
    """Cached config with mtime-based reload. Never raises."""
    global _cache, _cache_mtime, _cache_source
    path = _CONFIG_FILE
    try:
        mtime = path.stat().st_mtime if path.exists() else None
    except OSError:
        mtime = None

    if (
        not force_reload
        and _cache is not None
        and mtime == _cache_mtime
    ):
        return deepcopy(_cache)

    cfg, source, loaded_mtime = _load_from_disk()
    _cache = cfg
    _cache_mtime = loaded_mtime
    _cache_source = source
    return deepcopy(cfg)


def config_status() -> dict[str, Any]:
    """Metadata for GET /api/pie/config — call after get_config()."""
    path = _CONFIG_FILE
    exists = path.exists()
    # Ensure cache is warm
    get_config()
    return {
        "path": str(path),
        "exists": exists,
        "source": _cache_source,
        "mtime": _cache_mtime,
    }


def reset_config_cache() -> None:
    """Test helper — clear in-memory cache."""
    global _cache, _cache_mtime, _cache_source
    _cache = None
    _cache_mtime = None
    _cache_source = "defaults"
