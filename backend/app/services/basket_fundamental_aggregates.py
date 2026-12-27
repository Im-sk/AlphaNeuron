"""KPI basket-level fundamental aggregates (A4).

For each basket's *current* members (latest membership-log entry, else live
top-N scores) compute equal-weight fundamental KPIs:

  - PE — harmonic mean (portfolio_math.harmonic_pe); PE ≤ 0 skipped (reported)
  - ROE / ROCE / operating margin / net margin / sales & profit growth — arithmetic
  - D/E — median (plain ratio)
  - Piotroski F-Score — arithmetic mean via quality_scores.get_quality_scores
  - Sector concentration — top-sector share + HHI
  - Overlap with user holdings — count + symbols

Data: stock_unified_snapshot first (already canonical PERCENT / plain D/E),
then stock_fundamentals via units.normalize_pct. Never raises — gaps reported.
"""

from __future__ import annotations

import copy
import logging
import statistics
import threading
import time
from collections import Counter
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Holding,
    KpiBasketMembershipLog,
    PriceCache,
    StockFundamentals,
    StockUnifiedSnapshot,
)
from .basket_service import current_top_n_by_kpi, load_membership_log
from .portfolio import _resolve_account_ids
from .quality_scores import get_quality_scores
from .portfolio_math import (
    METRIC_FIELDS,
    PE_METHOD_NOTE,
    harmonic_pe,
    metrics_from_fundamentals as _extract_from_fundamentals,
    metrics_from_unified as _extract_from_unified,
)
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

BASKET_IDS: tuple[str, ...] = ("momentum", "trend", "fundamental")


_plain = plain_symbol


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _coverage(used: int, total: int) -> dict[str, Any]:
    pct = round(100.0 * used / total, 2) if total > 0 else None
    return {"used": used, "total": total, "pct": pct}


def _metric_block(
    *,
    value: Optional[float],
    used: int,
    total: int,
    method: str,
    note: Optional[str] = None,
    excluded_negative: int = 0,
) -> dict[str, Any]:
    block: dict[str, Any] = {
        "value": round(value, 4) if value is not None else None,
        "coverage": _coverage(used, total),
        "method": method,
    }
    if note:
        block["note"] = note
    if excluded_negative:
        block["excluded_negative"] = excluded_negative
    return block


