"""Track record of the app's signals: record them daily, judge them 5 / 20 / 60 sessions later.

Rules (no AI, deterministic):
* **Signal date** = the session whose close produced the signal. **Entry** = the NEXT session's open (the first
  price the user could actually get). **Exit** = close of the Nth session after the signal date (NSE calendar
  taken from ^NSEI candles).
* **Episodes, not days**: a stock staying on a scanner list is one signal; it counts again only after being off
  the list for more than ``COOLDOWN_SESSIONS``. A holding recommendation counts again only when it changes.
* Compared with **Nifty** and with the **median stock of the watchlist** over the same dates (the harder test).
* A one-day close move above 25 % inside the window means a split/bonus: the result is excluded, not guessed.
* No verdict until there are ``MIN_SAMPLES`` results from ``MIN_SIGNAL_DAYS`` different days. Signals from the
  same day move together, so even then the range shown is optimistic.
* Costs, taxes and slippage are not deducted.
"""

from __future__ import annotations

import bisect
import json
import logging
import math
from datetime import date
from statistics import median
from typing import Any, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CorporateAction, OhlcvDaily
from ..models_signal_track import SignalEpisode
from .symbols import plain_symbol

logger = logging.getLogger(__name__)

HORIZONS = (5, 20, 60)
COOLDOWN_SESSIONS = 5
TRIGGER_WINDOW = 5
MIN_SAMPLES = 30
MIN_SIGNAL_DAYS = 10
MAX_DAILY_MOVE = 0.25
NIFTY = "^NSEI"

BULLISH, BEARISH, NEUTRAL = 1, -1, 0
# signal_type -> (label, direction)
SIGNALS: dict[str, tuple[str, int]] = {
    "setup_breakout": ("Setup: Breakout", BULLISH),
    "setup_pivot": ("Setup: Near high", BULLISH),
    "setup_pullback": ("Setup: Pullback", BULLISH),
    "setup_reversal": ("Setup: Reversal", BULLISH),
    "breakout": ("Breakout list", BULLISH),
    "trend_template": ("Trend template list", BULLISH),
    "in_trend": ("In-trend list", BULLISH),
    "recovery": ("Recovery list", BULLISH),
    "turnaround": ("Turnaround list", BULLISH),
    "downtrend": ("Downtrend watch list", NEUTRAL),
    "downtrend_growing": ("Downtrend: business still growing", BULLISH),
    "rec_accumulate": ("Holding: Accumulate", BULLISH),
    "rec_core_hold": ("Holding: Core hold", BULLISH),
    "rec_hold": ("Holding: Hold", NEUTRAL),
    "rec_consolidate": ("Holding: Consolidate", BEARISH),
    "rec_exit_watch": ("Holding: Exit watch", BEARISH),
    "div_app_keener": ("App positive, analysts not", BULLISH),        # "Working" = the app was right
    "div_analysts_keener": ("Analysts positive, app negative", BULLISH),  # "Working" = analysts were right
}


# Scanner signals recorded before versions were stored.
_FIRST_SCANNER_VERSION = "scan_v1"


def current_versions() -> dict[str, str]:
    from .analyst_view import DIVERGENCE_VERSION
    from .pie_config import SCORE_VERSION
    from .scanner_rank import SCANNER_VERSION

    return {"scanner": SCANNER_VERSION, "holding": SCORE_VERSION, "analyst": DIVERGENCE_VERSION}


def rec_type(recommendation: str) -> str:
    return "rec_" + recommendation.strip().lower().replace(" ", "_")


def ensure_table(db: Session) -> None:
    SignalEpisode.__table__.create(bind=db.get_bind(), checkfirst=True)


# ── recording ────────────────────────────────────────────────────────────────
def _sessions(db: Session) -> list[date]:
    return list(db.scalars(
        select(OhlcvDaily.trade_date).where(OhlcvDaily.symbol == NIFTY, OhlcvDaily.close.isnot(None))
        .order_by(OhlcvDaily.trade_date)).all())


