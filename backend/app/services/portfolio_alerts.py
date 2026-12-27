"""Portfolio alerts — compute-on-request (no persistence).

Phase 4 alert system: allocation drift, P&L/drawdown, trade-plan price levels.
Never raises. Thresholds are module constants; callers may override via ``rules``.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Holding, OhlcvDaily, PriceCache, StockUnifiedSnapshot, TradePlan
from .pie_config import get_config
from .portfolio import _resolve_account_ids
from .position_ranges import recommend_position_range
from .symbols import plain_symbol
from app.services.numeric import safe_float

logger = logging.getLogger(__name__)

# ── Default thresholds (echoed in API ``rules``) ─────────────────────────────
DRAWDOWN_LEVELS_PCT: tuple[float, ...] = (-10.0, -20.0, -30.0)
DAY_MOVE_HOLDING_PCT: float = 5.0
PORTFOLIO_DAY_PNL_PCT: float = 2.0
TRAILING_STOP_BELOW_52W_PCT: float = 15.0
RANGE_TOLERANCE_PCT: float = 0.5  # pts beyond target range before flagging
ALLOC_BELOW_TOLERANCE_PP: float = 3.0  # pts below target_low before below_target alert
TOP_N_CONCENTRATION: int = 3
TOP_N_WEIGHT_PCT: float = 40.0
SECTOR_CONCENTRATION_PCT: float = 30.0
TRADE_PLAN_NEAR_PCT: float = 2.0  # within 2% of stop/target
OHLCV_LOOKBACK_DAYS: int = 400  # ~52 weeks + buffer

SEVERITY_RANK = {"info": 0, "warn": 1, "high": 2}
SEVERITIES = ("info", "warn", "high")

ALERT_TYPES = (
    "allocation_over_max",
    "allocation_under_min",
    "allocation_above_target",
    "allocation_below_target",
    "top_n_concentration",
    "sector_concentration",
    "drawdown_from_cost",
    "day_move_holding",
    "portfolio_day_pnl",
    "trailing_stop_52w",
    "trade_plan_stop",
    "trade_plan_target",
)


_plain = plain_symbol


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _safe_float(v: Any) -> Optional[float]:
    return safe_float(v, reject_inf=False)


def _alert(
    *,
    alert_type: str,
    severity: str,
    symbol: str,
    title: str,
    detail: str,
    values: Optional[dict[str, Any]] = None,
    suggested_note: str = "Review this position against your plan.",
) -> dict[str, Any]:
    sev = severity if severity in SEVERITIES else "info"
    return {
        "type": alert_type,
        "severity": sev,
        "symbol": symbol or "PORTFOLIO",
        "title": (title or "")[:200],
        "detail": detail or "",
        "values": values or {},
        "suggested_note": suggested_note,
    }


def _default_rules() -> dict[str, Any]:
    cfg = get_config()
    return {
        "min_position_pct": float(cfg.min_position_pct),
        "max_position_pct": float(cfg.max_position_pct),
        "range_tolerance_pct": RANGE_TOLERANCE_PCT,
        "alloc_below_tolerance_pp": ALLOC_BELOW_TOLERANCE_PP,
        "top_n_concentration": TOP_N_CONCENTRATION,
        "top_n_weight_pct": TOP_N_WEIGHT_PCT,
        "sector_concentration_pct": SECTOR_CONCENTRATION_PCT,
        "drawdown_levels_pct": list(DRAWDOWN_LEVELS_PCT),
        "day_move_holding_pct": DAY_MOVE_HOLDING_PCT,
        "portfolio_day_pnl_pct": PORTFOLIO_DAY_PNL_PCT,
        "trailing_stop_below_52w_pct": TRAILING_STOP_BELOW_52W_PCT,
        "trade_plan_near_pct": TRADE_PLAN_NEAR_PCT,
        "ohlcv_lookback_days": OHLCV_LOOKBACK_DAYS,
    }


def _merge_rules(overrides: Optional[dict[str, Any]]) -> dict[str, Any]:
    rules = _default_rules()
    if not overrides:
        return rules
    for k, v in overrides.items():
        if v is None or k not in rules:
            continue
        if k == "drawdown_levels_pct":
            try:
                levels = [float(x) for x in list(v)]
                if levels:
                    rules[k] = sorted(levels)  # most severe (most negative) last
            except (TypeError, ValueError):
                pass
            continue
        try:
            if isinstance(rules[k], int) and not isinstance(rules[k], bool):
                rules[k] = int(float(v))
            else:
                rules[k] = float(v)
        except (TypeError, ValueError):
            pass
    return rules


def _load_holdings_agg(
    db: Session, account_ids: list[int]
) -> list[dict[str, Any]]:
    """Aggregate holdings by symbol with live/cache price and sector."""
    if not account_ids:
        return []
    rows = db.scalars(select(Holding).where(Holding.account_id.in_(account_ids))).all()
    agg: dict[str, dict[str, Any]] = {}
    kite_ts: dict[str, Optional[datetime]] = {}
    for h in rows:
        sym = _plain(h.symbol)
        if not sym:
            continue
        a = agg.setdefault(
            sym,
            {
                "symbol": sym,
                "qty": 0.0,
                "invested": 0.0,
                "kite_last": None,
                "kite_close": None,
            },
        )
        a["qty"] += float(h.quantity or 0)
        a["invested"] += float(h.quantity or 0) * float(h.avg_price or 0)
        if h.kite_last_price is not None:
            ts = h.kite_quote_at
            prev_ts = kite_ts.get(sym)
            if prev_ts is None or (ts is not None and (prev_ts is None or ts >= prev_ts)):
                a["kite_last"] = float(h.kite_last_price)
                a["kite_close"] = (
                    float(h.kite_close_price) if h.kite_close_price is not None else None
                )
                kite_ts[sym] = ts

    symbols = list(agg.keys())
    if not symbols:
        return []

    # Price cache (YF key) + unified snapshot for sector / fallback price
    price_by_plain: dict[str, PriceCache] = {}
    for pc in db.scalars(select(PriceCache)).all():
        price_by_plain[_plain(pc.symbol)] = pc

    unified: dict[str, StockUnifiedSnapshot] = {}
    try:
        for u in db.scalars(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(symbols))
        ).all():
            unified[_plain(u.symbol)] = u
    except Exception:
        logger.debug("unified snapshot lookup failed", exc_info=True)

    out: list[dict[str, Any]] = []
    for sym, a in agg.items():
        if a["qty"] <= 0:
            continue
        avg = a["invested"] / a["qty"] if a["qty"] else 0.0
        pc = price_by_plain.get(sym)
        u = unified.get(sym)
        last = a["kite_last"]
        prev = a["kite_close"]
        if last is None and pc is not None:
            last = _safe_float(pc.price)
        if last is None and u is not None:
            last = _safe_float(u.last_price)
        if prev is None and pc is not None:
            prev = _safe_float(pc.previous_close)
        if prev is None and u is not None:
            prev = _safe_float(u.previous_close)
        sector = None
        if u is not None and u.sector:
            sector = str(u.sector)
        elif pc is not None and pc.sector:
            sector = str(pc.sector)
        mv = (last * a["qty"]) if last is not None else None
        day_pct = None
        if last is not None and prev is not None and prev > 0:
            day_pct = (last / prev - 1.0) * 100.0
        pnl_pct = None
        if last is not None and avg > 0:
            pnl_pct = (last / avg - 1.0) * 100.0
        out.append(
            {
                "symbol": sym,
                "qty": a["qty"],
                "avg_price": avg,
                "last_price": last,
                "prev_close": prev,
                "market_value": mv,
                "day_change_pct": day_pct,
                "pnl_pct": pnl_pct,
                "sector": sector or "Unknown",
            }
        )
    return out


def _52w_high(db: Session, symbol: str, lookback_days: int) -> Optional[float]:
    try:
        since = date.today() - timedelta(days=max(30, int(lookback_days)))
        hi = db.scalar(
            select(func.max(OhlcvDaily.high)).where(
                OhlcvDaily.symbol == symbol,
                OhlcvDaily.trade_date >= since,
                OhlcvDaily.high.isnot(None),
            )
        )
        return _safe_float(hi)
    except Exception:
        logger.debug("52w high lookup failed for %s", symbol, exc_info=True)
        return None


def _leader_score_from_snap(snap: Optional[StockUnifiedSnapshot]) -> Optional[float]:
    """Compute a 0–100 Trend + Growth + Fundamental leadership score for sizing tilts."""
    if snap is None:
        return None
    parts: list[tuple[float, float]] = []

    # 1. Trend & Momentum (45%): stronger uptrend deserves higher allocation
    t_vals: list[float] = []
    ts = _safe_float(getattr(snap, "trend_score", None))
    if ts is not None:
        t_vals.append(ts / 100.0 if ts > 100.0 else ts)
    ms = _safe_float(getattr(snap, "momentum_score", None))
    if ms is not None:
        t_vals.append(ms)
    if t_vals:
        parts.append((sum(t_vals) / len(t_vals), 0.45))

    # 2. Growth Quality (35%): Growth Visibility or trailing sales/profit growth
    gv = _safe_float(getattr(snap, "growth_visibility", None))
    if gv is not None:
        parts.append((gv, 0.35))
    else:
        g_vals: list[float] = []
        for field in ("profit_growth", "sales_growth"):
            gv_raw = _safe_float(getattr(snap, field, None))
            if gv_raw is not None:
                # Map [-10%, +40%] growth smoothly onto [15, 95]
                g_vals.append(max(10.0, min(95.0, 35.0 + gv_raw * 1.5)))
        if g_vals:
            parts.append((sum(g_vals) / len(g_vals), 0.35))

    # 3. Business Fundamentals (20%)
    fs = _safe_float(getattr(snap, "fundamental_score", None))
    if fs is not None:
        parts.append((fs, 0.20))

    if not parts:
        return None
    num = sum(v * w for v, w in parts)
    den = sum(w for _, w in parts)
    return round(num / den, 1) if den > 0 else None


def _compute_trend_growth_targets(
    db: Session,
    symbols: list[str],
    *,
    min_pct: float,
    max_pct: float,
) -> dict[str, dict[str, Any]]:
    """Compute concentrated (5–10 stock) Trend + Growth tilted target weight bands."""
    if not symbols:
        return {}
    snaps = {
        _plain(row.symbol): row
        for row in db.scalars(
            select(StockUnifiedSnapshot).where(StockUnifiedSnapshot.symbol.in_(symbols))
        ).all()
    }
    scores: dict[str, float] = {}
    has_real_score = False
    for s in symbols:
        sc = _leader_score_from_snap(snaps.get(s))
        if sc is not None:
            scores[s] = sc
            has_real_score = True
        else:
            scores[s] = 50.0

    n_eff = max(5, min(10, len(symbols)))
    equal_w = 100.0 / n_eff
    mean_sc = sum(scores.values()) / max(1, len(scores))

    # Tilt ±35% around equal weight by leadership rank (normalised to total book)
    mults: dict[str, float] = {}
    for s in symbols:
        if has_real_score:
            delta = (scores[s] - mean_sc) / 45.0
            mults[s] = max(0.65, min(1.40, 1.0 + delta * 0.40))
        else:
            mults[s] = 1.0

    avg_mult = sum(mults.values()) / max(1, len(mults))
    band_half = 3.0 if n_eff <= 7 else 2.5

    out: dict[str, dict[str, Any]] = {}
    for s in symbols:
        center = equal_w * (mults[s] / avg_mult)
        center = max(min_pct, min(max_pct, center))
        low = max(min_pct, round(center - band_half, 1))
        high = min(max_pct, round(center + band_half, 1))
        if high < low:
            high = low
        out[s] = {
            "target_center_pct": round(center, 1),
            "target_low_pct": low,
            "target_high_pct": high,
            "leader_score": scores[s] if has_real_score else None,
        }
    return out


def _allocation_alerts(
    db: Session,
    holdings: list[dict[str, Any]],
    rules: dict[str, Any],
    overrides: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    active = [h for h in holdings if h.get("market_value") and float(h["market_value"]) > 0]
    total_mv = sum(float(h["market_value"]) for h in active)
    if total_mv <= 0:
        return alerts

    ov = overrides or {}
    # Scale hard caps dynamically to a 5–10 stock concentrated book unless caller overrode them
    n_eff = max(5, min(10, len(active)))
    equal_w = 100.0 / n_eff
    min_pct = (
        float(rules["min_position_pct"])
        if "min_position_pct" in ov and ov["min_position_pct"] is not None
        else max(3.0, min(6.0, round(equal_w * 0.35, 1)))
    )
    max_pct = (
        float(rules["max_position_pct"])
        if "max_position_pct" in ov and ov["max_position_pct"] is not None
        else min(30.0, round(equal_w * 1.65, 1))
    )
    top_n_cap = (
        float(rules["top_n_weight_pct"])
        if "top_n_weight_pct" in ov and ov["top_n_weight_pct"] is not None
        else min(78.0, round(3.0 * equal_w * 1.50, 1))
    )
    sec_cap = (
        float(rules["sector_concentration_pct"])
        if "sector_concentration_pct" in ov and ov["sector_concentration_pct"] is not None
        else (40.0 if n_eff <= 8 else 35.0)
    )

    tol = float(rules["range_tolerance_pct"])
    below_tol = float(rules.get("alloc_below_tolerance_pp", ALLOC_BELOW_TOLERANCE_PP))

    symbols = [h["symbol"] for h in active]
    targets = _compute_trend_growth_targets(
        db, symbols, min_pct=min_pct, max_pct=max_pct
    )

    weighted: list[tuple[str, float, dict[str, Any]]] = []
    sector_w: dict[str, float] = defaultdict(float)
    sector_syms: dict[str, list[str]] = defaultdict(list)

    for h in active:
        mv = float(h["market_value"])
        w = mv / total_mv * 100.0
        weighted.append((h["symbol"], w, h))
        sec_name = str(h.get("sector") or "Unknown")
        sector_w[sec_name] += w
        sector_syms[sec_name].append(h["symbol"])

        t_info = targets.get(h["symbol"]) or {
            "target_center_pct": round(equal_w, 1),
            "target_low_pct": min_pct,
            "target_high_pct": max_pct,
            "leader_score": None,
        }
        low = float(t_info["target_low_pct"])
        high = float(t_info["target_high_pct"])
        leader = t_info.get("leader_score")
        cur = round(w, 2)
        leader_suffix = f" · Trend/Growth score {leader:.0f}/100" if leader is not None else ""

        if cur > max_pct:
            alerts.append(
                _alert(
                    alert_type="allocation_over_max",
                    severity="high",
                    symbol=h["symbol"],
                    title=f"{h['symbol']} above concentrated cap ({cur:.1f}% vs {max_pct:.0f}% max)",
                    detail=(
                        f"Weight {cur:.1f}% exceeds {n_eff}-stock max cap {max_pct:.1f}% "
                        f"(trend-tilted target {low:.1f}–{high:.1f}%{leader_suffix})."
                    ),
                    values={
                        "weight_pct": cur,
                        "max_position_pct": max_pct,
                        "target_low_pct": low,
                        "target_high_pct": high,
                        "leader_score": leader,
                    },
                    suggested_note=f"Review sizing versus trend-weighted target {low:.0f}–{high:.0f}%.",
                )
            )
        elif cur > high + tol:
            alerts.append(
                _alert(
                    alert_type="allocation_above_target",
                    severity="warn",
                    symbol=h["symbol"],
                    title=f"{h['symbol']} overweight vs trend target ({cur:.1f}% vs {low:.0f}–{high:.0f}%)",
                    detail=(
                        f"Weight {cur:.1f}% is above its trend/growth-weighted target "
                        f"{low:.1f}–{high:.1f}%{leader_suffix}."
                    ),
                    values={
                        "weight_pct": cur,
                        "target_low_pct": low,
                        "target_high_pct": high,
                        "tolerance_pct": tol,
                        "gap_pct": round(cur - high, 2),
                        "leader_score": leader,
                    },
                    suggested_note=(
                        "Review sizing versus stronger-trend holdings in the book."
                        if leader is not None and leader < 55
                        else f"Slightly above trend-weighted {low:.0f}–{high:.0f}% band."
                    ),
                )
            )
        elif cur < min_pct:
            alerts.append(
                _alert(
                    alert_type="allocation_under_min",
                    severity="info",
                    symbol=h["symbol"],
                    title=f"{h['symbol']} small sleeve ({cur:.1f}% vs {min_pct:.0f}% min)",
                    detail=(
                        f"Weight {cur:.1f}% is below the {n_eff}-stock minimum {min_pct:.1f}% "
                        f"(target {low:.1f}–{high:.1f}%{leader_suffix})."
                    ),
                    values={
                        "weight_pct": cur,
                        "min_position_pct": min_pct,
                        "target_low_pct": low,
                        "target_high_pct": high,
                        "leader_score": leader,
                    },
                    suggested_note="Either scale up into core range or consolidate out.",
                )
            )
        elif cur < low - below_tol:
            alerts.append(
                _alert(
                    alert_type="allocation_below_target",
                    severity="info",
                    symbol=h["symbol"],
                    title=f"{h['symbol']} underweight vs trend target ({cur:.1f}% vs {low:.0f}–{high:.0f}%)",
                    detail=(
                        f"Weight {cur:.1f}% is below its trend/growth target "
                        f"{low:.1f}–{high:.1f}%{leader_suffix}."
                    ),
                    values={
                        "weight_pct": cur,
                        "target_low_pct": low,
                        "target_high_pct": high,
                        "tolerance_pct": below_tol,
                        "alloc_below_tolerance_pp": below_tol,
                        "gap_pct": round(low - cur, 2),
                        "leader_score": leader,
                    },
                    suggested_note=(
                        f"Strong trend/growth supports target range {low:.0f}–{high:.0f}%."
                        if leader is not None and leader >= 65
                        else f"Below target range {low:.0f}–{high:.0f}%."
                    ),
                )
            )

    # Top-N concentration (dynamically scaled to book size unless overridden)
    n = max(1, int(rules["top_n_concentration"]))
    weighted.sort(key=lambda x: -x[1])
    top = weighted[:n]
    top_sum = sum(w for _, w, _ in top)
    if top and top_sum > top_n_cap:
        syms = [s for s, _, _ in top]
        alerts.append(
            _alert(
                alert_type="top_n_concentration",
                severity="high" if top_sum >= top_n_cap + 10 else "warn",
                symbol="PORTFOLIO",
                title=f"Top {n} holdings concentration",
                detail=(
                    f"Top {n} ({', '.join(syms)}) are {top_sum:.1f}% of portfolio "
                    f"(threshold {top_n_cap:.1f}%)."
                ),
                values={
                    "top_n": n,
                    "top_weight_pct": round(top_sum, 2),
                    "threshold_pct": top_n_cap,
                    "symbols": syms,
                },
                suggested_note="Review concentration across the largest holdings.",
            )
        )

    # Sector concentration (dynamically scaled to 5–10 stock book unless overridden)
    for sector, w in sorted(sector_w.items(), key=lambda x: -x[1]):
        if w > sec_cap:
            syms_in_sec = sector_syms.get(sector, [])
            syms_txt = f" ({', '.join(syms_in_sec)})" if syms_in_sec else ""
            alerts.append(
                _alert(
                    alert_type="sector_concentration",
                    severity="high" if w >= sec_cap + 10 else "warn",
                    symbol="PORTFOLIO",
                    title=f"{sector} sector at {w:.1f}%",
                    detail=(
                        f"{sector}{syms_txt} is {w:.1f}% of portfolio "
                        f"(threshold {sec_cap:.0f}%)."
                    ),
                    values={
                        "sector": sector,
                        "weight_pct": round(w, 2),
                        "threshold_pct": sec_cap,
                        "symbols": syms_in_sec,
                    },
                    suggested_note="Review sector exposure versus diversification goals.",
                )
            )

    return alerts


def _pnl_alerts(
    db: Session,
    holdings: list[dict[str, Any]],
    rules: dict[str, Any],
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    levels = [float(x) for x in rules["drawdown_levels_pct"]]
    day_thr = float(rules["day_move_holding_pct"])
    port_thr = float(rules["portfolio_day_pnl_pct"])
    trail_thr = float(rules["trailing_stop_below_52w_pct"])
    lookback = int(rules["ohlcv_lookback_days"])

    total_mv = 0.0
    total_prev = 0.0
    for h in holdings:
        last = h.get("last_price")
        prev = h.get("prev_close")
        qty = float(h.get("qty") or 0)
        if last is not None and qty > 0:
            total_mv += float(last) * qty
        if prev is not None and qty > 0:
            total_prev += float(prev) * qty

        pnl = h.get("pnl_pct")
        if pnl is not None and pnl < 0:
            # Pick the most severe crossed level
            crossed = [lvl for lvl in levels if pnl <= lvl]
            if crossed:
                worst = min(crossed)  # most negative
                sev = "high" if worst <= -30 else ("warn" if worst <= -20 else "info")
                alerts.append(
                    _alert(
                        alert_type="drawdown_from_cost",
                        severity=sev,
                        symbol=h["symbol"],
                        title=f"{h['symbol']} drawdown from cost",
                        detail=(
                            f"P&L from average cost is {pnl:.1f}% "
                            f"(crossed {worst:.0f}% level)."
                        ),
                        values={
                            "pnl_pct": round(pnl, 2),
                            "level_pct": worst,
                            "avg_price": round(float(h.get("avg_price") or 0), 2),
                            "last_price": round(float(last), 2) if last else None,
                        },
                        suggested_note="Review thesis and risk levels versus average cost.",
                    )
                )

        day = h.get("day_change_pct")
        if day is not None and abs(day) >= day_thr:
            sev = "high" if abs(day) >= day_thr * 2 else "warn"
            direction = "up" if day > 0 else "down"
            alerts.append(
                _alert(
                    alert_type="day_move_holding",
                    severity=sev,
                    symbol=h["symbol"],
                    title=f"{h['symbol']} day move {direction}",
                    detail=(
                        f"Day change {day:+.1f}% exceeds ±{day_thr:.1f}% threshold."
                    ),
                    values={
                        "day_change_pct": round(day, 2),
                        "threshold_pct": day_thr,
                        "last_price": round(float(last), 2) if last else None,
                        "prev_close": round(float(prev), 2) if prev else None,
                    },
                    suggested_note="Review intraday move versus recent context.",
                )
            )

        # Trailing-stop style vs 52w high
        if last is not None and last > 0:
            hi = _52w_high(db, h["symbol"], lookback)
            if hi is not None and hi > 0:
                below = (1.0 - float(last) / hi) * 100.0
                if below >= trail_thr:
                    sev = "high" if below >= trail_thr + 10 else "warn"
                    alerts.append(
                        _alert(
                            alert_type="trailing_stop_52w",
                            severity=sev,
                            symbol=h["symbol"],
                            title=f"{h['symbol']} below 52-week high",
                            detail=(
                                f"Price is {below:.1f}% below 52-week high "
                                f"(threshold {trail_thr:.1f}%)."
                            ),
                            values={
                                "last_price": round(float(last), 2),
                                "high_52w": round(hi, 2),
                                "below_high_pct": round(below, 2),
                                "threshold_pct": trail_thr,
                            },
                            suggested_note="Review distance from 52-week high versus your plan.",
                        )
                    )

    if total_prev > 0 and total_mv > 0:
        port_day = (total_mv / total_prev - 1.0) * 100.0
        if abs(port_day) >= port_thr:
            sev = "high" if abs(port_day) >= port_thr * 2 else "warn"
            alerts.append(
                _alert(
                    alert_type="portfolio_day_pnl",
                    severity=sev,
                    symbol="PORTFOLIO",
                    title="Portfolio day P&L",
                    detail=(
                        f"Portfolio day P&L {port_day:+.2f}% exceeds ±{port_thr:.1f}%."
                    ),
                    values={
                        "day_pnl_pct": round(port_day, 2),
                        "threshold_pct": port_thr,
                        "current_value": round(total_mv, 2),
                        "prev_value": round(total_prev, 2),
                    },
                    suggested_note="Review portfolio day move versus risk budget.",
                )
            )

    return alerts


def _trade_plan_alerts(
    db: Session,
    price_by_symbol: dict[str, float],
    rules: dict[str, Any],
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    near = float(rules["trade_plan_near_pct"])
    try:
        plans = db.scalars(
            select(TradePlan).where(TradePlan.status == "active")
        ).all()
    except Exception:
        logger.debug("trade plan query failed", exc_info=True)
        return alerts

    for plan in plans:
        sym = _plain(plan.symbol)
        px = price_by_symbol.get(sym)
        if px is None or px <= 0:
            continue
        stop = _safe_float(plan.stop_price)
        target = _safe_float(plan.target_price)

        if stop is not None and stop > 0:
            # Touched: price at/through stop (long assumption: price <= stop)
            if px <= stop:
                alerts.append(
                    _alert(
                        alert_type="trade_plan_stop",
                        severity="high",
                        symbol=sym,
                        title=f"{sym} stop level touched",
                        detail=(
                            f"Live {px:.2f} is at/through stop {stop:.2f} "
                            f"(plan #{plan.id})."
                        ),
                        values={
                            "last_price": round(px, 2),
                            "stop_price": round(stop, 2),
                            "plan_id": plan.id,
                            "kind": plan.kind,
                            "status": "touched",
                        },
                        suggested_note="Review the saved stop level on this trade plan.",
                    )
                )
            else:
                dist = (px - stop) / px * 100.0
                if 0 < dist <= near:
                    alerts.append(
                        _alert(
                            alert_type="trade_plan_stop",
                            severity="warn",
                            symbol=sym,
                            title=f"{sym} near stop level",
                            detail=(
                                f"Live {px:.2f} is within {near:.1f}% of stop "
                                f"{stop:.2f} (plan #{plan.id})."
                            ),
                            values={
                                "last_price": round(px, 2),
                                "stop_price": round(stop, 2),
                                "distance_pct": round(dist, 2),
                                "near_pct": near,
                                "plan_id": plan.id,
                                "kind": plan.kind,
                                "status": "near",
                            },
                            suggested_note="Review proximity to the saved stop level.",
                        )
                    )

        if target is not None and target > 0:
            if px >= target:
                alerts.append(
                    _alert(
                        alert_type="trade_plan_target",
                        severity="info",
                        symbol=sym,
                        title=f"{sym} target level touched",
                        detail=(
                            f"Live {px:.2f} is at/through target {target:.2f} "
                            f"(plan #{plan.id})."
                        ),
                        values={
                            "last_price": round(px, 2),
                            "target_price": round(target, 2),
                            "plan_id": plan.id,
                            "kind": plan.kind,
                            "status": "touched",
                        },
                        suggested_note="Review the saved target level on this trade plan.",
                    )
                )
            else:
                dist = (target - px) / px * 100.0
                if 0 < dist <= near:
                    alerts.append(
                        _alert(
                            alert_type="trade_plan_target",
                            severity="info",
                            symbol=sym,
                            title=f"{sym} near target level",
                            detail=(
                                f"Live {px:.2f} is within {near:.1f}% of target "
                                f"{target:.2f} (plan #{plan.id})."
                            ),
                            values={
                                "last_price": round(px, 2),
                                "target_price": round(target, 2),
                                "distance_pct": round(dist, 2),
                                "near_pct": near,
                                "plan_id": plan.id,
                                "kind": plan.kind,
                                "status": "near",
                            },
                            suggested_note="Review proximity to the saved target level.",
                        )
                    )

    return alerts


def _with_personal_cap(
    db: Session, accounts_param: Optional[str], overrides: Optional[dict[str, Any]]
) -> Optional[dict[str, Any]]:
    """Use the user's own 'Max per stock' (optimizer settings) as the concentration cap.

    Read-only (never creates a settings row). An explicit caller override still wins; with no personal
    cap set, the alerts keep their existing dynamic cap.
    """
    if overrides and overrides.get("max_position_pct") is not None:
        return overrides
    try:
        from ..models import PortfolioOptimizerSettings

        scope = (accounts_param or "all").strip().lower() or "all"
        cap = db.scalar(
            select(PortfolioOptimizerSettings.max_position_pct).where(
                PortfolioOptimizerSettings.account_scope == scope
            )
        )
    except Exception:  # noqa: BLE001
        return overrides
    if not cap:
        return overrides
    return {**(overrides or {}), "max_position_pct": float(cap)}


def compute_portfolio_alerts(
    db: Session,
    accounts_param: Optional[str] = "all",
    *,
    min_severity: str = "info",
    rules_override: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Compute all portfolio alerts. Never raises."""
    rules_override = _with_personal_cap(db, accounts_param, rules_override)
    rules = _merge_rules(rules_override)
    min_sev = min_severity if min_severity in SEVERITY_RANK else "info"
    min_rank = SEVERITY_RANK[min_sev]
    gaps: list[str] = []
    alerts: list[dict[str, Any]] = []

    try:
        account_ids = _resolve_account_ids(db, accounts_param)
    except Exception:
        logger.exception("account resolve failed")
        account_ids = []
        gaps.append("account_resolve_failed")

    try:
        holdings = _load_holdings_agg(db, account_ids)
    except Exception:
        logger.exception("holdings load failed")
        holdings = []
        gaps.append("holdings_load_failed")

    if not holdings and "holdings_load_failed" not in gaps:
        gaps.append("no_holdings")

    try:
        alerts.extend(_allocation_alerts(db, holdings, rules, rules_override))
    except Exception:
        logger.exception("allocation alerts failed")
        gaps.append("allocation_alerts_failed")

    try:
        alerts.extend(_pnl_alerts(db, holdings, rules))
    except Exception:
        logger.exception("pnl alerts failed")
        gaps.append("pnl_alerts_failed")

    try:
        price_map = {
            h["symbol"]: float(h["last_price"])
            for h in holdings
            if h.get("last_price") is not None
        }
        alerts.extend(_trade_plan_alerts(db, price_map, rules))
    except Exception:
        logger.exception("trade plan alerts failed")
        gaps.append("trade_plan_alerts_failed")

    # Filter + sort
    filtered = [a for a in alerts if SEVERITY_RANK.get(a["severity"], 0) >= min_rank]
    filtered.sort(
        key=lambda a: (
            -SEVERITY_RANK.get(a.get("severity"), 0),
            str(a.get("type") or ""),
            str(a.get("symbol") or ""),
        )
    )

    by_type: dict[str, int] = defaultdict(int)
    by_sev: dict[str, int] = defaultdict(int)
    for a in filtered:
        by_type[str(a.get("type"))] += 1
        by_sev[str(a.get("severity"))] += 1

    return {
        "accounts": accounts_param or "all",
        "min_severity": min_sev,
        "count": len(filtered),
        "alerts": filtered,
        "counts_by_type": dict(by_type),
        "counts_by_severity": dict(by_sev),
        "rules": rules,
        "data_gaps": gaps,
        "holdings_count": len(holdings),
        "as_of": _utcnow().isoformat(),
    }
