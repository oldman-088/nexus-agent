"""System prompt and message assembly."""

from __future__ import annotations

import json
from typing import Any

from app.connections.base import ChatMessage, ToolSpec

from .textproto import MARKER


def system_prompt(spec: dict[str, Any], tools: list[ToolSpec], text_protocol: bool) -> str:
    parts = [f"You are {spec['name']}."]
    for key, label in (("role", "Role"), ("goal", "Goal")):
        if spec.get(key):
            parts.append(f"{label}: {spec[key]}")
    if spec.get("instructions"):
        parts.append(str(spec["instructions"]))
    parts.append("Answer in the language the user writes in. Show plans and steps, not hidden reasoning.")
    if tools and text_protocol:
        parts.append(MARKER)
        parts.append(
            "You can use tools. On every turn reply with exactly ONE of the following and nothing else:\n"
            'ACTION: {"tool": "<tool name>", "input": { ... }}\n'
            "FINAL: <your answer to the user>\n"
            "After an ACTION you will get a message starting with OBSERVATION:. Then continue."
        )
        parts.append("Tools:")
        for t in tools:
            parts.append(
                f"- {t.name}: {t.description} Input schema: {json.dumps(t.input_schema, separators=(',', ':'))}"
            )
    return "\n\n".join(parts)


def fit(history: list[ChatMessage], budget_chars: int) -> list[ChatMessage]:
    """Keep the newest messages that fit. The last message is always kept."""
    kept: list[ChatMessage] = []
    used = 0
    for m in reversed(history):
        size = len(m.content) + 20
        if kept and used + size > budget_chars:
            break
        kept.append(m)
        used += size
    return list(reversed(kept))