def _session_on_or_before(sessions: list[date], day: date) -> Optional[date]:
    i = bisect.bisect_right(sessions, day)
    return sessions[i - 1] if i else None


def record_rows(db: Session, rows: Iterable[dict[str, Any]], day: date, sessions: list[date]) -> int:
    """Store new episodes for ``day``; extend running ones. Idempotent. Returns the number of NEW episodes."""
    signal_day = _session_on_or_before(sessions, day)
    if signal_day is None:
        return 0
    idx = bisect.bisect_left(sessions, signal_day)
    new = 0
    for row in rows:
        sym = plain_symbol(str(row.get("symbol") or ""))
        source, stype = row["source"], row["signal_type"]
        if not sym or stype not in SIGNALS:
            continue
        q = select(SignalEpisode).where(SignalEpisode.source == source, SignalEpisode.symbol == sym)
        if source != "holding":
            q = q.where(SignalEpisode.signal_type == stype)
        last = db.scalars(q.order_by(SignalEpisode.last_seen.desc(), SignalEpisode.id.desc()).limit(1)).first()
        if last is not None:
            if signal_day < last.last_seen:
                continue  # never rewrite history out of order
            if source == "holding" and signal_day == last.last_seen:
                continue  # already recorded this session: the first record of the day stands
            if source == "holding":
                same = last.signal_type == stype
            else:
                same = idx - bisect.bisect_left(sessions, last.last_seen) <= COOLDOWN_SESSIONS
            if same:
                last.last_seen = signal_day
                continue
        db.add(SignalEpisode(
            source=source, signal_type=stype, symbol=sym, signal_date=signal_day, last_seen=signal_day,
            entry_trigger=row.get("entry_trigger"), stop=row.get("stop"), score_version=row.get("score_version"),
            meta_json=json.dumps(row["meta"]) if row.get("meta") else None))
        db.flush()
        new += 1
    db.commit()
    return new


def scanner_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Rows from ``scanner_digest.collect_scanner_digest`` (every tab plus the setups sent to Telegram)."""
    from .scanner_rank import SCANNER_VERSION

    out: list[dict[str, Any]] = []
    for key, section in (data.get("sections") or {}).items():
        if key in (data.get("errors") or {}):
            continue
        for rank, r in enumerate(section.get("rows") or [], start=1):
            out.append({"source": "scanner", "signal_type": key, "symbol": r["symbol"], "meta": {"rank": rank},
                        "score_version": SCANNER_VERSION})
            if r.get("growing"):  # followed on its own, to learn whether it recovers better
                out.append({"source": "scanner", "signal_type": "downtrend_growing", "symbol": r["symbol"],
                            "meta": {"rank": rank}, "score_version": SCANNER_VERSION})
    for s in data.get("setups") or []:
        out.append({"source": "scanner", "signal_type": f"setup_{s['kind']}", "symbol": s["symbol"],
                    "entry_trigger": s.get("entry"), "stop": s.get("stop"), "score_version": SCANNER_VERSION,
                    "meta": {"score": s.get("score"), "why": s.get("why")}})
    return out


def holding_rows(db: Session) -> list[dict[str, Any]]:
    """Current recommendation per holding. ``persist=False``: no state transitions, alerts or clamp changes."""
    from .pie_config import SCORE_VERSION
    from .portfolio_optimizer import analyze_portfolio

    analysis = analyze_portfolio(db, "all", persist=False)
    return [{"source": "holding", "signal_type": rec_type(h.recommendation), "symbol": h.symbol,
             "score_version": SCORE_VERSION} for h in analysis.holdings if h.recommendation]


def record_signals(db: Session) -> dict[str, Any]:
    """Daily job: record today's scanner lists, setups and holding recommendations. Never raises."""
    summary: dict[str, Any] = {"signal_date": None, "scanner_new": 0, "holding_new": 0, "analyst_new": 0, "errors": []}
    try:
        ensure_table(db)
        sessions = _sessions(db)
        if not sessions:
            summary["errors"].append("no_nifty_candles")
            return summary
        day = sessions[-1]
    except Exception as e:  # noqa: BLE001
        summary["errors"].append(type(e).__name__)
        return summary
    try:
        from .scanner_digest import collect_scanner_digest

        data = collect_scanner_digest(db, None)
        day = date.fromisoformat(data["as_of"])
        summary["scanner_new"] = record_rows(db, scanner_rows(data), day, sessions)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        summary["errors"].append(f"scanner:{type(e).__name__}")
        logger.warning("signal track: scanner recording failed: %s: %s", type(e).__name__, e)
    try:
        summary["holding_new"] = record_rows(db, holding_rows(db), day, sessions)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        summary["errors"].append(f"holding:{type(e).__name__}")
        logger.warning("signal track: holding recording failed: %s: %s", type(e).__name__, e)
    try:
        from .analyst_view import signal_rows

        summary["analyst_new"] = record_rows(db, signal_rows(db), day, sessions)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        summary["errors"].append(f"analyst:{type(e).__name__}")
        logger.warning("signal track: analyst recording failed: %s: %s", type(e).__name__, e)
    summary["signal_date"] = _session_on_or_before(sessions, day).isoformat() if sessions else None
    return summary


