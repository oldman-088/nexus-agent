# Real integration readiness (written before any real provider was used)

> Update 2026-12-11: two real local Ollama direct runs (`qwen3:4b`) were made in an isolated state folder; the first
> returned an empty answer, the second a correct one. Details in `IMPLEMENTATION_STATUS.md`. Everything else below is
> still unverified against real providers.

Everything verified so far used Mock/fake connections. No login, credential, real message or real external operation was used.

## Ollama (local)
Ready to try: connection kind `local`, base_url `http://127.0.0.1:11434`, a pulled model. Needs: Ollama installed and running, the model pulled.
Behaviour to check: streaming, timeouts, that a repeated request is treated as `stateless` (asking again is harmless).

## OpenAI-compatible API
Ready to try: kind `api` with base_url, model, key stored by NEXUS (never logged). Needs: an API key the owner provides, budget awareness.
Check: failure classes (rate limit = retryable, auth = permanent), fallback behaviour, that an uncertain network drop is NOT silently resent unless the provider is `stateless`.

## Browser Bridge
Needs: bridge process on 4317 with its token, a dedicated browser profile (docs/BROWSER_PROFILES.md), the Tampermonkey userscript, a logged-in chat page done by the OWNER (NEXUS never handles passwords, never bypasses CAPTCHA).
Idempotency: only trusted when `/health` reports `idempotency.persistent` with an epoch; otherwise every uncertain delivery stays `unknown` for the owner.
Check on first real run: restart the bridge after a request is accepted and confirm a duplicate key returns the original result; confirm the epoch changes when the bridge database is deleted.

## Before any real test
Owner approval in writing; start with one agent, one task, low-risk tools; keep approval policy = human; watch `/operations` for unknown rows.
