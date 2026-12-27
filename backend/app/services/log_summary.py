"""Plain-language summary of what the app has been doing: problems (grouped), job health, data freshness.

Facts come from the rotating log file, the scheduler job-health record and cheap DB queries — nothing is
guessed. ``ai_narrative`` can optionally add a 2-3 sentence plain-English paragraph (NaraRouter) on top.

    GET /api/system/summary?hours=24[&format=text][&ai=true][&probe=true]
    python3 start.py logs [hours] [--ai] [--json]        (works even when the backend is down)
"""

from __future__ import annotations

import json
import re
import socket
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from ..logging_setup import LOG_FILE

_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+(\S+): (.*)$")
_EXC_LINE = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception|Warning|Exit|Interrupt)\b")
_DATA = Path(__file__).resolve().parent.parent.parent / "data"

# (regex on the message, plain-English meaning). First match wins.
HINTS: list[tuple[str, str]] = [
    (r"cannot reach Kite", "No internet/DNS when the Kite sync ran. It retries by itself; holdings may be a few minutes stale."),
    (r"Yahoo returned no price data", "Yahoo gave nothing. Usually the network was down; if the network is fine, those symbols aren't on Yahoo. NSE bhavcopy backs up quotes/history, but daily candles have no backup source."),
    (r"breaker OPEN|circuit", "A data source was paused after repeated failures; it retries automatically after its cool-down."),
    (r"sanity cap", "A day's portfolio return looked abnormal, so that NAV day was skipped. Check for a missing trade or corporate action."),
    (r"LLM provider .* failed", "An AI provider call failed; the plain (non-AI) message/digest is used instead."),
    (r"[Tt]elegram", "Telegram delivery problem; unsent items are retried on the next run."),
    (r"^SLOW ", "A request took several seconds, usually a first-time data fetch. Harmless if rare; repeated slowness means a data source is slow or the network is poor."),
    (r"Unhandled exception on", "A request crashed (the screen got an error). The 'cause' line is the real exception."),
]


def _hint(msg: str) -> Optional[str]:
    for rx, text in HINTS:
        if re.search(rx, msg):
            return text
    return None


def normalize(msg: str) -> str:
    """Collapse numbers/dates so 'same problem, different values' groups together."""
    m = re.sub(r"\d{4}-\d\d-\d\d", "DATE", msg)
    m = re.sub(r"\d+(\.\d+)?%?", "N", m)
    return m[:200]


def read_events(since: datetime, files: Optional[list[Path]] = None) -> list[dict[str, Any]]:
    """Parse the log (current + rotated files) into events at/after ``since``; continuation lines (tracebacks)
    are folded into ``detail`` = the last non-empty line of the block (the actual exception)."""
    paths = files if files is not None else [LOG_FILE.with_name(LOG_FILE.name + f".{i}") for i in (2, 1)] + [LOG_FILE]
    events: list[dict[str, Any]] = []
    for p in paths:
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            m = _LINE.match(line)
            if m:
                ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
                events.append({"ts": ts, "level": m.group(2), "logger": m.group(3), "msg": m.group(4), "detail": None})
            elif events and line.strip():
                st = line.strip()
                # keep the real exception line (e.g. "sqlalchemy.exc.IntegrityError: ..."); fall back to the
                # last line only if the block has none (ignores trailers like SQLAlchemy's "(Background on...)").
                if _EXC_LINE.match(st):
                    events[-1]["detail"], events[-1]["_exc"] = st, True
                elif not events[-1].get("_exc") and not st.startswith("("):
                    events[-1]["detail"] = st
    return [e for e in events if e["ts"] >= since]


def _component(logger_name: str) -> str:
    return logger_name.replace("app.services.", "").replace("app.routers.", "").replace("app.", "")


def group_issues(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple, dict[str, Any]] = {}
    for e in events:
        if e["level"] not in ("WARNING", "ERROR", "CRITICAL"):
            continue
        key = (e["level"], _component(e["logger"]), normalize(e["msg"]))
        g = groups.setdefault(key, {"level": e["level"], "component": key[1], "message": e["msg"][:240],
                                    "count": 0, "first": e["ts"], "last": e["ts"], "detail": None})
        g["count"] += 1
        g["last"] = max(g["last"], e["ts"])
        g["first"] = min(g["first"], e["ts"])
        g["detail"] = e["detail"] or g["detail"]
    out = sorted(groups.values(), key=lambda g: ({"CRITICAL": 0, "ERROR": 1, "WARNING": 2}[g["level"]], -g["count"]))
    for g in out:
        g["meaning"] = _hint(g["message"])
        g["first"], g["last"] = g["first"].strftime("%Y-%m-%d %H:%M"), g["last"].strftime("%Y-%m-%d %H:%M")
    return out


