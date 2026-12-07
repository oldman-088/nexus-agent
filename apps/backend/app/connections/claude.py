"""Claude through the official Anthropic SDK. Off by default (API connections are enabled in Settings).

The API key is stored encrypted like every other credential. Tools go through the text protocol the other
connections share, so no tool JSON crosses the wire here.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from typing import Any

import anthropic as sdk

from .base import (
    ChatMessage,
    ConnectionCapabilities,
    ConnectionFailure,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    collect,
)

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_MAX_TOKENS = 16_000
# Models that can decline a request for safety reasons. For these the API retries the same request on a
# fallback model inside the same call, so a manager is not stopped by one declined step.
FALLBACK_MODELS = frozenset(
    {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
)
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def split_messages(messages: list[ChatMessage]) -> tuple[str, list[dict[str, str]]]:
    """System text plus user/assistant turns. A tool result is sent as a user turn (text protocol)."""
    system: list[str] = []
    turns: list[dict[str, str]] = []
    for m in messages:
        if m.role == "system":
            if m.content:
                system.append(m.content)
        elif m.content:
            turns.append({"role": "assistant" if m.role == "assistant" else "user", "content": m.content})
    return "\n\n".join(system), turns


def failure_from(exc: Exception) -> ConnectionFailure:
    """One ConnectionFailure per kind of SDK error, most specific first."""
    if isinstance(exc, sdk.AuthenticationError | sdk.PermissionDeniedError):
        return ConnectionFailure("key_rejected", "Anthropic rejected the API key.")
    if isinstance(exc, sdk.NotFoundError):
        return ConnectionFailure("model_not_found", "Anthropic does not know this model name.")
    if isinstance(exc, sdk.RateLimitError):
        return ConnectionFailure("rate_limited", "Anthropic is rate limiting requests.", retryable=True)
    if isinstance(exc, sdk.APITimeoutError):
        return ConnectionFailure("timeout", "Claude did not answer in time.", retryable=True)
    if isinstance(exc, sdk.APIConnectionError):
        return ConnectionFailure("endpoint_unreachable", "Anthropic is not reachable.", retryable=True)
    if isinstance(exc, sdk.APIStatusError):
        return ConnectionFailure(
            "endpoint_error", f"Anthropic answered {exc.status_code}.", retryable=exc.status_code >= 500
        )
    return ConnectionFailure("endpoint_error", "The Claude request failed.")


class AnthropicConnection:
    kind: ConnectionKind = "api"
    delivery = "stateless"  # asking a model again is not a second action in the outside world

    def __init__(self, id: str, model: str, api_key: str, client: Any | None = None) -> None:
        self.id = id
        self.model = model or DEFAULT_MODEL
        self._client = client or sdk.AsyncAnthropic(api_key=api_key, max_retries=2)

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="unsupported",
            structured_output="not_verified",
            multimodal_input="not_verified",
            usage_reporting="supported",
            agent_mode="unsupported",
            max_concurrency=64,
            max_prompt_chars=800_000,
        )

    async def health(self) -> ConnectionHealth:
        try:
            await self._client.models.retrieve(self.model)
        except (sdk.AuthenticationError, sdk.PermissionDeniedError):
            return ConnectionHealth(state="not_configured", detail="key_rejected")
        except sdk.NotFoundError:
            return ConnectionHealth(state="degraded", detail="model_not_found")
        except sdk.APIConnectionError:
            return ConnectionHealth(state="unavailable", detail="endpoint_unreachable")
        except sdk.APIStatusError as exc:
            return ConnectionHealth(state="degraded", detail=f"http_{exc.status_code}")
        return ConnectionHealth(state="ok", detail="ready")

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        return await collect(self.stream(request))

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        model = request.model or self.model
        system, turns = split_messages(request.messages)
        if not turns:
            raise ConnectionFailure("empty_prompt", "There is nothing to send to Claude.")
        args: dict[str, Any] = {
            "model": model,
            "max_tokens": request.max_tokens or DEFAULT_MAX_TOKENS,
            "messages": turns,
            "timeout": request.timeout_s,
        }
        if system:
            args["system"] = system
        started = time.monotonic()
        try:
            if model in FALLBACK_MODELS:
                manager = self._client.beta.messages.stream(**args, betas=[FALLBACK_BETA], fallbacks="default")
            else:
                manager = self._client.messages.stream(**args)
            async with manager as stream:
                async for text in stream.text_stream:
                    yield GenerationChunk(text=text)
                final = await stream.get_final_message()
        except ConnectionFailure:
            raise
        except sdk.AnthropicError as exc:
            raise failure_from(exc) from exc
        if final.stop_reason == "refusal":
            raise ConnectionFailure("refused", "Claude declined this request.")
        usage = {"input_tokens": int(final.usage.input_tokens), "output_tokens": int(final.usage.output_tokens)}
        yield GenerationChunk(
            result=GenerationResult(
                usage=usage, duration_ms=int((time.monotonic() - started) * 1000), model=final.model
            )
        )
