"""chat() / health_check() / list_providers() with ordered fallback."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from typing import Any

import httpx

from . import config as cfg

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"


class LLMError(RuntimeError):
    """Raised when no provider could produce a reply."""


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    latency_ms: int
    usage: dict[str, int] | None = None


_NARAROUTER_CATALOG_TTL_SECONDS = 300.0
_nararouter_catalog_cache: dict[str, tuple[float, set[str]]] = {}


def is_enabled() -> bool:
    return bool(cfg.configured_order())


def active_providers() -> list[str]:
    return cfg.configured_order()


def _scrub(msg: str, p: cfg.ProviderConfig) -> str:
    return msg.replace(p.api_key, "***") if p.api_key else msg


def _timeout() -> httpx.Timeout:
    t = cfg.timeout_seconds()
    return httpx.Timeout(t, connect=min(t, 10.0))


# ---- request builders (pure; unit-tested) ---------------------------------

def build_openai_request(p, messages, system, max_tokens, temperature):
    msgs = ([{"role": "system", "content": system}] if system else []) + list(messages)
    headers = {"Content-Type": "application/json", **p.extra_headers}
    if p.api_key:
        headers["Authorization"] = f"Bearer {p.api_key}"
    body = {"model": p.model, "messages": msgs, "max_tokens": max_tokens, "temperature": temperature}
    return f"{p.base_url}/chat/completions", headers, body


def build_anthropic_request(p, messages, system, max_tokens, temperature):
    sys_parts = [system] if system else []
    msgs = []
    for m in messages:
        if m.get("role") == "system":
            sys_parts.append(str(m.get("content", "")))
        else:
            msgs.append({"role": m["role"], "content": m["content"]})
    headers = {
        "Content-Type": "application/json",
        "anthropic-version": ANTHROPIC_VERSION,
        **p.extra_headers,
    }
    if p.api_key:
        headers["x-api-key"] = p.api_key
    body = {"model": p.model, "max_tokens": max_tokens, "messages": msgs, "temperature": temperature}
    if sys_parts:
        body["system"] = "\n\n".join(sys_parts)
    return f"{p.base_url}/messages", headers, body


def _parse(p, data: dict) -> str:
    if p.kind == "anthropic":
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type", "text") == "text")
    else:
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    if not text.strip():
        raise LLMError("empty response")
    return text


def _usage(data: dict[str, Any]) -> dict[str, int] | None:
    raw = data.get("usage")
    if not isinstance(raw, dict):
        return None
    usage: dict[str, int] = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        try:
            if raw.get(key) is not None:
                usage[key] = int(raw[key])
        except (TypeError, ValueError):
            continue
    return usage or None


def _build(p, messages, system, max_tokens, temperature):
    fn = build_anthropic_request if p.kind == "anthropic" else build_openai_request
    return fn(p, messages, system, max_tokens, temperature)


def _check(p, resp: httpx.Response) -> dict:
    if resp.status_code >= 400:
        raise LLMError(f"HTTP {resp.status_code}: {_scrub(resp.text[:300], p)}")
    try:
        return resp.json()
    except ValueError as e:
        raise LLMError("non-JSON response") from e


def _call_one(p, messages, system, max_tokens, temperature) -> LLMResult:
    if not p.model:
        raise LLMError(f"no model set (add {cfg.env_prefix(p.name)}_MODEL=... to .env)")
    url, headers, body = _build(p, messages, system, max_tokens, temperature)
    t0 = time.monotonic()
    try:
        resp = httpx.post(url, headers=headers, json=body, timeout=_timeout())
    except httpx.HTTPError as e:
        raise LLMError(f"{type(e).__name__}: {_scrub(str(e), p)}") from e
    data = _check(p, resp)
    text = _parse(p, data)
    return LLMResult(text, p.name, p.model, int((time.monotonic() - t0) * 1000), _usage(data))


def _nararouter_available_models(p: cfg.ProviderConfig) -> set[str]:
    """Read the authenticated model catalogue; never trust public model lists."""
    if not p.api_key:
        raise LLMError("NaraRouter API key is missing")
    now = time.monotonic()
    cached = _nararouter_catalog_cache.get(p.base_url)
    if cached and cached[0] > now:
        return cached[1]
    headers = {"Authorization": f"Bearer {p.api_key}"}
    try:
        resp = httpx.get(f"{p.base_url}/models", headers=headers, timeout=_timeout())
    except httpx.HTTPError as e:
        raise LLMError(f"model catalogue {type(e).__name__}: {_scrub(str(e), p)}") from e
    data = _check(p, resp)
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise LLMError("model catalogue has an invalid response")
    models = {str(row.get("id")).strip() for row in rows if isinstance(row, dict) and row.get("id")}
    _nararouter_catalog_cache[p.base_url] = (now + _NARAROUTER_CATALOG_TTL_SECONDS, models)
    return models


def _call_nararouter(p, messages, system, max_tokens, temperature) -> LLMResult:
    approved = cfg.nararouter_models()
    if not approved:
        raise LLMError("no approved NaraRouter Tier 0 free models are configured")
    available = _nararouter_available_models(p)
    errors: list[str] = []
    for model in approved:
        if model not in available:
            errors.append(f"{model}: unavailable for this API key")
            continue
        try:
            result = _call_one(replace(p, model=model), messages, system, max_tokens, temperature)
            logger.info(
                "NaraRouter selected model=%s latency_ms=%s token_usage=%s",
                result.model,
                result.latency_ms,
                result.usage or {},
            )
            return result
        except LLMError as e:
            # Retry the next approved free model on any temporary, rate-limit, or
            # availability failure. No paid/default model is ever attempted.
            errors.append(f"{model}: {e}")
    raise LLMError("; ".join(errors))


def _order(provider: str | None) -> list[str]:
    if provider:
        return [x.strip().lower() for x in provider.split(",") if x.strip()]
    return cfg.configured_order()


def _plan(provider):
    names = _order(provider)
    if not names:
        raise LLMError("AI is off: set AI_PROVIDER in backend/.env")
    return names


def chat(messages, *, system=None, max_tokens=None, temperature=0.2, provider=None) -> LLMResult:
    """Send a chat; tries providers in order. Raises LLMError if all fail."""
    max_tokens = max_tokens or cfg.default_max_tokens()
    errors: list[str] = []
    for name in _plan(provider):
        p = cfg.resolve(name)
        if p is None:
            errors.append(f"{name}: unknown provider; set {cfg.env_prefix(name)}_BASE_URL")
            continue
        try:
            return _call_nararouter(p, messages, system, max_tokens, temperature) if name == "nararouter" else _call_one(p, messages, system, max_tokens, temperature)
        except LLMError as e:
            logger.warning("LLM provider %s failed: %s", name, e)
            errors.append(f"{name}: {e}")
    raise LLMError("; ".join(errors))


async def achat(messages, *, system=None, max_tokens=None, temperature=0.2, provider=None) -> LLMResult:
    """Async twin (runs the sync call in a worker thread)."""
    import asyncio
    return await asyncio.to_thread(
        chat, messages, system=system, max_tokens=max_tokens, temperature=temperature, provider=provider
    )


def health_check(provider: str | None = None) -> dict:
    """Tiny prompt against one provider (or the first that works). Never raises."""
    try:
        r = chat([{"role": "user", "content": "Reply with the single word: ok"}],
                 max_tokens=16, temperature=0, provider=provider)
        return {"ok": True, "provider": r.provider, "model": r.model,
                "latency_ms": r.latency_ms, "usage": r.usage, "text": r.text.strip()[:200]}
    except LLMError as e:
        return {"ok": False, "provider": provider, "error": str(e)}


def list_providers() -> dict:
    """Status of every known provider. Never includes key values."""
    order = cfg.configured_order()
    rows = []
    for name in cfg.known_names():
        p = cfg.resolve(name)
        if p is None:
            rows.append({"name": name, "usable": False, "active": name in order,
                         "error": f"set {cfg.env_prefix(name)}_BASE_URL"})
            continue
        row = {
            "name": name, "kind": p.kind, "preset": p.preset, "active": name in order,
            "model": p.model or None, "base_url_host": p.host,
            "key_present": bool(p.api_key), "usable": bool(p.model),
            **({} if p.model else {"error": f"set {cfg.env_prefix(name)}_MODEL"}),
        }
        if name == "nararouter":
            row["tier0_free_models"] = cfg.nararouter_models()
        rows.append(row)
    return {"enabled": bool(order), "order": order, "timeout_seconds": cfg.timeout_seconds(),
            "max_tokens": cfg.default_max_tokens(), "providers": rows}
