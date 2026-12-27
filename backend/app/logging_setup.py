"""Central logging: a readable console, a rotating file with full tracebacks, quiet third-party noise.

* Console  — one line per event. Unexpected exceptions show as ``↳ ErrorType: message [file:line in func]``
             instead of a 40-line traceback.
* File     — ``backend/logs/alphaneuron.log`` (5 MB x 3 files, git-ignored) with the FULL traceback.
* Noise    — yfinance's own "possibly delisted" errors (misleading when the network is down) and per-job
             "executed successfully" lines are silenced; real failures and our own warnings still show.

``log_throttled`` lets a recurring condition (e.g. "no internet") log once, then at most every N seconds.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
import threading
import time
import traceback
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_FILE = LOG_DIR / "alphaneuron.log"
_FMT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"


class ConciseFormatter(logging.Formatter):
    """Like Formatter, but exceptions collapse to one line (full traceback stays in the log file)."""

    def format(self, record: logging.LogRecord) -> str:
        saved = (record.exc_info, record.exc_text)
        try:
            record.exc_text = None  # never reuse (or leave behind) text cached by another handler's formatter
            return super().format(record)
        finally:
            record.exc_info, record.exc_text = saved

    def formatException(self, ei) -> str:  # noqa: N802 (logging API)
        etype, evalue, tb = ei
        frames = traceback.extract_tb(tb) if tb else []
        where = f" [{Path(frames[-1].filename).name}:{frames[-1].lineno} in {frames[-1].name}]" if frames else ""
        name = etype.__name__ if etype else "Error"
        return f"    ↳ {name}: {evalue}{where}  (full traceback: backend/logs/alphaneuron.log)"


def setup_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if getattr(root, "_alphaneuron_configured", False):
        return
    console = logging.StreamHandler()
    console.setFormatter(ConciseFormatter(_FMT, _DATEFMT))
    handlers: list[logging.Handler] = [console]
    try:
        if "pytest" in sys.modules:  # tests must never write into the real app log
            raise OSError("pytest: no file logging")
        LOG_DIR.mkdir(exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            LOG_FILE, maxBytes=5_000_000, backupCount=2, encoding="utf-8"
        )
        fh.setFormatter(logging.Formatter(_FMT, _DATEFMT))  # full tracebacks
        handlers.append(fh)
    except OSError:
        pass  # read-only checkout etc. — console logging still works
    root.setLevel(level)
    for h in handlers:
        root.addHandler(h)
    root._alphaneuron_configured = True  # type: ignore[attr-defined]

    # yfinance prints "possibly delisted; no price data found" for ANY failed download, including plain
    # network outages — misleading. Our own code logs a clear summary instead (see yfinance_client).
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    for noisy in ("httpx", "httpcore", "urllib3", "peewee"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # Hides the per-run "Running job / executed successfully" lines; job FAILURES are still logged (ERROR).
    logging.getLogger("apscheduler.executors.default").setLevel(logging.WARNING)
    # ~40 "Adding job / Added job" lines at every startup; the scheduler logs one summary line instead.
    logging.getLogger("apscheduler.scheduler").setLevel(logging.WARNING)


_throttle_lock = threading.Lock()
_throttle_last: dict[str, float] = {}


def log_throttled(logger: logging.Logger, key: str, interval_s: float, level: int, msg: str, *args) -> bool:
    """Log ``msg`` unless the same ``key`` was logged within ``interval_s`` seconds. Returns True if logged."""
    now = time.monotonic()
    with _throttle_lock:
        last = _throttle_last.get(key)
        if last is not None and now - last < interval_s:
            return False
        _throttle_last[key] = now
    logger.log(level, msg, *args)
    return True
