"""Refresh old saved data behind the screen instead of making the screen wait for the internet.

One worker per kind of data, and each stock at most once per wait: screens ask for the same stocks many times
a minute, and a thread per request used up every database connection."""

from __future__ import annotations

import logging
import queue
import threading
from time import monotonic
from typing import Callable, Hashable

logger = logging.getLogger(__name__)


class BackgroundRefresh:
    def __init__(self, name: str, refresh: Callable[..., None], wait_seconds: int = 30 * 60) -> None:
        """`refresh(symbols, *extra)` runs on the worker and opens its own database session."""
        self.name = name
        self._refresh = refresh
        self._wait = wait_seconds
        self.jobs: queue.Queue = queue.Queue()
        self._tried: dict[tuple, float] = {}  # (extra, symbol) -> when it was last queued
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None

    def add(self, symbols: list[str], *extra: Hashable) -> None:
        with self._lock:
            now = monotonic()
            due = [s for s in symbols if now - self._tried.get((extra, s), -self._wait) >= self._wait]
            if not due:
                return
            self._tried.update({(extra, s): now for s in due})
            self.jobs.put((due, extra))
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, daemon=True, name=self.name)
                self._worker.start()

    def forget(self) -> None:
        """Allow every stock to be queued again (tests)."""
        with self._lock:
            self._tried.clear()

    def _run(self) -> None:
        while True:
            symbols, extra = self.jobs.get()
            try:
                self._refresh(symbols, *extra)
            except Exception as exc:  # noqa: BLE001
                logger.warning("%s failed: %s", self.name, exc)
            finally:
                self.jobs.task_done()
