"""Telegram notifier — mocked httpx, in-memory SQLite, temp state file."""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
import app.models_alerts  # noqa: F401
import app.models_decisions  # noqa: F401
from app.db import Base
from app.models_alerts import SignalAlert
from app.services import telegram_notifier as tn

TOKEN = "123456:SECRET-TOKEN-xyz"


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)()


def _env(configured=True):
    d = tempfile.mkdtemp()
    os.environ["TELEGRAM_STATE_PATH"] = os.path.join(d, "state.json")
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TELEGRAM_ALERTS_ENABLED", "TELEGRAM_MAX_MESSAGES"):
        os.environ.pop(k, None)
    if configured:
        os.environ["TELEGRAM_BOT_TOKEN"] = TOKEN
        os.environ["TELEGRAM_CHAT_ID"] = "987654321"
    tn._sleep = lambda s: None


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


def _patch_post(responses, calls):
    it = iter(responses)

    def fake(url, json=None, timeout=None):
        calls.append((url, json))
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return r

    tn.httpx.post = fake


def _add_alert(db, sym, sev, key, hours_ago=1):
    db.add(
        SignalAlert(
            symbol=sym,
            alert_type="momentum_cross",
            severity=sev,
            title=f"{sym} momentum crossed 60",
            dedupe_key=key,
            created_at=datetime.now(timezone.utc) - timedelta(hours=hours_ago),
        )
    )
    db.commit()


def test_disabled_when_unconfigured():
    _env(configured=False)
    calls = []
    _patch_post([], calls)
    assert not tn.is_configured()
    assert tn.send_message("hi")["error"] == "not_configured"
    assert tn.send_test_message()["ok"] is False
    s = tn.notify_new_alerts(_session())
    assert s["configured"] is False and calls == []


def test_half_configured_and_master_switch():
    _env(configured=False)
    os.environ["TELEGRAM_BOT_TOKEN"] = TOKEN
    assert not tn.is_configured()
    os.environ["TELEGRAM_CHAT_ID"] = "1"
    assert tn.is_configured()
    os.environ["TELEGRAM_ALERTS_ENABLED"] = "false"
    assert not tn.is_configured()


def test_escape_md():
    assert tn.escape_md("a_b*c.d-e(1)!") == "a\\_b\\*c\\.d\\-e\\(1\\)\\!"
    assert tn.escape_md(None) == ""


def test_llm_summary_is_opt_in_and_plain_text(monkeypatch):
    _env()
    monkeypatch.delenv("TELEGRAM_LLM_SUMMARIES_ENABLED", raising=False)
    assert tn.summarize_for_telegram("source", message_kind="alerts") == (None, "disabled")
    monkeypatch.setenv("TELEGRAM_LLM_SUMMARIES_ENABLED", "true")

    class Reply:
        text = "  TCS hit its stop.\nReview in the app.  "

    from app.services import llm
    monkeypatch.setattr(llm, "chat", lambda *args, **kwargs: Reply())
    assert tn.summarize_for_telegram("source", message_kind="alerts") == (
        "TCS hit its stop. Review in the app.", None
    )


def test_dry_run_builds_without_send_or_state():
    _env()
    db = _session()
    _add_alert(db, "TCS", "warn", "k1")
    _add_alert(db, "INFY", "info", "k2")  # info excluded
    _add_alert(db, "OLD", "high", "k3", hours_ago=200)  # stale excluded
    calls = []
    _patch_post([], calls)
    s = tn.notify_new_alerts(db, dry_run=True)
    assert calls == [] and s["messages_built"] == 1
    text = s["previews"][0]
    assert "TCS" in text and "INFY" not in text and "OLD" not in text
    assert "Review only" in text and "127\\.0\\.0\\.1" in text
    assert not os.path.exists(os.environ["TELEGRAM_STATE_PATH"])


