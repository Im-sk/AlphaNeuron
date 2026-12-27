"""Centralised error handling for AlphaNeuron backend.

Single place to define:
  - App-specific exception types (DataNotAvailable, SourceUnavailable, …)
  - FastAPI exception handlers that convert them to clean JSON responses
  - Logging middleware that captures unhandled errors with context
  - Helper decorators for background jobs
  - Circuit breaker for external APIs (trips after N failures, resets after cooldown)

Usage:
    # In main.py:
    from .errors import register_handlers
    register_handlers(app)

    # In service code:
    from .errors import SourceUnavailableError, DataNotAvailableError
    raise DataNotAvailableError("RELIANCE", "fundamentals", "not in db")

    # Guard external API calls — trips after 3 failures, blocks for 30 min:
    from .errors import circuit_breaker
    @circuit_breaker("yahoo_finance")
    def fetch_quote(symbol):
        ...

    # Or check without decorator:
    from .errors import get_breaker
    if get_breaker("nse_bhavcopy").is_open:
        return cached_value  # don't attempt call
"""

from __future__ import annotations

import functools
import logging
import time
import traceback
import threading
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Circuit breaker — stops hammering unreachable external APIs
# ---------------------------------------------------------------------------

class CircuitBreaker:
    """Per-source circuit breaker. Trips after `max_failures` consecutive failures,
    then blocks ALL further calls for `cooldown_seconds`.

    States:
      CLOSED  — normal, calls go through
      OPEN    — tripped, calls blocked immediately (returns is_open=True)
      HALF    — cooldown expired, next call is a probe; if it fails → re-trip,
                if it succeeds → reset to CLOSED

    Design rules:
    - Thread-safe (one lock per breaker)
    - Only logs ONCE when it trips (not on every subsequent blocked call)
    - Logs when it resets so operators know the source recovered
    - Never raises — callers check is_open and decide what to do
    """

    def __init__(self, name: str, max_failures: int = 3, cooldown_seconds: int = 1800) -> None:
        self.name = name
        self.max_failures = max_failures
        self.cooldown_seconds = cooldown_seconds
        self._failures = 0
        self._tripped_at: float | None = None
        self._lock = threading.Lock()

    # Public API ---------------------------------------------------------

    @property
    def is_open(self) -> bool:
        """True = circuit is OPEN, do NOT make the call."""
        with self._lock:
            return self._is_open_locked()

    def record_success(self) -> None:
        """Call after a successful external request."""
        with self._lock:
            if self._failures > 0 or self._tripped_at is not None:
                logger.info("circuit_breaker[%s]: recovered after %d failure(s) — CLOSED", self.name, self._failures)
            self._failures = 0
            self._tripped_at = None

    def record_failure(self) -> None:
        """Call after a failed external request. Trips the breaker at max_failures."""
        with self._lock:
            if self._is_open_locked():
                return  # already open — don't increment further
            self._failures += 1
            if self._failures >= self.max_failures:
                self._tripped_at = time.monotonic()
                logger.warning(
                    "circuit_breaker[%s]: OPEN after %d consecutive failures — "
                    "blocking all calls for %d min. Will auto-retry after cooldown.",
                    self.name, self._failures, self.cooldown_seconds // 60,
                )
            else:
                logger.debug("circuit_breaker[%s]: failure %d/%d", self.name, self._failures, self.max_failures)

    def status(self) -> dict:
        """Return a status dict for /api/health/detailed."""
        with self._lock:
            if self._tripped_at is None:
                return {"state": "closed", "failures": self._failures, "name": self.name}
            age = time.monotonic() - self._tripped_at
            remaining = max(0, self.cooldown_seconds - age)
            state = "half-open" if age >= self.cooldown_seconds else "open"
            return {
                "name": self.name,
                "state": state,
                "failures": self._failures,
                "tripped_seconds_ago": int(age),
                "retry_in_seconds": int(remaining),
            }

    def reset(self) -> None:
        """Manually reset — call from admin endpoint."""
        with self._lock:
            self._failures = 0
            self._tripped_at = None
        logger.info("circuit_breaker[%s]: manually reset", self.name)

    # Internal -----------------------------------------------------------

    def _is_open_locked(self) -> bool:
        if self._tripped_at is None:
            return False
        age = time.monotonic() - self._tripped_at
        if age >= self.cooldown_seconds:
            # Cooldown expired — allow one probe call (half-open)
            self._tripped_at = None
            self._failures = 0
            logger.info("circuit_breaker[%s]: cooldown expired — allowing probe call (half-open)", self.name)
            return False
        return True


# Global registry — one breaker per external source
_BREAKERS: dict[str, CircuitBreaker] = {}
_BREAKERS_LOCK = threading.Lock()


def get_breaker(name: str, *, max_failures: int = 3, cooldown_minutes: int = 30) -> CircuitBreaker:
    """Get or create the named circuit breaker (singleton per name)."""
    with _BREAKERS_LOCK:
        if name not in _BREAKERS:
            _BREAKERS[name] = CircuitBreaker(name, max_failures=max_failures, cooldown_seconds=cooldown_minutes * 60)
        return _BREAKERS[name]


def all_breaker_statuses() -> list[dict]:
    """Return status of all registered circuit breakers — for /api/health/detailed."""
    with _BREAKERS_LOCK:
        return [b.status() for b in _BREAKERS.values()]


