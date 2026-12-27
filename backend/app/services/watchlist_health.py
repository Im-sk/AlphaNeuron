"""Watchlist Health Score — single 0–100 blend for a watchlist / holdings / all.

PROJECT.md §15 #1: weighted blend of signal quality, data freshness, and
conviction spread, plus data completeness. Never raises — degrades via
``data_gaps``.

Registered in app/main.py.
"""

from __future__ import annotations

import logging
import math
import statistics
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Holding,
    PriceCache,
    ReratingKpi,
    StockFundamentals,
    StockMomentum,
    StockUnifiedSnapshot,
    WatchlistItem,
    WatchlistList,
)
from app.services.numeric import clamp

logger = logging.getLogger(__name__)

# ── Blend weights (must sum to 1.0; echoed in API ``methodology``) ────────────
WEIGHT_SIGNAL_QUALITY = 0.35
WEIGHT_DATA_FRESHNESS = 0.25
WEIGHT_CONVICTION_SPREAD = 0.25
WEIGHT_DATA_COMPLETENESS = 0.15

# Freshness thresholds in hours: age < fresh → fresh; < aging → aging; else stale
FRESH_HOURS: dict[str, float] = {
    "price": 24.0,
    "momentum": 48.0,
    "fundamentals": 14 * 24.0,  # 14 days
    "rerating": 48.0,
}
AGING_HOURS: dict[str, float] = {
    "price": 72.0,
    "momentum": 7 * 24.0,
    "fundamentals": 45 * 24.0,
    "rerating": 7 * 24.0,
}

FRESHNESS_BUCKET_SCORE = {"fresh": 100.0, "aging": 55.0, "stale": 15.0, "missing": 0.0}

BULLISH_LABELS = frozenset({"Elite Momentum", "Strong Bullish", "Bullish"})
BEARISH_LABELS = frozenset({"Bearish", "Weak"})

# High-conviction threshold on blended GV/MPS/fundamental_score (0–100 scale)
HIGH_CONVICTION_THRESHOLD = 65.0
# Stdev target for full diversification credit on conviction distribution
CONVICTION_STDEV_TARGET = 18.0

# Key KPIs counted toward data completeness (per symbol)
COMPLETENESS_KEYS = (
    "momentum_score",
    "classification",
    "price",
    "fundamentals",
    "conviction_proxy",
    "nms",
)

LETTER_BANDS: list[tuple[float, str]] = [
    (85.0, "A"),
    (70.0, "B"),
    (55.0, "C"),
    (40.0, "D"),
    (0.0, "F"),
]

VALID_SCOPES = frozenset({"watchlist", "holdings", "all"})


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return clamp(v, lo, hi)


def _round1(v: Optional[float]) -> Optional[float]:
    if v is None:
        return None
    try:
        return round(float(v), 1)
    except (TypeError, ValueError):
        return None


def _letter_band(score: float) -> str:
    for threshold, letter in LETTER_BANDS:
        if score >= threshold:
            return letter
    return "F"


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _age_hours(ts: Optional[datetime], now: datetime) -> Optional[float]:
    aware = _aware(ts)
    if aware is None:
        return None
    try:
        return max(0.0, (now - aware).total_seconds() / 3600.0)
    except Exception:
        return None


def _freshness_bucket(age_h: Optional[float], source: str) -> str:
    if age_h is None:
        return "missing"
    fresh = FRESH_HOURS.get(source, 24.0)
    aging = AGING_HOURS.get(source, 72.0)
    if age_h <= fresh:
        return "fresh"
    if age_h <= aging:
        return "aging"
    return "stale"


def _resolve_symbols(
    db: Session,
    *,
    scope: str,
    list_id: Optional[int],
    data_gaps: list[str],
) -> tuple[list[str], Optional[dict[str, Any]]]:
    """Return sorted unique symbols + optional list meta."""
    scope_n = (scope or "watchlist").strip().lower()
    if scope_n not in VALID_SCOPES:
        data_gaps.append(f"invalid_scope:{scope}")
        scope_n = "watchlist"

    list_meta: Optional[dict[str, Any]] = None
    symbols: set[str] = set()

    if scope_n in ("watchlist", "all"):
        q = select(WatchlistItem.symbol)
        if list_id is not None:
            q = q.where(WatchlistItem.list_id == list_id)
            wl = db.get(WatchlistList, list_id)
            if wl is None:
                data_gaps.append(f"list_not_found:{list_id}")
            else:
                list_meta = {"list_id": wl.id, "list_name": wl.name}
        for row in db.scalars(q).all():
            if row:
                symbols.add(str(row).upper().strip())

    if scope_n in ("holdings", "all"):
        for row in db.scalars(select(Holding.symbol).distinct()).all():
            if row:
                symbols.add(str(row).upper().strip())

    out = sorted(symbols)
    if not out:
        data_gaps.append("empty_universe")
    return out, list_meta


