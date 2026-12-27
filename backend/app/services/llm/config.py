"""Provider presets and env-based resolution. Everything is read at call time from os.environ
(main.py loads backend/.env into os.environ at startup)."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

# kind: "openai" (generic OpenAI-compatible /chat/completions) or "anthropic" (native /messages)
PRESETS: dict[str, dict[str, str]] = {
    "openrouter": {"kind": "openai", "base_url": "https://openrouter.ai/api/v1", "model": ""},
    "lmstudio": {"kind": "openai", "base_url": "http://localhost:1234/v1", "model": ""},
    "ollama": {"kind": "openai", "base_url": "http://localhost:11434/v1", "model": ""},
    "openai": {"kind": "openai", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "groq": {"kind": "openai", "base_url": "https://api.groq.com/openai/v1", "model": "llama-3.3-70b-versatile"},
    "anthropic": {"kind": "anthropic", "base_url": "https://api.anthropic.com/v1", "model": "claude-haiku-5-5"},
    # OmniRoute: confirm the port in your OmniRoute dashboard (20128 is the usual default).
    "omniroute": {"kind": "openai", "base_url": "http://localhost:20128/v1", "model": ""},
    "nararouter": {"kind": "openai", "base_url": "https://router.bynara.id/v1", "model": "glm-5.3-flash-free"},
}

DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_TOKENS = 1024
NARAROUTER_TIER0_FREE_MODELS = (
    "glm-5.3-flash-free",
    "mistral-medium-free",
    "lfm3-1.7b",
    "subq-savant-1.4",
)


@dataclass
class ProviderConfig:
    name: str
    kind: str
    base_url: str
    model: str
    api_key: str = field(default="", repr=False)
    extra_headers: dict[str, str] = field(default_factory=dict)
    preset: bool = False

    @property
    def host(self) -> str:
        return urlparse(self.base_url).netloc or self.base_url


def env_prefix(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name.strip()).upper()


def _env(name: str, suffix: str) -> str:
    return (os.environ.get(f"{env_prefix(name)}_{suffix}") or "").strip()


def configured_order() -> list[str]:
    raw = os.environ.get("AI_PROVIDER") or ""
    out: list[str] = []
    for part in raw.split(","):
        p = part.strip().lower()
        if p and p not in out:
            out.append(p)
    return out


def timeout_seconds() -> float:
    try:
        return float(os.environ.get("AI_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT)
    except ValueError:
        return DEFAULT_TIMEOUT


def default_max_tokens() -> int:
    try:
        return int(os.environ.get("AI_MAX_TOKENS") or DEFAULT_MAX_TOKENS)
    except ValueError:
        return DEFAULT_MAX_TOKENS


def nararouter_models() -> list[str]:
    """Configured order, restricted to NaraRouter's approved Tier 0 models.

    The environment can reorder or select a subset but can never opt this
    integration into a paid or unverified model.
    """
    raw = os.environ.get("NARAROUTER_MODELS")
    requested = raw.split(",") if raw is not None else list(NARAROUTER_TIER0_FREE_MODELS)
    allowed = set(NARAROUTER_TIER0_FREE_MODELS)
    out: list[str] = []
    for item in requested:
        model = item.strip()
        if model and model in allowed and model not in out:
            out.append(model)
    return out


def resolve(name: str) -> ProviderConfig | None:
    """Build config for one provider name, or None if it cannot be used (unknown name without BASE_URL)."""
    key = name.strip().lower()
    preset = PRESETS.get(key)
    base_url = _env(key, "BASE_URL") or (preset["base_url"] if preset else "")
    if not base_url:
        return None
    headers: dict[str, str] = {}
    raw_headers = _env(key, "EXTRA_HEADERS")
    if raw_headers:
        try:
            parsed = json.loads(raw_headers)
            if isinstance(parsed, dict):
                headers = {str(k): str(v) for k, v in parsed.items()}
        except ValueError:
            pass  # surfaced as a warning in list_providers
    configured_model = _env(key, "MODEL") or (preset["model"] if preset else "")
    if key == "nararouter":
        models = nararouter_models()
        configured_model = models[0] if models else ""
    return ProviderConfig(
        name=key,
        kind=preset["kind"] if preset else "openai",
        base_url=base_url.rstrip("/"),
        model=configured_model,
        api_key=_env(key, "API_KEY"),
        extra_headers=headers,
        preset=preset is not None,
    )


def known_names() -> list[str]:
    """Presets + names in AI_PROVIDER + any custom NAME_BASE_URL found in the environment."""
    names = list(PRESETS)
    for n in configured_order():
        if n not in names:
            names.append(n)
    for k in os.environ:
        if k.endswith("_BASE_URL") and os.environ.get(k):
            n = k[: -len("_BASE_URL")].lower()
            if n and n not in names and env_prefix(n) == k[: -len("_BASE_URL")]:
                names.append(n)
    return names
