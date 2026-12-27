"""HMAC-SHA256 JWT (compact) for the app password gate — stdlib only."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Optional

from .config import settings

CLAIM_SUB = "sub"
CLAIM_EXP = "exp"
CLAIM_IAT = "iat"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = 4 - len(s) % 4
    if pad != 4:
        s += "=" * pad
    return base64.urlsafe_b64decode(s)


def create_access_token(*, sub: str) -> str:
    now = int(time.time())
    exp = now + settings.auth_token_expire_days * 86400
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload_dict: dict[str, Any] = {CLAIM_SUB: sub, CLAIM_EXP: exp, CLAIM_IAT: now}
    payload = _b64url_encode(json.dumps(payload_dict, separators=(",", ":")).encode())
    signing = f"{header}.{payload}".encode("utf-8")
    key = settings.auth_jwt_secret.encode("utf-8")
    sig = hmac.new(key, signing, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def verify_access_token(token: str) -> Optional[str]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        h_b, p_b, s_b = parts
        signing = f"{h_b}.{p_b}".encode("utf-8")
        key = settings.auth_jwt_secret.encode("utf-8")
        expected = hmac.new(key, signing, hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_decode(s_b), expected):
            return None
        p = json.loads(_b64url_decode(p_b).decode("utf-8"))
        if p.get(CLAIM_EXP, 0) < int(time.time()):
            return None
        sub = p.get(CLAIM_SUB)
        return str(sub) if sub else None
    except (ValueError, TypeError, json.JSONDecodeError, OSError, UnicodeError):
        return None
