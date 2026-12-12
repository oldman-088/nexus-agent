"""Local model through an Ollama server (loopback by default)."""

from __future__ import annotations

import json
import time
import uuid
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
from .limits import DEFAULT_NUM_CTX, PROMPT_SHARE, chars_for
from .loopback import NotLocal, loopback_url

DEFAULT_URL = "http://127.0.0.1:11434"


def _to_ollama(m: ChatMessage) -> dict[str, Any]:
    out: dict[str, Any] = {"role": m.role, "content": m.content}
    if m.tool_calls:
        out["tool_calls"] = [{"function": {"name": c.name, "arguments": c.arguments}} for c in m.tool_calls]
    return out


def _event(line: str) -> dict[str, Any]:
    """One line of the stream. A line that cannot be read means the rest of the answer cannot be trusted."""
    try:
        data = json.loads(line)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ConnectionFailure(
            "ollama_bad_response", "Ollama sent something that is not a valid answer.", uncertain=True
        )
    return data


class OllamaConnection:
    kind: ConnectionKind = "local"
    delivery = "stateless"  # asking a model again is not a second action in the outside world

    def __init__(
        self,
        id: str,
        model: str,
        base_url: str = DEFAULT_URL,
        native_tools: bool = False,
        client: httpx.AsyncClient | None = None,
        num_ctx: int = DEFAULT_NUM_CTX,
        think: bool | None = None,
    ) -> None:
        self.id = id
        self.model = model
        # The context window is always asked for explicitly. Left to Ollama's own default it is small and can change
        # between versions, and a prompt longer than the window is cut at the START, silently.
        self.num_ctx = num_ctx
        # ``None``: the field is not sent at all (the model's own behaviour). ``False`` turns reasoning off, which
        # not every model supports, so it is only sent when the owner chose it for this connection.
        self.think = think
        try:  # checked here, so no request of any kind can be made to an address that is not local
            self.base_url = loopback_url(base_url)
        except NotLocal as exc:
            raise ConnectionFailure("endpoint_not_local", str(exc)) from exc
        self.native_tools = native_tools
        # trust_env=False: a proxy set in the environment must not carry local traffic elsewhere
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=None), trust_env=False)

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            # Only the owner can know whether the chosen model handles tools; it is never assumed.
            native_tool_calling="supported" if self.native_tools else "not_verified",
            structured_output="partial",
            multimodal_input="not_verified",
            usage_reporting="supported",
            agent_mode="unsupported",
            max_concurrency=1,
            max_prompt_chars=chars_for(int(self.num_ctx * PROMPT_SHARE)),
        )

    async def health(self) -> ConnectionHealth:
        try:
            resp = await self._client.get(f"{self.base_url}/api/tags", timeout=3.0)
            resp.raise_for_status()
        except httpx.HTTPError:
            return ConnectionHealth(state="unavailable", detail="ollama_unreachable")
        names = {str(m.get("name", "")) for m in resp.json().get("models", [])}
        wanted = {self.model, f"{self.model}:latest"}
        if not names & wanted:
            return ConnectionHealth(state="degraded", detail="model_not_pulled")
        return ConnectionHealth(state="ok", detail="ready")

    async def list_models(self) -> list[str]:
        try:
            resp = await self._client.get(f"{self.base_url}/api/tags", timeout=5.0)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise ConnectionFailure("ollama_unreachable", "Ollama is not reachable.", retryable=True) from exc
        return sorted(str(m.get("name", "")) for m in resp.json().get("models", []))

    async def pull_model(self, name: str) -> None:
        """Blocks until the model is downloaded (run it as a background task)."""
        try:
            resp = await self._client.post(
                f"{self.base_url}/api/pull", json={"name": name, "stream": False}, timeout=None
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise ConnectionFailure("pull_failed", "The model could not be downloaded.") from exc

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        return await collect(self.stream(request))

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        body: dict[str, Any] = {
            "model": request.model or self.model,
            "messages": [_to_ollama(m) for m in request.messages],
            "stream": True,
        }
        if self.native_tools and request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {"name": t.name, "description": t.description, "parameters": t.input_schema},
                }
                for t in request.tools
            ]
        body["options"] = {"num_ctx": self.num_ctx}
        if request.max_tokens:
            body["options"]["num_predict"] = request.max_tokens
        if self.think is not None:
            body["think"] = self.think
        started = time.monotonic()
        calls: list[ToolCall] = []
        usage: dict[str, int] | None = None
        reasoning = 0
        done = False
        # Where the request stands decides what a failure means. Before it is sent, or when Ollama itself answers
        # with an error, nothing is in doubt. Once it is sent, only a final ``done: true`` event says it finished:
        # anything else leaves the outcome unknown (``uncertain``), and a partial answer is never a result.
        try:
            async with self._client.stream(
                "POST", f"{self.base_url}/api/chat", json=body, timeout=httpx.Timeout(10.0, read=request.timeout_s)
            ) as resp:
                if resp.status_code == 400 and self.think is not None:
                    detail = (await resp.aread()).decode("utf-8", "replace").lower()
                    if "think" in detail:  # this model/version does not take the field: say so, do not retry
                        raise ConnectionFailure(
                            "think_unsupported",
                            "This Ollama model does not accept the think setting. Remove it from the connection.",
                        )
                if resp.status_code != 200:
                    raise ConnectionFailure(
                        "ollama_error", f"Ollama answered {resp.status_code}.", retryable=resp.status_code >= 500
                    )
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    data = _event(line)
                    if data.get("error"):
                        raise ConnectionFailure(
                            "ollama_error", f"Ollama reported an error: {str(data['error'])[:300]}", retryable=True
                        )
                    msg = data.get("message") or {}
                    reasoning += len(str(msg.get("thinking") or ""))  # counted, never shown or kept
                    if msg.get("content"):
                        yield GenerationChunk(text=str(msg["content"]))
                    for call in msg.get("tool_calls") or []:
                        fn = call.get("function") or {}
                        args = fn.get("arguments")
                        calls.append(
                            ToolCall(
                                id=f"call_{uuid.uuid4().hex[:12]}",
                                name=str(fn.get("name")),
                                arguments=args if isinstance(args, dict) else {},
                            )
                        )
                    if data.get("done") is True:
                        done = True
                        if "prompt_eval_count" in data or "eval_count" in data:
                            usage = {
                                "input_tokens": int(data.get("prompt_eval_count", 0)),
                                "output_tokens": int(data.get("eval_count", 0)),
                            }
                        break
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:  # never left this process
            raise ConnectionFailure("ollama_unreachable", "Ollama is not reachable.", retryable=True) from exc
        except httpx.TimeoutException as exc:
            raise ConnectionFailure(
                "timeout", "The model did not answer in time.", retryable=True, uncertain=True
            ) from exc
        except httpx.HTTPError as exc:
            raise ConnectionFailure(
                "ollama_interrupted",
                "The connection to Ollama broke before the answer was complete.",
                retryable=True,
                uncertain=True,
            ) from exc
        if not done:
            raise ConnectionFailure(
                "ollama_incomplete", "Ollama's answer ended before it was complete.", retryable=True, uncertain=True
            )
        yield GenerationChunk(
            result=GenerationResult(
                tool_calls=calls,
                usage=usage,
                duration_ms=int((time.monotonic() - started) * 1000),
                model=body["model"],
                reasoning_chars=reasoning,
            )
        )