def _conviction_proxy(
    snap: Optional[StockUnifiedSnapshot],
) -> tuple[Optional[float], list[str]]:
    """Blend available GV / MPS / fundamental_score (prefer conviction_score)."""
    if snap is None:
        return None, []
    if snap.conviction_score is not None:
        try:
            return float(snap.conviction_score), ["conviction_score"]
        except (TypeError, ValueError):
            pass
    parts: list[tuple[str, float]] = []
    for key in ("growth_visibility", "mps", "fundamental_score"):
        v = getattr(snap, key, None)
        if v is None:
            continue
        try:
            parts.append((key, float(v)))
        except (TypeError, ValueError):
            continue
    if not parts:
        return None, []
    return sum(p[1] for p in parts) / len(parts), [p[0] for p in parts]


def _score_signal_quality(
    rows: list[dict[str, Any]],
    data_gaps: list[str],
) -> dict[str, Any]:
    classified = [r for r in rows if r.get("classification")]
    n = len(rows)
    n_cls = len(classified)
    if n_cls == 0:
        data_gaps.append("no_momentum_classifications")
        return {
            "score": 0.0,
            "reasons": ["No momentum classifications available"],
            "bullish_share": None,
            "bearish_share": None,
            "mean_momentum_score": None,
            "n_classified": 0,
            "n_symbols": n,
        }

    n_bull = sum(1 for r in classified if r["classification"] in BULLISH_LABELS)
    n_bear = sum(1 for r in classified if r["classification"] in BEARISH_LABELS)
    bull_share = n_bull / n_cls
    bear_share = n_bear / n_cls
    net = bull_share - bear_share  # [-1, 1]
    classification_score = 50.0 + 50.0 * net

    mom_vals = [
        float(r["momentum_score"])
        for r in rows
        if r.get("momentum_score") is not None
    ]
    mean_mom = statistics.fmean(mom_vals) if mom_vals else None
    if mean_mom is None:
        data_gaps.append("no_momentum_scores")
        mean_mom_for_blend = 50.0
    else:
        mean_mom_for_blend = _clamp(mean_mom)

    score = _clamp(0.60 * classification_score + 0.40 * mean_mom_for_blend)
    reasons = [
        f"{n_bull}/{n_cls} bullish ({bull_share * 100:.0f}%) vs "
        f"{n_bear}/{n_cls} bearish/weak ({bear_share * 100:.0f}%)",
        (
            f"Mean momentum score {mean_mom:.1f}"
            if mean_mom is not None
            else "Mean momentum score unavailable — blended at neutral 50"
        ),
    ]
    if n_cls < n:
        reasons.append(f"{n - n_cls} symbol(s) missing classification")
    return {
        "score": round(score, 1),
        "reasons": reasons,
        "bullish_share": round(bull_share, 4),
        "bearish_share": round(bear_share, 4),
        "mean_momentum_score": _round1(mean_mom),
        "n_classified": n_cls,
        "n_symbols": n,
        "classification_score": round(classification_score, 1),
    }


