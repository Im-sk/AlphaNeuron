from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Annotated, Optional
from urllib.parse import urlencode, urlparse, urlunparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Account
from ..schemas.common import KiteStatus, KiteSyncResult
from ..services import kite_client as kc
from ..services.kite_client import KiteClientError
from ..services.kite_sync import execute_kite_sync, is_likely_token_error

router = APIRouter(prefix="/api/kite", tags=["kite"])
logger = logging.getLogger(__name__)
COOKIE_NAME = "kite_oauth_account"


def _account_or_404(db: Session, account_id: int) -> Account:
    acc = db.get(Account, account_id)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    return acc


def _apply_redirect_base(url: str, query: dict[str, str]) -> str:
    p = urlparse(url)
    q = urlencode(query)
    path = p.path
    if p.query:
        return urlunparse((p.scheme, p.netloc, path, p.params, f"{p.query}&{q}", p.fragment))
    return urlunparse((p.scheme, p.netloc, path, p.params, q, p.fragment))


@router.get("/status", response_model=KiteStatus)
def kite_status() -> KiteStatus:
    cb = (settings.kite_redirect_url or "").strip() or "http://127.0.0.1:8000/api/kite/callback"
    post = (settings.kite_post_login_url or "").strip() or "http://127.0.0.1:5173"
    return KiteStatus(
        configured=kc.kite_env_configured(),
        login_path_template="/api/kite/login?account_id=ACCOUNT_ID",
        callback_url=cb,
        post_login_url=post,
    )


@router.get("/login")
def kite_login(
    account_id: int,
    db: Session = Depends(get_db),
) -> Response:
    acc = _account_or_404(db, account_id)
    creds = kc.resolve_credentials_for_account(acc)
    if not creds:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Kite is not configured for this account. Add a Kite app key+secret in Add account, "
            "or set KITE_API_KEY and KITE_API_SECRET in the server .env",
        )
    url = kc.build_login_url(creds[0], account_id)
    r = RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)
    r.set_cookie(
        key=COOKIE_NAME,
        value=str(account_id),
        max_age=900,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return r


@router.get("/callback")
def kite_callback(
    request: Request,
    request_token: Optional[str] = None,
    # Kite sends `status=success|error` — must not shadow FastAPI's `status` module (caused 500).
    oauth_status: Annotated[Optional[str], Query(alias="status")] = None,
    account_id: Optional[int] = None,
    db: Session = Depends(get_db),
) -> Response:
    """Kite redirects here with request_token; optional account_id from redirect_params or cookie."""
    def _err(msg: str) -> RedirectResponse:
        target = _apply_redirect_base(
            settings.kite_post_login_url, {"kite": "error", "message": msg}
        )
        r = RedirectResponse(target, status_code=status.HTTP_302_FOUND)
        r.delete_cookie(COOKIE_NAME, path="/")
        return r

    if oauth_status == "error" or (request_token in (None, "")):
        return _err("Kite+login+was+cancelled+or+failed")

    aid: Optional[int] = account_id
    if aid is None and request.cookies.get(COOKIE_NAME):
        try:
            aid = int(request.cookies[COOKIE_NAME])
        except ValueError:
            aid = None
    if aid is None:
        return _err("Missing+account_id")
    acc = _account_or_404(db, aid)
    creds0 = kc.resolve_credentials_for_account(acc)
    if not creds0:
        return _err("Kite+app+not+configured+for+this+account")
    try:
        data = kc.exchange_request_token(request_token, creds0[0], creds0[1])
    except KiteClientError as e:
        logger.exception("Kite session exchange")
        r = _err(str(e).replace(" ", "+")[:200])
        return r

    kite_user_id = (data.get("user_id") or "").strip()
    if kite_user_id:
        existing = db.scalar(
            select(Account).where(
                Account.kite_user_id == kite_user_id,
                Account.id != aid,
            )
        )
        if existing is not None:
            return _err(
                f"This+Zerodha+login+({kite_user_id})+is+already+linked+to+"
                f"account+{existing.name.replace(' ', '+')}.+Log+out+at+"
                f"kite.zerodha.com+first,+then+Connect+again+for+this+account."
            )

    acc.kite_access_token = data.get("access_token")
    acc.kite_user_id = kite_user_id or None
    acc.kite_user_name = data.get("user_name")
    acc.kite_token_set_at = datetime.now(timezone.utc)
    acc.kite_session_api_key = creds0[0]
    acc.kite_session_status = "active"
    db.commit()

    target = _apply_redirect_base(
        settings.kite_post_login_url, {"kite": "ok", "account": str(aid)}
    )
    r = RedirectResponse(target, status_code=status.HTTP_302_FOUND)
    r.delete_cookie(COOKIE_NAME, path="/")
    return r


@router.post("/disconnect/{account_id}", response_model=dict)
def kite_disconnect(account_id: int, db: Session = Depends(get_db)) -> dict:
    acc = _account_or_404(db, account_id)
    tok = acc.kite_access_token
    creds = kc.resolve_credentials_for_account(acc)
    api_key: str | None = None
    if tok:
        try:
            api_key = kc.api_key_for_session(acc, creds)
        except kc.KiteClientError as e:
            logger.info("Kite disconnect: cannot resolve api_key for revoke: %s", e)
    if tok and api_key:
        try:
            with httpx.Client(base_url=kc.KITE_API_ROOT, timeout=15.0) as client:
                r = client.delete(
                    "/session/token",
                    params={"api_key": api_key, "access_token": tok},
                    headers={"X-Kite-Version": "3"},
                )
            if r.status_code not in (200, 201):
                logger.info("Kite session delete: HTTP %s %s", r.status_code, r.text[:200])
        except Exception as e:  # noqa: BLE001
            logger.info("Kite session delete (ignored): %s", e)

    acc.kite_access_token = None
    acc.kite_user_id = None
    acc.kite_user_name = None
    acc.kite_token_set_at = None
    acc.kite_session_api_key = None
    acc.kite_last_sync_at = None
    acc.kite_session_status = "unknown"
    db.commit()
    return {"ok": True}


@router.post("/sync/{account_id}", response_model=KiteSyncResult)
def kite_sync(
    account_id: int,
    include_trades: bool = True,
    db: Session = Depends(get_db),
) -> KiteSyncResult:
    """Fetch holdings from Kite (replaces the account's holdings) and optionally today's trades."""
    try:
        result = execute_kite_sync(
            db, account_id, include_trades=include_trades, scheduled=False
        )
        from ..services.portfolio import invalidate_summary_cache
        invalidate_summary_cache()
        return result
    except ValueError as e:
        msg = str(e)
        if msg == "Account not found":
            raise HTTPException(status.HTTP_404_NOT_FOUND, msg) from e
        code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if "credentials" in msg.lower() or "api key" in msg.lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(code, msg) from e
    except KiteClientError as e:
        msg = str(e)
        hint = ""
        if is_likely_token_error(msg):
            hint = (
                " Session likely expired (~6:00 am IST) or the stored Kite app key no longer "
                "matches this login — open **Connect / re-login**, then **Sync** again."
            )
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Kite portfolio/holdings failed: {msg}{hint}",
        ) from e