# ── live status (cheap DB queries; each guarded so one failure never breaks the summary) ──────────────────────
def collect_status(db) -> dict[str, Any]:
    from sqlalchemy import text

    st: dict[str, Any] = {}

    def q(sql: str):
        return db.execute(text(sql)).scalar()

    for key, sql in (
        ("latest_candle", "select max(trade_date) from ohlcv_daily"),
        ("latest_nav", "select max(nav_date) from portfolio_nav_daily"),
        ("latest_momentum", "select date(max(created_at)) from momentum_score_history"),
    ):
        try:
            st[key] = str(q(sql)) if q(sql) else None
        except Exception as e:  # noqa: BLE001
            st[key] = f"unavailable ({type(e).__name__})"
    try:
        row = db.execute(text(
            "with tracked as (select symbol from holdings union select symbol from watchlist_items),"
            " last as (select symbol, max(trade_date) mx from ohlcv_daily group by symbol),"
            " top as (select max(trade_date) m from ohlcv_daily)"
            " select count(*), sum(l.mx is null), sum(l.mx < (select m from top)) from tracked t left join last l using(symbol)"
        )).one()
        st["tracked_symbols"] = {"total": row[0], "no_candles": int(row[1] or 0), "stale": int(row[2] or 0)}
    except Exception as e:  # noqa: BLE001
        st["tracked_symbols"] = f"unavailable ({type(e).__name__})"
    try:
        tg = json.loads((_DATA / "telegram_state.json").read_text()).get("last_run")
        st["telegram_last_run"] = tg
    except (OSError, ValueError):
        st["telegram_last_run"] = None
    try:
        from . import llm
        st["ai_providers_active"] = llm.active_providers() if llm.is_enabled() else []
    except Exception:  # noqa: BLE001
        st["ai_providers_active"] = []
    try:
        from ..errors import all_breaker_statuses
        st["breakers_open"] = [b["name"] for b in all_breaker_statuses() if b["state"] in ("open", "half-open")]
    except Exception:  # noqa: BLE001
        st["breakers_open"] = []
    return st


def probe_network(timeout: float = 2.0) -> dict[str, str]:
    """DNS reachability of the services the app depends on."""
    hosts = {"yahoo": "query1.finance.yahoo.com", "kite": "api.kite.trade", "nse": "archives.nseindia.com"}

    def one(h: str) -> str:
        try:
            socket.gethostbyname(h)
            return "ok"
        except OSError:
            return "dns_fail"

    out: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {k: ex.submit(one, h) for k, h in hosts.items()}
        for k, f in futs.items():
            try:
                out[k] = f.result(timeout=timeout)
            except Exception:  # noqa: BLE001
                out[k] = "timeout"
    return out


def summarize(hours: int = 24, db=None, probe: bool = False, now: Optional[datetime] = None) -> dict[str, Any]:
    from .job_health import snapshot as job_snapshot

    now = now or datetime.now()
    since = now - timedelta(hours=hours)
    events = read_events(since)
    totals = {lv: sum(1 for e in events if e["level"] == lv) for lv in ("INFO", "WARNING", "ERROR", "CRITICAL")}
    issues = group_issues(events)
    jobs = job_snapshot()
    bad_jobs = [j for j in jobs if j.get("last_status") in ("error", "missed", "degraded")]
    status = collect_status(db) if db is not None else {}
    net = probe_network() if probe else None

    problems = [i for i in issues if i["level"] in ("ERROR", "CRITICAL")]
    attention = bool(issues) or bool(bad_jobs) or bool(status.get("breakers_open")) or (
        isinstance(status.get("tracked_symbols"), dict) and (status["tracked_symbols"]["stale"] or status["tracked_symbols"]["no_candles"])
    ) or bool(net and any(v != "ok" for v in net.values()))
    verdict = "problem" if problems or any(j.get("last_status") == "error" for j in jobs) else ("attention" if attention else "ok")
    return {
        "generated_at": now.strftime("%Y-%m-%d %H:%M"), "hours": hours, "since": since.strftime("%Y-%m-%d %H:%M"),
        "verdict": verdict, "log_lines_by_level": totals, "issues": issues,
        "jobs": {"total": len(jobs), "ok": len(jobs) - len(bad_jobs), "needs_attention": bad_jobs},
        "status": status, "network": net,
        "log_file": str(LOG_FILE), "log_found": LOG_FILE.exists(),
    }