def _score_data_freshness(
    rows: list[dict[str, Any]],
    data_gaps: list[str],
) -> dict[str, Any]:
    bucket_counts = {"fresh": 0, "aging": 0, "stale": 0, "missing": 0}
    per_source_scores: list[float] = []
    symbol_scores: list[float] = []

    sources = ("price", "momentum", "fundamentals", "rerating")
    for r in rows:
        sym_buckets: list[float] = []
        for src in sources:
            b = r.get(f"freshness_{src}", "missing")
            if b not in bucket_counts:
                b = "missing"
            bucket_counts[b] += 1
            sc = FRESHNESS_BUCKET_SCORE[b]
            per_source_scores.append(sc)
            sym_buckets.append(sc)
        symbol_scores.append(statistics.fmean(sym_buckets))

    total_checks = sum(bucket_counts.values()) or 1
    pct = {k: round(v / total_checks, 4) for k, v in bucket_counts.items()}
    score = statistics.fmean(symbol_scores) if symbol_scores else 0.0

    if bucket_counts["missing"] == total_checks:
        data_gaps.append("all_timestamps_missing")
    elif pct["stale"] + pct["missing"] > 0.5:
        data_gaps.append("majority_stale_or_missing_timestamps")

    reasons = [
        f"Fresh {pct['fresh'] * 100:.0f}% · aging {pct['aging'] * 100:.0f}% · "
        f"stale {pct['stale'] * 100:.0f}% · missing {pct['missing'] * 100:.0f}% "
        f"across price/momentum/fundamentals/rerating checks",
        (
            f"Mean symbol freshness {score:.0f}/100 "
            f"(fresh=100, aging=55, stale=15, missing=0)"
        ),
    ]
    return {
        "score": round(_clamp(score), 1),
        "reasons": reasons,
        "pct_fresh": pct["fresh"],
        "pct_aging": pct["aging"],
        "pct_stale": pct["stale"],
        "pct_missing": pct["missing"],
        "bucket_counts": bucket_counts,
        "thresholds_hours": {
            "fresh": dict(FRESH_HOURS),
            "aging": dict(AGING_HOURS),
        },
    }


def _score_conviction_spread(
    rows: list[dict[str, Any]],
    data_gaps: list[str],
) -> dict[str, Any]:
    proxies = [
        float(r["conviction_proxy"])
        for r in rows
        if r.get("conviction_proxy") is not None
    ]
    n = len(rows)
    n_proxy = len(proxies)

    if n_proxy == 0:
        data_gaps.append("no_conviction_proxies")
        return {
            "score": 0.0,
            "reasons": [
                "No growth_visibility / mps / fundamental_score values on "
                "unified snapshot"
            ],
            "stdev": None,
            "high_conviction_share": None,
            "low_confidence_share": None,
            "n_with_proxy": 0,
        }

    stdev = statistics.pstdev(proxies) if n_proxy >= 2 else 0.0
    stdev_score = _clamp((stdev / CONVICTION_STDEV_TARGET) * 100.0)

    n_high = sum(1 for v in proxies if v >= HIGH_CONVICTION_THRESHOLD)
    high_share = n_high / n_proxy
    high_score = high_share * 100.0

    n_low_conf = sum(1 for r in rows if r.get("confidence") == "Low")
    # Denominator: symbols that have a rerating confidence label
    n_conf = sum(1 for r in rows if r.get("confidence"))
    if n_conf == 0:
        low_share = 0.0
        data_gaps.append("no_rerating_confidence_labels")
        low_penalty_score = 70.0  # neutral-ish when unknown
        low_reason = "No rerating confidence labels — low-conf share treated neutrally"
    else:
        low_share = n_low_conf / n_conf
        low_penalty_score = (1.0 - low_share) * 100.0
        low_reason = (
            f"{n_low_conf}/{n_conf} Low-confidence rerating rows "
            f"({low_share * 100:.0f}%)"
        )

    score = _clamp(
        0.35 * stdev_score + 0.40 * high_score + 0.25 * low_penalty_score
    )
    reasons = [
        f"Conviction proxy stdev {stdev:.1f} "
        f"(target ≥{CONVICTION_STDEV_TARGET:.0f} for full diversification credit)",
        f"{n_high}/{n_proxy} high-conviction "
        f"(≥{HIGH_CONVICTION_THRESHOLD:.0f}) names ({high_share * 100:.0f}%)",
        low_reason,
    ]
    if n_proxy < n:
        reasons.append(f"{n - n_proxy} symbol(s) missing conviction proxies")

    return {
        "score": round(score, 1),
        "reasons": reasons,
        "stdev": round(stdev, 2),
        "high_conviction_share": round(high_share, 4),
        "low_confidence_share": round(low_share, 4) if n_conf else None,
        "n_with_proxy": n_proxy,
        "high_conviction_threshold": HIGH_CONVICTION_THRESHOLD,
    }


