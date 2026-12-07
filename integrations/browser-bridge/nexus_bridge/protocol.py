"""Wire protocol between the userscript and the bridge, plus shared enums.

The JSON Schema in ``packages/contracts/bridge-to-userscript.schema.json`` describes the messages the
bridge sends; ``tests/test_contracts.py`` checks that every outbound model validates against it.
"""

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

BRIDGE_VERSION = "0.1.0"
PROTOCOL_VERSION = 1

MAX_PROMPT_CHARS = 120_000
MAX_RESPONSE_CHARS = 200_000
MAX_EVENTS_PER_TAB = 50


class CloseCode(IntEnum):
    """WebSocket close codes. Each refusal reason has its own code (docs/PROTOCOL.md)."""

    BAD_MESSAGE = 4400
    BAD_CREDENTIAL = 4401
    ORIGIN_REFUSED = 4403
    NOT_REGISTERED = 4404
    REPLACED = 4409
    REVOKED = 4410
    SCRIPT_TOO_OLD = 4426
    HEARTBEAT_TIMEOUT = 4408


class TabState(StrEnum):
    DISCONNECTED = "DISCONNECTED"
    PAIRING_REQUIRED = "PAIRING_REQUIRED"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    AUTHENTICATED = "AUTHENTICATED"
    READY = "READY"
    BUSY = "BUSY"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    RATE_LIMITED = "RATE_LIMITED"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    ERROR = "ERROR"


# States in which the queue is paused until a human presses Resume.
BLOCKED_STATES = frozenset({TabState.WAITING_FOR_USER, TabState.RATE_LIMITED, TabState.SESSION_EXPIRED})


class AgentPageState(StrEnum):
    READY = "ready"
    GENERATING = "generating"
    IDLE = "idle"
    KEEP_WORKING_VISIBLE = "keep_working_visible"
    TOOL_CALL_LIMIT = "tool_call_limit"
    PR_READY = "pr_ready"
    NEEDS_HUMAN = "needs_human"
    OFFLINE = "offline"


class ErrorCode(StrEnum):
    SELECTOR_NOT_FOUND = "SELECTOR_NOT_FOUND"
    SEND_FAILED = "SEND_FAILED"
    GENERATION_TIMEOUT = "GENERATION_TIMEOUT"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    RATE_LIMITED = "RATE_LIMITED"
    USER_ACTION_REQUIRED = "USER_ACTION_REQUIRED"
    TOOL_CALL_LIMIT = "TOOL_CALL_LIMIT"
    UNCERTAIN_SUBMISSION = "UNCERTAIN_SUBMISSION"
    # Extensions beyond the spec list (documented in docs/PROTOCOL.md):
    PROVIDER_ERROR = "PROVIDER_ERROR"
    COMMAND_FAILED = "COMMAND_FAILED"
    CANCELLED = "CANCELLED"
    TAB_DISCONNECTED = "TAB_DISCONNECTED"


AGENT_COMMANDS = (
    "new_session",
    "submit",
    "keep_working",
    "stop",
    "read_last_reply",
    "selector_test",
    "select_repo",
    "create_pr",
    "close_feedback",
)
READ_ONLY_COMMANDS = frozenset({"read_last_reply", "selector_test"})
# Commands that bypass the per-tab queue (they never submit anything to the provider).
QUEUE_BYPASS_COMMANDS = READ_ONLY_COMMANDS | {"stop"}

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