_ICON = {"ok": "OK  ", "attention": "WARN", "problem": "FAIL"}


def render_text(s: dict[str, Any], narrative: Optional[str] = None) -> str:
    out: list[str] = []
    out.append(f"AlphaNeuron health — last {s['hours']}h ({s['since']} → {s['generated_at']})   OVERALL: {_ICON[s['verdict']]} {s['verdict'].upper()}")
    if narrative:
        out += ["", "In short: " + narrative]
    out.append("")
    issues = s["issues"]
    if not issues:
        out.append("Problems: none logged in this period.")
    else:
        out.append(f"Problems ({len(issues)} distinct):")
        for i in issues:
            when = i["last"] if i["first"] == i["last"] else f"{i['first']} → {i['last']}"
            out.append(f"  [{i['level']}] {i['count']}× {i['component']}: {i['message']}  ({when})")
            if i.get("detail"):
                out.append(f"        cause: {i['detail'][:200]}")
            if i.get("meaning"):
                out.append(f"        meaning: {i['meaning']}")
    out.append("")
    j = s["jobs"]
    out.append(f"Scheduled jobs: {j['total']} tracked, {j['ok']} fine" + (f", {len(j['needs_attention'])} need attention:" if j["needs_attention"] else "."))
    for b in j["needs_attention"]:
        out.append(f"  - {b['name']}: {b.get('last_status')} (last run {b.get('last_run','?')[:16].replace('T',' ')} UTC; "
                   f"{b.get('errors',0)} errors, {b.get('degraded',0)} degraded) {b.get('last_error') or ''}")
    st = s["status"]
    if st:
        out.append("")
        out.append("Data right now:")
        out.append(f"  candles up to {st.get('latest_candle')}, NAV up to {st.get('latest_nav')}, momentum scores up to {st.get('latest_momentum')}")
        ts = st.get("tracked_symbols")
        if isinstance(ts, dict):
            out.append(f"  tracked symbols (holdings + watchlists): {ts['total']}, stale candles: {ts['stale']}, no candles: {ts['no_candles']}")
        if st.get("breakers_open"):
            out.append(f"  paused data sources (circuit breakers open): {', '.join(st['breakers_open'])}")
        tg = st.get("telegram_last_run")
        if tg:
            out.append(f"  Telegram last run: {tg.get('at','?')[:16].replace('T',' ')} UTC — sent {tg.get('sent')}, errors {tg.get('errors')}")
        out.append(f"  AI providers active: {', '.join(st.get('ai_providers_active') or []) or 'none'}")
    if s.get("network"):
        out.append("  network: " + ", ".join(f"{k}={v}" for k, v in s["network"].items()))
    lv = s["log_lines_by_level"]
    out.append("")
    out.append(f"(log lines: {lv['INFO']} info, {lv['WARNING']} warning, {lv['ERROR'] + lv['CRITICAL']} error — full detail in {s['log_file']})")
    if not s["log_found"]:
        out.append("NOTE: no log file yet — the backend has not been started since file logging was enabled.")
    return "\n".join(out)


def ai_narrative(s: dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
    """2-3 plain sentences via NaraRouter from the deterministic facts. Returns (text, error)."""
    try:
        from . import llm

        if not llm.is_enabled():
            return None, "ai_disabled"
        result = llm.chat(
            [{"role": "user", "content": render_text(s)[:6000]}],
            system=("You are the ops assistant for a personal stock-portfolio app. In 2-3 short plain sentences, say whether "
                    "the app is healthy and what (if anything) the owner should do. Use only facts in the report. "
                    "No markdown, no invented causes."),
            max_tokens=160, temperature=0.1, provider="nararouter",
        )
        text = " ".join(result.text.split())
        return (text or None), (None if text else "empty_response")
    except Exception as e:  # noqa: BLE001
        return None, type(e).__name__


def main() -> None:  # python -m app.services.log_summary
    import argparse

    ap = argparse.ArgumentParser(description="AlphaNeuron plain-language health summary")
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--ai", action="store_true", help="add a short AI-written paragraph (NaraRouter)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-probe", action="store_true", help="skip the DNS reachability check")
    a = ap.parse_args()
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env", override=False)
    from ..db import SessionLocal

    with SessionLocal() as db:
        s = summarize(a.hours, db=db, probe=not a.no_probe)
    narrative = ai_narrative(s)[0] if a.ai else None
    print(json.dumps(s, indent=2, default=str) if a.json else render_text(s, narrative))


if __name__ == "__main__":
    main()
