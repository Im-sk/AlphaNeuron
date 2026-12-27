"""A3 — Sector relative ranking for tracked symbols (watchlist + holdings).

The combined rank is made of three things every stock can be judged on alike:
  growth   sales and profit growth
  quality  ROE, ROCE, operating margin, debt to equity (debt is skipped for lenders),
           plus a bonus for a debt-free company doing very well, less a small amount for pledged shares
           (smaller companies often pledge to fund working capital, so it is a mark, not a verdict)
  momentum momentum_score: 35% price, 40% institutional score, 15% delivery, 10% volume

Kept out of the rank on purpose, and shown beside it:
  valuation          P/E against the sector's middle P/E — expensive is not the same as weak
  growth_visibility  and mps: mostly the same growth and margin figures again unless research is typed in,
                     so they would count growth twice

Peers are the watchlist and holdings in the same sector. A measure needs two peers with a value.
Never raises — missing data → null fields + data_gaps.
"""

from __future__ import annotations

import logging
from statistics import median
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Holding,
    InstitutionalMomentum,
    MultibaggerResearch,
    PortfolioScoreSnapshot,
    PriceCache,
    ScreenerCache,
    StockFundamentals,
    StockMomentum,
    StockUnifiedSnapshot,
    WatchlistItem,
)
from .growth_pillars import compute_growth_pillars, compute_growth_visibility_detailed, compute_mps_detailed
from .symbols import plain_symbol

RANK_METRICS = ("growth", "quality", "momentum_score")
# pillar -> ((field, higher_is_better), ...)
PILLARS: dict[str, tuple[tuple[str, bool], ...]] = {
    "growth": (("sales_growth", True), ("profit_growth", True)),
    "quality": (("roe", True), ("roce", True), ("operating_margin", True), ("debt_to_equity", False)),
}
NO_DEBT_TEST_SECTORS = ("Financial Services",)  # borrowing is a lender's raw material
EXPENSIVE_ABOVE, CHEAP_BELOW = 1.25, 0.8        # P/E as a multiple of the sector's middle P/E
DEBT_FREE_MAX = 0.1            # debt to equity at or below this counts as debt-free
STRONG_ROCE, STRONG_PROFIT_GROWTH = 20.0, 15.0  # "working very well", both needed
DEBT_FREE_BONUS = 10.0          # quality points
PLEDGE_POINTS_PER_PCT = 0.1     # quality points lost per 1% of promoter holding pledged (10 at most)
COMPOSITE_WEIGHT = 1.0
MIN_PARTS = 2                                   # combined rank needs two of the three
MIN_PEERS = 6                                   # fewer ranked stocks than this: too few to compare

FUNDAMENTAL_INPUTS = ("sales_growth", "profit_growth", "roce", "operating_margin", "debt_to_equity", "pe")


_plain = plain_symbol
logger = logging.getLogger(__name__)


def _lookup_price_cache(db: Session, plain: str) -> Optional[PriceCache]:
    for key in (f"{plain}.NS", f"{plain}.BO", plain):
        row = db.get(PriceCache, key)
        if row is not None:
            return row
    return None


def tracked_symbols(db: Session) -> list[str]:
    """Union of watchlist + holdings, bare uppercase symbols, stable order."""
    seen: dict[str, None] = {}
    for s in db.scalars(select(WatchlistItem.symbol)).all():
        seen[_plain(s)] = None
    for s in db.scalars(select(Holding.symbol).distinct()).all():
        seen[_plain(s)] = None
    return list(seen.keys())


