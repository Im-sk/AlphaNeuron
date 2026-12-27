"""Kite Connect REST client (v3) using httpx only — no kiteconnect package required.

Credentials: per `Account` (kite_api_key + kite_api_secret) or fall back to server
`KITE_*` in .env. See https://kite.trade/docs/connect/v3/
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Optional

import httpx

from ..config import settings
from .zerodha_csv import normalize_trading_symbol

if TYPE_CHECKING:
    from ..models import Account

KITE_API_ROOT = "https://api.kite.trade"
KITE_LOGIN = "https://kite.zerodha.com/connect/login"


class KiteClientError(Exception):
    pass


def kite_env_configured() -> bool:
    """True if the server has default Kite app credentials in .env."""
    return bool(
        (settings.kite_api_key or "").strip() and (settings.kite_api_secret or "").strip()
    )


def api_key_for_session(
    account: "Account", creds: Optional[tuple[str, str]]
) -> str:
    """
    Kite access_token is bound to the api_key used at OAuth. Always send that key in
    `Authorization: token api_key:access_token`, even if resolve_credentials_for_account
    would now pick a different app (e.g. user added per-account keys after logging in with global).
    """
    stored = (account.kite_session_api_key or "").strip()
    if stored:
        return stored
    if creds:
        return creds[0]
    raise KiteClientError(
        "No Kite API key available for this session (re-connect Kite after configuring keys)."
    )


def resolve_credentials_for_account(account: "Account | None" = None) -> Optional[tuple[str, str]]:
    """
    (api_key, secret) to use for this account’s Kite app: account-specific
    if both set, otherwise server .env, otherwise None.
    """
    if account is not None:
        k = (account.kite_api_key or "").strip()
        s = (account.kite_api_secret or "").strip()
        if k and s:
            return (k, s)
    gk = (settings.kite_api_key or "").strip()
    gs = (settings.kite_api_secret or "").strip()
    if gk and gs:
        return (gk, gs)
    return None


def kite_app_configured() -> bool:
    """Back-compat: server .env has Kite keys."""
    return kite_env_configured()


def _checksum(request_token: str, api_key: str, secret: str) -> str:
    raw = f"{api_key}{request_token}{secret}"
    return hashlib.sha256(raw.encode()).hexdigest()


def build_login_url(api_key: str, account_id: int) -> str:
    """Kite public login. redirect_params is echoed back to our callback URL query."""
    from urllib.parse import quote, urlencode

    rparams = urlencode({"account_id": str(account_id)})
    return (
        f"{KITE_LOGIN}"
        f"?v=3&api_key={quote(api_key)}"
        f"&redirect_params={quote(rparams)}"
    )


def exchange_request_token(request_token: str, api_key: str, api_secret: str) -> dict[str, Any]:
    r = httpx.post(
        f"{KITE_API_ROOT}/session/token",
        headers={"X-Kite-Version": "3"},
        data={
            "api_key": api_key,
            "request_token": request_token,
            "checksum": _checksum(request_token, api_key, api_secret),
        },
        timeout=30.0,
    )
    try:
        body = r.json()
    except Exception as e:  # noqa: BLE001
        raise KiteClientError(
            f"Kite session/token returned non-JSON ({r.status_code}): {r.text[:500]}"
        ) from e
    if body.get("status") != "success" or "data" not in body:
        err = body.get("message", body.get("error_type", r.text))
        raise KiteClientError(f"Kite session failed: {err}")
    return body["data"]


def kite_request(
    method: str, path: str, api_key: str, access_token: str, **kwargs: Any
) -> Any:
    h = {
        "X-Kite-Version": "3",
        "Authorization": f"token {api_key}:{access_token}",
        **(kwargs.pop("headers", None) or {}),
    }
    with httpx.Client(base_url=KITE_API_ROOT, timeout=30.0) as client:
        r = client.request(method, path, headers=h, **kwargs)
    try:
        body = r.json()
    except Exception as e:  # noqa: BLE001
        raise KiteClientError(
            f"Kite {path} returned non-JSON ({r.status_code}): {r.text[:500]}"
        ) from e
    if body.get("status") != "success":
        err = body.get("message", body.get("error_type", str(body)))
        raise KiteClientError(f"Kite {path} failed: {err}")
    return body.get("data", body)


def fetch_holdings(api_key: str, access_token: str) -> list[dict[str, Any]]:
    data = kite_request("GET", "/portfolio/holdings", api_key, access_token)
    return data if isinstance(data, list) else []


def fetch_mtf_positions(api_key: str, access_token: str) -> list[dict[str, Any]]:
    """Fetch open MTF positions from /portfolio/positions and normalise to the
    same field shape as /portfolio/holdings so merge_holdings_by_symbol can
    blend them with CNC rows transparently."""
    data = kite_request("GET", "/portfolio/positions", api_key, access_token)
    rows: list[dict[str, Any]] = []
    raw = []
    if isinstance(data, dict):
        # Kite wraps positions as {"net": [...], "day": [...]}; "net" is the live book.
        raw = data.get("net") or []
    elif isinstance(data, list):
        raw = data
    for pos in raw:
        if str(pos.get("product", "")).upper() != "MTF":
            continue
        qty = float(pos.get("quantity") or 0)
        if qty <= 0:
            continue
        rows.append({
            "tradingsymbol": pos.get("tradingsymbol", ""),
            "exchange": pos.get("exchange", "NSE"),
            "quantity": qty,
            "t1_quantity": 0.0,          # positions settle same-day; no T+1 bucket
            "average_price": float(pos.get("average_price") or pos.get("buy_price") or 0),
            "isin": pos.get("isin"),
            "last_price": pos.get("last_price"),
            "close_price": pos.get("close_price"),
        })
    return rows


def fetch_todays_cnc_positions(api_key: str, access_token: str) -> list[dict[str, Any]]:
    """Fetch CNC positions bought today that are not yet in /portfolio/holdings.

    After market close Zerodha clears ``t1_quantity`` from /holdings before the
    T+1 settlement credit.  During that gap (market close → next morning) a CNC
    buy made today is visible only in /portfolio/positions (net book) with
    ``overnight_quantity == 0``.  We surface those rows so today's purchases
    show in the portfolio immediately, exactly as Tickertape does.
    """
    data = kite_request("GET", "/portfolio/positions", api_key, access_token)
    rows: list[dict[str, Any]] = []
    raw: list[dict[str, Any]] = []
    if isinstance(data, dict):
        raw = data.get("net") or []
    elif isinstance(data, list):
        raw = data
    for pos in raw:
        if str(pos.get("product", "")).upper() != "CNC":
            continue
        qty = float(pos.get("quantity") or 0)
        if qty <= 0:
            continue
        # overnight_quantity == 0 means this lot was bought today (unsettled).
        # If overnight_quantity > 0 the position already exists in /holdings.
        overnight = float(pos.get("overnight_quantity") or 0)
        if overnight != 0:
            continue
        rows.append({
            "tradingsymbol": pos.get("tradingsymbol", ""),
            "exchange": pos.get("exchange", "NSE"),
            "quantity": qty,
            "t1_quantity": 0.0,
            "average_price": float(pos.get("average_price") or pos.get("buy_price") or 0),
            "isin": pos.get("isin"),
            "last_price": pos.get("last_price"),
            "close_price": pos.get("close_price"),
        })
    return rows


def fetch_todays_trades(api_key: str, access_token: str) -> list[dict[str, Any]]:
    data = kite_request("GET", "/trades", api_key, access_token)
    return data if isinstance(data, list) else []


def merge_holdings_by_symbol(
    raw: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Merge duplicate tradingsymbol (e.g. NSE + BSE) with weighted averages.

    Kite `/portfolio/holdings` exposes **T2** ``quantity`` and **T1** ``t1_quantity``
    separately. Zerodha's holdings MTM uses **both** for total shares — omitting T1
    understates invested / current value vs Kite.

    When the same symbol appears twice (dual listing), ``last_price`` / ``close_price``
    are merged by **quantity-weighted average** so LTP matches a blended position.
    """
    now = datetime.now(timezone.utc)
    merged: dict[str, dict[str, Any]] = {}
    for h in raw:
        sym = normalize_trading_symbol(str(h.get("tradingsymbol", "")))
        if not sym:
            continue
        q_t2 = float(h.get("quantity") or 0)
        q_t1 = float(h.get("t1_quantity") or 0)
        # MTF-funded shares are held in a nested mtf sub-object; always add
        # them so the total position count is correct for mixed CNC+MTF holdings.
        mtf_block = h.get("mtf") or {}
        q_mtf = float(mtf_block.get("quantity") or 0)
        q = q_t2 + q_t1 + q_mtf
        if q <= 0:
            continue
        ap = float(h.get("average_price") or 0)
        exch = str(h.get("exchange", "NSE") or "NSE").upper()
        isin = h.get("isin")
        isin_s = str(isin).strip() if isin is not None else None
        lp, cp = h.get("last_price"), h.get("close_price")
        lp_f = float(lp) if lp is not None else None
        cp_f = float(cp) if cp is not None else None

        if sym not in merged:
            merged[sym] = {
                "symbol": sym,
                "total_qty": 0.0,
                "cost": 0.0,
                "exchange": exch,
                "isin": isin_s,
                "kite_last_price": None,
                "kite_close_price": None,
                "kite_quote_at": now,
            }
        m = merged[sym]
        prev_qty = float(m["total_qty"])

        if lp_f is not None:
            old_lp = m.get("kite_last_price")
            if prev_qty > 0 and old_lp is not None:
                m["kite_last_price"] = (old_lp * prev_qty + lp_f * q) / (prev_qty + q)
            elif prev_qty == 0 or old_lp is None:
                m["kite_last_price"] = lp_f

        if cp_f is not None:
            old_cp = m.get("kite_close_price")
            if prev_qty > 0 and old_cp is not None:
                m["kite_close_price"] = (old_cp * prev_qty + cp_f * q) / (prev_qty + q)
            elif prev_qty == 0 or old_cp is None:
                m["kite_close_price"] = cp_f

        m["total_qty"] = prev_qty + q
        m["cost"] = float(m["cost"]) + q * ap
        if not m.get("isin") and isin_s:
            m["isin"] = isin_s

    out: list[dict[str, Any]] = []
    for m in merged.values():
        tq = float(m["total_qty"])
        if tq <= 0:
            continue
        out.append(
            {
                "symbol": m["symbol"],
                "quantity": tq,
                "avg_price": float(m["cost"]) / tq,
                "isin": m.get("isin"),
                "exchange": m.get("exchange", "NSE"),
                "kite_last_price": m.get("kite_last_price"),
                "kite_close_price": m.get("kite_close_price"),
                "kite_quote_at": m.get("kite_quote_at"),
            }
        )
    return out
