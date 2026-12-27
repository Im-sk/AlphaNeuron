from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from ..auth_util import create_access_token
from ..config import settings
from ..schemas.common import LoginDefaultsResponse, LoginRequest, MeResponse, TokenResponse
from .deps import bearer_username

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/login-defaults", response_model=LoginDefaultsResponse)
def login_defaults() -> LoginDefaultsResponse:
    """Expose configured app login for the SPA prefill (local dev convenience)."""
    if not settings.app_expose_login_defaults:
        return LoginDefaultsResponse(exposed=False)
    return LoginDefaultsResponse(
        exposed=True,
        username=settings.app_auth_username,
        password=settings.app_auth_password,
    )


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest) -> TokenResponse:
    if (
        body.username != settings.app_auth_username
        or body.password != settings.app_auth_password
    ):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid username or password",
        )
    return TokenResponse(access_token=create_access_token(sub=body.username))


@router.get("/me", response_model=MeResponse)
def me(user: str = Depends(bearer_username)) -> MeResponse:
    return MeResponse(username=user)