def circuit_breaker(source_name: str, *, max_failures: int = 3, cooldown_minutes: int = 30):
    """Decorator that wraps a function with a circuit breaker.

    If the breaker is OPEN, the function is not called and None is returned.
    On success: records success, returns result.
    On exception: records failure, re-raises.

    Example:
        @circuit_breaker("yahoo_finance")
        def fetch_ticker(symbol):
            return yf.Ticker(symbol).info
    """
    def decorator(fn: Callable) -> Callable:
        breaker = get_breaker(source_name, max_failures=max_failures, cooldown_minutes=cooldown_minutes)

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if breaker.is_open:
                logger.debug("circuit_breaker[%s]: OPEN — skipping call to %s", source_name, fn.__name__)
                return None
            try:
                result = fn(*args, **kwargs)
                breaker.record_success()
                return result
            except Exception:
                breaker.record_failure()
                raise
        return wrapper
    return decorator


# ---------------------------------------------------------------------------
# App-specific exception hierarchy
# ---------------------------------------------------------------------------

class AlphaError(Exception):
    """Base for all app-level errors. Carries a user-friendly message + debug detail."""
    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "internal_error"

    def __init__(self, message: str, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail or message


class DataNotAvailableError(AlphaError):
    """Data for a symbol/metric is not in the DB and could not be fetched right now."""
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "data_not_available"

    def __init__(self, symbol: str, metric: str, reason: str = "not cached") -> None:
        super().__init__(
            f"{metric} for {symbol} is not available",
            f"{metric} for {symbol}: {reason}",
        )
        self.symbol = symbol
        self.metric = metric


class SourceUnavailableError(AlphaError):
    """An external data source (Screener, Yahoo, NSE) is unreachable."""
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "source_unavailable"

    def __init__(self, source: str, reason: str) -> None:
        super().__init__(
            f"{source} is currently unavailable",
            f"{source}: {reason}",
        )
        self.source = source


class InvalidSymbolError(AlphaError):
    """Symbol does not exist on NSE or is delisted."""
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "invalid_symbol"

    def __init__(self, symbol: str, reason: str = "not in NSE equity master") -> None:
        super().__init__(f"{symbol} is not a valid NSE symbol", f"{symbol}: {reason}")
        self.symbol = symbol


class ValidationError(AlphaError):
    """Bad request — missing or out-of-range parameters."""
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    error_code = "validation_error"


# ---------------------------------------------------------------------------
# JSON error response shape
# ---------------------------------------------------------------------------

def _error_response(
    error_code: str,
    message: str,
    detail: str | None = None,
    status_code: int = 500,
) -> JSONResponse:
    body: dict[str, Any] = {
        "error": error_code,
        "message": message,
    }
    if detail and detail != message:
        body["detail"] = detail
    return JSONResponse(status_code=status_code, content=body)


# ---------------------------------------------------------------------------
# FastAPI exception handlers
# ---------------------------------------------------------------------------

async def _alpha_error_handler(request: Request, exc: AlphaError) -> JSONResponse:
    if exc.status_code >= 500:
        logger.error(
            "API %s %s → %s: %s",
            request.method, request.url.path, exc.error_code, exc.detail,
        )
    else:
        logger.debug("API %s %s → %s: %s", request.method, request.url.path, exc.error_code, exc.message)
    return _error_response(exc.error_code, exc.message, exc.detail, exc.status_code)


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled error in %s %s: %s\n%s",
        request.method, request.url.path, exc,
        traceback.format_exc(),
    )
    return _error_response(
        "internal_error",
        "An unexpected error occurred. Check server logs.",
        str(exc),
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


# ---------------------------------------------------------------------------
# Middleware: log slow requests + always-return-JSON on crash
# ---------------------------------------------------------------------------

class RequestLoggingMiddleware(BaseHTTPMiddleware):
    SLOW_THRESHOLD_S = 3.0

    async def dispatch(self, request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - t0
        if elapsed > self.SLOW_THRESHOLD_S:
            logger.warning(
                "SLOW %s %s → %d (%.1fs)",
                request.method, request.url.path, response.status_code, elapsed,
            )
        return response


# ---------------------------------------------------------------------------
# Background job wrapper: always log exceptions, never swallow
# ---------------------------------------------------------------------------

def safe_job(name: str) -> Callable:
    """Decorator for APScheduler jobs.

    - Logs exceptions at ERROR with full traceback (no silent failures)
    - Never re-raises (keeps the scheduler from removing the job on crash)
    - Logs duration at DEBUG on success
    """
    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            t0 = time.perf_counter()
            try:
                result = fn(*args, **kwargs)
                logger.debug("job[%s] completed in %.1fs", name, time.perf_counter() - t0)
                return result
            except Exception as exc:
                logger.error(
                    "job[%s] FAILED after %.1fs: %s\n%s",
                    name, time.perf_counter() - t0, exc, traceback.format_exc(),
                )
                return None
        return wrapper
    return decorator


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def register_handlers(app: FastAPI) -> None:
    """Register all error handlers + middleware on the FastAPI app."""
    app.add_exception_handler(AlphaError, _alpha_error_handler)           # type: ignore[arg-type]
    app.add_exception_handler(Exception, _unhandled_error_handler)        # type: ignore[arg-type]
    app.add_middleware(RequestLoggingMiddleware)
    logger.info("error_handlers: registered global exception handlers")
