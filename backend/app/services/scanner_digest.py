"""Scanner digest: Telegram summary of the four Analyze > Scanners tabs, built for taking positions.

Full digest (sent 08:40, before the open, for the last completed session):
  1. What's moving   - counts per tab (with change), new entrants, volume surges, leaders, sector themes
  2. Top setups      - up to TOP_SETUPS stocks with setup type, entry, stop and risk %
  3. Four tables     - top ROWS_PER_SECTION stocks per tab (new ones marked *), "+N more", dropped
Short list (mode="morning", preview only, not scheduled): the top setups with their trigger levels.

Tabs mirrored (same rules as the UI; the exact thresholds live in scanner_rank.py):
  Breakout        uptrend at or near a pivot high after a base, with volume
  Uptrend         trending names that are not breakouts
  Downtrend       good-quality falling stocks at a buying zone (+ marks a business still growing)
  Trend Template  Minervini Stage 2 (>= 7 of 8 criteria)
  Recovery Rally  off its 52W low and above its short averages (▼ marks one far below its high)
  Turnaround      "Re-rating underway" / "Confirming" stages (rule-based score)

Technical fields (52W high, SMA50, EMA20, relative volume) come from the Trend Template engine,
which computes them from daily candles. WatchlistMetric.relative_volume is NOT used: it compares a
partial/stale intraday volume and reads ~0.1x for most stocks.

Setup rules (rule-based, review only - not advice):
  breakout  Stage 2 or recovery, <= 1 % below 52W high, relative volume >= 1.5x
  pivot     Stage 2, <= 5 % below 52W high      -> entry = buy above the 52W high
  pullback  Stage 2, 5-15 % below high, price 0-3 % above EMA20
  reversal  Recovery Rally hit
  stop = structure level if within the max risk, else a fixed max-risk stop:
         breakout/pivot 20-EMA, pullback 50-DMA, reversal 50-EMA; max 8 % (reversal 10 %).
  extended = price > 15 % above the 50-DMA or > 40 % above EMA220 (flag: wait; −10 score for the latter);
  +10 when the stock sits in a good zone (Buy zone / At 200-DMA / Consolidating badge).
  score (0-100) = stage + setup type + volume + confluence (independent families: Breakout and
  Stage 2 overlap, so together they are one family) + not-extended + up day.
Breakout / Recovery rows are ranked by scanner_rank.breakout_score / recovery_score (shared with the UI).

Layers, so an LLM can be added later without touching the scanners:
  collect_scanner_digest(db, prev) -> plain JSON-serialisable dict (LLM-ready input)
  render_digest_messages(data)     -> MarkdownV2 messages (deterministic template, the fallback)

"New" / "dropped" are diffs against the lists stored at the last *sent* scheduled digest
(state key "scanners" in backend/data/telegram_state.json). The first run only sets the baseline.
"""

from __future__ import annotations

import html
import logging
from datetime import date
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from . import scanner_rank as sr
from . import telegram_notifier as tn

logger = logging.getLogger(__name__)

ROWS_PER_SECTION = 7
TOP_SETUPS = 5
MIN_SETUP_SCORE = 50
VOLUME_SURGE = 1.5
TOP_SECTORS = 3
NAMES_SHOWN = 6

# Breakout (StrategyScanner.tsx defaults)
# Recovery Rally: rules live in scanner_rank.recovery_reject_reason (same as NearLowScanner.tsx)
# Trend Template minimum criteria (UI default)
TT_MIN_CRITERIA = 7
# Turnaround stages worth listing, best first
TURNAROUND_STAGES = ("Re-rating underway", "Confirming")

SECTIONS = (
    ("breakout", "🚀", "Breakout"),
    ("in_trend", "📶", "Uptrend"),      # key kept as in_trend so the new/dropped baseline carries over
    ("downtrend", "📉", "Downtrend"),
    ("recovery", "🔄", "Recovery"),
    ("turnaround", "🌱", "Turnaround"),
)
SHORT = {"breakout": "Breakout", "in_trend": "Uptrend", "downtrend": "Downtrend", "trend_template": "Stage2", "recovery": "Recovery",
         "turnaround": "Turnaround"}


def _f(v: Any) -> Optional[float]:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


# ── scanners ─────────────────────────────────────────────────────────────────
def _tech_map(db: Session) -> dict[str, dict[str, Any]]:
    """Per-symbol technicals from daily candles (every watchlist symbol, no filter)."""
    from .trend_template_scanner import scan_trend_template

    res = scan_trend_template(db, mode="template", min_criteria=0, limit=500, scope="watchlist")
    return {r["symbol"]: r for r in res.get("results", [])}


def _relvol(tech: dict[str, Any], sym: str) -> Optional[float]:
    return _f((tech.get(sym) or {}).get("relvol"))