def _arith_mean(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return sum(values) / len(values)


def _harmonic_pe(values: list[float]) -> Optional[float]:
    """Equal-weight harmonic mean of positive PEs: n / Σ(1/PE)."""
    return harmonic_pe((v, 1.0) for v in values)


def _median(values: list[float]) -> Optional[float]:
    if not values:
        return None
    return float(statistics.median(values))


def resolve_current_members(
    db: Session,
    basket_id: str,
    top_n: int,
) -> tuple[list[str], str, Optional[date]]:
    """Return (symbols, resolution_method, as_of_date).

    Prefer the latest ``kpi_basket_membership_log`` row for (series_id, top_n);
    fall back to live watchlist top-N scores.
    """
    sid = (basket_id or "").strip().lower()
    tn = max(1, min(int(top_n), 50))
    try:
        timeline = load_membership_log(db, sid, tn)
        if timeline:
            d, syms = timeline[-1]
            cleaned = [_plain(s) for s in (syms or []) if _plain(s)]
            return cleaned, "membership_log", d
    except Exception as exc:  # noqa: BLE001
        logger.debug("membership_log resolve failed for %s/%s: %s", sid, tn, exc)

    try:
        live = current_top_n_by_kpi(db, tn)
        cleaned = [_plain(s) for s in (live.get(sid) or []) if _plain(s)]
        return cleaned, "live_scores", None
    except Exception as exc:  # noqa: BLE001
        logger.debug("live_scores resolve failed for %s/%s: %s", sid, tn, exc)
        return [], "none", None


def _holding_symbols(db: Session, accounts_param: Optional[str]) -> set[str]:
    try:
        account_ids = _resolve_account_ids(db, accounts_param)
        if not account_ids:
            return set()
        rows = db.scalars(select(Holding).where(Holding.account_id.in_(account_ids))).all()
        return {_plain(h.symbol) for h in rows if _plain(h.symbol)}
    except Exception as exc:  # noqa: BLE001
        logger.debug("holding symbol resolve failed: %s", exc)
        return set()


def _sector_concentration(
    sectors: list[str],
    n_members: int,
) -> dict[str, Any]:
    """Equal-weight sector shares → top share + HHI (0–1 scale)."""
    if n_members <= 0 or not sectors:
        return {
            "top_sector": None,
            "top_sector_share": None,
            "hhi": None,
            "coverage": _coverage(0, n_members),
            "breakdown": [],
        }
    counts = Counter(sectors)
    shares = {sec: cnt / n_members for sec, cnt in counts.items()}
    top_sec, top_cnt = counts.most_common(1)[0]
    hhi = sum(s * s for s in shares.values())
    breakdown = [
        {"sector": sec, "count": cnt, "share": round(cnt / n_members, 4)}
        for sec, cnt in counts.most_common()
    ]
    return {
        "top_sector": top_sec,
        "top_sector_share": round(top_cnt / n_members, 4),
        "hhi": round(hhi, 4),
        "coverage": _coverage(len(sectors), n_members),
        "breakdown": breakdown,
    }


def _empty_basket(
    basket_id: str,
    top_n: int,
    *,
    members: Optional[list[str]] = None,
    method: str = "none",
    member_as_of: Optional[date] = None,
    data_gaps: Optional[list[str]] = None,
) -> dict[str, Any]:
    n = len(members or [])
    gaps = list(data_gaps or [])
    if n == 0 and "no_members" not in gaps:
        gaps.append("no_members")
    metrics = {
        "pe": _metric_block(value=None, used=0, total=n, method="harmonic"),
        "roe": _metric_block(value=None, used=0, total=n, method="arithmetic"),
        "roce": _metric_block(value=None, used=0, total=n, method="arithmetic"),
        "operating_margin": _metric_block(value=None, used=0, total=n, method="arithmetic"),
        "net_margin": _metric_block(value=None, used=0, total=n, method="arithmetic"),
        "sales_growth": _metric_block(value=None, used=0, total=n, method="arithmetic"),
        "profit_growth": _metric_block(value=None, used=0, total=n, method="arithmetic"),
        "debt_to_equity": _metric_block(value=None, used=0, total=n, method="median"),
        "piotroski": _metric_block(value=None, used=0, total=n, method="arithmetic"),
    }
    return {
        "basket_id": basket_id,
        "top_n": top_n,
        "members": list(members or []),
        "member_count": n,
        "member_resolution": method,
        "member_as_of": member_as_of.isoformat() if member_as_of else None,
        "weighting": "equal",
        "metrics": metrics,
        "sector_concentration": _sector_concentration([], n),
        "overlap": {"count": 0, "symbols": [], "holding_universe": 0},
        "sources": {"unified": 0, "fundamentals": 0, "missing": n},
        "data_gaps": gaps,
        "as_of": _iso(datetime.now(timezone.utc)),
        "methodology": {
            "pe": f"equal-weight {PE_METHOD_NOTE}",
            "margins_growth_roe": "equal-weight arithmetic mean",
            "debt_to_equity": "median (plain ratio)",
            "piotroski": "mean of available F-Scores (financial_statement_year)",
            "sector": "equal-weight share of members with known sector; HHI = Σ share²",
            "units": "PERCENT for ROE/ROCE/margins/growth; D/E plain ratio; PE multiple",
            "data_source": (
                "stock_unified_snapshot (Screener-enriched when present) → "
                "stock_fundamentals + units.normalize_pct"
            ),
        },
    }


def compute_basket_aggregates(
    db: Session,
    basket_id: str,
    *,
    top_n: int = 7,
    accounts: Optional[str] = "all",
) -> dict[str, Any]:
    """Compute fundamental aggregates for one KPI basket. Never raises."""
    sid = (basket_id or "").strip().lower()
    tn = max(1, min(int(top_n or 7), 50))
    accounts_param = (accounts or "all").strip() or "all"

    try:
        if sid not in BASKET_IDS:
            return _empty_basket(
                sid or "unknown",
                tn,
                data_gaps=[f"unknown_basket_id:{sid or 'empty'}"],
            )

        members, method, member_as_of = resolve_current_members(db, sid, tn)
        if not members:
            return _empty_basket(sid, tn, members=[], method=method, member_as_of=member_as_of)

        n = len(members)
        data_gaps: list[str] = []

        unified_rows = {
            _plain(r.symbol): r
            for r in db.scalars(
                select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(members))
            ).all()
        }
        fund_rows = {
            _plain(r.symbol): r
            for r in db.scalars(
                select(StockFundamentals).where(StockFundamentals.symbol.in_(members))
            ).all()
        }
        # Sector fallback from price_cache
        price_sectors: dict[str, str] = {}
        try:
            for pr in db.scalars(select(PriceCache)).all():
                plain = _plain(pr.symbol)
                if plain in members and pr.sector and plain not in price_sectors:
                    price_sectors[plain] = pr.sector
        except Exception as exc:  # noqa: BLE001
            logger.debug("price_cache sector scan failed: %s", exc)

        pe_vals: list[float] = []
        pe_neg = 0
        arith_buckets: dict[str, list[float]] = {
            "roe": [],
            "roce": [],
            "operating_margin": [],
            "net_profit_margin": [],
            "sales_growth": [],
            "profit_growth": [],
        }
        de_vals: list[float] = []
        pio_vals: list[float] = []
        sectors: list[str] = []
        src_unified = 0
        src_fund = 0
        src_missing = 0
        missing_fundamentals: list[str] = []

        for sym in members:
            u = unified_rows.get(sym)
            f = fund_rows.get(sym)
            metrics: Optional[dict[str, Any]] = None
            if u is not None and any(getattr(u, fld, None) is not None for fld in METRIC_FIELDS):
                metrics = _extract_from_unified(u)
                src_unified += 1
            elif f is not None and any(getattr(f, fld, None) is not None for fld in METRIC_FIELDS):
                metrics = _extract_from_fundamentals(f)
                src_fund += 1
            else:
                src_missing += 1
                missing_fundamentals.append(sym)

            sector: Optional[str] = None
            if metrics:
                sector = metrics.get("sector") or price_sectors.get(sym)
                pe = metrics.get("pe")
                if pe is not None:
                    try:
                        pe_f = float(pe)
                    except (TypeError, ValueError):
                        pe_f = None
                    if pe_f is not None:
                        if pe_f <= 0:
                            pe_neg += 1
                        else:
                            pe_vals.append(pe_f)
                for key in arith_buckets:
                    v = metrics.get(key)
                    if v is None:
                        continue
                    try:
                        arith_buckets[key].append(float(v))
                    except (TypeError, ValueError):
                        pass
                de = metrics.get("debt_to_equity")
                if de is not None:
                    try:
                        de_vals.append(float(de))
                    except (TypeError, ValueError):
                        pass
            else:
                sector = price_sectors.get(sym)

            if sector:
                sectors.append(sector)

            # Piotroski — read-only via quality_scores
            try:
                qs = get_quality_scores(db, sym, allow_network=False)
                score = (qs.get("piotroski") or {}).get("score")
                if score is not None:
                    pio_vals.append(float(score))
            except Exception as exc:  # noqa: BLE001
                logger.debug("piotroski for %s failed: %s", sym, exc)

        if missing_fundamentals:
            data_gaps.append(f"missing_fundamentals:{','.join(missing_fundamentals)}")
        if pe_neg:
            data_gaps.append(f"pe_negative:{pe_neg}")
        if len(pio_vals) < n:
            data_gaps.append(f"piotroski_coverage:{len(pio_vals)}/{n}")
        if len(sectors) < n:
            data_gaps.append(f"sector_coverage:{len(sectors)}/{n}")

        pe_note = f"excluded {pe_neg} PE≤0" if pe_neg else None

        metrics_out = {
            "pe": _metric_block(
                value=_harmonic_pe(pe_vals),
                used=len(pe_vals),
                total=n,
                method="harmonic",
                note=pe_note,
                excluded_negative=pe_neg,
            ),
            "roe": _metric_block(
                value=_arith_mean(arith_buckets["roe"]),
                used=len(arith_buckets["roe"]),
                total=n,
                method="arithmetic",
            ),
            "roce": _metric_block(
                value=_arith_mean(arith_buckets["roce"]),
                used=len(arith_buckets["roce"]),
                total=n,
                method="arithmetic",
            ),
            "operating_margin": _metric_block(
                value=_arith_mean(arith_buckets["operating_margin"]),
                used=len(arith_buckets["operating_margin"]),
                total=n,
                method="arithmetic",
            ),
            "net_margin": _metric_block(
                value=_arith_mean(arith_buckets["net_profit_margin"]),
                used=len(arith_buckets["net_profit_margin"]),
                total=n,
                method="arithmetic",
            ),
            "sales_growth": _metric_block(
                value=_arith_mean(arith_buckets["sales_growth"]),
                used=len(arith_buckets["sales_growth"]),
                total=n,
                method="arithmetic",
            ),
            "profit_growth": _metric_block(
                value=_arith_mean(arith_buckets["profit_growth"]),
                used=len(arith_buckets["profit_growth"]),
                total=n,
                method="arithmetic",
            ),
            "debt_to_equity": _metric_block(
                value=_median(de_vals),
                used=len(de_vals),
                total=n,
                method="median",
            ),
            "piotroski": _metric_block(
                value=_arith_mean(pio_vals),
                used=len(pio_vals),
                total=n,
                method="arithmetic",
            ),
        }

        holding_syms = _holding_symbols(db, accounts_param)
        overlap_syms = sorted(set(members) & holding_syms)

        result = _empty_basket(
            sid, tn, members=members, method=method, member_as_of=member_as_of
        )
        result["metrics"] = metrics_out
        result["sector_concentration"] = _sector_concentration(sectors, n)
        result["overlap"] = {
            "count": len(overlap_syms),
            "symbols": overlap_syms,
            "holding_universe": len(holding_syms),
            "accounts": accounts_param,
        }
        result["sources"] = {
            "unified": src_unified,
            "fundamentals": src_fund,
            "missing": src_missing,
        }
        result["data_gaps"] = data_gaps
        return result
    except Exception as exc:  # noqa: BLE001
        logger.exception("compute_basket_aggregates failed for %s: %s", basket_id, exc)
        return _empty_basket(
            sid or "unknown",
            tn,
            data_gaps=[f"internal_error:{type(exc).__name__}"],
        )


