# 06 — AI providers (provider-agnostic LLM layer)

Status: infrastructure only. Not wired into Telegram or any feature yet. AI is OFF unless `AI_PROVIDER` is set.

Code: `backend/app/services/llm/` (`chat`, `achat`, `health_check`, `list_providers`), router `backend/app/routers/ai.py`.

## Switch provider (1-2 lines in `backend/.env`, then restart backend)

```
AI_PROVIDER=lmstudio            # or: openrouter,lmstudio  (comma = fallback order)
LMSTUDIO_MODEL=<model id>
```

Per provider: `<NAME>_BASE_URL`, `<NAME>_API_KEY`, `<NAME>_MODEL`, optional `<NAME>_EXTRA_HEADERS` (JSON).
Global: `AI_TIMEOUT_SECONDS` (60), `AI_MAX_TOKENS` (1024). A ready, commented section exists in `.env`.

## Presets

| Name | Connector | Default base URL | Default model |
|---|---|---|---|
| openrouter | OpenAI-compatible | https://openrouter.ai/api/v1 | none (set `OPENROUTER_MODEL`) |
| lmstudio | OpenAI-compatible | http://localhost:1234/v1 | none |
| ollama | OpenAI-compatible | http://localhost:11434/v1 | none |
| openai | OpenAI-compatible | https://api.openai.com/v1 | gpt-4o-mini |
| groq | OpenAI-compatible | https://api.groq.com/openai/v1 | llama-3.3-70b-versatile |
| omniroute | OpenAI-compatible | http://localhost:20128/v1 (confirm port in OmniRoute dashboard) | none |
| nararouter | OpenAI-compatible | https://router.bynara.id/v1 | Tier 0 free-model list only |
| anthropic | native `/v1/messages` | https://api.anthropic.com/v1 | claude-haiku-5-5 |

## Any other provider

Pick a name, set its base URL (plus key and model), and list it:

```
AI_PROVIDER=together
TOGETHER_BASE_URL=https://api.together.xyz/v1
TOGETHER_API_KEY=...
TOGETHER_MODEL=meta-llama/...
```

Unknown names are treated as OpenAI-compatible (`POST {base}/chat/completions`, Bearer key optional).

## NaraRouter Telegram summaries

The Telegram sender can optionally add a one- or two-sentence factual AI summary to a scanner
digest. The complete expandable scanner digest is always preserved. If the provider fails, it
sends the existing deterministic digest unchanged.

```env
AI_PROVIDER=nararouter
NARAROUTER_API_KEY=sk-nry-your-api-key
NARAROUTER_BASE_URL=https://router.bynara.id/v1
NARAROUTER_MODELS=glm-5.3-flash-free,mistral-medium-free,lfm3-1.7b,subq-savant-1.4
TELEGRAM_LLM_SUMMARIES_ENABLED=true
```

The models are attempted in that order. The list may be reordered or restricted to a subset,
but this integration accepts only those four approved Tier 0 models: it never tries paid,
publicly listed, or OmniRoute models. Before each cached validation window it reads the
authenticated `GET /v1/models` catalogue, so a model is used only if the API key can access it.
Unavailable, rate-limited, and temporary failures move to the next approved model; if they all
fail, the full deterministic Telegram scanner digest is sent instead. Selected models and token
usage are logged server-side without secrets.

Restart the backend after changing `.env`. `NARAROUTER_EMBEDDING_MODEL`,
`NARAROUTER_MCP_URL`, and `NARAROUTER_IMAGE_BASE_URL` are documented in `.env.example`
but are not used by the current Telegram chat summarizer.

## Test

```
curl -s -H "Authorization: Bearer $JWT" http://localhost:8000/api/ai/providers
curl -s -X POST -H "Authorization: Bearer $JWT" "http://localhost:8000/api/ai/test?provider=lmstudio"
```

`providers` shows order, model, base-URL host and `key_present` (never the key). Failures fall through to the next provider in `AI_PROVIDER`; errors are scrubbed of keys.