class _Msg(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- userscript -> bridge


class HelloMsg(_Msg):
    type: Literal["hello"]
    script_version: str = Field(max_length=32)
    page_origin: str = Field(max_length=300)
    page_url: str = Field(max_length=2000)
    page_title: str = Field(default="", max_length=300)
    tab_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    device_id: str | None = Field(default=None, max_length=64)
    credential: str | None = Field(default=None, max_length=128)
    inflight_request_id: str | None = Field(default=None, max_length=64)
    # The page reloaded mid-request but kept the request (it was accepted) and will report its result itself.
    resuming: bool = False


class PairMsg(_Msg):
    type: Literal["pair"]
    code: str = Field(min_length=6, max_length=8)
    device_name: str = Field(default="", max_length=80)


class HeartbeatMsg(_Msg):
    type: Literal["heartbeat"]
    session_token: str = Field(max_length=128)


class StateMsg(_Msg):
    type: Literal["state"]
    condition: Literal["ok", "waiting_for_user", "rate_limited", "session_expired", "provider_error"]
    reason: str | None = Field(default=None, max_length=200)
    agent_state: AgentPageState | None = None
    page_url: str | None = Field(default=None, max_length=2000)
    page_title: str | None = Field(default=None, max_length=300)


class DeltaMsg(_Msg):
    type: Literal["delta"]
    request_id: str = Field(max_length=64)
    offset: int = Field(ge=0)
    text: str = Field(max_length=MAX_RESPONSE_CHARS)


class ResultError(_Msg):
    code: ErrorCode
    message: str = Field(max_length=300)


class ResultMsg(_Msg):
    type: Literal["result"]
    request_id: str = Field(max_length=64)
    ok: bool
    content: str | None = Field(default=None, max_length=MAX_RESPONSE_CHARS)
    data: dict[str, Any] | None = None
    error: ResultError | None = None


class EventMsg(_Msg):
    type: Literal["event"]
    kind: str = Field(max_length=48)
    detail: str | None = Field(default=None, max_length=200)


InboundMsg = Annotated[
    HelloMsg | PairMsg | HeartbeatMsg | StateMsg | DeltaMsg | ResultMsg | EventMsg,
    Field(discriminator="type"),
]


class InboundEnvelope(BaseModel):
    msg: InboundMsg


# ---------------------------------------------------------------- bridge -> userscript


class PairingRequiredOut(_Msg):
    type: Literal["pairing_required"] = "pairing_required"
    reason: Literal["no_credential"] = "no_credential"


class PairedOut(_Msg):
    type: Literal["paired"] = "paired"
    device_id: str
    credential: str


class WelcomeOut(_Msg):
    type: Literal["welcome"] = "welcome"
    protocol_version: int = PROTOCOL_VERSION
    bridge_version: str = BRIDGE_VERSION
    tab_id: str
    session_token: str
    session_expires_in_ms: int
    heartbeat_interval_ms: int
    adapter: dict[str, Any]
    paused: bool


class HeartbeatAckOut(_Msg):
    type: Literal["heartbeat_ack"] = "heartbeat_ack"
    session_token: str
    session_expires_in_ms: int


class AdapterOut(_Msg):
    type: Literal["adapter"] = "adapter"
    adapter: dict[str, Any]


class PromptOut(_Msg):
    type: Literal["prompt"] = "prompt"
    request_id: str
    idempotency_key: str
    text: str
    timeout_ms: int


class CommandOut(_Msg):
    type: Literal["command"] = "command"
    request_id: str
    name: AgentCommandName
    args: dict[str, Any]
    timeout_ms: int


class ResumedOut(_Msg):
    type: Literal["resumed"] = "resumed"


class AttentionOut(_Msg):
    """Fallback for 'Focus this tab' when no live-view browser is connected: the page flashes its title."""

    type: Literal["attention"] = "attention"


class RotateOut(_Msg):
    type: Literal["rotate"] = "rotate"
    device_id: str
    credential: str


OUTBOUND_MODELS: tuple[type[_Msg], ...] = (
    PairingRequiredOut,
    PairedOut,
    WelcomeOut,
    HeartbeatAckOut,
    AdapterOut,
    PromptOut,
    CommandOut,
    ResumedOut,
    AttentionOut,
    RotateOut,
)


def parse_version(value: str) -> tuple[int, int, int]:
    parts = (value or "").strip().split(".")
    out: list[int] = []
    for part in parts[:3]:
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits) if digits else 0)
    while len(out) < 3:
        out.append(0)
    return out[0], out[1], out[2]