_AGG_TTL_S = 60.0
_AGG_CACHE: dict[tuple, tuple[float, dict[str, Any]]] = {}
_AGG_LOCKS: dict[tuple, threading.Lock] = {}
_AGG_GUARD = threading.Lock()


def clear_aggregates_cache() -> None:
    with _AGG_GUARD:
        _AGG_CACHE.clear()


def compute_all_basket_aggregates(
    db: Session,
    *,
    top_n: int = 7,
    accounts: Optional[str] = "all",
    baskets: Optional[str] = "all",
) -> dict[str, Any]:
    """TTL-cached (60s) wrapper keyed by (accounts, top_n, baskets).

    Concurrent identical cold requests compute once (per-key lock); different
    keys never block each other.
    """
    tn = max(1, min(int(top_n or 7), 50))
    acc = (accounts or "all").strip() or "all"
    try:
        bind_id = id(db.get_bind())
    except Exception:  # noqa: BLE001
        bind_id = 0
    key = (bind_id, acc, tn, (baskets or "all").strip().lower())

    def _hit() -> Optional[dict[str, Any]]:
        with _AGG_GUARD:
            ent = _AGG_CACHE.get(key)
        if ent and time.monotonic() - ent[0] < _AGG_TTL_S:
            return copy.deepcopy(ent[1])
        return None

    cached = _hit()
    if cached is not None:
        return cached
    with _AGG_GUARD:
        lock = _AGG_LOCKS.setdefault(key, threading.Lock())
    with lock:
        cached = _hit()
        if cached is not None:
            return cached
        out = _compute_all_basket_aggregates_uncached(
            db, top_n=tn, accounts=acc, baskets=baskets
        )
        with _AGG_GUARD:
            _AGG_CACHE[key] = (time.monotonic(), out)
        return copy.deepcopy(out)


