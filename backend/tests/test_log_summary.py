"""Plain-language summary: log parsing/grouping, hints, verdict, job health."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED

from app.services import job_health as jh
from app.services import log_summary as ls

LOG = """\
2026-12-25 10:00:01 INFO    app.services.snapshot_job: Scheduler started with 30 jobs
2026-12-25 10:01:00 WARNING app.services.kite_job: Scheduled Kite sync skipped: cannot reach Kite (ConnectError - no internet/DNS?). Will retry
2026-12-25 10:16:00 WARNING app.services.kite_job: Scheduled Kite sync skipped: cannot reach Kite (ConnectError - no internet/DNS?). Will retry
2026-12-25 11:00:00 ERROR   apscheduler.executors.default: Job "x" raised an exception
Traceback (most recent call last):
  File "a.py", line 1, in run
KeyError: 'boom'
2026-12-24 09:00:00 WARNING app.services.nav_daily: Skip NAV 2026-12-07 scope=all: daily return 13.00% exceeds sanity cap
2026-12-25 12:00:00 WARNING app.services.nav_daily: Skip NAV 2026-12-08 scope=all: daily return 14.20% exceeds sanity cap
"""


def _events(tmp_path, since="2026-12-25 00:00:00"):
    f = tmp_path / "a.log"
    f.write_text(LOG)
    return ls.read_events(datetime.strptime(since, "%Y-%m-%d %H:%M:%S"), files=[f])


def test_parse_folds_traceback_and_filters_by_time(tmp_path):
    ev = _events(tmp_path)
    assert len(ev) == 5  # the 12-24 line is outside the window
    err = [e for e in ev if e["level"] == "ERROR"][0]
    assert err["detail"] == "KeyError: 'boom'"  # the actual exception, not the whole traceback


def test_same_problem_with_different_numbers_groups_together(tmp_path):
    issues = ls.group_issues(_events(tmp_path))
    kite = [i for i in issues if "Kite" in i["message"]][0]
    assert kite["count"] == 2 and kite["first"] == "2026-12-25 10:01" and kite["last"] == "2026-12-25 10:16"
    assert "No internet/DNS" in kite["meaning"]
    nav = [i for i in issues if "NAV" in i["message"]]
    assert len(nav) == 1 and nav[0]["count"] == 1 and "NAV day was skipped" in nav[0]["meaning"]
    assert issues[0]["level"] == "ERROR"  # errors sort first


def test_summary_verdict_and_text(tmp_path, monkeypatch):
    f = tmp_path / "alphaneuron.log"
    f.write_text(LOG)
    monkeypatch.setattr(ls, "LOG_FILE", f)
    monkeypatch.setattr(jh, "STATE_FILE", tmp_path / "jobs.json")
    monkeypatch.setattr(jh, "_state", {})
    s = ls.summarize(24, db=None, now=datetime(2026, 12, 25, 13, 0))
    assert s["verdict"] == "problem" and s["log_lines_by_level"]["ERROR"] == 1
    txt = ls.render_text(s, narrative="Kite was offline for a while.")
    assert "OVERALL: FAIL PROBLEM" in txt and "In short: Kite was offline" in txt and "2× kite_job" in txt
    # clean log -> ok
    f.write_text("2026-12-25 10:00:01 INFO    x: all good\n")
    assert ls.summarize(24, db=None, now=datetime(2026, 12, 25, 13, 0))["verdict"] == "ok"


def test_job_health_records_ok_error_and_degraded(tmp_path, monkeypatch):
    monkeypatch.setattr(jh, "STATE_FILE", tmp_path / "jobs.json")
    monkeypatch.setattr(jh, "_state", {})
    monkeypatch.setattr(jh, "_scheduler", None)
    jh.on_event(SimpleNamespace(job_id="a", code=EVENT_JOB_EXECUTED, retval={"ok": 1}))
    jh.on_event(SimpleNamespace(job_id="b", code=EVENT_JOB_ERROR, exception=KeyError("boom"), retval=None))
    jh.on_event(SimpleNamespace(job_id="c", code=EVENT_JOB_EXECUTED, retval={"network_error": 1}))
    rows = {r["id"]: r for r in jh.snapshot()}
    assert rows["a"]["last_status"] == "ok" and rows["b"]["last_status"] == "error"
    assert rows["b"]["last_error"].startswith("KeyError") and rows["c"]["last_status"] == "degraded"
    assert (tmp_path / "jobs.json").exists()  # persisted for the CLI
    s = ls.summarize(24, db=None, now=datetime(2026, 12, 25, 13, 0))
    assert s["jobs"]["total"] == 3 and len(s["jobs"]["needs_attention"]) == 2 and s["verdict"] == "problem"