def _bulk_metric_inputs(
    db: Session,
    symbols: list[str],
) -> dict[str, dict[str, Any]]:
    """Load per-symbol ranking inputs: unified first, source-table fallbacks for NULLs."""
    if not symbols:
        return {}

    out: dict[str, dict[str, Any]] = {
        s: {
            "sector": None,
            "momentum_score": None,
            "growth_visibility": None,
            "mps": None,
            "roe": None,
            "pledged_pct": None,
            **{f: None for f in FUNDAMENTAL_INPUTS},
        }
        for s in symbols
    }

    unified_rows = db.scalars(
        select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(symbols))
    ).all()
    for r in unified_rows:
        plain = _plain(r.symbol)
        if plain not in out:
            continue
        out[plain]["sector"] = r.sector
        out[plain]["momentum_score"] = r.momentum_score
        out[plain]["growth_visibility"] = r.growth_visibility
        out[plain]["mps"] = r.mps
        out[plain]["roe"] = r.roe

    need_mom = [s for s in symbols if out[s]["momentum_score"] is None]
    if need_mom:
        for r in db.scalars(select(StockMomentum).where(StockMomentum.symbol.in_(need_mom))).all():
            plain = _plain(r.symbol)
            if plain in out and out[plain]["momentum_score"] is None and r.momentum_score is not None:
                out[plain]["momentum_score"] = r.momentum_score

    need_pie = [
        s for s in symbols
        if out[s]["growth_visibility"] is None or out[s]["mps"] is None
    ]
    if need_pie:
        pie_rows = db.scalars(
            select(PortfolioScoreSnapshot)
            .where(PortfolioScoreSnapshot.symbol.in_(need_pie))
            .order_by(PortfolioScoreSnapshot.score_date.desc())
        ).all()
        seen_pie: set[str] = set()
        for r in pie_rows:
            plain = _plain(r.symbol)
            if plain not in out or plain in seen_pie:
                continue
            seen_pie.add(plain)
            if out[plain]["growth_visibility"] is None and r.growth_visibility is not None:
                out[plain]["growth_visibility"] = r.growth_visibility
            if out[plain]["mps"] is None and r.mps is not None:
                out[plain]["mps"] = r.mps

    need_roe = [s for s in symbols if out[s]["roe"] is None]
    if need_roe:
        for r in db.scalars(
            select(StockFundamentals).where(StockFundamentals.symbol.in_(need_roe))
        ).all():
            plain = _plain(r.symbol)
            if plain in out and out[plain]["roe"] is None and r.roe is not None:
                out[plain]["roe"] = r.roe
        still = [s for s in need_roe if out[s]["roe"] is None]
        if still:
            for r in db.scalars(
                select(ScreenerCache).where(ScreenerCache.symbol.in_(still))
            ).all():
                plain = _plain(r.symbol)
                if (
                    plain in out
                    and out[plain]["roe"] is None
                    and r.fetch_status == "ok"
                    and r.roe is not None
                ):
                    out[plain]["roe"] = r.roe
        still = [s for s in need_roe if out[s]["roe"] is None]
        for plain in still:
            pc = _lookup_price_cache(db, plain)
            if pc is not None and pc.roe is not None:
                out[plain]["roe"] = pc.roe

    for r in db.scalars(select(StockFundamentals).where(StockFundamentals.symbol.in_(symbols))).all():
        plain = _plain(r.symbol)
        if plain in out:
            for field in FUNDAMENTAL_INPUTS:
                out[plain][field] = getattr(r, field)

    for r in db.scalars(select(InstitutionalMomentum).where(InstitutionalMomentum.symbol.in_(symbols))).all():
        plain = _plain(r.symbol)
        if plain in out:
            out[plain]["pledged_pct"] = r.pledged_pct

    need_sector = [s for s in symbols if not out[s]["sector"]]
    for plain in need_sector:
        pc = _lookup_price_cache(db, plain)
        if pc is not None and pc.sector:
            out[plain]["sector"] = pc.sector

    return out


def _metric_value(metrics: Optional[dict[str, Any]], metric: str) -> Optional[float]:
    if metrics is None:
        return None
    val = metrics.get(metric)
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _percentile_and_rank(
    values: list[tuple[str, float]],
    symbol: str,
) -> tuple[Optional[float], Optional[int], int]:
    """Higher is better. Percentile = fraction of peers ≤ self × 100.

    Returns (percentile, rank_1_based, n). Equal values share a rank and the next
    rank is skipped (1, 1, 3).
    """
    n = len(values)
    mine = dict(values).get(symbol)
    if mine is None:
        return None, None, n
    pct = round(100.0 * sum(1 for _, v in values if v <= mine) / n, 1)
    return pct, 1 + sum(1 for _, v in values if v > mine), n


def _band(rank: Optional[int], n: int) -> Optional[str]:
    """Top / middle / bottom third of the ranked peers; None when there are too few."""
    if rank is None or n < MIN_PEERS:
        return None
    third = round(n / 3)
    return "top" if rank <= third else "bottom" if rank > n - third else "middle"


def _debt_free_and_strong(m: Optional[dict[str, Any]], sector: Optional[str]) -> bool:
    if sector in NO_DEBT_TEST_SECTORS:
        return False
    debt, roce, growth = (_metric_value(m, f) for f in ("debt_to_equity", "roce", "profit_growth"))
    if debt is None or roce is None or growth is None:
        return False
    return debt <= DEBT_FREE_MAX and roce >= STRONG_ROCE and growth >= STRONG_PROFIT_GROWTH


