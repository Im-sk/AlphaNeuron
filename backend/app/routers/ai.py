"""AI / LLM provider status + test. Auth is enforced app-wide by AppAuthMiddleware (all /api/*)."""

from __future__ import annotations

from fastapi import APIRouter, Query

from ..services import llm

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/providers")
def providers() -> dict:
    return llm.list_providers()


@router.post("/test")
def test_provider(provider: str | None = Query(default=None, description="Provider name; default = active order")) -> dict:
    return llm.health_check(provider)
