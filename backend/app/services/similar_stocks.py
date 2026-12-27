"""Deterministic 'stocks like this' peer comparison (PROJECT.md §15 #8).

Builds a feature vector per tracked symbol (watchlist + holdings), standardises
numeric features, ranks peers by weighted cosine similarity with sector / phase
bonuses, and flags whether a momentum signal looks sector-wide vs stock-specific.

Never raises — sparse / missing data is reported via ``data_gaps``.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Holding, StockMomentum, StockUnifiedSnapshot, WatchlistItem
from app.services.numeric import safe_float

logger = logging.getLogger(__name__)

# ── Feature weights (echoed in API ``methodology``) ───────────────────────────
FEATURE_WEIGHTS: dict[str, float] = {
    "momentum_score": 1.20,
    "trend_score": 0.80,
    "fundamental_score": 1.00,
    "growth_visibility": 1.00,
    "mps": 0.90,
    "nms": 1.10,
    "frgs": 0.90,
    "egr_ratio": 0.80,
    "pe": 0.70,
    "roe": 0.80,
    "sales_growth": 0.90,
    "profit_growth": 0.90,
    "rank_1m": 0.60,
    "rank_3m": 0.80,
    "rank_6m": 0.80,
    "rank_1y": 0.70,
    "rank_52w": 0.70,
    "rank_ema": 0.60,
    "market_cap_band": 0.50,
}

NUMERIC_FEATURES: tuple[str, ...] = tuple(FEATURE_WEIGHTS.keys())

# Soft bonuses added to cosine before mapping to 0–100 similarity.
SECTOR_MATCH_BONUS = 0.08
PHASE_MATCH_BONUS = 0.05

MIN_FEATURE_OVERLAP = 5
DEFAULT_N = 5
MAX_N = 20
TOP_FEATURE_CHIPS = 3

# Same-sector peers share of matching momentum classification → sector-wide.
SECTOR_WIDE_SHARE = 0.50
SECTOR_WIDE_MIN_PEERS = 2

# Indian market-cap bands in ₹ Cr (unified snapshot stores Cr-scale values).
_CAP_BANDS: tuple[tuple[float, str, int], ...] = (
    (100_000.0, "mega", 4),
    (20_000.0, "large", 3),
    (5_000.0, "mid", 2),
    (500.0, "small", 1),
    (0.0, "micro", 0),
)

RANK_FIELDS: tuple[str, ...] = (
    "rank_1m",
    "rank_3m",
    "rank_6m",
    "rank_1y",
    "rank_52w",
    "rank_ema",
)

UNIFIED_NUMERIC: tuple[str, ...] = (
    "momentum_score",
    "trend_score",
    "fundamental_score",
    "growth_visibility",
    "mps",
    "nms",
    "frgs",
    "egr_ratio",
    "pe",
    "roe",
    "sales_growth",
    "profit_growth",
)


def _all_symbols(db: Session) -> list[str]:
    """Watchlist ∪ holdings — same resolution as unified_snapshot._all_symbols."""
    wl = {s.strip().upper() for s in db.scalars(select(WatchlistItem.symbol)).all() if s}
    hl = {h.symbol.strip().upper() for h in db.scalars(select(Holding)).all() if h.symbol}
    return sorted(wl | hl)


def _watchlist_symbols(db: Session) -> list[str]:
    return sorted(
        {s.strip().upper() for s in db.scalars(select(WatchlistItem.symbol)).all() if s}
    )


def _market_cap_band(mcap: Optional[float]) -> tuple[Optional[str], Optional[int]]:
    """Return (label, ordinal) for market cap in ₹ Cr."""
    if mcap is None:
        return None, None
    try:
        v = float(mcap)
    except (TypeError, ValueError):
        return None, None
    if v != v or v < 0:
        return None, None
    # Absolute INR (Yahoo) → Cr
    if v > 1_000_000:
        v = v / 1e7
    for threshold, label, ordinal in _CAP_BANDS:
        if v >= threshold:
            return label, ordinal
    return "micro", 0


_safe_float = safe_float


def _cap_n(n: Optional[int]) -> int:
    if n is None:
        return DEFAULT_N
    try:
        return max(1, min(int(n), MAX_N))
    except (TypeError, ValueError):
        return DEFAULT_N


def _build_raw_vectors(
    db: Session, symbols: list[str]
) -> dict[str, dict[str, Any]]:
    """Load unified + momentum rows and build raw feature dicts."""
    if not symbols:
        return {}
    upper = [s.strip().upper() for s in symbols if s and s.strip()]
    unified_rows = {
        r.symbol.strip().upper(): r
        for r in db.scalars(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(upper))
        ).all()
    }
    mom_rows = {
        r.symbol.strip().upper(): r
        for r in db.scalars(
            select(StockMomentum).where(StockMomentum.symbol.in_(upper))
        ).all()
    }

    out: dict[str, dict[str, Any]] = {}
    for sym in upper:
        u = unified_rows.get(sym)
        m = mom_rows.get(sym)
        feats: dict[str, Optional[float]] = {}
        for f in UNIFIED_NUMERIC:
            feats[f] = _safe_float(getattr(u, f, None) if u else None)
        for f in RANK_FIELDS:
            feats[f] = _safe_float(getattr(m, f, None) if m else None)

        mcap = _safe_float(getattr(u, "market_cap", None) if u else None)
        band_label, band_ord = _market_cap_band(mcap)
        feats["market_cap_band"] = float(band_ord) if band_ord is not None else None

        sector = None
        if u and u.sector:
            sector = str(u.sector).strip() or None
        if not sector and m and m.sector:
            sector = str(m.sector).strip() or None

        phase = None
        if u and u.phase_label:
            phase = str(u.phase_label).strip() or None

        classification = None
        if m and m.classification:
            classification = str(m.classification).strip() or None

        present = sum(1 for f in NUMERIC_FEATURES if feats.get(f) is not None)
        out[sym] = {
            "symbol": sym,
            "features": feats,
            "sector": sector,
            "phase_label": phase,
            "classification": classification,
            "market_cap": mcap,
            "market_cap_band_label": band_label,
            "feature_count": present,
            "has_unified": u is not None,
            "has_momentum": m is not None,
        }
    return out


def _robust_z_maps(
    vectors: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Optional[float]]]:
    """Per-feature robust z-score (median / MAD) across the candidate universe."""
    # Collect values per feature
    columns: dict[str, list[tuple[str, float]]] = {f: [] for f in NUMERIC_FEATURES}
    for sym, row in vectors.items():
        feats = row["features"]
        for f in NUMERIC_FEATURES:
            v = feats.get(f)
            if v is not None:
                columns[f].append((sym, float(v)))

    stats: dict[str, tuple[float, float]] = {}
    for f, pairs in columns.items():
        if len(pairs) < 2:
            continue
        vals = sorted(v for _, v in pairs)
        mid = len(vals) // 2
        if len(vals) % 2:
            median = vals[mid]
        else:
            median = 0.5 * (vals[mid - 1] + vals[mid])
        abs_dev = sorted(abs(v - median) for v in vals)
        mid_d = len(abs_dev) // 2
        if len(abs_dev) % 2:
            mad = abs_dev[mid_d]
        else:
            mad = 0.5 * (abs_dev[mid_d - 1] + abs_dev[mid_d])
        scale = 1.4826 * mad if mad > 1e-12 else 0.0
        stats[f] = (median, scale)

    z_map: dict[str, dict[str, Optional[float]]] = {}
    for sym, row in vectors.items():
        z_feats: dict[str, Optional[float]] = {}
        feats = row["features"]
        for f in NUMERIC_FEATURES:
            v = feats.get(f)
            if v is None or f not in stats:
                z_feats[f] = None
                continue
            median, scale = stats[f]
            if scale <= 0:
                z_feats[f] = 0.0
            else:
                z_feats[f] = (float(v) - median) / scale
        z_map[sym] = z_feats
    return z_map


def _weighted_cosine(
    a: dict[str, Optional[float]],
    b: dict[str, Optional[float]],
) -> tuple[Optional[float], list[str]]:
    """Weighted cosine on overlapping features. Returns (cosine, overlap_keys)."""
    keys = [
        f
        for f in NUMERIC_FEATURES
        if a.get(f) is not None and b.get(f) is not None and FEATURE_WEIGHTS.get(f, 0) > 0
    ]
    if len(keys) < MIN_FEATURE_OVERLAP:
        return None, keys

    dot = 0.0
    na = 0.0
    nb = 0.0
    for f in keys:
        w = FEATURE_WEIGHTS[f]
        wa = math.sqrt(w) * float(a[f])  # type: ignore[arg-type]
        wb = math.sqrt(w) * float(b[f])  # type: ignore[arg-type]
        dot += wa * wb
        na += wa * wa
        nb += wb * wb
    if na <= 1e-18 or nb <= 1e-18:
        # Constant features → all-zero z vectors after MAD≈0; treat as identical.
        if na <= 1e-18 and nb <= 1e-18:
            return 1.0, keys
        return 0.0, keys
    return dot / math.sqrt(na * nb), keys


def _cosine_to_similarity(cosine: float, sector_match: bool, phase_match: bool) -> float:
    boosted = cosine
    if sector_match:
        boosted += SECTOR_MATCH_BONUS
    if phase_match:
        boosted += PHASE_MATCH_BONUS
    # Map roughly [-1, 1+bonuses] → [0, 100]
    sim = (boosted + 1.0) / 2.0 * 100.0
    return round(max(0.0, min(100.0, sim)), 1)


def _feature_chips(
    query_raw: dict[str, Optional[float]],
    peer_raw: dict[str, Optional[float]],
    query_z: dict[str, Optional[float]],
    peer_z: dict[str, Optional[float]],
    overlap: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Most similar / different overlapping features by abs z-delta."""
    scored: list[tuple[float, str]] = []
    for f in overlap:
        qz = query_z.get(f)
        pz = peer_z.get(f)
        if qz is None or pz is None:
            continue
        scored.append((abs(float(qz) - float(pz)), f))
    scored.sort(key=lambda t: t[0])

    def _chip(f: str) -> dict[str, Any]:
        qv = query_raw.get(f)
        pv = peer_raw.get(f)
        delta = None
        if qv is not None and pv is not None:
            delta = round(float(pv) - float(qv), 4)
        return {
            "feature": f,
            "query_value": round(float(qv), 4) if qv is not None else None,
            "peer_value": round(float(pv), 4) if pv is not None else None,
            "delta": delta,
            "abs_z_delta": round(
                abs(float(query_z[f]) - float(peer_z[f])), 4  # type: ignore[arg-type]
            )
            if query_z.get(f) is not None and peer_z.get(f) is not None
            else None,
        }

    similar = [_chip(f) for _, f in scored[:TOP_FEATURE_CHIPS]]
    different = [_chip(f) for _, f in sorted(scored, key=lambda t: -t[0])[:TOP_FEATURE_CHIPS]]
    return similar, different


