from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .auth_util import verify_access_token


def _is_public_path(path: str) -> bool:
    if path in ("/api/health", "/api/health/detailed", "/api/eod-prices/status") or path == "/api/auth/login" or path == "/api/auth/login-defaults":
        return True
    if path == "/api/kite/callback" or path.startswith("/api/kite/login"):
        return True
    if path == "/openapi.json":
        return True
    if path.startswith("/docs") or path.startswith("/redoc"):
        return True
    return False


def _bearer_sub(request: Request) -> str | None:
    a = request.headers.get("Authorization", "")
    if not a or not a.lower().startswith("bearer "):
        return None
    t = a[7:].strip()
    if not t:
        return None
    return verify_access_token(t)


class AppAuthMiddleware(BaseHTTPMiddleware):
    """Require Bearer JWT for /api/* except a small public list (health, login, Kite redirect)."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)
        p = request.url.path
        if not p.startswith("/api/") or _is_public_path(p):
            return await call_next(request)
        if _bearer_sub(request) is not None:
            return await call_next(request)
        return JSONResponse(
            status_code=401, content={"detail": "Not authenticated"}
        )