def _breakout(metrics: list[Any], tech: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    """Breakout candidates by the pivot rules in scanner_rank.py (same rules as the Analyze tab)."""
    tech = tech or {}
    rows = []
    for m in metrics:
        # real base setups only; trend continuation names are listed under Uptrend
        if not sr.is_breakout_candidate(m) or sr.breakout_tier(m) != 0:
            continue
        d = _f(m.distance_from_52w_high)
        below = _f((tech.get(m.symbol) or {}).get("pct_below_high"))
        below = round((1 - d) * 100, 1) if below is None and d is not None else (round(below, 1) if below is not None else None)
        score = sr.breakout_score(m)
        rows.append(
            {"symbol": m.symbol, "price": _f(m.last_price), "day_pct": _f(m.day_change_pct),
             "below_high_pct": below, "high_vol_days": m.high_vol_days_30d, "score": score,
             "stage": sr.breakout_stage(m), "pivot_pct": round(_f(m.pct_vs_pivot) or 0.0, 1),
             "extended": sr.is_extended(m), "relvol": _relvol(tech, m.symbol), "_rank": score,
             "_tier": sr.breakout_tier(m)}
        )
    rows.sort(key=lambda r: (r["_tier"], -r["_rank"], r["symbol"]))  # setups first, then score
    return rows


def _in_trend(metrics: list[Any]) -> list[dict[str, Any]]:
    """Trending names that are not Breakout base setups, entry zone first (scanner_rank.py)."""
    rows = []
    for m in metrics:
        if not sr.is_in_trend(m):
            continue
        rows.append(
            {"symbol": m.symbol, "price": _f(m.last_price), "day_pct": _f(m.day_change_pct),
             "zone": sr.trend_zone(m), "strength": sr.trend_strength(m),
             "below_high_pct": round(sr.pct_below_high(m) or 0.0, 1), "extended": sr.is_extended(m),
             "_rank": (sr.trend_zone_rank(m), -sr.trend_strength(m))}
        )
    rows.sort(key=lambda r: (r["_rank"], r["symbol"]))
    return rows


def _downtrend(metrics: list[Any]) -> list[dict[str, Any]]:
    """Good-quality falling stocks that reached a buying zone (multiple bottoms, 200-DMA, basing).
    "Still falling" names are not actionable → app only (Trend → Downtrend → All)."""
    rows = []
    for m in metrics:
        if not sr.is_downtrend_watch(m) or sr.downtrend_zone(m) == "Still falling":
            continue
        q = _f(m.fundamental_score) or 0.0
        rows.append(
            {"symbol": m.symbol, "price": _f(m.last_price), "day_pct": _f(m.day_change_pct),
             "zone": sr.downtrend_zone(m), "signals": sr.downtrend_signals(m), "quality": round(q, 0),
             "below_high_pct": round(sr.pct_below_high(m) or 0.0, 1),
             "support": _f(m.support_level), "support_touches": m.support_touches,
             "bouncing": sr.is_bouncing(m), "growing": sr.is_still_growing(m),
             "_rank": (sr.downtrend_zone_rank(m), -q)}
        )
    rows.sort(key=lambda r: (r["_rank"], r["symbol"]))
    return rows


def _recovery(metrics: list[Any], tech: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    tech = tech or {}
    rows = []
    for m in metrics:
        if not sr.is_recovery_candidate(m):
            continue
        rec, p, r1 = _f(m.return_from_52w_low_pct) or 0.0, _f(m.last_price), _f(m.return_1m_pct) or 0.0
        score = sr.recovery_score(m)
        rows.append(
            {"symbol": m.symbol, "price": p, "day_pct": _f(m.day_change_pct),
             "off_low_pct": round(rec, 0), "return_1m_pct": round(r1, 1),
             "return_3m_pct": _f(m.return_3m_pct), "score": score,
             "relvol": _relvol(tech, m.symbol), "weak": sr.recovery_far_below_high(m), "_rank": score}
        )
    rows.sort(key=lambda r: (-r["_rank"], r["symbol"]))  # recovery score, not "most extended first"
    return rows


def _trend_template(tech: dict[str, Any], by_sym: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for sym, t in tech.items():
        if (t.get("criteria_passed") or 0) < TT_MIN_CRITERIA:
            continue
        m = by_sym.get(sym)
        rows.append(
            {"symbol": sym, "price": _f(t.get("close")),
             "day_pct": _f(getattr(m, "day_change_pct", None)),
             "criteria": f"{t.get('criteria_passed')}/{t.get('criteria_total')}",
             "below_high_pct": _f(t.get("pct_below_high")), "relvol": _f(t.get("relvol")),
             "_rank": (t.get("criteria_passed") or 0, _f(t.get("pct_of_high")) or 0)}
        )
    rows.sort(key=lambda r: (-r["_rank"][0], -r["_rank"][1], r["symbol"]))
    return rows


def _turnaround(db: Session, by_sym: dict[str, Any]) -> list[dict[str, Any]]:
    from .turnaround_detector import scan_turnaround

    res = scan_turnaround(db, limit=200)
    rows = []
    for c in res.get("candidates", []):
        if c.get("stage") not in TURNAROUND_STAGES:
            continue
        m = by_sym.get(c["symbol"])
        rows.append(
            {"symbol": c["symbol"], "price": _f(getattr(m, "last_price", None)),
             "day_pct": _f(getattr(m, "day_change_pct", None)),
             "stage": c["stage"], "score": c.get("score"), "confidence": c.get("confidence"),
             "return_3m_pct": _f(getattr(m, "return_3m_pct", None)),
             "_rank": (TURNAROUND_STAGES[::-1].index(c["stage"]) * 1000) + (c.get("score") or 0)}
        )
    rows.sort(key=lambda r: -r["_rank"])
    return rows


# ── setups ───────────────────────────────────────────────────────────────────
def _classify(t: dict[str, Any], price: float, in_recovery: bool,
              off_low: Optional[float]) -> Optional[tuple[str, str, float]]:
    """(kind, why, entry) or None when the stock is not a setup."""
    stage2 = (t.get("criteria_passed") or 0) >= TT_MIN_CRITERIA
    below, rv = _f(t.get("pct_below_high")), _f(t.get("relvol"))
    high, ema20 = _f(t.get("high_52w")), _f(t.get("ema20"))
    if (stage2 or in_recovery) and below is not None and below <= 1.0 and (rv or 0) >= VOLUME_SURGE:
        return "breakout", f"new 52W high on {rv:.1f}x volume", price
    if stage2 and below is not None and below <= 5.0:
        why = "at the 52W high, needs volume" if below <= 1.0 else f"{below:.1f}% below 52W high"
        return "pivot", why, max(high or price, price)
    if stage2 and ema20 and below is not None and 5.0 < below <= 15.0 \
            and 0.0 <= (price / ema20 - 1) * 100 <= 3.0:
        return "pullback", f"pullback to 20-EMA, {below:.0f}% off high", price
    if in_recovery:
        return "reversal", f"reversal, +{off_low:.0f}% off low" if off_low else "reversal off lows", price
    return None


_KIND_PTS = {"breakout": 25, "pivot": 20, "pullback": 18, "reversal": 12}
# Breakout and Stage 2 list mostly the same stocks, so together they count as one family
FAMILY = {"breakout": "trend", "in_trend": "trend", "downtrend": "downtrend", "trend_template": "trend", "recovery": "recovery", "turnaround": "turnaround"}
MAX_RISK_PCT = {"breakout": 8.0, "pivot": 8.0, "pullback": 8.0, "reversal": 10.0}
EXTENDED_ABOVE_50DMA = 15.0  # % above the 50-DMA = stretched, wait for a pullback


def _stop_for(kind: str, entry: float, t: dict[str, Any], m: Any) -> tuple[Optional[float], str]:
    """Structure stop if it is within the max risk, else a fixed max-risk stop.

    breakout / pivot -> 20-EMA, pullback -> 50-DMA, reversal -> 50-EMA; capped at 8 % (10 % reversal).
    """
    anchor_name, anchor = {
        "breakout": ("20-EMA", _f(t.get("ema20"))),
        "pivot": ("20-EMA", _f(t.get("ema20"))),
        "pullback": ("50-DMA", _f(t.get("sma50"))),
        "reversal": ("50-EMA", _f(getattr(m, "ema_50_price", None))),
    }[kind]
    cap = MAX_RISK_PCT[kind]
    if anchor and anchor < entry and (entry - anchor) / entry * 100 <= cap:
        return anchor, anchor_name
    return entry * (1 - cap / 100), f"{cap:.0f}% max"


def _setups(sections: dict[str, Any], tech: dict[str, Any], by_sym: dict[str, Any],
            sector_of: Callable[[str], Optional[str]]) -> list[dict[str, Any]]:
    member: dict[str, list[str]] = {}
    for key in sections:  # all collected scanners, incl. ones not shown as a section (Stage 2)
        for r in sections[key]["rows"]:
            member.setdefault(r["symbol"], []).append(key)
    rec_rows = {r["symbol"]: r for r in sections["recovery"]["rows"]}
    out = []
    for sym, keys in member.items():
        t = tech.get(sym) or {}
        m = by_sym.get(sym)
        price = _f(t.get("close")) or _f(getattr(m, "last_price", None))
        if not price:
            continue
        cls = _classify(t, price, sym in rec_rows, (rec_rows.get(sym) or {}).get("off_low_pct"))
        if cls is None:
            continue
        kind, why, entry = cls
        sma50 = _f(t.get("sma50")) or _f(getattr(m, "ema_50_price", None))
        stop, stop_basis = _stop_for(kind, entry, t, m)
        risk = round((entry - stop) / entry * 100, 1) if stop else None
        above50 = (price / sma50 - 1) * 100 if sma50 else None
        lt_ext = m is not None and sr.extension_kind(m) == "long"  # > 40 % over EMA220
        extended = (above50 is not None and above50 > EXTENDED_ABOVE_50DMA) or lt_ext
        good_zone = m is not None and any(
            b in ("Buy zone", "At 200-DMA", "Consolidating") for b in sr.stock_badges(m))
        crit, rv = t.get("criteria_passed") or 0, _f(t.get("relvol")) or 0.0
        day = _f(getattr(m, "day_change_pct", None))
        families = {FAMILY[k] for k in keys}
        score = (25 if crit >= 8 else 18 if crit >= TT_MIN_CRITERIA else 10)
        score += _KIND_PTS[kind]
        score += 15 if rv >= 2 else 10 if rv >= VOLUME_SURGE else 5 if rv >= 1 else 0
        score += min(10, 5 * (len(families) - 1))  # Breakout+Stage2 = one family (they overlap)
        score += 0 if above50 is None else 15 if above50 <= 8 else 8 if above50 <= EXTENDED_ABOVE_50DMA else 0
        score += -10 if lt_ext else 0      # rallied too sharply: consolidation/reversion is likely
        score += 10 if good_zone else 0    # consistent buying at good zones (pullback, 200-DMA, base)
        score += 5 if (day or 0) > 0 else 0
        out.append(
            {"symbol": sym, "kind": kind, "why": why, "score": score, "price": price,
             "day_pct": day, "entry": round(entry, 2), "stop": None if stop is None else round(stop, 2),
             "stop_basis": stop_basis, "risk_pct": risk, "extended": extended,
             "above_50dma_pct": None if above50 is None else round(above50, 1),
             "relvol": rv or None, "scanners": [SHORT[k] for k in keys], "sector": sector_of(sym)}
        )
    out.sort(key=lambda s: (-s["score"], s["risk_pct"] if s["risk_pct"] is not None else 99))
    return [s for s in out if s["score"] >= MIN_SETUP_SCORE][:TOP_SETUPS]


# ── collect ──────────────────────────────────────────────────────────────────
def collect_scanner_digest(db: Session, prev: Optional[dict[str, list[str]]] = None) -> dict[str, Any]:
    """Run all four scans + setups. Each part fails independently (error -> empty + note)."""
    from .momentum import get_watchlist_metrics
    from .trend_template_scanner import _universe_symbols

    symbols = _universe_symbols(db, "watchlist")
    errors: dict[str, str] = {}

    def safe(name: str, fn: Callable[[], Any], default: Any) -> Any:
        try:
            return fn()
        except Exception as e:
            errors[name] = type(e).__name__
            logger.warning("scanner digest %s failed: %s", name, type(e).__name__)
            return default

    metrics = safe("metrics", lambda: get_watchlist_metrics(db, symbols), [])
    tech = safe("technicals", lambda: _tech_map(db), {})
    by_sym = {m.symbol: m for m in metrics}

    def _sector_fn() -> Callable[[str], Optional[str]]:
        from .momentum import _plain_symbol, _resolve_sector_map

        smap = _resolve_sector_map(db)
        return lambda s: smap.get(_plain_symbol(s))

    sector_of = safe("sectors", _sector_fn, lambda s: None)

    runners = {
        "breakout": lambda: _breakout(metrics, tech),
        "in_trend": lambda: _in_trend(metrics),
        "downtrend": lambda: _downtrend(metrics),
        "trend_template": lambda: _trend_template(tech, by_sym),
        "recovery": lambda: _recovery(metrics, tech),
        "turnaround": lambda: _turnaround(db, by_sym),
    }
    sections: dict[str, Any] = {}
    for key, fn in runners.items():
        rows = safe(key, fn, [])
        if key == "trend_template" and "technicals" in errors:
            errors[key] = errors["technicals"]
        cur = [r["symbol"] for r in rows]
        have_prev = prev is not None and key in prev and key not in errors
        old = set(prev[key]) if have_prev else set()
        new = [s for s in cur if s not in old] if have_prev else []
        dropped = sorted(old - set(cur)) if have_prev else []
        for r in rows:
            r["is_new"] = r["symbol"] in new
            r.pop("_rank", None)
            r.pop("_tier", None)
        rows.sort(key=lambda r: not r["is_new"])  # new entrants first, then scanner order
        sections[key] = {"count": len(rows), "prev_count": len(prev[key]) if have_prev else None,
                         "new": new, "dropped": dropped, "rows": rows}

    setups = safe("setups", lambda: _setups(sections, tech, by_sym, sector_of), [])

    def _guard() -> dict[str, Any]:
        from .scanner_data_guard import run_scanner_data_guard

        return run_scanner_data_guard(db, heal=False, metrics=metrics)

    data_check = safe("data_check", _guard, {})

    # what's moving (across every stock listed by any tab)
    listed = {r["symbol"]: r for key, _i, _t in SECTIONS for r in sections[key]["rows"]}
    surges = sorted(((s, _relvol(tech, s)) for s in listed if (_relvol(tech, s) or 0) >= VOLUME_SURGE),
                    key=lambda x: -x[1])
    leaders = sorted(((s, r["day_pct"]) for s, r in listed.items() if (r.get("day_pct") or 0) > 0),
                     key=lambda x: -x[1])
    tally: dict[str, int] = {}
    for s in listed:
        sec = sector_of(s)
        if sec:
            tally[sec] = tally.get(sec, 0) + 1
    themes = [[n, c] for n, c in sorted(tally.items(), key=lambda kv: (-kv[1], kv[0])) if c >= 2]
    as_of = max((t.get("as_of") or "" for t in tech.values()), default="") or date.today().isoformat()
    return {
        "date": date.today().isoformat(),
        "as_of": as_of,
        "universe": len(symbols),
        "has_previous": prev is not None,
        "moving": {
            "volume_surges": [[s, round(v, 1)] for s, v in surges[:5]],
            "leaders": [[s, round(v, 1)] for s, v in leaders[:3]],
            "themes": themes[:TOP_SECTORS],
        },
        "setups": setups,
        "sections": sections,
        "data_check": data_check,
        "errors": errors,
    }


# ── render ───────────────────────────────────────────────────────────────────
def _pct(v: Optional[float], digits: int = 1, sign: bool = True) -> str:
    if v is None:
        return "-"
    return f"{v:+.{digits}f}%" if sign else f"{v:.{digits}f}%"


def _rs(v: Optional[float]) -> str:
    if v is None:
        return "-"
    return f"₹{v:,.0f}" if v >= 100 else f"₹{v:,.1f}"


def _code(text: str) -> str:
    return text.replace("\\", "").replace("`", "'")


_STAGE_SHORT = {"Breaking out": "Brkout", "Above pivot": "Above", "At pivot": "At pivot",
                "Near pivot": "Near", "New high (trend)": "Trend"}

_ZONE_SHORT = {"Buy zone": "Buy zone", "Consolidating": "Base",
               "Riding highs": "At high", "Pulling back": "Dipping", "Extended": "Wait"}
_DOWN_SHORT = {"Multiple bottoms": "Bottoms", "At 200-DMA": "200-DMA", "Basing": "Basing",
               "Still falling": "Falling"}

_HEADERS = {
    "breakout": ("Stage", "Pivot"),
    "in_trend": ("Zone", "Str"),
    "downtrend": ("Zone", "Q"),
    "trend_template": ("Crit", "ToHigh"),
    "recovery": ("OffLow", "1M"),
    "turnaround": ("Stage", "Score"),
}


def _cols(key: str, r: dict[str, Any]) -> tuple[str, str]:
    rv = r.get("relvol")
    if key == "breakout":
        return _STAGE_SHORT.get(r.get("stage") or "", "-"), _pct(r.get("pivot_pct"))
    if key == "in_trend":
        return _ZONE_SHORT.get(r.get("zone") or "", "-"), f"{r.get('strength', 0):.0f}"
    if key == "downtrend":
        z = _DOWN_SHORT.get(r.get("zone") or "", "-")
        if r.get("zone") == "Multiple bottoms" and r.get("support_touches"):
            z += f" x{r['support_touches']}"
        if "At 200-DMA" in (r.get("signals") or []) and r.get("zone") != "At 200-DMA":
            z += "+200"
        return z, f"{r.get('quality', 0):.0f}"
    if key == "trend_template":
        return r["criteria"], _pct(r.get("below_high_pct"), sign=False)
    if key == "recovery":
        return f"+{r['off_low_pct']:.0f}%", f"{r['return_1m_pct']:+.0f}%"
    return ("ReRate" if r["stage"].startswith("Re-rating") else "Confirm"), str(r.get("score") or "-")


def _row(mark: str, sym: str, day: str, c1: str, c2: str) -> str:
    return f"{mark}{sym[:10]:<10} {day:>6} {c1:>7} {c2:>6}"


def _delta(sec: dict[str, Any]) -> str:
    if sec.get("prev_count") is None:
        return ""
    d = sec["count"] - sec["prev_count"]
    return f" ({d:+d})" if d else ""


def _moving_lines(data: dict[str, Any]) -> list[str]:
    esc = tn.escape_md
    secs = data["sections"]
    lines = ["• " + esc(" · ".join(f"{t} {secs[k]['count']}{_delta(secs[k])}" for k, _i, t in SECTIONS))]
    if not data.get("has_previous"):
        lines.append("• " + esc("First digest: baseline saved, new entries show from the next one."))
    else:
        new_parts = []
        for k, _i, t in SECTIONS:
            if secs[k]["new"]:
                names = ", ".join(secs[k]["new"][:NAMES_SHOWN])
                more = len(secs[k]["new"]) - NAMES_SHOWN
                new_parts.append(f"{names}{f' +{more}' if more > 0 else ''} ({t})")
        gone = sum(len(s["dropped"]) for s in secs.values())
        if new_parts:
            lines.append("• " + esc("New: " + "; ".join(new_parts)))
        if gone:
            lines.append("• " + esc(f"Dropped out: {gone} (listed under each tab)"))
        if not new_parts and not gone:
            lines.append("• " + esc("No changes since the last digest."))
    mv = data["moving"]
    if mv["volume_surges"]:
        lines.append("• " + esc("Volume surge: " + ", ".join(f"{s} {v:.1f}x" for s, v in mv["volume_surges"])))
    if mv["leaders"]:
        lines.append("• " + esc("Leaders today: " + ", ".join(f"{s} {v:+.1f}%" for s, v in mv["leaders"])))
    if mv["themes"]:
        lines.append("• " + esc("Themes: " + " · ".join(f"{n} {c}" for n, c in mv["themes"])))
    return lines


def _setup_lines(setups: list[dict[str, Any]], *, morning: bool = False) -> list[str]:
    esc = tn.escape_md
    out = []
    for n, s in enumerate(setups, 1):
        head = f"{n}\\. *{esc(s['symbol'])}* {esc(_pct(s['day_pct']))} · {esc(s['why'])}"
        if s["kind"] == "pivot" and s["entry"] > s["price"]:
            entry = f"buy above {_rs(s['entry'])}"
        else:
            entry = f"entry ~{_rs(s['entry'])}"
        plan = entry
        if s["stop"] is not None:
            plan += f" · stop {_rs(s['stop'])} ({s.get('stop_basis', '50-DMA')}) · risk {s['risk_pct']:.0f}%"
        if s["extended"]:
            plan += " · extended, wait for a pullback"
        if not morning:
            plan += f" · {'+'.join(s['scanners'])}"
        out += [head, "   " + esc(plan)]
    return out


def render_digest_messages(data: dict[str, Any]) -> list[str]:
    """Deterministic MarkdownV2 evening digest. One message, or two if it would exceed the limit."""
    esc = tn.escape_md
    day = date.fromisoformat(data["as_of"]).strftime("%a %d %b")
    head = [f"📊 *Scanner digest* · {esc('close of ' + day)}", "", "*What's moving*", *_moving_lines(data)]
    head += ["", "🎯 *Top setups* " + esc("(rule-based, not advice)")]
    if data["errors"].get("setups") or data["errors"].get("technicals"):
        head.append(esc("setup data unavailable"))
    elif data["setups"]:
        head += _setup_lines(data["setups"])
    else:
        head.append(esc("No clean setups today. Patience is a position."))

    tables: list[str] = []
    for key, icon, title in SECTIONS:
        sec = data["sections"][key]
        line = f"{icon} *{esc(title)}* — {sec['count']}"
        if sec["new"]:
            line += f" \\(\\+{len(sec['new'])} new\\)"
        tables += ["", line]
        if data["errors"].get(key):
            tables.append(esc("data unavailable"))
            continue
        if not sec["rows"]:
            tables.append(esc("none today"))
            continue
        h1, h2 = _HEADERS[key]
        rows = [_row(" ", "Stock", "Day", h1, h2)]
        for r in sec["rows"][:ROWS_PER_SECTION]:
            suffix = "▼" if r.get("weak") else "+" if r.get("growing") else ""
            name = f"{r['symbol'][:9]}{suffix}" if suffix else r["symbol"]
            rows.append(_row("*" if r["is_new"] else " ", name, _pct(r.get("day_pct")), *_cols(key, r)))
        tables.append("```\n" + _code("\n".join(rows)) + "\n```")
        tail = []
        extra = sec["count"] - ROWS_PER_SECTION
        if extra > 0:
            tail.append(f"+{extra} more in the app")
        if sec["dropped"]:
            shown = ", ".join(sec["dropped"][:4])
            more = len(sec["dropped"]) - 4
            tail.append(f"dropped: {shown}{f' +{more}' if more > 0 else ''}")
        if tail:
            tables.append(esc(" · ".join(tail)))
    dc_line = _data_check_line(data.get("data_check") or {})
    footer = ([""] + [esc(dc_line)] if dc_line else []) + ["", esc(f"* = new since last digest. Review only. {tn.app_url()}")]
    legend = ["*Key*"] + [f"• *{esc(t)}* — {esc(d)}" for t, d in _legend_items([k for k, _i, _t in SECTIONS])]

    one = "\n".join(head + tables + footer)
    if len(one) <= tn.MAX_TEXT_LEN:
        out = [one]
    else:
        out = ["\n".join(head)[: tn.MAX_TEXT_LEN],
               "\n".join(["📋 *Scanner tables*", *tables, *footer])[: tn.MAX_TEXT_LEN]]
    # key: appended when it fits, else its own short message (bullets, term bold, description plain)
    if len(out[-1]) + 2 + len("\n".join(legend)) <= tn.MAX_TEXT_LEN:
        out[-1] = out[-1] + "\n\n" + "\n".join(legend)
    else:
        out.append("\n".join(legend)[: tn.MAX_TEXT_LEN])
    return out


def render_digest_text(data: dict[str, Any]) -> str:
    """All digest messages joined (previews / tests)."""
    return "\n\n".join(render_digest_messages(data))


def render_morning_text(data: dict[str, Any]) -> Optional[str]:
    """Short pre-market reminder: only the top setups and their trigger levels."""
    if not data["setups"]:
        return None
    esc = tn.escape_md
    day = date.fromisoformat(data["as_of"]).strftime("%a %d %b")
    out = [f"☀️ *Today's watch* · {esc(date.fromisoformat(data['date']).strftime('%d %b'))}",
           esc(f"Setups from the {day} close (rule-based, not advice):"),
           *_setup_lines(data["setups"], morning=True),
           esc(f"Full tables: the last scanner digest. {tn.app_url()}")]
    return "\n".join(out)[: tn.MAX_TEXT_LEN]


# ── rich render (sendRichMessage: native tables that fit the phone screen) ──────
def _h(text: Any) -> str:
    """Escape for rich HTML (only &lt; &gt; &amp; are needed in text nodes)."""
    return html.escape(str(text if text is not None else ""), quote=False)


def _day_cell(v: Optional[float]) -> str:
    if v is None:
        return "-"
    arrow = "▲" if v > 0 else "▼" if v < 0 else ""
    return f"{arrow}{abs(v):.1f}%"


_SETUP_LABEL = {"breakout": "Breakout", "pivot": "Near high", "pullback": "Pullback", "reversal": "Reversal"}


def _setup_cells(s: dict[str, Any]) -> list[str]:
    kind = _SETUP_LABEL[s["kind"]]
    if s["kind"] == "breakout" and s.get("relvol"):
        kind += f" {s['relvol']:.1f}x vol"
    elif s["kind"] == "pivot":
        kind += " (at high)" if "at the 52W" in s["why"] else f" ({s['why'].split('%')[0]}%)"
    entry = (f"above {_rs(s['entry'])}" if s["kind"] == "pivot" and s["entry"] > s["price"]
             else _rs(s["entry"]))
    stop = (f"{_rs(s['stop'])} {s.get('stop_basis', '')}".strip()) if s["stop"] is not None else "-"
    risk = "-" if s["risk_pct"] is None else f"{s['risk_pct']:.0f}%" + (" ⚠️" if s["extended"] else "")
    return [f"<b>{_h(s['symbol'])}</b>", _h(kind), _h(entry), _h(stop), _h(risk)]


def _table(header: list[str], rows: list[list[str]], aligns: list[str]) -> str:
    out = ["<table bordered striped compact><tr>"]
    out += [f'<th align="{a}">{_h(c)}</th>' for c, a in zip(header, aligns)]
    out.append("</tr>")
    for r in rows:
        out.append("<tr>" + "".join(f'<td align="{a}">{c}</td>' for c, a in zip(r, aligns)) + "</tr>")
    out.append("</table>")
    return "".join(out)


def _setups_rich(setups: list[dict[str, Any]]) -> str:
    rows = [_setup_cells(s) for s in setups]
    out = _table(["Stock", "Setup", "Entry", "Stop", "Risk"], rows,
                 ["left", "left", "right", "right", "right"])
    if any(s["extended"] for s in setups):
        out += ("<p><i>⚠️ extended: price is more than 15% above its 50-DMA or 40% above its 200-DMA, "
                "wait for a pullback.</i></p>")
    return out


def _section_rich(key: str, sec: dict[str, Any], failed: bool) -> str:
    _k, icon, title = next(x for x in SECTIONS if x[0] == key)
    summary = f"{icon} {title}: {sec['count']}"
    if sec["new"]:
        summary += f" · {len(sec['new'])} new"
    if failed:
        return f"<details><summary>{_h(summary)}</summary><p>data unavailable</p></details>"
    if not sec["rows"]:
        return f"<details><summary>{_h(summary)}</summary><p>none today</p></details>"
    h1, h2 = _HEADERS[key]
    scored = key in ("breakout", "recovery")
    rows = []
    for r in sec["rows"][:ROWS_PER_SECTION]:
        name = (_h(r["symbol"]) + (" 🆕" if r["is_new"] else "") + (" ⚠️" if r.get("extended") else "")
                + (" ↗" if r.get("bouncing") and r.get("zone") != "Still falling" else "")
                + (" ▼" if r.get("weak") else "") + (" 📈" if r.get("growing") else ""))
        c1, c2 = _cols(key, r)
        cells = [f"<b>{name}</b>", _h(_day_cell(r.get("day_pct"))), _h(c1), _h(c2)]
        if scored:
            cells.append(_h(f"{r.get('score', 0):.0f}"))
        rows.append(cells)
    header = ["Stock", "Day", h1, h2] + (["Score"] if scored else [])
    body = _table(header, rows, ["left"] + ["right"] * (len(header) - 1))
    tail = []
    extra = sec["count"] - ROWS_PER_SECTION
    if extra > 0:
        tail.append(f"+{extra} more in the app")
    if sec["dropped"]:
        shown = ", ".join(sec["dropped"][:4])
        more = len(sec["dropped"]) - 4
        tail.append(f"dropped: {shown}{f' +{more}' if more > 0 else ''}")
    if tail:
        body += f"<p><i>{_h(' · '.join(tail))}</i></p>"
    return f"<details open><summary>{_h(summary)}</summary>{body}</details>"


# Legend: (term, description) pairs rendered as a bullet list — term bold, description plain.
_LEGEND_COMMON = [
    ("🆕", "new since the last digest"),
    ("⚠️", "extended: more than 15% over the 50-DMA or 40% over the 200-DMA, wait for a pullback"),
    ("↗", "bounce started: back above the 20-day average"),
]
_COL_HELP: dict[str, list[tuple[str, str]]] = {
    "breakout": [
        ("Pivot", "price vs the prior-year high (excluding the last 2 weeks)"),
        ("Brkout", "crossed the pivot in the last 5 days after a base"),
        ("At / Near", "just under the pivot"),
    ],
    "in_trend": [
        ("Uptrend", "trending names that are not breakouts"),
        ("Buy zone", "dip to the 20-DMA, 3-10% off the high"),
        ("Base", "tight range after a run"),
        ("At high / Dipping", "riding highs / pulling back"),
        ("Wait", "stretched, see ⚠️"),
        ("Str", "trend strength 0-100"),
    ],
    "downtrend": [
        ("Downtrend", "quality stocks (score 50+) down 15%+ from the high, now at a buying zone"),
        ("Bottoms xN", "bounced N times from the same price level"),
        ("+200", "also sitting on the 200-day average"),
        ("200-DMA", "steadying at the 200-day average"),
        ("Basing", "selling has dried up, tight range"),
        ("Q", "fundamental quality score 0-100"),
        ("📈 or +", "business still growing: sales up 10%+, profit up 15%+ (tracked, not yet proven)"),
    ],
    "trend_template": [("Crit", "Stage 2 criteria met (of 8)")],
    "recovery": [
        ("OffLow", "% above the 52-week low"),
        ("1M", "1-month return"),
        ("▼", "over 20% below the 52-week high: these have done worse than other recovery names"),
        ("Score", "0-100 rank within its tab (Breakout, Recovery, Turnaround)"),
    ],
    "turnaround": [
        ("ReRate / Confirm", "turnaround stage; needs the price to agree (falling stocks are held back)"),
    ],
}


def _legend_items(keys: list[str]) -> list[tuple[str, str]]:
    items = _LEGEND_COMMON + [it for k in keys for it in _COL_HELP.get(k, [])]
    items.append(("Stop", "20-EMA / 50-DMA, max 8% risk"))
    return items


def _legend_rich(keys: list[str]) -> str:
    items = _legend_items(keys)
    return "<h4>Key</h4><ul>" + "".join(f"<li><b>{_h(t)}</b> — {_h(d)}</li>" for t, d in items) + "</ul>"


def render_digest_rich(data: dict[str, Any]) -> str:
    """Evening digest as rich HTML for sendRichMessage."""
    day = date.fromisoformat(data["as_of"]).strftime("%a %d %b")
    secs, mv = data["sections"], data["moving"]
    out = [f"<h3>📊 Scanner digest · {_h(day)} close</h3>"]
    dc = data.get("data_check") or {}
    dc_line = _data_check_line(dc)
    if dc_line and not dc.get("ok", True):  # broken data: say so first
        out.append(f"<p><b>{_h(dc_line)}</b></p>")
    out.append("<p>" + _h(" · ".join(f"{t} {secs[k]['count']}{_delta(secs[k])}" for k, _i, t in SECTIONS)) + "</p>")

    items = []
    if not data.get("has_previous"):
        items.append("<b>First digest:</b> baseline saved, new entries show from the next one")
    else:
        new_parts = [f"{', '.join(secs[k]['new'][:NAMES_SHOWN])} ({t})" for k, _i, t in SECTIONS if secs[k]["new"]]
        gone = sum(len(x["dropped"]) for x in secs.values())
        items.append("<b>New:</b> " + _h("; ".join(new_parts)) if new_parts else "<b>New:</b> none")
        if gone:
            items.append(f"<b>Dropped out:</b> {gone}")
    if mv["volume_surges"]:
        items.append("<b>Volume surge:</b> " + _h(", ".join(f"{s} {v:.1f}x" for s, v in mv["volume_surges"])))
    if mv["leaders"]:
        items.append("<b>Leaders:</b> " + _h(", ".join(f"{s} {v:+.1f}%" for s, v in mv["leaders"])))
    if mv["themes"]:
        items.append("<b>Sectors:</b> " + _h(" · ".join(f"{n} {c}" for n, c in mv["themes"])))
    out.append("<h4>What's moving</h4><ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>")

    out.append("<h4>🎯 Top setups</h4>")
    if data["errors"].get("setups") or data["errors"].get("technicals"):
        out.append("<p>setup data unavailable</p>")
    elif data["setups"]:
        out.append(_setups_rich(data["setups"]))
    else:
        out.append("<p>No clean setups today.</p>")

    out.append("<h4>Scanners (top 7)</h4>")
    for key, _i, _t in SECTIONS:
        out.append(_section_rich(key, secs[key], bool(data["errors"].get(key))))
    if dc_line and dc.get("ok", True):
        out.append(f"<p><i>{_h(dc_line)}</i></p>")
    out.append(_legend_rich([k for k, _i, _t in SECTIONS]))
    out.append("<footer>Rule-based, review only, not advice.</footer>")
    return "".join(out)


def _data_check_line(dc: dict[str, Any]) -> str:
    if not dc:
        return ""
    from .scanner_data_guard import summary_line

    return summary_line(dc)


def render_morning_rich(data: dict[str, Any]) -> Optional[str]:
    if not data["setups"]:
        return None
    day = date.fromisoformat(data["as_of"]).strftime("%a %d %b")
    dc = data.get("data_check") or {}
    warn = f"<p><b>{_h(_data_check_line(dc))}</b></p>" if dc.get("issues") else ""
    return (f"<h3>☀️ Today's watch · {_h(date.fromisoformat(data['date']).strftime('%d %b'))}</h3>"
            + warn + f"<p>Setups from the {_h(day)} close.</p>"
            + _setups_rich(data["setups"])
            + "<footer>Stop = 20-EMA / 50-DMA, max 8% risk. ⚠️ = stretched, wait for a pullback. "
              "Full tables in the last digest. "
              "Rule-based, review only, not advice.</footer>")


def _add_ai_summary_to_rich_digest(rich: Optional[str], text: str) -> Optional[str]:
    """Keep every expandable scanner section and add a safely escaped AI line."""
    if not rich:
        return rich
    line = f"<p><b>AI summary:</b> {_h(text)}</p>"
    return rich.replace("</h3>", f"</h3>{line}", 1)


# ── market-closed announcer ──────────────────────────────────────────────────
def _closed_reason(today: date) -> str:
    return "Weekend" if today.weekday() >= 5 else "NSE holiday"


def render_closed_rich(data: dict[str, Any], today: date, nxt: date) -> str:
    """One short message instead of a digest full of zeros: market closed + next session's setups."""
    head = (f"<h3>🛑 Market closed today · {_h(today.strftime('%a %d %b'))}</h3>"
            f"<p>{_h(_closed_reason(today))}. Next session: <b>{_h(nxt.strftime('%a %d %b'))}</b>.</p>")
    if not data.get("setups"):
        return head
    day = date.fromisoformat(data["as_of"]).strftime("%a %d %b")
    return (head + f"<p>Setups to watch from the {_h(day)} close:</p>" + _setups_rich(data["setups"])
            + "<footer>Stop = 20-EMA / 50-DMA, max 8% risk. ⚠️ = stretched, wait for a pullback. "
              "Rule-based, review only, not advice.</footer>")


def render_closed_text(data: dict[str, Any], today: date, nxt: date) -> str:
    esc = tn.escape_md
    out = [f"🛑 *Market closed today* · {esc(today.strftime('%a %d %b'))}",
           esc(f"{_closed_reason(today)}. Next session: {nxt.strftime('%a %d %b')}.")]
    if data.get("setups"):
        day = date.fromisoformat(data["as_of"]).strftime("%a %d %b")
        out += [esc(f"Setups to watch from the {day} close (rule-based, not advice):"),
                *_setup_lines(data["setups"], morning=True)]
    return "\n".join(out)[: tn.MAX_TEXT_LEN]


# ── send ─────────────────────────────────────────────────────────────────────
def notify_scanner_digest(db: Session, *, dry_run: bool = False, mode: str = "evening",
                          save_baseline: bool = True) -> dict[str, Any]:
    """Build and send. mode="evening" (the default, sent each morning): full digest, saves the
    new/dropped baseline after a successful send. mode="morning": top setups only, never touches
    the baseline.
    save_baseline=False (manual "send now"): send, but leave the new/dropped baseline untouched so the
    next scheduled digest still diffs against the last scheduled one."""
    morning = mode == "morning"
    summary: dict[str, Any] = {"configured": tn.is_configured(), "dry_run": dry_run, "mode": mode,
                               "sent": False, "messages": 0, "errors": [], "preview": None,
                               "counts": {}, "setups": [], "format": None,
                               "llm_summary": {"enabled": tn.llm_summaries_enabled(), "used": False}}
    try:
        with tn._state_lock:
            state = tn.load_state()
            prev = state.get("scanners") if isinstance(state.get("scanners"), dict) else None
            data = collect_scanner_digest(db, prev)
            summary["counts"] = {k: v["count"] for k, v in data["sections"].items()}
            summary["setups"] = [s["symbol"] for s in data["setups"]]
            from . import market_calendar as mc
            closed = mc.is_trading_day() is False
            if closed:
                # Market closed: never send the normal digest (all counts/changes are 0 or stale).
                # Send one short announcer with the next session's setups; leave the baseline alone.
                today = mc.now_ist().date()
                nxt = mc.next_trading_day(today)
                rich = render_closed_rich(data, today, nxt)
                texts = [render_closed_text(data, today, nxt)]
                summary["closed"] = True
                save_baseline = False
            elif morning:
                rich = render_morning_rich(data)
                one = render_morning_text(data)
                texts = [one] if one else []
            else:
                rich = render_digest_rich(data)
                texts = render_digest_messages(data)
            summary["preview"] = "\n\n".join(texts) if texts else None
            summary["preview_rich"] = rich
            if dry_run or not texts:
                return summary
            if not tn.is_configured():
                summary["errors"].append("not_configured")
                return summary
            condensed, llm_error = tn.summarize_for_telegram(
                summary["preview"] or "", message_kind=f"scanner_{mode}"
            )
            if condensed:
                summary["llm_summary"]["used"] = True
                rich = _add_ai_summary_to_rich_digest(rich, condensed)
                summary["preview_rich"] = rich
            else:
                if llm_error and llm_error != "disabled":
                    summary["llm_summary"]["error"] = llm_error
            # Always send the complete rich scanner digest. The AI output, when
            # available, is an added line—not a replacement for its sections.
            res = tn.send_rich_message(rich) if rich else {"ok": False, "error": "no_rich"}
            if res.get("ok"):
                summary["messages"], summary["format"] = 1, "rich"
                summary["sent"] = True
            else:
                summary["rich_error"] = tn._scrub(str(res.get("error")))
                summary["format"] = "markdown"
                for t in texts:
                    r2 = tn.send_message(t)
                    if not r2.get("ok"):
                        summary["errors"].append(tn._scrub(str(r2.get("error"))))
                        break
                    summary["messages"] += 1
                summary["sent"] = summary["messages"] == len(texts)
            if summary["sent"] and not morning and save_baseline and not summary.get("closed"):
                good = {k: [r["symbol"] for r in v["rows"]]
                        for k, v in data["sections"].items() if k not in data["errors"]}
                state["scanners"] = {**(prev or {}), **good}
                tn.save_state(state)
    except Exception as e:
        summary["errors"].append(tn._scrub(type(e).__name__))
        logger.warning("notify_scanner_digest failed: %s", type(e).__name__)
    return summary
