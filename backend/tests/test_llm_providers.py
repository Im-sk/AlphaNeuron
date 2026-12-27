import httpx
import pytest

from app.services import llm
from app.services.llm import client, config as cfg

ENV_KEYS = ["AI_PROVIDER", "AI_TIMEOUT_SECONDS", "AI_MAX_TOKENS", "NARAROUTER_MODELS"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    import os
    for k in list(os.environ):
        if k in ENV_KEYS or any(k.startswith(cfg.env_prefix(n) + "_") and k.split("_")[-1] in
                                ("KEY", "MODEL", "MODELS", "URL", "HEADERS") for n in list(cfg.PRESETS) + ["together"]):
            monkeypatch.delenv(k, raising=False)
    client._nararouter_catalog_cache.clear()


class FakeResp:
    def __init__(self, data, status=200):
        self._d, self.status_code, self.text = data, status, str(data)

    def json(self):
        return self._d


def test_ai_off_by_default():
    assert not llm.is_enabled()
    assert llm.list_providers()["enabled"] is False
    r = llm.health_check()
    assert r["ok"] is False and "AI is off" in r["error"]
    with pytest.raises(llm.LLMError):
        llm.chat([{"role": "user", "content": "x"}])


def test_order_and_presets(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "OpenRouter, lmstudio,openrouter")
    assert llm.active_providers() == ["openrouter", "lmstudio"]
    p = cfg.resolve("lmstudio")
    assert p.base_url == "http://localhost:1234/v1"
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://host:9/v1/")
    monkeypatch.setenv("LMSTUDIO_MODEL", "m")
    p = cfg.resolve("lmstudio")
    assert p.base_url == "http://host:9/v1" and p.model == "m"
    assert cfg.resolve("anthropic").model == "claude-haiku-5-5"


def test_custom_name(monkeypatch):
    assert cfg.resolve("together") is None
    monkeypatch.setenv("TOGETHER_BASE_URL", "https://api.together.xyz/v1")
    monkeypatch.setenv("TOGETHER_MODEL", "x/y")
    p = cfg.resolve("together")
    assert p.kind == "openai" and not p.preset and p.host == "api.together.xyz"
    assert "together" in cfg.known_names()


def test_nararouter_preset(monkeypatch):
    monkeypatch.setenv("NARAROUTER_API_KEY", "sk-nry-secret")
    p = cfg.resolve("nararouter")
    assert p.kind == "openai" and p.base_url == "https://router.bynara.id/v1"
    assert p.model == "glm-5.3-flash-free" and p.api_key == "sk-nry-secret"
    monkeypatch.setenv("NARAROUTER_MODELS", "mistral-medium-free,not-a-free-model,lfm3-1.7b")
    assert cfg.nararouter_models() == ["mistral-medium-free", "lfm3-1.7b"]


def test_nararouter_validates_catalogue_and_falls_back_between_free_models(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "nararouter")
    monkeypatch.setenv("NARAROUTER_API_KEY", "sk-nry-secret")
    monkeypatch.setenv("NARAROUTER_MODELS", "glm-5.3-flash-free,mistral-medium-free")
    seen_models = []

    def fake_get(url, headers=None, timeout=None):
        assert url.endswith("/v1/models") and headers["Authorization"] == "Bearer sk-nry-secret"
        return FakeResp({"data": [{"id": "glm-5.3-flash-free"}, {"id": "mistral-medium-free"}]})

    def fake_post(url, headers=None, json=None, timeout=None):
        seen_models.append(json["model"])
        if json["model"] == "glm-5.3-flash-free":
            return FakeResp({"error": "rate limited"}, 429)
        return FakeResp({"choices": [{"message": {"content": "summary"}}],
                         "usage": {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}})

    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(httpx, "post", fake_post)
    r = llm.chat([{"role": "user", "content": "hi"}])
    assert seen_models == ["glm-5.3-flash-free", "mistral-medium-free"]
    assert r.model == "mistral-medium-free" and r.usage == {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}


def test_openai_request_shape(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret")
    monkeypatch.setenv("OPENROUTER_MODEL", "m1")
    monkeypatch.setenv("OPENROUTER_EXTRA_HEADERS", '{"X-Title":"T"}')
    p = cfg.resolve("openrouter")
    url, h, body = client.build_openai_request(p, [{"role": "user", "content": "hi"}], "sys", 50, 0.1)
    assert url == "https://openrouter.ai/api/v1/chat/completions"
    assert h["Authorization"] == "Bearer sk-secret" and h["X-Title"] == "T"
    assert body["messages"][0] == {"role": "system", "content": "sys"}
    assert body["model"] == "m1" and body["max_tokens"] == 50


def test_no_key_no_auth_header(monkeypatch):
    monkeypatch.setenv("LMSTUDIO_MODEL", "m")
    _, h, _ = client.build_openai_request(cfg.resolve("lmstudio"), [], None, 5, 0)
    assert "Authorization" not in h


def test_anthropic_request_and_parse(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ak")
    p = cfg.resolve("anthropic")
    url, h, body = client.build_anthropic_request(
        p, [{"role": "user", "content": "hi"}], "sys", 20, 0.0)
    assert url == "https://api.anthropic.com/v1/messages"
    assert h["x-api-key"] == "ak" and h["anthropic-version"] == "2023-06-01"
    assert body["model"] == "claude-haiku-5-5" and body["system"] == "sys" and body["max_tokens"] == 20
    assert client._parse(p, {"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}) == "ab"


def test_chat_fallback(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openrouter,lmstudio")
    monkeypatch.setenv("OPENROUTER_MODEL", "m1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret")
    monkeypatch.setenv("LMSTUDIO_MODEL", "m2")
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(url)
        if "openrouter" in url:
            return FakeResp({"err": "sk-secret bad"}, 500)
        return FakeResp({"choices": [{"message": {"content": "hello"}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    r = llm.chat([{"role": "user", "content": "hi"}])
    assert (r.text, r.provider, r.model) == ("hello", "lmstudio", "m2")
    assert len(calls) == 2


def test_all_fail_error_hides_key(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_MODEL", "m1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret")

    def boom(*a, **k):
        raise httpx.ConnectError("conn sk-secret refused")

    monkeypatch.setattr(httpx, "post", boom)
    out = llm.health_check()
    assert out["ok"] is False and "sk-secret" not in out["error"]


def test_providers_output_never_has_key(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-topsecret")
    monkeypatch.setenv("TOGETHER_BASE_URL", "https://t/v1")
    out = llm.list_providers()
    assert "sk-topsecret" not in repr(out)
    row = next(r for r in out["providers"] if r["name"] == "openai")
    assert row["key_present"] is True and row["active"] and row["base_url_host"] == "api.openai.com"
