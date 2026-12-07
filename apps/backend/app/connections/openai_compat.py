"""One OpenAI-compatible chat-completions endpoint. Off by default; the API key is stored encrypted."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .base import (
    ChatMessage,
    ConnectionCapabilities,
    ConnectionFailure,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    ToolCall,
    collect,
)


def _to_openai(m: ChatMessage) -> dict[str, Any]:
    out: dict[str, Any] = {"role": m.role, "content": m.content}
    if m.tool_calls:
        out["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
            for c in m.tool_calls
        ]
        out["content"] = m.content or None
    if m.role == "tool":
        out["tool_call_id"] = m.tool_call_id or ""
    return out


class OpenAICompatibleConnection:
    kind: ConnectionKind = "api"
    delivery = "stateless"  # asking a model again is not a second action in the outside world

    def __init__(
        self,
        id: str,
        base_url: str,
        model: str,
        api_key: str,
        native_tools: bool = False,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("base_url must be http(s)")
        self.id = id
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._api_key = api_key
        self.native_tools = native_tools
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=None))

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="supported" if self.native_tools else "not_verified",
            structured_output="not_verified",
            multimodal_input="not_verified",
            usage_reporting="partial",  # servers may omit usage in streams
            agent_mode="unsupported",
            max_concurrency=64,
            max_prompt_chars=400_000,
        )

    async def health(self) -> ConnectionHealth:
        try:
            resp = await self._client.get(f"{self.base_url}/models", headers=self._headers, timeout=5.0)
        except httpx.HTTPError:
            return ConnectionHealth(state="unavailable", detail="endpoint_unreachable")
        if resp.status_code in (401, 403):
            return ConnectionHealth(state="not_configured", detail="key_rejected")
        if resp.status_code >= 400:
            return ConnectionHealth(state="degraded", detail=f"http_{resp.status_code}")
        return ConnectionHealth(state="ok", detail="ready")

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        return await collect(self.stream(request))

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        body: dict[str, Any] = {
            "model": request.model or self.model,
            "messages": [_to_openai(m) for m in request.messages],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.native_tools and request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {"name": t.name, "description": t.description, "parameters": t.input_schema},
                }
                for t in request.tools
            ]
        if request.max_tokens:
            body["max_tokens"] = request.max_tokens
        started = time.monotonic()
        partial: dict[int, dict[str, str]] = {}
        usage: dict[str, int] | None = None
        try:
            async with self._client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers,
                json=body,
                timeout=httpx.Timeout(10.0, read=request.timeout_s),
            ) as resp:
                if resp.status_code in (401, 403):
                    raise ConnectionFailure("key_rejected", "The endpoint rejected the API key.")
                if resp.status_code == 429:
                    raise ConnectionFailure("rate_limited", "The endpoint is rate limiting requests.", retryable=True)
                if resp.status_code >= 400:
                    raise ConnectionFailure(
                        "endpoint_error",
                        f"The endpoint answered {resp.status_code}.",
                        retryable=resp.status_code >= 500,
                    )
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    data = json.loads(payload)
                    if data.get("usage"):
                        u = data["usage"]
                        usage = {
                            "input_tokens": int(u.get("prompt_tokens", 0)),
                            "output_tokens": int(u.get("completion_tokens", 0)),
                        }
                    for choice in data.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            yield GenerationChunk(text=str(delta["content"]))
                        for tc in delta.get("tool_calls") or []:
                            slot = partial.setdefault(int(tc.get("index", 0)), {"id": "", "name": "", "arguments": ""})
                            slot["id"] = tc.get("id") or slot["id"]
                            fn = tc.get("function") or {}
                            slot["name"] = fn.get("name") or slot["name"]
                            slot["arguments"] += fn.get("arguments") or ""
        except httpx.TimeoutException as exc:
            raise ConnectionFailure("timeout", "The endpoint did not answer in time.", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ConnectionFailure("endpoint_unreachable", "The endpoint is not reachable.", retryable=True) from exc
        calls: list[ToolCall] = []
        for idx in sorted(partial):
            slot = partial[idx]
            try:
                args = json.loads(slot["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append(
                ToolCall(
                    id=slot["id"] or f"call_{idx}", name=slot["name"], arguments=args if isinstance(args, dict) else {}
                )
            )
        yield GenerationChunk(
            result=GenerationResult(
                tool_calls=calls, usage=usage, duration_ms=int((time.monotonic() - started) * 1000), model=body["model"]
            )
        )
