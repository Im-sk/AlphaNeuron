"""Scheduler job health: last run / status / error per APScheduler job, persisted to a small JSON file.

APScheduler's own per-run log lines are silenced (too noisy), so this is the record of "what ran and did it
work". It is fed by scheduler events, kept in memory, and mirrored to ``backend/data/job_health.json`` so the
CLI summary (``python3 start.py logs``) can read it even though the scheduler lives in the server process.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED

STATE_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "job_health.json"
_lock = threading.Lock()
_state: dict[str, dict[str, Any]] = {}
_scheduler = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load() -> None:
    try:
        data = json.loads(STATE_FILE.read_text())
        if isinstance(data, dict):
            _state.update(data)
    except (OSError, ValueError):
        pass


def _save() -> None:
    try:
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_state))
        os.replace(tmp, STATE_FILE)
    except OSError:
        pass  # health bookkeeping must never break a job


def on_event(ev) -> None:
    jid = getattr(ev, "job_id", None)
    if not jid:
        return
    name = jid
    try:
        job = _scheduler.get_job(jid) if _scheduler else None
        if job is not None:
            name = job.name or jid
    except Exception:  # noqa: BLE001
        pass
    with _lock:
        row = _state.setdefault(jid, {"name": name, "runs": 0, "errors": 0, "missed": 0, "degraded": 0})
        row["name"] = name
        row["last_run"] = _now()
        if ev.code == EVENT_JOB_ERROR:
            row["errors"] += 1
            row["last_status"] = "error"
            row["last_error"] = f"{type(ev.exception).__name__}: {ev.exception}"[:240]
        elif ev.code == EVENT_JOB_MISSED:
            row["missed"] += 1
            row["last_status"] = "missed"
        else:
            row["runs"] += 1
            rv = getattr(ev, "retval", None)
            if isinstance(rv, dict) and rv.get("network_error"):
                row["degraded"] += 1
                row["last_status"] = "degraded"
                row["last_error"] = "no network (could not reach the remote service)"
            else:
                row["last_status"] = "ok"
                row["last_error"] = None
        _save()


def install(scheduler) -> None:
    """Attach to a (not yet started) APScheduler instance."""
    global _scheduler
    _scheduler = scheduler
    with _lock:
        _load()
    scheduler.add_listener(on_event, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED)


def snapshot() -> list[dict[str, Any]]:
    """Current job health (in-memory if the scheduler runs in this process, else the saved file)."""
    with _lock:
        if not _state:
            _load()
        rows = [{"id": k, **v} for k, v in _state.items()]
    return sorted(rows, key=lambda r: (r.get("last_status") == "ok", r.get("name", "")))