def test_send_then_dedupe():
    _env()
    db = _session()
    _add_alert(db, "TCS", "high", "k1")
    _add_alert(db, "RELIANCE", "warn", "k2")
    calls = []
    _patch_post([_Resp(200)], calls)
    s = tn.notify_new_alerts(db)
    assert s["messages_sent"] == 1 and len(calls) == 1  # batched into one message
    assert TOKEN in calls[0][0] and calls[0][1]["chat_id"] == "987654321"
    s2 = tn.notify_new_alerts(db)
    assert s2["messages_built"] == 0 and len(calls) == 1
    st = tn.load_state()
    assert "sig:k1" in st["sent"] and st["last_run"]["sent"] == 0


def test_many_alerts_fold_into_one_short_message():
    _env()
    db = _session()
    for i in range(40):
        _add_alert(db, f"S{i}", "warn", f"k{i}")
    calls = []
    _patch_post([_Resp(200)], calls)
    s = tn.notify_new_alerts(db)
    assert s["messages_built"] == 1 and s["messages_sent"] == 1 and len(calls) == 1
    text = calls[0][1]["text"]
    assert text.count("\n") <= 10 and len(text) < 1000
    assert "40 alerts" in text and "\\+35 more" in text
    assert len(tn.load_state()["sent"]) == 40  # all folded alerts are deduped
    assert tn.notify_new_alerts(db)["messages_built"] == 0


def test_digest_label_and_once_per_label_per_day(monkeypatch):
    _env()
    db = _session()
    monkeypatch.setattr(tn, "_day_pnl_line", lambda d: "PNL-LINE")
    calls = []
    _patch_post([_Resp(200), _Resp(200)], calls)
    assert tn.notify_new_alerts(db, include_digest=True, label="Morning")["messages_sent"] == 1
    assert "Morning" in calls[0][1]["text"] and "PNL-LINE" in calls[0][1]["text"]
    assert tn.notify_new_alerts(db, include_digest=True, label="Morning")["messages_built"] == 0
    assert tn.notify_new_alerts(db, include_digest=True, label="Evening")["messages_sent"] == 1
    assert "No new alerts" in calls[1][1]["text"]


def test_urgent_only_skips_signals_and_digest(monkeypatch):
    _env()
    db = _session()
    _add_alert(db, "TCS", "high", "k1")
    monkeypatch.setattr(tn, "_day_pnl_line", lambda d: "PNL-LINE")
    built = tn.build_alert_messages(db, include_digest=True, urgent_only=True)
    assert built["messages"] == []


def test_llm_summary_is_appended_to_alert_not_replacing_it(monkeypatch):
    _env()
    db = _session()
    _add_alert(db, "TCS", "high", "k1")
    sent = []
    monkeypatch.setattr(tn, "summarize_for_telegram", lambda *a, **k: ("TCS hit its stop. (x_y)", None))
    monkeypatch.setattr(tn, "send_message", lambda text, **k: sent.append((text, k)) or {"ok": True})
    r = tn.notify_new_alerts(db)
    assert r["messages_sent"] == 1 and r["llm_summary"]["used"] is True
    text, kw = sent[0]
    assert "TCS" in text and "*AI summary:* TCS hit its stop\\. \\(x\\_y\\)" in text  # original kept, AI line escaped
    assert kw.get("parse_mode", "MarkdownV2") == "MarkdownV2"


def test_llm_summary_skipped_when_it_would_overflow(monkeypatch):
    _env()
    db = _session()
    _add_alert(db, "TCS", "high", "k1")
    sent = []
    monkeypatch.setattr(tn, "summarize_for_telegram", lambda *a, **k: ("y" * 500, None))
    monkeypatch.setattr(tn, "build_alert_messages",
                        lambda *a, **k: {"messages": [{"text": "x" * 3800, "keys": ["k1"]}], "counts": {}})
    monkeypatch.setattr(tn, "send_message", lambda text, **k: sent.append(text) or {"ok": True})
    r = tn.notify_new_alerts(db)
    assert sent == ["x" * 3800] and r["llm_summary"]["error"] == "too_long" and not r["llm_summary"]["used"]