def _peer_scores(
    peers: list[str], metric_map: dict[str, dict[str, Any]], sector: str
) -> dict[str, dict[str, float]]:
    """{symbol: {growth, quality, momentum_score}} — the raw score of each part, before ranking."""
    out: dict[str, dict[str, float]] = {p: {} for p in peers}
    for pillar, fields in PILLARS.items():
        parts: dict[str, list[float]] = {p: [] for p in peers}
        for field, higher_better in fields:
            if field == "debt_to_equity" and sector in NO_DEBT_TEST_SECTORS:
                continue
            sign = 1.0 if higher_better else -1.0
            pairs = [(p, sign * v) for p in peers if (v := _metric_value(metric_map.get(p), field)) is not None]
            if len(pairs) < 2:
                continue
            for p, _ in pairs:
                parts[p].append(_percentile_and_rank(pairs, p)[0])
        for p, values in parts.items():
            if values:
                out[p][pillar] = sum(values) / len(values)
    for p in peers:
        if "quality" not in out[p]:
            continue
        if _debt_free_and_strong(metric_map.get(p), sector):
            out[p]["quality"] += DEBT_FREE_BONUS
        pledged = _metric_value(metric_map.get(p), "pledged_pct")
        if pledged:
            out[p]["quality"] -= min(pledged, 100.0) * PLEDGE_POINTS_PER_PCT
    for p in peers:
        v = _metric_value(metric_map.get(p), "momentum_score")
        if v is not None:
            out[p]["momentum_score"] = v
    return out


def _standing(scores: dict[str, dict[str, float]]) -> dict[str, dict[str, Any]]:
    """Percentile and rank of every part and of the combined figure, for each peer."""
    result: dict[str, dict[str, Any]] = {p: {"metrics": {}} for p in scores}
    for metric in RANK_METRICS:
        pairs = [(p, s[metric]) for p, s in scores.items() if metric in s]
        for p in scores:
            pct, rank, _ = _percentile_and_rank(pairs, p) if len(pairs) >= 2 else (None, None, 0)
            result[p]["metrics"][metric] = {"percentile": pct, "rank": rank, "n": len(pairs)}
    combined = {}
    for p in scores:
        pcts = {m: v["percentile"] for m, v in result[p]["metrics"].items() if v["percentile"] is not None}
        if len(pcts) >= MIN_PARTS:
            combined[p] = round(sum(pcts.values()) / len(pcts), 1)
        result[p]["used"] = list(pcts)
    for p in scores:
        rank = _percentile_and_rank(list(combined.items()), p)[1] if len(combined) >= 2 else None
        result[p]["composite"] = {"percentile": combined.get(p), "rank": rank, "n": len(combined),
                                  "band": _band(rank, len(combined)), "too_few": len(combined) < MIN_PEERS,
                                  "metrics_used": result[p]["used"] if p in combined else [],
                                  "weight": COMPOSITE_WEIGHT}
    return result


def _detail(metric: str, m: dict[str, Any]) -> str:
    """The real figures behind a part, in words."""
    def have(field: str, text: str) -> str:
        v = m.get(field)
        return "" if v is None else text.format(v)

    if metric == "growth":
        parts = (have("sales_growth", "sales {:+.0f}%"), have("profit_growth", "profit {:+.0f}%"))
    elif metric == "quality":
        parts = (have("roe", "ROE {:.1f}%"), have("roce", "ROCE {:.1f}%"),
                 have("operating_margin", "margin {:.0f}%"), have("debt_to_equity", "debt {:.2f}x equity"),
                 have("pledged_pct", "{:.1f}% of promoter shares pledged") if m.get("pledged_pct") else "")
    else:
        parts = (have("momentum_score", "score {:.0f} of 100 from price, institutions and delivery"),)
    return ", ".join(x for x in parts if x)


