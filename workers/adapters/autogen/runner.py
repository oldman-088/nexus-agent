"""AutoGen AgentChat adapter process. Runs ONLY inside this folder's own virtual environment.

It has no credentials and calls no model itself: every model call is sent to NEXUS as a JSON line on stdout and the
answer is read from stdin. One writer drafts, one critic reviews, in a round-robin team.

Protocol (one JSON object per line):
  parent -> {"type": "start", "task": str, "system": str, "max_messages": int}
  child  -> {"type": "model_request", "agent": str, "messages": [{"role": str, "content": str}]}
  parent -> {"type": "model_response", "content": str}
  child  -> {"type": "agent_message", "agent": str, "content": str}
  child  -> {"type": "done", "output": str, "stop_reason": str} | {"type": "error", "message": str}
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncGenerator, Mapping, Sequence
from typing import Any

from autogen_agentchat.agents import AssistantAgent
from autogen_agentchat.base import TaskResult
from autogen_agentchat.conditions import MaxMessageTermination, TextMentionTermination
from autogen_agentchat.messages import TextMessage
from autogen_agentchat.teams import RoundRobinGroupChat
from autogen_core.models import (
    AssistantMessage,
    ChatCompletionClient,
    CreateResult,
    ModelFamily,
    ModelInfo,
    RequestUsage,
    SystemMessage,
)

APPROVE = "APPROVE"


def send(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


async def receive() -> dict[str, Any]:
    line = await asyncio.to_thread(sys.stdin.readline)
    if not line:
        raise SystemExit(1)  # NEXUS went away
    return json.loads(line)  # type: ignore[no-any-return]


class NexusModelClient(ChatCompletionClient):
    """A model client that asks the parent process. Tool calling is declared unsupported."""

    def __init__(self, agent: str) -> None:
        self.agent = agent

    async def create(self, messages: Sequence[Any], *, tools: Sequence[Any] = [], **_: Any) -> CreateResult:
        if tools:
            raise ValueError("tools are not supported by this adapter")
        wire = []
        for m in messages:
            role = (
                "system" if isinstance(m, SystemMessage) else "assistant" if isinstance(m, AssistantMessage) else "user"
            )
            wire.append({"role": role, "content": str(m.content)})
        send({"type": "model_request", "agent": self.agent, "messages": wire})
        reply = await receive()
        return CreateResult(finish_reason="stop", content=str(reply["content"]), usage=RequestUsage(0, 0), cached=False)

    async def create_stream(self, messages: Sequence[Any], **kwargs: Any) -> AsyncGenerator[Any, None]:
        yield await self.create(messages, **kwargs)

    async def close(self) -> None:
        return None

    def actual_usage(self) -> RequestUsage:
        return RequestUsage(0, 0)  # NEXUS records usage itself, and only when the connection reports it

    def total_usage(self) -> RequestUsage:
        return RequestUsage(0, 0)

    def count_tokens(self, messages: Sequence[Any], **_: Any) -> int:
        return sum(len(str(m.content)) for m in messages) // 4

    def remaining_tokens(self, messages: Sequence[Any], **_: Any) -> int:
        return 100_000

    @property
    def capabilities(self) -> Mapping[str, Any]:  # type: ignore[override]
        return self.model_info

    @property
    def model_info(self) -> ModelInfo:
        return ModelInfo(
            vision=False, function_calling=False, json_output=False, family=ModelFamily.UNKNOWN, structured_output=False
        )


async def main() -> None:
    start = await receive()
    writer = AssistantAgent("writer", NexusModelClient("writer"), system_message=start["system"])
    critic = AssistantAgent(
        "critic",
        NexusModelClient("critic"),
        system_message=f"Review the latest answer. If it is good, reply {APPROVE} only. Otherwise say what to fix.",
    )
    termination = TextMentionTermination(APPROVE, sources=["critic"]) | MaxMessageTermination(start["max_messages"])
    team = RoundRobinGroupChat([writer, critic], termination_condition=termination)
    answer = ""
    async for item in team.run_stream(task=start["task"]):
        if isinstance(item, TaskResult):
            send({"type": "done", "output": answer, "stop_reason": str(item.stop_reason or "")})
        elif isinstance(item, TextMessage) and item.source in ("writer", "critic"):
            if item.source == "writer":
                answer = item.content
            send({"type": "agent_message", "agent": item.source, "content": item.content})


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:  # reported to NEXUS, which fails the run
        send({"type": "error", "message": f"{type(exc).__name__}: {exc}"[:500]})
        sys.exit(1)