def _compute_all_basket_aggregates_uncached(
    db: Session,
    *,
    top_n: int = 7,
    accounts: Optional[str] = "all",
    baskets: Optional[str] = "all",
) -> dict[str, Any]:
    """Return aggregates for requested baskets (default: all three KPI series)."""
    tn = max(1, min(int(top_n or 7), 50))
    accounts_param = (accounts or "all").strip() or "all"
    raw = (baskets or "all").strip().lower()
    if raw in ("", "all", "*"):
        ids = list(BASKET_IDS)
    else:
        ids = []
        for part in raw.split(","):
            p = part.strip().lower()
            if p in BASKET_IDS and p not in ids:
                ids.append(p)
            elif p and p not in BASKET_IDS:
                ids.append(p)  # still compute → unknown_basket_id gap

    items = [
        compute_basket_aggregates(db, bid, top_n=tn, accounts=accounts_param) for bid in ids
    ]
    return {
        "top_n": tn,
        "accounts": accounts_param,
        "baskets": items,
        "as_of": _iso(datetime.now(timezone.utc)),
    }


def list_membership_log_basket_ids(db: Session) -> list[dict[str, Any]]:
    """Diagnostic helper: distinct (series_id, top_n) present in the membership log."""
    try:
        rows = db.execute(
            select(
                KpiBasketMembershipLog.series_id,
                KpiBasketMembershipLog.top_n,
            ).distinct()
        ).all()
        return [{"basket_id": r[0], "top_n": r[1]} for r in rows]
    except Exception as exc:  # noqa: BLE001
        logger.debug("list_membership_log_basket_ids failed: %s", exc)
        return []