def import_recommendation_log(db: Session, scope: str = "all") -> int:
    """One-time: seed holding episodes from the older ``recommendation_log`` rows. Safe to re-run."""
    from ..models_reco_log import RecommendationLog

    ensure_table(db)
    sessions = _sessions(db)
    rows = db.scalars(select(RecommendationLog).where(RecommendationLog.account_scope == scope)
                      .order_by(RecommendationLog.log_date, RecommendationLog.symbol)).all()
    by_day: dict[date, list[dict[str, Any]]] = {}
    for r in rows:
        if r.rec_final:
            by_day.setdefault(r.log_date, []).append(
                {"source": "holding", "signal_type": rec_type(r.rec_final), "symbol": r.symbol,
                 "score_version": r.score_version})
    return sum(record_rows(db, by_day[d], d, sessions) for d in sorted(by_day))


# ── evaluation ───────────────────────────────────────────────────────────────
def _load_bars(db: Session, symbols: Iterable[str], since: date) -> dict[str, dict[date, tuple]]:
    wanted = sorted(set(symbols))
    out: dict[str, dict[date, tuple]] = {}
    for i in range(0, len(wanted), 500):
        for sym, d, o, h, l, c in db.execute(
            select(OhlcvDaily.symbol, OhlcvDaily.trade_date, OhlcvDaily.open, OhlcvDaily.high,
                   OhlcvDaily.low, OhlcvDaily.close)
            .where(OhlcvDaily.symbol.in_(wanted[i:i + 500]), OhlcvDaily.trade_date >= since,
                   OhlcvDaily.close.isnot(None))
        ).all():
            out.setdefault(sym, {})[d] = (o, h, l, c)
    return out