def _score_data_completeness(
    rows: list[dict[str, Any]],
    data_gaps: list[str],
) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        data_gaps.append("completeness_empty_universe")
        return {
            "score": 0.0,
            "reasons": ["No symbols in scope"],
            "pct_complete": 0.0,
            "missing_by_key": {k: 0 for k in COMPLETENESS_KEYS},
            "symbols_missing_any": 0,
        }

    missing_by_key = {k: 0 for k in COMPLETENESS_KEYS}
    symbols_missing_any = 0
    present_cells = 0
    total_cells = n * len(COMPLETENESS_KEYS)

    for r in rows:
        missing_here = False
        for k in COMPLETENESS_KEYS:
            ok = bool(r.get(f"has_{k}"))
            if ok:
                present_cells += 1
            else:
                missing_by_key[k] += 1
                missing_here = True
        if missing_here:
            symbols_missing_any += 1

    pct_complete = present_cells / total_cells if total_cells else 0.0
    score = _clamp(pct_complete * 100.0)
    worst = sorted(missing_by_key.items(), key=lambda x: -x[1])[:3]
    worst_txt = ", ".join(f"{k}×{v}" for k, v in worst if v > 0) or "none"
    reasons = [
        f"{present_cells}/{total_cells} key KPI cells present "
        f"({pct_complete * 100:.0f}%)",
        f"{symbols_missing_any}/{n} symbols missing ≥1 key KPI",
        f"Top gaps: {worst_txt}",
    ]
    if pct_complete < 0.5:
        data_gaps.append("majority_kpi_cells_missing")
    return {
        "score": round(score, 1),
        "reasons": reasons,
        "pct_complete": round(pct_complete, 4),
        "missing_by_key": missing_by_key,
        "symbols_missing_any": symbols_missing_any,
        "keys": list(COMPLETENESS_KEYS),
    }


def _drag_score(row: dict[str, Any]) -> tuple[float, list[str]]:
    """Higher = worse drag. Returns (penalty, why bullets)."""
    penalty = 0.0
    why: list[str] = []
    cls = row.get("classification")
    if cls in BEARISH_LABELS:
        penalty += 28.0
        why.append(f"{cls} momentum")
    elif cls is None:
        penalty += 12.0
        why.append("missing classification")

    mom = row.get("momentum_score")
    if mom is not None and float(mom) < 40:
        penalty += 12.0
        why.append(f"low momentum {float(mom):.0f}")

    stale_n = sum(
        1
        for src in ("price", "momentum", "fundamentals", "rerating")
        if row.get(f"freshness_{src}") in ("stale", "missing")
    )
    if stale_n:
        penalty += 8.0 * stale_n
        why.append(f"{stale_n}/4 data sources stale/missing")

    missing_kpi = sum(
        1 for k in COMPLETENESS_KEYS if not row.get(f"has_{k}")
    )
    if missing_kpi:
        penalty += 5.0 * missing_kpi
        why.append(f"{missing_kpi} key KPIs missing")

    proxy = row.get("conviction_proxy")
    if proxy is None:
        penalty += 10.0
        why.append("no conviction proxy")
    elif float(proxy) < 40:
        penalty += 14.0
        why.append(f"low conviction proxy {float(proxy):.0f}")

    if row.get("confidence") == "Low":
        penalty += 10.0
        why.append("Low rerating confidence")

    return penalty, why


