"""The single interface for every AI connection (spec 4.4)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

Support = Literal["supported", "partial", "unsupported", "not_verified"]
ConnectionKind = Literal["browser_session", "local", "api", "mcp", "cli", "custom"]


class ConnectionCapabilities(BaseModel):
    streaming: Support
    native_tool_calling: Support
    structured_output: Support
    multimodal_input: Support
    usage_reporting: Support
    agent_mode: Support
    max_concurrency: int
    max_prompt_chars: int


class ToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    name: str | None = None


class GenerationRequest(BaseModel):
    messages: list[ChatMessage]
    tools: list[ToolSpec] = Field(default_factory=list)
    max_tokens: int | None = None
    timeout_s: float = 180.0
    idempotency_key: str | None = None
    model: str | None = None
    # Browser sessions only: read the answer of this earlier, uncertain request from the page. Nothing is sent.
    recover: bool = False
    # Browser sessions only: the prompt is complete in itself and goes into an empty conversation, so nothing said
    # about another task is in front of the model. Other connections send only ``messages`` and ignore this.
    new_conversation: bool = False


class GenerationResult(BaseModel):
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: dict[str, int] | None = None  # None when the provider reports nothing (never invented)
    duration_ms: int = 0
    model: str | None = None
    # How much the model "thought" (a separate stream some models send before the answer). Only a size: the thinking is
    # not kept, and it is never an answer.
    reasoning_chars: int = 0


class GenerationChunk(BaseModel):
    text: str = ""
    result: GenerationResult | None = None  # set on the last chunk


class ConnectionHealth(BaseModel):
    state: Literal["ok", "busy", "waiting_for_user", "degraded", "unavailable", "not_configured"]
    detail: str = ""
    queue: int | None = None


class ConnectionFailure(Exception):
    """A connection could not produce an answer. ``uncertain`` means the prompt may have been delivered.

    ``answered`` means the provider itself reported how THIS request ended (it is a verdict on the request, not a
    problem reaching the provider), so it also settles an earlier attempt under the same key."""

    def __init__(
        self, code: str, message: str, *, retryable: bool = False, uncertain: bool = False, answered: bool = False
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.uncertain = uncertain
        self.answered = answered
        # (ledger key, connection the request went to) when a mission call ends in doubt, so it can be reconciled
        self.operation: tuple[str, str] | None = None


AgentCommandName = Literal[
    "new_session",
    "submit",
    "keep_working",
    "stop",
    "read_last_reply",
    "selector_test",
    "select_repo",
    "create_pr",
    "close_feedback",
]
AgentPageState = Literal[
    "ready", "generating", "idle", "keep_working_visible", "tool_call_limit", "pr_ready", "needs_human", "offline"
]


class AgentCommand(BaseModel):
    name: AgentCommandName
    args: dict[str, Any] = Field(default_factory=dict)


class AgentCommandResult(BaseModel):
    ok: bool
    data: dict[str, Any] | None = None
    error: dict[str, str] | None = None


@dataclass(frozen=True)
class OperationStatus:
    """What a provider says became of one request, asked by its key without sending anything.

    completed: it ran, ``content`` is its answer. failed: it ran and failed, or provably never reached the page.
    pending: still in progress. unknown: the provider cannot tell either. absent: the provider has no record of the
    key (conclusive only while its key store is the one the request was sent to, see ``epoch``).
    unsupported: this provider cannot be asked. unreachable: it could not be asked right now."""

    state: Literal["completed", "failed", "pending", "unknown", "absent", "unsupported", "unreachable"]
    content: str = ""
    detail: str = ""
    epoch: str | None = None


# Called by a connection while it waits: ("queued", position) | ("waiting_for_user", reason) | ("resumed", None)
StateHint = Callable[[str, Any], Awaitable[None]]


@runtime_checkable
class ModelConnection(Protocol):
    id: str
    kind: ConnectionKind

    async def capabilities(self) -> ConnectionCapabilities: ...
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...
    def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]: ...
    async def health(self) -> ConnectionHealth: ...


@runtime_checkable
class AgentModeConnection(ModelConnection, Protocol):
    async def command(self, cmd: AgentCommand) -> AgentCommandResult: ...
    async def agent_state(self) -> AgentPageState: ...


async def collect(stream: AsyncIterator[GenerationChunk]) -> GenerationResult:
    """Default ``generate``: drain ``stream`` and return its final result."""
    text: list[str] = []
    result: GenerationResult | None = None
    async for chunk in stream:
        if chunk.text:
            text.append(chunk.text)
        if chunk.result is not None:
            result = chunk.result
    if result is None:
        return GenerationResult(content="".join(text))
    if not result.content:
        result = result.model_copy(update={"content": "".join(text)})
    return result


def flatten_messages(messages: list[ChatMessage], *, system_label: str = "System", plain: bool = False) -> str:
    """One text prompt for connections that have a single message box (browser sessions).

    A chat page treats a "System:" block inside the user's message as an injection attempt, so browser sessions
    pass ``plain=True``: the system text is sent as it is, with no label, and an empty message is left out. The
    labels that mark who spoke in a conversation ("User:", "Assistant:", "Tool result:") stay, because a page reads
    the turns by them. Without ``plain`` the system text carries ``system_label`` too.
    """
    parts: list[str] = []
    for m in messages:
        if plain and not m.content.strip():
            continue
        if plain and m.role == "system":
            parts.append(m.content.strip("\n"))
            continue
        label = {"system": system_label, "user": "User", "assistant": "Assistant", "tool": "Tool result"}[m.role]
        parts.append(f"{label}:\n{m.content}")
    return "\n\n".join(parts)