def _window(bars: dict[date, tuple], sessions: list[date], i: int, n: int) -> tuple[Optional[dict], str]:
    """Result of holding from session i+1 (open) to the close of session i+n. Status: ok|pending|no_data|split."""
    if i + n >= len(sessions):
        return None, "pending"
    entry_day, exit_day = sessions[i + 1], sessions[i + n]
    entry_bar = bars.get(entry_day)
    if not entry_bar or not (entry_bar[0] or entry_bar[3]):
        return None, "no_data"
    entry = float(entry_bar[0] or entry_bar[3])
    days = [d for d in sessions[i + 1:i + n + 1] if d in bars]
    if not days or exit_day not in bars and len([d for d in sessions[i + 1:i + n + 1] if d > days[-1]]) > 5:
        return None, "no_data"  # stopped trading well before the exit date
    prev = bars.get(sessions[i], (None, None, None, None))[3] or entry
    for d in days:
        c = bars[d][3]
        if prev and abs(c / prev - 1.0) > MAX_DAILY_MOVE:
            return None, "split"
        prev = c
    exit_close = float(bars[days[-1]][3])
    highs = [bars[d][1] or bars[d][3] for d in days]
    lows = [bars[d][2] or bars[d][3] for d in days]
    return {"entry_day": entry_day, "exit_day": exit_day, "entry": entry, "exit": exit_close,
            "ret": exit_close / entry - 1.0, "max_up": max(highs) / entry - 1.0,
            "max_down": min(lows) / entry - 1.0, "low": min(lows),
            "high_early": max(highs[:TRIGGER_WINDOW])}, "ok"


def evaluate(db: Session) -> list[dict[str, Any]]:
    """Every episode with its result for each horizon (computed now from candles)."""
    ensure_table(db)
    episodes = db.scalars(select(SignalEpisode).order_by(SignalEpisode.signal_date.desc(),
                                                         SignalEpisode.signal_type, SignalEpisode.symbol)).all()
    if not episodes:
        return []
    sessions = _sessions(db)
    if not sessions:
        return []
    try:
        from .trend_template_scanner import _universe_symbols

        universe = [plain_symbol(s) for s in _universe_symbols(db, "watchlist")]
    except Exception:  # noqa: BLE001
        universe = []
    first = min(e.signal_date for e in episodes)
    start = sessions[max(0, bisect.bisect_left(sessions, first) - 1)]
    bars = _load_bars(db, [e.symbol for e in episodes] + universe + [NIFTY], start)
    nifty = bars.get(NIFTY, {})
    splits: dict[str, list[tuple[date, float]]] = {}
    for c in db.scalars(select(CorporateAction).where(
            CorporateAction.action_type == "split", CorporateAction.action_date > first)):
        if c.ratio and c.ratio > 0:
            splits.setdefault(c.symbol, []).append((c.action_date, c.ratio))

    list_cache: dict[tuple[int, int], Optional[float]] = {}

    def list_median(i: int, n: int) -> Optional[float]:
        if (i, n) not in list_cache:
            rets = [w["ret"] for s in universe
                    for w, st in [_window(bars.get(s, {}), sessions, i, n)] if st == "ok"]
            list_cache[(i, n)] = median(rets) if len(rets) >= 10 else None
        return list_cache[(i, n)]

    out = []
    for e in episodes:
        i = bisect.bisect_right(sessions, e.signal_date) - 1
        item: dict[str, Any] = {
            "source": e.source, "signal_type": e.signal_type, "symbol": e.symbol,
            "label": SIGNALS.get(e.signal_type, (e.signal_type, NEUTRAL))[0],
            "signal_date": e.signal_date.isoformat(), "score_version": e.score_version or _FIRST_SCANNER_VERSION,
            "results": {}}
        # Stop and trigger were noted at the price scale of that day; candles are re-scaled after a split.
        factor = math.prod(r for d, r in splits.get(e.symbol, []) if d > e.signal_date)
        stop = e.stop / factor if e.stop else e.stop
        entry_trigger = e.entry_trigger / factor if e.entry_trigger else e.entry_trigger
        for n in HORIZONS:
            res, status = _window(bars.get(e.symbol, {}), sessions, i, n) if i >= 0 else (None, "no_data")
            entry: dict[str, Any] = {"status": status}
            if res:
                mkt, _ = _window(nifty, sessions, i, n)
                med = list_median(i, n)
                entry.update(
                    ret=res["ret"], vs_nifty=None if not mkt else res["ret"] - mkt["ret"],
                    vs_list=None if med is None else res["ret"] - med,
                    max_up=res["max_up"], max_down=res["max_down"],
                    stop_hit=None if not stop else res["low"] <= stop,
                    triggered=None if not entry_trigger else res["high_early"] >= entry_trigger)
            item["results"][str(n)] = entry
        out.append(item)
    return out


