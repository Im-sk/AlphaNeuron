"""Provider-agnostic LLM layer. Configure entirely via .env (see wiki/next-steps/06-ai-providers.md).

    from app.services.llm import chat
    r = chat([{"role": "user", "content": "hi"}], system="Be brief.")
    r.text, r.provider, r.model, r.latency_ms
"""

from .client import (
    LLMError,
    LLMResult,
    achat,
    active_providers,
    chat,
    health_check,
    is_enabled,
    list_providers,
)

__all__ = [
    "LLMError", "LLMResult", "achat", "active_providers", "chat",
    "health_check", "is_enabled", "list_providers",
]
