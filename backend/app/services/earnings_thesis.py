"""Earnings thesis tracker & guidance engine (AI_ARCHITECTURE §23.3).

Deterministic core: company GUIDANCE items are compared with ACTUALS that are
derived from data already in the DB (annual statements, unified snapshot /
stock_fundamentals, results calendar) or entered manually. Colours are
assigned ONLY by the rules below (never by an LLM). Price structure
(50/200 DMA, distance from 52w high) from ``ohlcv_daily`` is context only and
never changes a grade.

Lead integration (not applied from this lane):
    db.init_db:  from . import models_thesis_tracker  # noqa: F401
    main.py:     from .routers import earnings_thesis; app.include_router(earnings_thesis.router)
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Account,
    Holding,
    OhlcvDaily,
    StockFundamentals,
    StockResultsCalendar,
    StockUnifiedSnapshot,
)
from ..models_financials import FinancialStatementYear
from ..models_thesis_tracker import GuidanceItem, ThesisNote, ensure_table
from .units import normalize_pct

# ---------------------------------------------------------------------------
# Rules (echoed as ``rules`` in the API)
# ---------------------------------------------------------------------------

# tol_kind: "pp"  -> percentage points; "abs" -> absolute ratio units;
#           "rel" -> fraction of target magnitude.
# green_tol: shortfall <= green_tol  -> Green
# yellow_band: shortfall <= green_tol + yellow_band -> Yellow, else Red
METRICS: dict[str, dict[str, Any]] = {
    "revenue_growth_pct": {"label": "Revenue growth %", "unit": "%", "direction": "higher",
                           "tol_kind": "pp", "green_tol": 1.0, "yellow_band": 5.0, "derivable": True},
    "ebitda_margin_pct": {"label": "EBITDA margin %", "unit": "%", "direction": "higher",
                          "tol_kind": "pp", "green_tol": 0.5, "yellow_band": 2.5, "derivable": True},
    "pat_growth_pct": {"label": "PAT growth %", "unit": "%", "direction": "higher",
                       "tol_kind": "pp", "green_tol": 2.0, "yellow_band": 8.0, "derivable": True},
    "pat_margin_pct": {"label": "PAT margin %", "unit": "%", "direction": "higher",
                       "tol_kind": "pp", "green_tol": 0.5, "yellow_band": 2.0, "derivable": True},
    "debt_to_equity": {"label": "Debt / Equity (x)", "unit": "x", "direction": "lower",
                       "tol_kind": "abs", "green_tol": 0.05, "yellow_band": 0.25, "derivable": True},
    "order_book_value": {"label": "Order book value", "unit": "", "direction": "higher",
                         "tol_kind": "rel", "green_tol": 0.05, "yellow_band": 0.20, "derivable": False},
    "capex": {"label": "Capex", "unit": "", "direction": "higher",
              "tol_kind": "rel", "green_tol": 0.05, "yellow_band": 0.20, "derivable": False},
    "debt_reduction": {"label": "Debt reduction", "unit": "", "direction": "higher",
                       "tol_kind": "rel", "green_tol": 0.05, "yellow_band": 0.20, "derivable": False},
}

STALE_DAYS_MANUAL = 200      # manual actual older than this -> capped at Yellow
STALE_DAYS_SNAPSHOT = 45     # snapshot/fundamentals row older than this -> capped at Yellow
PRICE_STALE_DAYS = 10
HEAVY_WEIGHT = 3             # a Red on an item this heavy => thesis at risk
AT_RISK_RED_SHARE = 0.40     # weighted Red share of known items => at risk
WATCH_YELLOW_SHARE = 0.50    # weighted Yellow share of known items => watch
MIN_COVERAGE = 0.50          # fewer than this share of items gradable => watch
MAX_WEIGHT = 5
STATUS_RANK = {"green": 0, "yellow": 1, "red": 2}

PERIOD_RE = re.compile(r"^(?:Q([1-4]))?FY(\d{2})$")
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&\-]{0,29}$")

RULES: dict[str, Any] = {
    "statuses": ["green", "yellow", "red", "unknown"],
    "metrics": METRICS,
    "periods": "FYyy (e.g. FY27) or QnFYyy (e.g. Q2FY27); FY ends 31 Mar",
    "grading": (
        "shortfall = how far the actual is on the wrong side of the target "
        "(higher-better: target-actual; lower-better: actual-target; ranges use the "
        "low end for higher-better and the high end for lower-better). "
        "shortfall <= green_tol -> green; <= green_tol + yellow_band -> yellow; else red. "
        "A sign flip (positive target, actual <= 0 for higher-better) is red (contradicted). "
        "No actual -> unknown. Stale actual caps green at yellow."
    ),
    "stale_days": {"manual": STALE_DAYS_MANUAL, "snapshot": STALE_DAYS_SNAPSHOT},
    "rollup": {
        "weights": f"1..{MAX_WEIGHT} per item",
        "at_risk": f"any red item with weight >= {HEAVY_WEIGHT}, or weighted red share >= {AT_RISK_RED_SHARE}",
        "watch": (f"any red, or weighted yellow share >= {WATCH_YELLOW_SHARE}, "
                  f"or gradable coverage < {MIN_COVERAGE}"),
        "intact": "otherwise, with at least one green and no red",
        "unknown": "no gradable items",
    },
    "price_overlay": "context only (50/200 DMA, distance from 52w high); never changes grades",
}


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def normalize_symbol(symbol: str) -> str:
    s = (symbol or "").strip().upper()
    for suf in (".NS", ".BO", ".BSE", ".NSE"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    if not SYMBOL_RE.match(s):
        raise ValueError(f"Invalid symbol: {symbol!r}")
    return s


def parse_period(period: str) -> tuple[str, Optional[int], int]:
    """Return (normalised period, quarter or None, fiscal-year-end calendar year)."""
    p = (period or "").strip().upper()
    m = PERIOD_RE.match(p)
    if not m:
        raise ValueError(f"Invalid period {period!r}; use FY27 or Q2FY27")
    q = int(m.group(1)) if m.group(1) else None
    return p, q, 2000 + int(m.group(2))


def period_end(period: str) -> date:
    _, q, fy = parse_period(period)
    if q is None or q == 4:
        return date(fy, 3, 31)
    return {1: date(fy - 1, 6, 30), 2: date(fy - 1, 9, 30), 3: date(fy - 1, 12, 31)}[q]


def _finite(v: Any, name: str) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if not math.isfinite(f) or abs(f) > 1e12:
        raise ValueError(f"{name} out of range")
    return f


def _validate_fields(f: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "metric" in f:
        if f["metric"] not in METRICS:
            raise ValueError(f"Unknown metric {f['metric']!r}")
        out["metric"] = f["metric"]
    if "period" in f:
        out["period"] = parse_period(f["period"])[0]
    for k in ("target_value", "target_high", "miss_band"):
        if k in f:
            out[k] = None if f[k] is None else _finite(f[k], k)
    if "weight" in f and f["weight"] is not None:
        w = int(f["weight"])
        if not 1 <= w <= MAX_WEIGHT:
            raise ValueError(f"weight must be 1..{MAX_WEIGHT}")
        out["weight"] = w
    if out.get("miss_band") is not None and out["miss_band"] < 0:
        raise ValueError("miss_band must be >= 0")
    for k, n in (("source_note", 500), ("thesis_note", 1000), ("actual_note", 300)):
        if k in f:
            v = f[k]
            if v is not None and len(str(v)) > n:
                raise ValueError(f"{k} too long (max {n})")
            out[k] = None if v in (None, "") else str(v)
    for k in ("source_date", "actual_asof"):
        if k in f:
            v = f[k]
            if v is None or isinstance(v, date):
                out[k] = v
            else:
                try:
                    out[k] = date.fromisoformat(str(v)[:10])
                except ValueError:
                    raise ValueError(f"{k} must be YYYY-MM-DD")
    return out


def _check_range(d: dict[str, Any]) -> None:
    hi, lo = d.get("target_high"), d.get("target_value")
    if hi is not None and lo is not None and hi < lo:
        raise ValueError("target_high must be >= target_value")


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def add_guidance(db: Session, symbol: str, **fields: Any) -> GuidanceItem:
    ensure_table(db)
    sym = normalize_symbol(symbol)
    if "metric" not in fields or "period" not in fields or fields.get("target_value") is None:
        raise ValueError("metric, period and target_value are required")
    clean = _validate_fields(fields)
    _check_range(clean)
    item = GuidanceItem(symbol=sym, **clean)
    if item.weight is None:
        item.weight = 1
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def update_guidance(db: Session, item_id: int, **fields: Any) -> Optional[GuidanceItem]:
    ensure_table(db)
    item = db.get(GuidanceItem, item_id)
    if item is None:
        return None
    clean = _validate_fields(fields)
    if "target_value" in clean and clean["target_value"] is None:
        raise ValueError("target_value cannot be null")
    merged = {"target_value": item.target_value, "target_high": item.target_high, **clean}
    _check_range(merged)
    for k, v in clean.items():
        setattr(item, k, v)
    db.commit()
    db.refresh(item)
    return item


def delete_guidance(db: Session, item_id: int) -> bool:
    ensure_table(db)
    item = db.get(GuidanceItem, item_id)
    if item is None:
        return False
    db.delete(item)
    db.commit()
    return True


def set_actual(
    db: Session,
    item_id: int,
    value: Optional[float],
    asof: Optional[date] = None,
    note: Optional[str] = None,
) -> Optional[GuidanceItem]:
    """Set (or clear with value=None) the manual actual for an item."""
    ensure_table(db)
    item = db.get(GuidanceItem, item_id)
    if item is None:
        return None
    clean = _validate_fields({"actual_asof": asof, "actual_note": note})
    item.actual_value = None if value is None else _finite(value, "actual_value")
    item.actual_asof = clean["actual_asof"] if value is not None else None
    item.actual_note = clean["actual_note"] if value is not None else None
    db.commit()
    db.refresh(item)
    return item


def set_note(db: Session, symbol: str, note: Optional[str]) -> dict:
    ensure_table(db)
    sym = normalize_symbol(symbol)
    if note is not None and len(note) > 4000:
        raise ValueError("note too long (max 4000)")
    row = db.get(ThesisNote, sym)
    if row is None:
        row = ThesisNote(symbol=sym, note=note)
        db.add(row)
    else:
        row.note = note
    db.commit()
    return {"symbol": sym, "note": note}


def item_to_dict(item: GuidanceItem) -> dict:
    return {
        "id": item.id, "symbol": item.symbol, "metric": item.metric, "period": item.period,
        "target_value": item.target_value, "target_high": item.target_high,
        "weight": item.weight, "miss_band": item.miss_band,
        "source_note": item.source_note,
        "source_date": item.source_date.isoformat() if item.source_date else None,
        "thesis_note": item.thesis_note,
        "actual_value": item.actual_value,
        "actual_asof": item.actual_asof.isoformat() if item.actual_asof else None,
        "actual_note": item.actual_note,
    }


# ---------------------------------------------------------------------------
# Pure grading
# ---------------------------------------------------------------------------

def grade_value(
    metric: str,
    actual: Optional[float],
    target: float,
    target_high: Optional[float] = None,
    miss_band: Optional[float] = None,
    stale: bool = False,
) -> dict:
    """Deterministic grade. Returns status, shortfall, gap, reason."""
    spec = METRICS[metric]
    if actual is None or (isinstance(actual, float) and not math.isfinite(actual)):
        return {"status": "unknown", "shortfall": None, "gap": None, "reason": "no actual available"}

    lower = spec["direction"] == "lower"
    ref = (target_high if (lower and target_high is not None) else target)
    green_tol = spec["green_tol"]
    band = spec["yellow_band"] if miss_band is None else miss_band

    if lower:
        raw = actual - ref
    else:
        raw = ref - actual
    if spec["tol_kind"] == "rel":
        denom = abs(ref) or 1.0
        shortfall = raw / denom
    else:
        shortfall = raw
    gap = actual - ref

    contradicted = (not lower) and ref > 0 and actual <= 0 and spec["tol_kind"] in ("pp", "rel")
    if contradicted:
        status, reason = "red", "contradicted: actual is non-positive vs positive target"
    elif shortfall <= green_tol:
        status, reason = "green", "meeting or exceeding guidance within tolerance"
    elif shortfall <= green_tol + band:
        status, reason = "yellow", "within miss band"
    else:
        status, reason = "red", "missed beyond miss band"

    if stale and status == "green":
        status, reason = "yellow", "actual is stale; green capped at yellow"
    elif stale:
        reason += " (stale actual)"
    return {"status": status, "shortfall": round(shortfall, 4), "gap": round(gap, 4), "reason": reason}


def rollup(items: list[dict]) -> dict:
    """Weighted worst-of rollup. ``items`` need ``status`` and ``weight``."""
    n = len(items)
    known = [i for i in items if i["status"] in STATUS_RANK]
    total_w = sum(max(1, i.get("weight") or 1) for i in known)
    counts = {s: sum(1 for i in items if i["status"] == s) for s in ("green", "yellow", "red", "unknown")}
    if not known:
        return {"thesis_status": "unknown" if n else "none", "color": "unknown" if n else "none",
                "counts": counts, "coverage": 0.0, "red_share": 0.0, "yellow_share": 0.0,
                "reasons": ["no gradable guidance items"] if n else ["no guidance entered"]}
    w = lambda s: sum(max(1, i.get("weight") or 1) for i in known if i["status"] == s)  # noqa: E731
    red_share, yellow_share = w("red") / total_w, w("yellow") / total_w
    coverage = len(known) / n
    heavy_red = any(i["status"] == "red" and (i.get("weight") or 1) >= HEAVY_WEIGHT for i in known)
    reasons: list[str] = []
    if heavy_red or red_share >= AT_RISK_RED_SHARE:
        label, color = "at_risk", "red"
        reasons.append("heavy-weight red item" if heavy_red else f"red share {red_share:.0%}")
    elif counts["red"] or yellow_share >= WATCH_YELLOW_SHARE or coverage < MIN_COVERAGE:
        label, color = "watch", "yellow"
        if counts["red"]:
            reasons.append("at least one red item")
        if yellow_share >= WATCH_YELLOW_SHARE:
            reasons.append(f"yellow share {yellow_share:.0%}")
        if coverage < MIN_COVERAGE:
            reasons.append(f"only {len(known)}/{n} items gradable")
    else:
        label, color = "intact", "green"
        reasons.append("no red items; guidance largely met")
    return {"thesis_status": label, "color": color, "counts": counts,
            "coverage": round(coverage, 3), "red_share": round(red_share, 3),
            "yellow_share": round(yellow_share, 3), "reasons": reasons}


# ---------------------------------------------------------------------------
# Actuals derivation
# ---------------------------------------------------------------------------

def _to_date(v: Any) -> Optional[date]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else None


def _fs_rows(db: Session, symbol: str, fy: int) -> tuple[Optional[Any], Optional[Any]]:
    try:
        rows = db.scalars(
            select(FinancialStatementYear).where(
                FinancialStatementYear.symbol == symbol,
                FinancialStatementYear.fiscal_year.in_([fy, fy - 1]),
            )
        ).all()
    except Exception:  # noqa: BLE001 - table may not exist in a fresh DB
        db.rollback()
        return None, None
    by = {r.fiscal_year: r for r in rows}
    return by.get(fy), by.get(fy - 1)


def _snapshot_value(db: Session, symbol: str, field: str) -> Optional[dict]:
    uni = db.get(StockUnifiedSnapshot, symbol)
    if uni is not None and getattr(uni, field, None) is not None:
        v = normalize_pct(getattr(uni, field), field, "unified")
        ts = uni.fundamentals_updated_at or uni.snapshot_built_at
        return {"value": v, "asof": _to_date(ts), "src": "unified_snapshot"}
    fund = db.get(StockFundamentals, symbol)
    if fund is not None and getattr(fund, field, None) is not None:
        v = normalize_pct(getattr(fund, field), field, fund.source or "stock_fundamentals")
        return {"value": v, "asof": _to_date(fund.updated_at), "src": "stock_fundamentals"}
    return None


_SNAPSHOT_FIELD = {
    "revenue_growth_pct": "sales_growth",
    "pat_growth_pct": "profit_growth",
    "ebitda_margin_pct": "operating_margin",
    "pat_margin_pct": "net_profit_margin",
    "debt_to_equity": "debt_to_equity",
}


def _pct_change(cur: Optional[float], prev: Optional[float]) -> Optional[float]:
    if cur is None or prev is None or prev <= 0:
        return None
    return (cur / prev - 1.0) * 100.0


def derive_actual(db: Session, symbol: str, metric: str, period: str, today: date) -> dict:
    """Return {value, basis, asof, confidence, stale, note} (value None => not derivable)."""
    none = lambda note: {"value": None, "basis": None, "asof": None, "confidence": None,  # noqa: E731
                         "stale": False, "note": note}
    if not METRICS[metric]["derivable"]:
        return none("manual entry required for this metric")
    _, q, fy = parse_period(period)
    pend = period_end(period)

    if q is None:
        cur, prev = _fs_rows(db, symbol, fy)
        if cur is not None and pend < today:
            val: Optional[float] = None
            basis = "annual_statement"
            if metric == "revenue_growth_pct" and prev is not None:
                val = _pct_change(cur.revenue, prev.revenue)
            elif metric == "pat_growth_pct" and prev is not None:
                val = _pct_change(cur.net_income, prev.net_income)
            elif metric == "pat_margin_pct" and cur.revenue and cur.net_income is not None and cur.revenue > 0:
                val = cur.net_income / cur.revenue * 100.0
            elif metric == "ebitda_margin_pct" and cur.revenue and cur.ebit is not None and cur.revenue > 0:
                val, basis = cur.ebit / cur.revenue * 100.0, "ebit_margin_proxy"
            if val is not None:
                return {"value": round(val, 4), "basis": basis, "asof": pend, "confidence": "high",
                        "stale": False, "note": f"FY{fy % 100} reported statements"}
    else:
        cal = db.get(StockResultsCalendar, symbol)
        if cal is None or not cal.latest_quarter:
            return none("no results calendar entry; enter the actual manually")
        if cal.latest_quarter.strip().upper() != period:
            return none(f"latest reported quarter is {cal.latest_quarter}, not {period}")

    field = _SNAPSHOT_FIELD.get(metric)
    snap = _snapshot_value(db, symbol, field) if field else None
    if snap is None or snap["value"] is None:
        return none("no fundamentals snapshot value; enter the actual manually")
    if q is None and pend >= today:
        basis = "ttm_proxy_fy_in_progress"
    elif q is None:
        basis = "ttm_proxy"
    else:
        basis = "latest_quarter_snapshot"
    age = (today - snap["asof"]).days if snap["asof"] else None
    stale = age is None or age > STALE_DAYS_SNAPSHOT
    return {"value": round(float(snap["value"]), 4), "basis": basis, "asof": snap["asof"],
            "confidence": "low", "stale": stale,
            "note": f"{snap['src']} ({field}); proxy, not the exact period figure"}


# ---------------------------------------------------------------------------
# Price-structure overlay (context only)
# ---------------------------------------------------------------------------

def price_structure(db: Session, symbol: str, today: Optional[date] = None) -> dict:
    today = today or date.today()
    rows = db.execute(
        select(OhlcvDaily.trade_date, OhlcvDaily.close, OhlcvDaily.adjusted_close, OhlcvDaily.high)
        .where(OhlcvDaily.symbol == symbol)
        .order_by(OhlcvDaily.trade_date.desc())
        .limit(700)
    ).all()
    by_date: dict[date, tuple[float, Optional[float]]] = {}
    for d, close, adj, high in rows:
        px = adj if adj is not None else close
        if px is None or d in by_date:
            continue
        by_date[d] = (float(px), float(high) if high is not None else None)
    dates = sorted(by_date, reverse=True)
    out: dict[str, Any] = {"available": False, "last_close": None, "last_date": None,
                           "dma_50": None, "dma_200": None, "above_50": None, "above_200": None,
                           "pct_vs_200": None, "high_52w": None, "pct_from_52w_high": None,
                           "stale": True, "bars": len(dates)}
    if not dates:
        return out
    closes = [by_date[d][0] for d in dates]
    last = closes[0]
    out.update(available=True, last_close=round(last, 2), last_date=dates[0].isoformat(),
               stale=(today - dates[0]).days > PRICE_STALE_DAYS)
    if len(closes) >= 50:
        out["dma_50"] = round(sum(closes[:50]) / 50, 2)
        out["above_50"] = last >= out["dma_50"]
    if len(closes) >= 200:
        out["dma_200"] = round(sum(closes[:200]) / 200, 2)
        out["above_200"] = last >= out["dma_200"]
        out["pct_vs_200"] = round((last / out["dma_200"] - 1) * 100, 2)
    win = [d for d in dates if (dates[0] - d).days <= 365]
    highs = [(by_date[d][1] if by_date[d][1] is not None else by_date[d][0]) for d in win]
    if highs:
        h = max(highs)
        out["high_52w"] = round(h, 2)
        out["pct_from_52w_high"] = round((last / h - 1) * 100, 2) if h > 0 else None
    return out


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

def evaluate_item(db: Session, item: GuidanceItem, today: Optional[date] = None) -> dict:
    today = today or date.today()
    base = item_to_dict(item)
    spec = METRICS.get(item.metric)
    if spec is None:
        return {**base, "status": "unknown", "reason": "unknown metric", "actual": None}

    if item.actual_value is not None:
        asof = item.actual_asof
        stale = bool(asof and (today - asof).days > STALE_DAYS_MANUAL)
        actual = {"value": item.actual_value, "basis": "manual", "asof": asof,
                  "confidence": "high", "stale": stale, "note": item.actual_note or "manual entry"}
    else:
        actual = derive_actual(db, item.symbol, item.metric, item.period, today)

    g = grade_value(item.metric, actual["value"], item.target_value, item.target_high,
                    item.miss_band, stale=actual["stale"])
    if actual["value"] is None:
        g["reason"] = actual["note"] or g["reason"]
    exceeds = bool(
        actual["value"] is not None and item.target_high is not None
        and spec["direction"] == "higher" and actual["value"] > item.target_high
    )
    return {
        **base,
        "label": spec["label"], "unit": spec["unit"], "direction": spec["direction"],
        "status": g["status"], "reason": g["reason"],
        "shortfall": g["shortfall"], "gap": g["gap"], "exceeds_range": exceeds,
        "actual": {**actual, "asof": actual["asof"].isoformat() if actual["asof"] else None},
        "period_end": period_end(item.period).isoformat(),
    }


def evaluate_company(db: Session, symbol: str, today: Optional[date] = None,
                     include_price: bool = True) -> dict:
    ensure_table(db)
    sym = normalize_symbol(symbol)
    today = today or date.today()
    items = db.scalars(
        select(GuidanceItem).where(GuidanceItem.symbol == sym).order_by(GuidanceItem.id)
    ).all()
    evaluated = [evaluate_item(db, it, today) for it in items]
    note_row = db.get(ThesisNote, sym)
    cal = db.get(StockResultsCalendar, sym)
    return {
        "symbol": sym,
        "items": evaluated,
        "rollup": rollup(evaluated),
        "thesis_note": note_row.note if note_row else None,
        "latest_quarter": cal.latest_quarter if cal else None,
        "price_structure": price_structure(db, sym, today) if include_price else None,
        "rules": RULES,
    }


def _account_ids(db: Session, accounts: Optional[str]) -> list[int]:
    if accounts is None or accounts.strip().lower() in ("", "all"):
        return [a.id for a in db.scalars(select(Account)).all()]
    ids: list[int] = []
    for part in accounts.split(","):
        try:
            ids.append(int(part.strip()))
        except ValueError:
            continue
    return ids


def portfolio_overview(db: Session, accounts: Optional[str] = "all",
                       today: Optional[date] = None) -> dict:
    ensure_table(db)
    today = today or date.today()
    ids = _account_ids(db, accounts)
    held: set[str] = set()
    if ids:
        held = {
            (s or "").upper()
            for s in db.scalars(select(Holding.symbol).where(Holding.account_id.in_(ids))).all()
        }
    guided = {s for s in db.scalars(select(GuidanceItem.symbol).distinct()).all()}
    rows = []
    for sym in held | guided:
        ev = evaluate_company(db, sym, today, include_price=True) if SYMBOL_RE.match(sym) else None
        if ev is None:
            continue
        ps = ev["price_structure"] or {}
        rows.append({
            "symbol": sym, "held": sym in held, "item_count": len(ev["items"]),
            "thesis_status": ev["rollup"]["thesis_status"], "color": ev["rollup"]["color"],
            "counts": ev["rollup"]["counts"], "coverage": ev["rollup"]["coverage"],
            "above_200": ps.get("above_200"), "above_50": ps.get("above_50"),
            "pct_from_52w_high": ps.get("pct_from_52w_high"),
        })
    sev = {"at_risk": 0, "watch": 1, "unknown": 2, "intact": 3, "none": 4}
    rows.sort(key=lambda r: (0 if r["held"] else 1, sev.get(r["thesis_status"], 5), r["symbol"]))
    return {"accounts": accounts or "all", "companies": rows, "rules": RULES}
