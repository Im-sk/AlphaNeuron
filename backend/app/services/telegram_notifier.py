"""Telegram notifier (server-side only, spec: wiki/AI_ARCHITECTURE.md §23.4).

Sends batched, review-only alert summaries to a Telegram chat via the Bot API.
Disabled unless TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are both set
(TELEGRAM_ALERTS_ENABLED=false is a master off switch).

Env:
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_ALERTS_ENABLED (default true),
  TELEGRAM_APP_URL (default http://127.0.0.1:5173),
  TELEGRAM_MAX_MESSAGES (default 10), TELEGRAM_STATE_PATH (override state file).

Dedup state lives in backend/data/telegram_state.json (no DB columns).
The token is never logged or returned; exceptions are scrubbed.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import httpx
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

API_ROOT = "https://api.telegram.org"
DEFAULT_APP_URL = "http://127.0.0.1:5173"
DEFAULT_MAX_MESSAGES = 10
MAX_ATTEMPTS = 3
MAX_RETRY_AFTER_S = 30.0
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
STATE_TTL_DAYS = 14
MAX_TEXT_LEN = 3800  # Telegram hard limit is 4096
MAX_SUMMARY_ITEMS = 5  # lines shown per summary message
LLM_SUMMARY_MAX_CHARS = 500
SIGNAL_LOOKBACK_HOURS = 48
SIGNAL_SEVERITIES = {"warn", "high"}
PORTFOLIO_WARN_TYPES = {"trade_plan_stop", "trade_plan_target"}

_state_lock = threading.Lock()
_sleep = time.sleep  # patched in tests

_MD_SPECIAL = re.compile(r"([_*\[\]()~`>#+\-=|{}.!\\])")


# ── config ───────────────────────────────────────────────────────────────────
def _token() -> str:
    return (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()


def _chat_id() -> str:
    return (os.getenv("TELEGRAM_CHAT_ID") or "").strip()


def _flag_enabled() -> bool:
    raw = (os.getenv("TELEGRAM_ALERTS_ENABLED") or "true").strip().lower()
    return raw not in ("0", "false", "no", "off")


def is_configured() -> bool:
    return bool(_token() and _chat_id() and _flag_enabled())


def app_url() -> str:
    return (os.getenv("TELEGRAM_APP_URL") or DEFAULT_APP_URL).strip().rstrip("/")


def max_messages() -> int:
    try:
        return max(1, int(os.getenv("TELEGRAM_MAX_MESSAGES") or DEFAULT_MAX_MESSAGES))
    except ValueError:
        return DEFAULT_MAX_MESSAGES


def llm_summaries_enabled() -> bool:
    """Whether Telegram messages may be condensed by the configured LLM.

    This is deliberately opt-in: a failed or unavailable provider always leaves
    the existing deterministic Telegram message in place.
    """
    raw = (os.getenv("TELEGRAM_LLM_SUMMARIES_ENABLED") or "false").strip().lower()
    return raw in ("1", "true", "yes", "on")


def summarize_for_telegram(source_text: str, *, message_kind: str) -> tuple[Optional[str], Optional[str]]:
    """Return a 1–2 sentence plain-text LLM summary, or a safe fallback signal.

    The returned text is sent without a Telegram parse mode, so model output
    cannot break MarkdownV2 rendering. No alert is dropped if the provider is
    off, slow, or returns an error.
    """
    if not llm_summaries_enabled():
        return None, "disabled"
    try:
        from . import llm

        result = llm.chat(
            [{"role": "user", "content": f"Source notification:\n{source_text[:12000]}"}],
            system=(
                "Summarize this AlphaNeuron investment-dashboard notification in exactly one or two "
                "short plain-text sentences (maximum 500 characters). Preserve important stock symbols, "
                "numbers, and risk warnings. Do not invent facts, give trade advice, use Markdown, or "
                "mention that you are an AI. End with 'Review in the app.' only if it is useful."
            ),
            max_tokens=140,
            temperature=0.1,
            # Telegram summaries deliberately use NaraRouter only. Other configured
            # providers remain available to future features but are never a fallback here.
            provider="nararouter",
        )
        text = " ".join(result.text.split())[:LLM_SUMMARY_MAX_CHARS].strip()
        if not text:
            return None, "empty_response"
        return text, None
    except Exception as e:  # fallback to deterministic content; keys are scrubbed by the LLM layer
        logger.warning("telegram LLM summary unavailable: %s", type(e).__name__)
        return None, type(e).__name__


def state_path() -> Path:
    override = os.getenv("TELEGRAM_STATE_PATH")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "data" / "telegram_state.json"


def mask(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 6:
        return "***"
    return f"{value[:2]}***{value[-2:]}"


def _scrub(text: str) -> str:
    """Remove token / chat id from any string (httpx errors embed the URL)."""
    out = str(text)
    tok = _token()
    if tok:
        out = out.replace(tok, "***")
    return out


# ── markdown ─────────────────────────────────────────────────────────────────
def escape_md(text: Any) -> str:
    """Escape for Telegram MarkdownV2."""
    return _MD_SPECIAL.sub(r"\\\1", str(text if text is not None else ""))


# ── state ────────────────────────────────────────────────────────────────────
def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def load_state() -> dict[str, Any]:
    try:
        data = json.loads(state_path().read_text())
        if isinstance(data, dict) and isinstance(data.get("sent"), dict):
            return data
    except Exception:
        pass
    return {"sent": {}, "last_run": None}


def _prune(state: dict[str, Any], now: Optional[datetime] = None) -> None:
    cutoff = (now or _utcnow()) - timedelta(days=STATE_TTL_DAYS)
    keep: dict[str, str] = {}
    for k, ts in state.get("sent", {}).items():
        try:
            if datetime.fromisoformat(ts) >= cutoff:
                keep[k] = ts
        except Exception:
            continue
    state["sent"] = keep


def save_state(state: dict[str, Any]) -> None:
    """Atomic write (tmp file + rename)."""
    path = state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _prune(state)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tg_state_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(state, fh, indent=1, sort_keys=True)
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception as e:
        logger.warning("telegram state save failed: %s", type(e).__name__)


# ── sending ──────────────────────────────────────────────────────────────────
RICH_MAX_CHARS = 32000  # Bot API limit is 32768 UTF-8 characters


def send_message(text: str, *, parse_mode: Optional[str] = "MarkdownV2") -> dict[str, Any]:
    """POST sendMessage with retries. Never raises, never logs the token."""
    if not is_configured():
        return {"ok": False, "error": "not_configured", "attempts": 0}
    payload: dict[str, Any] = {
        "chat_id": _chat_id(),
        "text": text[:4096],
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    return _post("sendMessage", payload)


def send_rich_message(html_text: str) -> dict[str, Any]:
    """POST sendRichMessage (Bot API 10.x): native headings, lists, tables, <details>.

    Rich HTML is rendered to fit the phone screen, unlike monospace tables which wrap.
    Callers should fall back to send_message if this returns ok=False.
    """
    if not is_configured():
        return {"ok": False, "error": "not_configured", "attempts": 0}
    payload = {
        "chat_id": _chat_id(),
        "rich_message": {"html": html_text[:RICH_MAX_CHARS], "skip_entity_detection": True},
    }
    return _post("sendRichMessage", payload)


def _post(method: str, payload: dict[str, Any]) -> dict[str, Any]:
    """POST a Bot API method with retries. Never raises, never logs the token."""
    url = f"{API_ROOT}/bot{_token()}/{method}"
    last_err = "unknown"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = httpx.post(url, json=payload, timeout=TIMEOUT)
        except Exception as e:  # network/timeouts: message may embed the URL
            last_err = f"{type(e).__name__}"
            logger.warning("telegram send attempt %d failed: %s", attempt, last_err)
            if attempt < MAX_ATTEMPTS:
                _sleep(min(2.0 ** attempt, 10.0))
            continue
        status = resp.status_code
        if status == 200:
            return {"ok": True, "attempts": attempt}
        body: dict[str, Any] = {}
        try:
            body = resp.json() or {}
        except Exception:
            pass
        desc = _scrub(str(body.get("description") or ""))[:200]
        last_err = f"http_{status}" + (f": {desc}" if desc else "")
        if status == 429:
            retry_after = 1.0
            try:
                retry_after = float((body.get("parameters") or {}).get("retry_after") or 1)
            except (TypeError, ValueError):
                pass
            if attempt < MAX_ATTEMPTS and retry_after <= MAX_RETRY_AFTER_S:
                logger.warning("telegram 429, waiting %.0fs", retry_after)
                _sleep(retry_after)
                continue
            return {"ok": False, "error": last_err, "attempts": attempt}
        if 400 <= status < 500:  # permanent client error (bad token/chat/markdown)
            logger.warning("telegram rejected message: %s", last_err)
            return {"ok": False, "error": last_err, "attempts": attempt}
        logger.warning("telegram send attempt %d got %s", attempt, last_err)
        if attempt < MAX_ATTEMPTS:
            _sleep(min(2.0 ** attempt, 10.0))
    return {"ok": False, "error": last_err, "attempts": MAX_ATTEMPTS}


def send_test_message() -> dict[str, Any]:
    if not is_configured():
        return {"ok": False, "error": "not_configured", "attempts": 0}
    text = (
        "*AlphaNeuron* test message\n"
        + escape_md("Telegram alerts are connected. This is a review-only notification channel.")
    )
    return send_message(text)


# ── message building ─────────────────────────────────────────────────────────
_SEV_ICON = {"high": "🔴", "warn": "🟠", "info": "⚪"}


def _line(sev: str, symbol: str, text: str) -> str:
    return f"{_SEV_ICON.get(sev, '⚪')} *{escape_md(symbol)}* — {escape_md(text)}"


def _signal_items(db: Session, state: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        from .signal_alerts import list_alerts

        rows = list_alerts(db, unread_only=False, limit=200)
    except Exception as e:
        logger.warning("signal alerts unavailable: %s", type(e).__name__)
        return []
    cutoff = _utcnow() - timedelta(hours=SIGNAL_LOOKBACK_HOURS)
    sent = state.get("sent", {})
    items = []
    for r in rows:
        if r.get("severity") not in SIGNAL_SEVERITIES:
            continue
        key = f"sig:{r.get('dedupe_key') or r.get('id')}"
        if key in sent:
            continue
        try:
            created = datetime.fromisoformat(r["created_at"]) if r.get("created_at") else None
            if created is not None:
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if created < cutoff:
                    continue
        except Exception:
            pass
        items.append(
            {
                "key": key,
                "severity": r["severity"],
                "symbol": r.get("symbol") or "?",
                "text": r.get("title") or r.get("alert_type") or "signal changed",
            }
        )
    items.sort(key=lambda i: (i["severity"] != "high", i["symbol"]))
    return items


def _portfolio_items(db: Session, state: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        from .portfolio_alerts import compute_portfolio_alerts

        res = compute_portfolio_alerts(db, "all", min_severity="warn")
    except Exception as e:
        logger.warning("portfolio alerts unavailable: %s", type(e).__name__)
        return []
    iso = _utcnow().isocalendar()
    bucket = f"{iso[0]}-W{iso[1]:02d}"
    sent = state.get("sent", {})
    items = []
    for a in res.get("alerts", []):
        sev, typ = a.get("severity"), a.get("type")
        if not (sev == "high" or (sev == "warn" and typ in PORTFOLIO_WARN_TYPES)):
            continue
        key = f"pf:{typ}:{a.get('symbol')}:{bucket}"
        if key in sent:
            continue
        items.append(
            {
                "key": key,
                "severity": sev,
                "symbol": a.get("symbol") or "PORTFOLIO",
                "text": a.get("title") or str(typ),
                "type": typ,
            }
        )
    return _group_items(items)


def _group_items(items: list[dict[str, Any]], min_group: int = 2) -> list[dict[str, Any]]:
    """Fold same-type alerts (e.g. 5x "above max allocation") into one line.

    Stop/target alerts stay individual (they are urgent and per-stock).
    The grouped item carries every folded dedupe key in "keys".
    """
    by_type: dict[str, list[dict[str, Any]]] = {}
    for i in items:
        if i.get("type") and i["type"] not in PORTFOLIO_WARN_TYPES:
            by_type.setdefault(i["type"], []).append(i)
    grouped: dict[str, dict[str, Any]] = {}
    for typ, group in by_type.items():
        if len(group) < min_group:
            continue
        label = group[0]["text"].replace(group[0]["symbol"], "", 1).strip() or typ.replace("_", " ")
        syms = [g["symbol"] for g in group]
        shown = ", ".join(syms[:4]) + (f" +{len(syms) - 4}" if len(syms) > 4 else "")
        grouped[typ] = {
            "key": group[0]["key"],
            "keys": [g["key"] for g in group],
            "severity": "high" if any(g["severity"] == "high" for g in group) else "warn",
            "symbol": f"{len(group)} stocks",
            "text": f"{label}: {shown}",
        }
    out: list[dict[str, Any]] = []
    done: set[str] = set()
    for i in items:
        typ = i.get("type")
        if typ in grouped:
            if typ not in done:
                out.append(grouped[typ])
                done.add(typ)
        else:
            out.append(i)
    return out


def _day_pnl_line(db: Session) -> Optional[str]:
    """One-line portfolio headline: value and day P&L. Best effort."""
    try:
        from .portfolio import compute_summary

        s = compute_summary(db, "all")
        icon = "🟢" if s.day_pnl >= 0 else "🔴"
        return (
            f"{icon} Portfolio ₹{escape_md(f'{s.current_value:,.0f}')} \\| day "
            f"{escape_md(f'{s.day_pnl:+,.0f}')} \\({escape_md(f'{s.day_pnl_pct:+.2f}')}%\\)"
        )
    except Exception as e:
        logger.warning("digest pnl unavailable: %s", type(e).__name__)
        return None


def build_alert_messages(
    db: Session,
    *,
    include_digest: bool = False,
    state: Optional[dict[str, Any]] = None,
    label: str = "Update",
    urgent_only: bool = False,
) -> dict[str, Any]:
    """Return {messages:[{text, keys}], counts} - at most ONE short message.

    Layout: title, portfolio headline (digest only), alert counts, top
    MAX_SUMMARY_ITEMS lines, "+N more" and the app link. Every alert folded into
    the summary is marked sent (even those shown only as "+N more").
    urgent_only: only trade-plan stop/target alerts (no signals, no digest).
    Read-only; never raises.
    """
    st = state if state is not None else load_state()
    counts = {"signal": 0, "portfolio": 0, "digest": 0}
    messages: list[dict[str, Any]] = []
    try:
        pf = _portfolio_items(db, st)
        if urgent_only:  # only trade-plan stop/target hits are urgent (not allocation etc.)
            pf = [i for i in pf if i.get("type") in PORTFOLIO_WARN_TYPES]
        sig = [] if urgent_only else _signal_items(db, st)
        counts["signal"], counts["portfolio"] = len(sig), len(pf)
        items = sorted(pf, key=lambda i: i["severity"] != "high") + sig  # portfolio first, high first
        keys = [k for i in items for k in (i.get("keys") or [i["key"]])]

        headline: Optional[str] = None
        if include_digest and not urgent_only:
            dkey = f"digest:{date.today().isoformat()}:{label}"
            if dkey not in st.get("sent", {}):
                headline = _day_pnl_line(db)
                if headline:
                    counts["digest"] = 1
                    keys.append(dkey)
        if not items and not headline:
            return {"messages": [], "counts": counts}

        title = "🚨 *Urgent*" if urgent_only else f"*AlphaNeuron* — {escape_md(label)}"
        parts = [f"{title} · {escape_md(date.today().strftime('%d %b'))}"]
        if headline:
            parts.append(headline)
        if items:
            high = sum(1 for i in items if i["severity"] == "high")
            warn = len(items) - high
            parts.append(
                escape_md(f"{len(items)} alert{'s' if len(items) != 1 else ''}: {high} high, {warn} warn")
            )
            parts += [_line(i["severity"], i["symbol"], i["text"]) for i in items[:MAX_SUMMARY_ITEMS]]
            if len(items) > MAX_SUMMARY_ITEMS:
                parts.append(escape_md(f"+{len(items) - MAX_SUMMARY_ITEMS} more in the app"))
        elif headline:
            parts.append(escape_md("No new alerts."))
        parts.append(escape_md(f"Review only. {app_url()}"))
        messages.append({"text": "\n".join(parts)[:MAX_TEXT_LEN], "keys": keys})
    except Exception as e:
        logger.warning("build_alert_messages failed: %s", type(e).__name__)
    return {"messages": messages, "counts": counts}


def notify_new_alerts(
    db: Session,
    *,
    dry_run: bool = False,
    include_digest: bool = False,
    label: str = "Update",
    urgent_only: bool = False,
) -> dict[str, Any]:
    """Send unsent alerts. Never raises. dry_run builds only (no send, no state write)."""
    summary: dict[str, Any] = {
        "configured": is_configured(),
        "dry_run": dry_run,
        "messages_built": 0,
        "messages_sent": 0,
        "messages_deferred": 0,
        "counts": {},
        "previews": [],
        "errors": [],
        "llm_summary": {"enabled": llm_summaries_enabled(), "used": False},
    }
    try:
        with _state_lock:
            state = load_state()
            built = build_alert_messages(
                db, include_digest=include_digest, state=state, label=label, urgent_only=urgent_only
            )
            msgs = built["messages"]
            summary["counts"] = built["counts"]
            summary["messages_built"] = len(msgs)
            cap = max_messages()
            to_send = msgs[:cap]
            summary["messages_deferred"] = max(0, len(msgs) - cap)
            if dry_run:
                summary["previews"] = [m["text"] for m in to_send]
                return summary
            if not is_configured():
                summary["errors"].append("not_configured")
                return summary
            for m in to_send:
                text = m["text"]
                condensed, llm_error = summarize_for_telegram(text, message_kind="alerts")
                if condensed:
                    # Keep the full formatted alert; the AI line is only ever ADDED (escaped for
                    # MarkdownV2) and skipped if it would push the message past Telegram's limit.
                    extra = "\n\n*AI summary:* " + escape_md(condensed)
                    if len(text) + len(extra) <= 4000:
                        text += extra
                        summary["llm_summary"]["used"] = True
                    else:
                        summary["llm_summary"]["error"] = "too_long"
                elif llm_error and llm_error != "disabled":
                    summary["llm_summary"]["error"] = llm_error
                res = send_message(text)
                if res.get("ok"):
                    summary["messages_sent"] += 1
                    now = _utcnow().isoformat()
                    for k in m["keys"]:
                        state["sent"][k] = now
                else:
                    summary["errors"].append(_scrub(str(res.get("error"))))
                    break  # stop on failure; unsent keys retry next run
            state["last_run"] = {
                "at": _utcnow().isoformat(),
                "sent": summary["messages_sent"],
                "built": summary["messages_built"],
                "errors": len(summary["errors"]),
            }
            save_state(state)
    except Exception as e:
        summary["errors"].append(_scrub(type(e).__name__))
        logger.warning("notify_new_alerts failed: %s", type(e).__name__)
    return summary


def status() -> dict[str, Any]:
    st = load_state()
    return {
        "configured": is_configured(),
        "token_set": bool(_token()),
        "chat_id_set": bool(_chat_id()),
        "enabled_flag": _flag_enabled(),
        "token_masked": mask(_token()),
        "chat_id_masked": mask(_chat_id()),
        "app_url": app_url(),
        "max_messages_per_run": max_messages(),
        "llm_summaries_enabled": llm_summaries_enabled(),
        "last_run": st.get("last_run"),
        "dedupe_keys_tracked": len(st.get("sent", {})),
    }