def _empty_response(
    *,
    scope: str,
    list_id: Optional[int],
    data_gaps: list[str],
    list_meta: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    return {
        "overall_score": 0.0,
        "letter_band": "F",
        "scope": scope,
        "list_id": list_id,
        "list": list_meta,
        "n_symbols": 0,
        "symbols": [],
        "sub_scores": {
            "signal_quality": {
                "score": 0.0,
                "reasons": ["Empty universe"],
                "bullish_share": None,
                "bearish_share": None,
                "mean_momentum_score": None,
            },
            "data_freshness": {
                "score": 0.0,
                "reasons": ["Empty universe"],
                "pct_fresh": 0.0,
                "pct_aging": 0.0,
                "pct_stale": 0.0,
                "pct_missing": 1.0,
            },
            "conviction_spread": {
                "score": 0.0,
                "reasons": ["Empty universe"],
                "stdev": None,
                "high_conviction_share": None,
                "low_confidence_share": None,
            },
            "data_completeness": {
                "score": 0.0,
                "reasons": ["Empty universe"],
                "pct_complete": 0.0,
            },
        },
        "drag_symbols": [],
        "methodology": _methodology(),
        "data_gaps": data_gaps,
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }


def _methodology() -> dict[str, Any]:
    return {
        "weights": {
            "signal_quality": WEIGHT_SIGNAL_QUALITY,
            "data_freshness": WEIGHT_DATA_FRESHNESS,
            "conviction_spread": WEIGHT_CONVICTION_SPREAD,
            "data_completeness": WEIGHT_DATA_COMPLETENESS,
        },
        "freshness_hours": {
            "fresh_max": dict(FRESH_HOURS),
            "aging_max": dict(AGING_HOURS),
        },
        "freshness_bucket_scores": dict(FRESHNESS_BUCKET_SCORE),
        "bullish_labels": sorted(BULLISH_LABELS),
        "bearish_labels": sorted(BEARISH_LABELS),
        "high_conviction_threshold": HIGH_CONVICTION_THRESHOLD,
        "conviction_stdev_target": CONVICTION_STDEV_TARGET,
        "completeness_keys": list(COMPLETENESS_KEYS),
        "letter_bands": [
            {"min": t, "band": b} for t, b in LETTER_BANDS
        ],
        "signal_quality_blend": {
            "classification_weight": 0.60,
            "mean_momentum_weight": 0.40,
            "classification_score": "50 + 50*(bullish_share - bearish_share)",
        },
        "conviction_spread_blend": {
            "stdev_weight": 0.35,
            "high_conviction_weight": 0.40,
            "low_confidence_inverse_weight": 0.25,
            "sources": [
                "conviction_score",
                "growth_visibility",
                "mps",
                "fundamental_score",
                "rerating_kpi.confidence",
            ],
        },
        "project_ref": "PROJECT.md §15 #1 Watchlist health score",
    }


def compute_watchlist_health(
    db: Session,
    *,
    list_id: Optional[int] = None,
    scope: str = "watchlist",
) -> dict[str, Any]:
    """Compute watchlist health. Never raises — returns degraded payload on errors."""
    data_gaps: list[str] = []
    scope_n = (scope or "watchlist").strip().lower() or "watchlist"
    try:
        symbols, list_meta = _resolve_symbols(
            db, scope=scope_n, list_id=list_id, data_gaps=data_gaps
        )
    except Exception as exc:  # noqa: BLE001 — degrade, never raise
        logger.exception("watchlist_health symbol resolve failed")
        data_gaps.append(f"resolve_error:{type(exc).__name__}")
        return _empty_response(
            scope=scope_n, list_id=list_id, data_gaps=data_gaps
        )

    if not symbols:
        return _empty_response(
            scope=scope_n,
            list_id=list_id,
            data_gaps=data_gaps,
            list_meta=list_meta,
        )

    try:
        now = datetime.now(timezone.utc)

        mom_by = {
            r.symbol.upper(): r
            for r in db.scalars(
                select(StockMomentum).where(StockMomentum.symbol.in_(symbols))
            ).all()
        }
        # price_cache is keyed by Yahoo symbol (``ABB.NS``) for almost every row, while ``symbols`` are
        # plain — look up both forms and keep the freshest row per plain symbol.
        price_by: dict[str, PriceCache] = {}
        for r in db.scalars(
            select(PriceCache).where(
                PriceCache.symbol.in_(list(symbols) + [f"{x}.NS" for x in symbols])
            )
        ).all():
            key = r.symbol.upper().removesuffix(".NS")
            cur = price_by.get(key)
            if cur is None or (r.fetched_at is not None and (cur.fetched_at is None or r.fetched_at > cur.fetched_at)):
                price_by[key] = r
        fund_by = {
            r.symbol.upper(): r
            for r in db.scalars(
                select(StockFundamentals).where(
                    StockFundamentals.symbol.in_(symbols)
                )
            ).all()
        }
        rer_by = {
            r.symbol.upper(): r
            for r in db.scalars(
                select(ReratingKpi).where(ReratingKpi.symbol.in_(symbols))
            ).all()
        }
        snap_by = {
            r.symbol.upper(): r
            for r in db.scalars(
                select(StockUnifiedSnapshot).where(
                    StockUnifiedSnapshot.symbol.in_(symbols)
                )
            ).all()
        }

        rows: list[dict[str, Any]] = []
        for sym in symbols:
            mom = mom_by.get(sym)
            price = price_by.get(sym)
            fund = fund_by.get(sym)
            rer = rer_by.get(sym)
            snap = snap_by.get(sym)

            proxy, proxy_sources = _conviction_proxy(snap)
            price_val = None
            if price is not None and price.price is not None:
                price_val = float(price.price)
            elif snap is not None and snap.last_price is not None:
                price_val = float(snap.last_price)

            has_fundamentals = False
            if fund is not None and (
                fund.pe is not None or fund.roe is not None or fund.roce is not None
            ):
                has_fundamentals = True
            elif snap is not None and (
                snap.pe is not None or snap.roe is not None or snap.roce is not None
            ):
                has_fundamentals = True

            nms = None
            if rer is not None and rer.nms is not None:
                nms = float(rer.nms)
            elif snap is not None and snap.nms is not None:
                nms = float(snap.nms)

            age_price = _age_hours(
                price.fetched_at if price else None, now
            )
            age_mom = _age_hours(mom.updated_at if mom else None, now)
            age_fund = _age_hours(fund.updated_at if fund else None, now)
            age_rer = _age_hours(rer.computed_at if rer else None, now)

            row: dict[str, Any] = {
                "symbol": sym,
                "classification": mom.classification if mom else None,
                "momentum_score": (
                    float(mom.momentum_score)
                    if mom and mom.momentum_score is not None
                    else None
                ),
                "conviction_proxy": proxy,
                "conviction_proxy_sources": proxy_sources,
                "confidence": rer.confidence if rer else None,
                "freshness_price": _freshness_bucket(age_price, "price"),
                "freshness_momentum": _freshness_bucket(age_mom, "momentum"),
                "freshness_fundamentals": _freshness_bucket(
                    age_fund, "fundamentals"
                ),
                "freshness_rerating": _freshness_bucket(age_rer, "rerating"),
                "age_hours": {
                    "price": _round1(age_price),
                    "momentum": _round1(age_mom),
                    "fundamentals": _round1(age_fund),
                    "rerating": _round1(age_rer),
                },
                "has_momentum_score": mom is not None
                and mom.momentum_score is not None,
                "has_classification": bool(mom and mom.classification),
                "has_price": price_val is not None,
                "has_fundamentals": has_fundamentals,
                "has_conviction_proxy": proxy is not None,
                "has_nms": nms is not None,
            }
            rows.append(row)

        sq = _score_signal_quality(rows, data_gaps)
        df = _score_data_freshness(rows, data_gaps)
        cs = _score_conviction_spread(rows, data_gaps)
        dc = _score_data_completeness(rows, data_gaps)

        overall = _clamp(
            WEIGHT_SIGNAL_QUALITY * float(sq["score"])
            + WEIGHT_DATA_FRESHNESS * float(df["score"])
            + WEIGHT_CONVICTION_SPREAD * float(cs["score"])
            + WEIGHT_DATA_COMPLETENESS * float(dc["score"])
        )
        if any(
            math.isnan(x) or math.isinf(x)
            for x in (overall, float(sq["score"]), float(df["score"]))
        ):
            data_gaps.append("non_finite_score")
            overall = 0.0

        drag: list[dict[str, Any]] = []
        for r in rows:
            pen, why = _drag_score(r)
            if pen <= 0:
                continue
            drag.append(
                {
                    "symbol": r["symbol"],
                    "drag_penalty": round(pen, 1),
                    "why": why,
                    "classification": r.get("classification"),
                    "momentum_score": _round1(r.get("momentum_score")),
                    "conviction_proxy": _round1(r.get("conviction_proxy")),
                }
            )
        drag.sort(key=lambda d: (-float(d["drag_penalty"]), d["symbol"]))
        drag = drag[:5]

        return {
            "overall_score": round(overall, 1),
            "letter_band": _letter_band(overall),
            "scope": scope_n,
            "list_id": list_id,
            "list": list_meta,
            "n_symbols": len(symbols),
            "symbols": symbols,
            "sub_scores": {
                "signal_quality": sq,
                "data_freshness": df,
                "conviction_spread": cs,
                "data_completeness": dc,
            },
            "drag_symbols": drag,
            "methodology": _methodology(),
            "data_gaps": data_gaps,
            "computed_at": now.isoformat(),
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("watchlist_health compute failed")
        data_gaps.append(f"compute_error:{type(exc).__name__}:{exc}")
        return _empty_response(
            scope=scope_n,
            list_id=list_id,
            data_gaps=data_gaps,
            list_meta=list_meta,
        )