def _valuation(symbol: str, peers: list[str], metric_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    pes = [v for p in peers if (v := _metric_value(metric_map.get(p), "pe")) is not None and v > 0]
    pe = _metric_value(metric_map.get(symbol), "pe")
    mid = median(pes) if len(pes) >= 3 else None
    label = None
    if pe is not None and pe > 0 and mid:
        ratio = pe / mid
        label = "expensive" if ratio > EXPENSIVE_ABOVE else "cheap" if ratio < CHEAP_BELOW else "in_line"
    return {"pe": pe, "sector_pe": None if mid is None else round(mid, 1), "label": label}


def _forward(db: Session, symbols: list[str], metric_map: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Growth visibility and MPS with the share of their inputs that really has data."""
    def rows(model):
        return {_plain(r.symbol): r for r in db.scalars(select(model).where(model.symbol.in_(symbols))).all()}

    fund, inst, manual = rows(StockFundamentals), rows(InstitutionalMomentum), rows(MultibaggerResearch)
    out = {}
    for s in symbols:
        pillars = compute_growth_pillars(fund.get(s), inst.get(s), manual.get(s))
        gv = compute_growth_visibility_detailed(pillars, fund.get(s), manual.get(s))
        mps, _ = compute_mps_detailed(pillars, fund.get(s))
        stored = metric_map.get(s) or {}
        out[s] = {
            "growth_visibility": stored.get("growth_visibility") or (gv.score if fund.get(s) else None),
            "mps": stored.get("mps") or (mps.score if fund.get(s) else None),
            "inputs_pct": round(gv.coverage * 100),
            "research_entered": s in manual,
        }
    return out


def build_sector_ranking(
    db: Session,
    symbols: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Rank requested (or all tracked) symbols vs sector peers. Never raises."""
    try:
        return _build_sector_ranking(db, symbols)
    except Exception as exc:  # noqa: BLE001
        logger.exception("sector ranking failed")
        return {"count": 0, "items": [], "assumptions": _assumptions(),
                "data_gaps": [f"sector_ranking_error:{type(exc).__name__}"]}


def _assumptions() -> dict[str, Any]:
    return {
        "metrics": list(RANK_METRICS),
        "composite": "equal_weight_mean_of_growth_quality_momentum_percentiles",
        "valuation": "shown separately, not part of the rank",
        "peer_universe": "watchlist_union_holdings",
    }


def _build_sector_ranking(db: Session, symbols: Optional[list[str]]) -> dict[str, Any]:
    tracked = tracked_symbols(db)
    if not tracked:
        return {"count": 0, "items": [], "assumptions": _assumptions(), "data_gaps": ["no_tracked_symbols"]}

    foci = list(dict.fromkeys(_plain(s) for s in symbols)) if symbols else list(tracked)
    metric_map = _bulk_metric_inputs(db, list(dict.fromkeys([*tracked, *foci])))
    by_sector: dict[str, list[str]] = {}
    for plain in tracked:
        if sec := metric_map[plain]["sector"]:
            by_sector.setdefault(sec, []).append(plain)

    forward = _forward(db, foci, metric_map)
    cache: dict[tuple[str, ...], dict[str, dict[str, Any]]] = {}
    items: list[dict[str, Any]] = []
    gaps: list[str] = []
    for plain in foci:
        m = metric_map[plain]
        sec = m["sector"]
        item = {"symbol": plain, "sector": sec, "peer_count": 0, "forward": forward[plain],
                "valuation": {"pe": m.get("pe"), "sector_pe": None, "label": None}, "data_gaps": []}
        if not sec:
            item["metrics"] = {k: {"value": None, "percentile": None, "rank": None, "n": 0, "detail": _detail(k, m)}
                               for k in RANK_METRICS}
            item["composite"] = {"percentile": None, "rank": None, "n": 0, "metrics_used": [],
                                 "band": None, "too_few": True}
            item["data_gaps"].append("missing_sector")
            gaps.append(f"{plain}:missing_sector")
            items.append(item)
            continue

        peers = by_sector.get(sec, [])
        peers = peers if plain in peers else [*peers, plain]   # an untracked stock is compared with the tracked ones
        key = (sec, *peers)
        if key not in cache:
            scores = _peer_scores(peers, metric_map, sec)
            standing = _standing(scores)
            for p in peers:
                standing[p]["scores"] = scores[p]
            cache[key] = standing
        mine = cache[key][plain]
        item["peer_count"] = len(peers)
        item["valuation"] = _valuation(plain, peers, metric_map)
        item["composite"] = mine["composite"]
        item["metrics"] = {}
        for metric in RANK_METRICS:
            value = mine["scores"].get(metric)
            detail = _detail(metric, m)
            if metric == "quality" and value is not None and _debt_free_and_strong(m, sec):
                detail += " · bonus: debt-free and strong"
            item["metrics"][metric] = {"value": None if value is None else round(value, 1),
                                       "detail": detail, **mine["metrics"][metric]}
            if value is None:
                item["data_gaps"].append(f"missing_{metric}")
        if item["composite"]["percentile"] is None:
            item["data_gaps"].append("composite_unavailable")
        items.append(item)

    return {"count": len(items), "items": items, "assumptions": _assumptions(), "data_gaps": gaps}


def build_sector_ranking_for_symbol(db: Session, symbol: str) -> dict[str, Any]:
    """Convenience wrapper returning a single-symbol payload."""
    plain = _plain(symbol)
    result = build_sector_ranking(db, symbols=[plain])
    item = next((i for i in result["items"] if i["symbol"] == plain), None)
    return {
        "symbol": plain,
        "ranking": item,
        "assumptions": result["assumptions"],
        "data_gaps": list(
            dict.fromkeys(
                (result.get("data_gaps") or [])
                + ((item or {}).get("data_gaps") or [])
            )
        ),
    }
