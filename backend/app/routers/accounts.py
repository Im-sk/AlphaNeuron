from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Account, Holding, Trade
from ..schemas.common import (
    AccountCreate,
    AccountRead,
    KiteAppCredentialsUpdate,
)
from ..services import kite_client as kc

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


def _account_to_read(db: Session, acc: Account) -> AccountRead:
    holdings_count = db.scalar(
        select(func.count(Holding.id)).where(Holding.account_id == acc.id)
    ) or 0
    trades_count = db.scalar(
        select(func.count(Trade.id)).where(Trade.account_id == acc.id)
    ) or 0
    return AccountRead(
        id=acc.id,
        name=acc.name,
        broker=acc.broker,
        created_at=acc.created_at,
        holdings_count=holdings_count,
        trades_count=trades_count,
        kite_connected=bool(acc.kite_access_token and acc.kite_access_token.strip()),
        kite_user_id=acc.kite_user_id,
        kite_app_ready=kc.resolve_credentials_for_account(acc) is not None,
        kite_last_sync_at=acc.kite_last_sync_at,
        kite_session_status=acc.kite_session_status or "unknown",
    )


@router.get("", response_model=list[AccountRead])
def list_accounts(db: Session = Depends(get_db)) -> list[AccountRead]:
    rows = db.scalars(select(Account).order_by(Account.created_at.asc())).all()
    return [_account_to_read(db, a) for a in rows]


def _coerce_secrets(ks: str | None, sec: str | None) -> tuple[str | None, str | None]:
    a = (ks or "").strip()
    b = (sec or "").strip()
    if not a and not b:
        return (None, None)
    if a and b:
        return (a, b)
    raise HTTPException(
        status.HTTP_400_BAD_REQUEST,
        "Kite app API key and secret must both be provided together, or omit both to use the server .env",
    )


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreate, db: Session = Depends(get_db)) -> AccountRead:
    existing = db.scalar(select(Account).where(Account.name == payload.name))
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Account '{payload.name}' already exists")
    ak, asec = _coerce_secrets(payload.kite_api_key, payload.kite_api_secret)
    acc = Account(
        name=payload.name,
        broker=payload.broker,
        kite_api_key=ak,
        kite_api_secret=asec,
    )
    db.add(acc)
    db.commit()
    db.refresh(acc)
    return _account_to_read(db, acc)


@router.put("/{account_id}/kite-app", response_model=AccountRead)
def put_kite_app_credentials(
    account_id: int,
    body: KiteAppCredentialsUpdate,
    db: Session = Depends(get_db),
) -> AccountRead:
    """Set or change the Kite [Connect app] API key+secret for this account."""
    acc = db.get(Account, account_id)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    k = body.kite_api_key.strip()
    s = body.kite_api_secret.strip()
    if not k or not s:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "API key and secret are required")
    acc.kite_api_key = k
    acc.kite_api_secret = s
    db.commit()
    return _account_to_read(db, acc)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(account_id: int, db: Session = Depends(get_db)) -> None:
    acc = db.get(Account, account_id)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    db.delete(acc)
    db.commit()