def _signal_scope_flag(
    query: dict[str, Any],
    universe: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Share of same-sector peers with the same momentum classification."""
    q_sector = query.get("sector")
    q_class = query.get("classification")
    same_sector = [
        row
        for sym, row in universe.items()
        if sym != query["symbol"]
        and q_sector
        and row.get("sector")
        and str(row["sector"]).strip().lower() == str(q_sector).strip().lower()
    ]
    if not q_class or not q_sector:
        return {
            "label": "unknown",
            "query_sector": q_sector,
            "query_classification": q_class,
            "same_sector_peer_count": len(same_sector),
            "same_classification_count": 0,
            "share": None,
            "threshold": SECTOR_WIDE_SHARE,
            "min_peers": SECTOR_WIDE_MIN_PEERS,
            "note": "missing_sector_or_classification",
        }

    same_class = [
        row
        for row in same_sector
        if row.get("classification")
        and str(row["classification"]).strip().lower() == str(q_class).strip().lower()
    ]
    n_peers = len(same_sector)
    n_match = len(same_class)
    share = (n_match / n_peers) if n_peers > 0 else None

    if n_peers < SECTOR_WIDE_MIN_PEERS or share is None:
        label = "unknown"
        note = "insufficient_same_sector_peers"
    elif share >= SECTOR_WIDE_SHARE:
        label = "sector-wide"
        note = "majority_same_sector_peers_share_classification"
    else:
        label = "stock-specific"
        note = "minority_same_sector_peers_share_classification"

    return {
        "label": label,
        "query_sector": q_sector,
        "query_classification": q_class,
        "same_sector_peer_count": n_peers,
        "same_classification_count": n_match,
        "share": round(share, 4) if share is not None else None,
        "threshold": SECTOR_WIDE_SHARE,
        "min_peers": SECTOR_WIDE_MIN_PEERS,
        "note": note,
    }


def _methodology() -> dict[str, Any]:
    return {
        "weights": dict(FEATURE_WEIGHTS),
        "standardization": "robust_z_score",
        "distance": "weighted_cosine",
        "sector_match_bonus": SECTOR_MATCH_BONUS,
        "phase_match_bonus": PHASE_MATCH_BONUS,
        "min_feature_overlap": MIN_FEATURE_OVERLAP,
        "similarity_scale": "0-100",
        "market_cap_bands_cr": {
            label: {"min_cr": thr, "ordinal": ord_}
            for thr, label, ord_ in _CAP_BANDS
        },
        "sector_wide_share_threshold": SECTOR_WIDE_SHARE,
        "sector_wide_min_peers": SECTOR_WIDE_MIN_PEERS,
        "deterministic": True,
        "no_ai": True,
    }


def _empty_response(
    symbol: str,
    *,
    scope: str,
    n: int,
    gaps: list[str],
    signal_scope: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "scope": scope,
        "n": n,
        "peers": [],
        "signal_scope": signal_scope
        or {
            "label": "unknown",
            "query_sector": None,
            "query_classification": None,
            "same_sector_peer_count": 0,
            "same_classification_count": 0,
            "share": None,
            "threshold": SECTOR_WIDE_SHARE,
            "min_peers": SECTOR_WIDE_MIN_PEERS,
            "note": "unavailable",
        },
        "methodology": _methodology(),
        "data_gaps": gaps,
        "meta": {
            "candidate_count": 0,
            "compared_count": 0,
            "computed_at": datetime.now(timezone.utc).isoformat(),
        },
    }


def find_similar_stocks(
    db: Session,
    symbol: str,
    *,
    n: int = DEFAULT_N,
    scope: str = "all",
) -> dict[str, Any]:
    """Return top-N peers with similar signal profiles. Never raises."""
    try:
        return _find_similar_stocks_inner(db, symbol, n=n, scope=scope)
    except Exception as exc:  # noqa: BLE001 — API contract: never raise
        logger.exception("similar_stocks failed for %s: %s", symbol, exc)
        sym = (symbol or "").strip().upper() or "UNKNOWN"
        return _empty_response(
            sym,
            scope=scope if scope in ("watchlist", "all") else "all",
            n=_cap_n(n),
            gaps=[f"internal_error:{type(exc).__name__}"],
        )


def _find_similar_stocks_inner(
    db: Session,
    symbol: str,
    *,
    n: int = DEFAULT_N,
    scope: str = "all",
) -> dict[str, Any]:
    sym = (symbol or "").strip().upper()
    n = _cap_n(n)
    scope_norm = (scope or "all").strip().lower()
    if scope_norm not in ("watchlist", "all"):
        scope_norm = "all"

    gaps: list[str] = []
    if not sym:
        return _empty_response("", scope=scope_norm, n=n, gaps=["missing_symbol"])

    if scope_norm == "watchlist":
        candidates = _watchlist_symbols(db)
    else:
        candidates = _all_symbols(db)

    # Ensure query is loadable even if not in scoped candidate list
    load_syms = sorted(set(candidates) | {sym})
    vectors = _build_raw_vectors(db, load_syms)

    query = vectors.get(sym)
    if query is None or not query.get("has_unified"):
        gaps.append("query_missing_unified_snapshot")
        # Still try with whatever we have
        if query is None:
            return _empty_response(sym, scope=scope_norm, n=n, gaps=gaps)

    if query["feature_count"] < MIN_FEATURE_OVERLAP:
        gaps.append("query_vector_too_sparse")
        return _empty_response(
            sym,
            scope=scope_norm,
            n=n,
            gaps=gaps,
            signal_scope=_signal_scope_flag(query, vectors),
        )

    # Standardise across full loaded universe (stable z reference)
    z_map = _robust_z_maps(vectors)
    q_z = z_map.get(sym, {})
    q_raw = query["features"]

    peer_rows: list[dict[str, Any]] = []
    skipped_sparse = 0
    for cand in candidates:
        if cand == sym:
            continue
        crow = vectors.get(cand)
        if crow is None:
            continue
        c_z = z_map.get(cand, {})
        cosine, overlap = _weighted_cosine(q_z, c_z)
        if cosine is None:
            skipped_sparse += 1
            continue
        sector_match = bool(
            query.get("sector")
            and crow.get("sector")
            and str(query["sector"]).strip().lower()
            == str(crow["sector"]).strip().lower()
        )
        phase_match = bool(
            query.get("phase_label")
            and crow.get("phase_label")
            and str(query["phase_label"]).strip().lower()
            == str(crow["phase_label"]).strip().lower()
        )
        similarity = _cosine_to_similarity(cosine, sector_match, phase_match)
        similar_feats, different_feats = _feature_chips(
            q_raw, crow["features"], q_z, c_z, overlap
        )
        peer_rows.append(
            {
                "symbol": cand,
                "similarity": similarity,
                "cosine": round(cosine, 6),
                "sector": crow.get("sector"),
                "phase_label": crow.get("phase_label"),
                "momentum_classification": crow.get("classification"),
                "market_cap_band": crow.get("market_cap_band_label"),
                "same_sector": sector_match,
                "same_phase": phase_match,
                "feature_overlap": len(overlap),
                "similar_features": similar_feats,
                "different_features": different_feats,
            }
        )

    peer_rows.sort(key=lambda r: (-r["similarity"], r["symbol"]))
    top = peer_rows[:n]

    if skipped_sparse and not top:
        gaps.append("all_candidates_below_min_overlap")
    elif skipped_sparse:
        gaps.append(f"skipped_sparse_candidates:{skipped_sparse}")

    if not candidates:
        gaps.append("empty_candidate_universe")

    signal_scope = _signal_scope_flag(query, vectors)

    return {
        "symbol": sym,
        "scope": scope_norm,
        "n": n,
        "query": {
            "sector": query.get("sector"),
            "phase_label": query.get("phase_label"),
            "momentum_classification": query.get("classification"),
            "market_cap_band": query.get("market_cap_band_label"),
            "feature_count": query.get("feature_count"),
        },
        "peers": top,
        "signal_scope": signal_scope,
        "methodology": _methodology(),
        "data_gaps": gaps,
        "meta": {
            "candidate_count": len([c for c in candidates if c != sym]),
            "compared_count": len(peer_rows),
            "computed_at": datetime.now(timezone.utc).isoformat(),
        },
    }
