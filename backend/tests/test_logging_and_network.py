"""Readable logs: concise console exceptions, full file tracebacks, throttled network warnings."""

from __future__ import annotations

import io
import logging

import httpx

from app import logging_setup as ls
from app.services import kite_job


def _boom():
    try:
        raise httpx.ConnectError("[Errno 8] nodename nor servname provided, or not known")
    except httpx.ConnectError:
        return logging.getLogger("t").makeRecord("t", logging.ERROR, __file__, 1, "job failed", (), __import__("sys").exc_info())


def test_console_is_one_line_but_file_keeps_full_traceback():
    rec = _boom()
    console = ls.ConciseFormatter("%(levelname)s %(message)s").format(rec)
    full = logging.Formatter("%(levelname)s %(message)s").format(rec)
    assert console.count("\n") == 1 and "↳ ConnectError: [Errno 8]" in console and "Traceback" not in console
    assert "Traceback (most recent call last)" in full  # not poisoned by the console formatter's cache
    # order must not matter: file formatter first, console second
    rec2 = _boom()
    assert "Traceback" in logging.Formatter("%(message)s").format(rec2)
    assert "Traceback" not in ls.ConciseFormatter("%(message)s").format(rec2)


def test_log_throttled_logs_once_per_window():
    stream = io.StringIO()
    lg = logging.getLogger("throttle-test"); lg.handlers = [logging.StreamHandler(stream)]; lg.propagate = False
    ls._throttle_last.pop("k-test", None)
    assert ls.log_throttled(lg, "k-test", 60, logging.WARNING, "offline %s", 1) is True
    assert ls.log_throttled(lg, "k-test", 60, logging.WARNING, "offline %s", 2) is False
    assert stream.getvalue().count("offline") == 1


def test_kite_sync_network_error_is_a_warning_not_a_crash(monkeypatch, caplog):
    monkeypatch.setattr(kite_job.settings, "kite_auto_sync_enabled", True, raising=False)
    monkeypatch.setattr(kite_job, "_in_auto_sync_window", lambda now: True)

    def offline(*, context):
        raise httpx.ConnectError("nodename nor servname provided, or not known")

    monkeypatch.setattr(kite_job, "_sync_all_kite_accounts", offline)
    ls._throttle_last.pop("kite-network", None)
    with caplog.at_level(logging.WARNING):
        r1 = kite_job.run_scheduled_kite_sync()   # must not raise
        r2 = kite_job.run_scheduled_kite_sync()
    assert r1["network_error"] == 1 and r2["network_error"] == 1
    msgs = [r.getMessage() for r in caplog.records if "Kite sync skipped" in r.getMessage()]
    assert len(msgs) == 1 and "no internet/DNS" in msgs[0]   # throttled: once, not every minute
    assert all(r.exc_info is None for r in caplog.records)    # no traceback spam


def test_unexpected_kite_errors_still_propagate(monkeypatch):
    monkeypatch.setattr(kite_job.settings, "kite_auto_sync_enabled", True, raising=False)
    monkeypatch.setattr(kite_job, "_in_auto_sync_window", lambda now: True)
    monkeypatch.setattr(kite_job, "_sync_all_kite_accounts", lambda *, context: (_ for _ in ()).throw(KeyError("bug")))
    try:
        kite_job.run_scheduled_kite_sync()
    except KeyError:
        return
    raise AssertionError("real bugs must not be swallowed")
