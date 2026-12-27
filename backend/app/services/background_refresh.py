"""Refresh old saved data behind the screen instead of making the screen wait for the internet.

A screen is answered from what is saved; the download runs here, in parallel up to a limit, in small batches that
are each saved as they finish. A stock that is already queued or was just tried is not asked for again: a new
thread per request used up every database connection and left the screens blank."""

from __future__ import annotations

import logging
import queue
import threading
from time import monotonic
from typing import Callable, Hashable, Optional

logger = logging.getLogger(__name__)


class BackgroundRefresh:
    def __init__(self, name: str, refresh: Callable[..., None], *, wait_seconds: int = 30 * 60,
                 workers: int = 1, batch: Optional[int] = None) -> None:
        """`refresh(items, *extra)` runs on a worker and opens its own database session."""
        self.name = name
        self._refresh = refresh
        self._wait = wait_seconds
        self._batch = batch
        self.jobs: queue.Queue = queue.Queue()
        self._tried: dict[tuple, float] = {}  # (extra, item) -> when it was last queued
        self._busy: set[tuple] = set()  # queued or downloading right now
        self._lock = threading.Lock()
        self._workers: list[Optional[threading.Thread]] = [None] * workers

    def add(self, items: list[str], *extra: Hashable) -> None:
        with self._lock:
            now = monotonic()
            due = [i for i in dict.fromkeys(items)
                   if (extra, i) not in self._busy and now - self._tried.get((extra, i), -self._wait) >= self._wait]
            if not due:
                return
            self._tried.update({(extra, i): now for i in due})
            self._busy.update((extra, i) for i in due)
            size = self._batch or len(due)
            for start in range(0, len(due), size):
                self.jobs.put((due[start:start + size], extra))
            for n, worker in enumerate(self._workers):
                if worker is None or not worker.is_alive():
                    self._workers[n] = threading.Thread(target=self._run, daemon=True, name=f"{self.name}-{n}")
                    self._workers[n].start()

    def forget(self) -> None:
        """Allow everything to be queued again (tests)."""
        with self._lock:
            self._tried.clear()

    def _run(self) -> None:
        while True:
            items, extra = self.jobs.get()
            try:
                self._refresh(items, *extra)
            except Exception as exc:  # noqa: BLE001
                logger.warning("%s failed: %s", self.name, exc)
            finally:
                with self._lock:
                    self._busy.difference_update((extra, i) for i in items)
                self.jobs.task_done()