def test_429_retry_after_respected():
    _env()
    sleeps = []
    tn._sleep = lambda s: sleeps.append(s)
    calls = []
    _patch_post([_Resp(429, {"parameters": {"retry_after": 3}}), _Resp(200)], calls)
    r = tn.send_message("x")
    assert r["ok"] and r["attempts"] == 2 and sleeps == [3.0]


def test_retries_capped_at_three_and_failure_not_marked_sent():
    _env()
    db = _session()
    _add_alert(db, "TCS", "high", "k1")
    calls = []
    _patch_post([_Resp(500), _Resp(502), _Resp(503)], calls)
    s = tn.notify_new_alerts(db)
    assert len(calls) == 3 and s["messages_sent"] == 0 and s["errors"]
    assert "sig:k1" not in tn.load_state()["sent"]


def test_client_error_no_retry():
    _env()
    calls = []
    _patch_post([_Resp(400, {"description": "can't parse entities"})], calls)
    r = tn.send_message("x")
    assert not r["ok"] and len(calls) == 1


def test_token_never_in_logs_or_results():
    _env()
    import io

    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    tn.logger.addHandler(h)
    tn.logger.setLevel(logging.DEBUG)
    try:
        calls = []
        _patch_post(
            [Exception(f"conn failed https://api.telegram.org/bot{TOKEN}/sendMessage")] * 3, calls
        )
        r = tn.send_message("x")
        db = _session()
        _add_alert(db, "TCS", "high", "k1")
        _patch_post([_Resp(401, {"description": f"bad {TOKEN}"})], [])
        s = tn.notify_new_alerts(db)
    finally:
        tn.logger.removeHandler(h)
    assert TOKEN not in buf.getvalue()
    assert TOKEN not in str(r) and TOKEN not in str(s)
    st = tn.status()
    assert TOKEN not in str(st) and "987654321" not in str(st)
    assert st["token_masked"].startswith("12***")


def test_state_pruned_after_14_days_and_atomic():
    _env()
    old = (datetime.now(timezone.utc) - timedelta(days=15)).isoformat()
    new = datetime.now(timezone.utc).isoformat()
    tn.save_state({"sent": {"a": old, "b": new}, "last_run": None})
    st = tn.load_state()
    assert list(st["sent"]) == ["b"]
    leftovers = [f for f in os.listdir(os.path.dirname(os.environ["TELEGRAM_STATE_PATH"])) if f.endswith(".tmp")]
    assert leftovers == []


def test_router_importable():
    from app.routers import telegram_alerts

    paths = {r.path for r in telegram_alerts.router.routes}
    assert "/api/telegram-alerts/status" in paths and "/api/telegram-alerts/notify" in paths


def test_same_type_portfolio_alerts_group_into_one_line_but_all_deduped():
    items = [
        {"key": f"pf:allocation_over_max:S{i}:W1", "severity": "high", "symbol": f"S{i}",
         "text": f"S{i} above max allocation", "type": "allocation_over_max"}
        for i in range(6)
    ] + [{"key": "pf:trade_plan_stop:X:W1", "severity": "warn", "symbol": "X",
          "text": "X hit stop", "type": "trade_plan_stop"}]
    out = tn._group_items(items)
    assert len(out) == 2  # 1 grouped + the stop alert stays individual
    g = out[0]
    assert g["symbol"] == "6 stocks" and "above max allocation: S0, S1, S2, S3 +2" == g["text"]
    assert len(g["keys"]) == 6 and out[1]["symbol"] == "X"
    assert tn._group_items(items[:1]) == items[:1]  # a single alert is not grouped


def test_send_rich_message_payload():
    _env()
    calls = []
    _patch_post([_Resp(200)], calls)
    r = tn.send_rich_message("<h3>Hi</h3><table><tr><td>A</td></tr></table>")
    assert r["ok"] and calls[0][0].endswith("/sendRichMessage")
    body = calls[0][1]
    assert body["chat_id"] == "987654321"
    assert body["rich_message"] == {"html": "<h3>Hi</h3><table><tr><td>A</td></tr></table>",
                                    "skip_entity_detection": True}
    _env(configured=False)
    assert tn.send_rich_message("<p>x</p>")["error"] == "not_configured"
