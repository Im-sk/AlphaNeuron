from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status

from ..auth_util import verify_access_token

_auth_header_name = "Authorization"  # noqa: S105 — header name, not a secret


def _parse_bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not authenticated",
        )
    return authorization[7:].strip()


def bearer_token(authorization: str | None = Header(None)) -> str:
    return _parse_bearer(authorization)


def bearer_username(token: str = Depends(bearer_token)) -> str:
    sub = verify_access_token(token)
    if not sub:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid or expired session",
        )
    return sub