def _wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    p = hits / n
    d = 1 + z * z / n
    mid = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (mid - spread) / d, (mid + spread) / d


def _pct(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(x * 100, 1)


def _share(flags: list[bool]) -> Optional[float]:
    return _pct(sum(flags) / len(flags)) if flags else None


def summarize(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per (signal type, horizon). Success = beat (bearish: lagged) the typical watchlist stock."""
    rows = []
    for stype, (label, direction) in SIGNALS.items():
        group = [i for i in items if i["signal_type"] == stype]
        if not group:
            continue
        for n in HORIZONS:
            res = [(i, i["results"][str(n)]) for i in group]
            done = [(i, r) for i, r in res if r["status"] == "ok"]
            sign = -1 if direction == BEARISH else 1
            vs_list = [r["vs_list"] for _, r in done if r["vs_list"] is not None]
            vs_nifty = [r["vs_nifty"] for _, r in done if r["vs_nifty"] is not None]
            rets = [r["ret"] for _, r in done]
            days = len({i["signal_date"] for i, r in done if r["vs_list"] is not None})
            hits = sum(1 for x in vs_list if sign * x > 0)
            low = high = None
            if vs_list:
                low, high = _wilson(hits, len(vs_list))
            if direction == NEUTRAL:
                verdict = "Watch only"
            elif len(vs_list) < MIN_SAMPLES or days < MIN_SIGNAL_DAYS:
                verdict = "Too few to judge"
            elif low > 0.5:
                verdict = "Working"
            elif high < 0.5:
                verdict = "Not working"
            else:
                verdict = "No clear edge"
            wins = [x for x in rets if x > 0]
            losses = [x for x in rets if x <= 0]
            rows.append({
                "signal_type": stype, "label": label, "horizon": n,
                "direction": {BULLISH: "buy", BEARISH: "avoid", NEUTRAL: "watch"}[direction],
                "signals": len(group), "results": len(done), "signal_days": days,
                "pending": sum(1 for _, r in res if r["status"] == "pending"),
                "excluded": sum(1 for _, r in res if r["status"] in ("no_data", "split")),
                "beat_list_pct": _share([sign * x > 0 for x in vs_list]),
                "beat_nifty_pct": _share([sign * x > 0 for x in vs_nifty]),
                "range_low_pct": _pct(low), "range_high_pct": _pct(high),
                "median_return_pct": _pct(median(rets)) if rets else None,
                "median_vs_list_pct": _pct(median(vs_list)) if vs_list else None,
                "median_vs_nifty_pct": _pct(median(vs_nifty)) if vs_nifty else None,
                "avg_gain_pct": _pct(sum(wins) / len(wins)) if wins else None,
                "avg_loss_pct": _pct(sum(losses) / len(losses)) if losses else None,
                "stop_hit_pct": _share([r["stop_hit"] for _, r in done if r["stop_hit"] is not None]),
                "triggered_pct": _share([r["triggered"] for _, r in done if r["triggered"] is not None]),
                "verdict": verdict,
            })
    return rows


def track_record(db: Session, *, recent: int = 100, current_only: bool = False) -> dict[str, Any]:
    """``current_only`` keeps just the signals made by today's scoring / scanner rules."""
    everything = evaluate(db)
    now = current_versions()
    current = [i for i in everything if i["score_version"] == now[i["source"]]]
    items = current if current_only else everything
    return {
        "older_rule_signals": len(everything) - len(current),
        "current_only": current_only,
        "since": min((i["signal_date"] for i in items), default=None),
        "total_signals": len(items),
        "min_results": MIN_SAMPLES, "min_signal_days": MIN_SIGNAL_DAYS,
        "summary": summarize(items),
        "recent": items[:recent],
    }
