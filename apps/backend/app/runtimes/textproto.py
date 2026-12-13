"""Text action protocol for connections without native tool calling.

The model must answer with exactly one of::

    ACTION: {"tool": "<name>", "input": {...}}
    FINAL: <answer for the user>

Parsing is strict. For chat-page connections (``plain_is_final``) a plain reply with no ACTION in it counts as the
final answer.
The runtime may ask the model to repair its answer a bounded number of times.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

MARKER = "[NEXUS-ACTION-PROTOCOL v1]"
MAX_REPAIRS = 2


@dataclass(frozen=True)
class Parsed:
    kind: str  # "final" | "action" | "invalid"
    text: str = ""  # final answer
    tool: str = ""
    input: dict[str, Any] | None = None
    problem: str = ""


# A model sometimes leaves the closing tag of its own tool-call markup after the JSON (seen on Arena:
# "</arg_value:...>"). Closing tags say nothing and ask for nothing, so they are not worth another round trip.
_LEFTOVER_TAGS = re.compile(r"(?:\s*</[A-Za-z_][\w.:-]*>)*\s*")


def parse(raw: str, *, plain_is_final: bool = False) -> Parsed:
    text = raw.strip()
    if text.startswith("FINAL:"):
        answer = text[len("FINAL:") :].strip()
        return Parsed("final", text=answer) if answer else Parsed("invalid", problem="FINAL: needs an answer.")
    if text.startswith("ACTION:"):
        body = text[len("ACTION:") :].strip()
        try:
            obj, end = json.JSONDecoder().raw_decode(body)
        except json.JSONDecodeError:
            return Parsed("invalid", problem="After ACTION: put one JSON object.")
        if not _LEFTOVER_TAGS.fullmatch(body[end:]):
            return Parsed("invalid", problem="Put nothing after the ACTION JSON object.")
        if not isinstance(obj, dict) or not isinstance(obj.get("tool"), str):
            return Parsed("invalid", problem='The JSON must look like {"tool": "<name>", "input": {...}}.')
        args = obj.get("input", {})
        if not isinstance(args, dict):
            return Parsed("invalid", problem='"input" must be a JSON object.')
        return Parsed("action", tool=obj["tool"], input=args)
    if plain_is_final and text and "ACTION:" not in text:
        # Chat pages (Arena...) often answer in plain prose and ignore the FINAL: marker. A reply that shows no
        # intent to call a tool is the answer; repairing it would cost two more slow round trips.
        return Parsed("final", text=text)
    return Parsed("invalid", problem="Start your reply with ACTION: or FINAL:.")


REPAIR_PROMPT = (
    "Your last reply did not follow the protocol ({problem}). Reply again with exactly one of:\n"
    'ACTION: {{"tool": "<tool name>", "input": {{...}}}}\nFINAL: <your answer>'
)


class StreamRouter:
    """Decides, while text arrives, whether it is a FINAL answer (stream it) or an ACTION (do not)."""

    def __init__(self) -> None:
        self.buffer = ""
        self.mode: str | None = None  # "final" | "other"
        self.emitted = 0

    def feed(self, text: str) -> str:
        """Returns the part of the answer that can be shown now (may be empty)."""
        self.buffer += text
        if self.mode is None:
            head = self.buffer.lstrip()
            if len(head) < len("FINAL:"):
                if not "FINAL:".startswith(head):
                    self.mode = "other"
                return ""
            self.mode = "final" if head.startswith("FINAL:") else "other"
        if self.mode != "final":
            return ""
        answer = self.buffer.lstrip()[len("FINAL:") :].lstrip()
        new = answer[self.emitted :]
        self.emitted = len(answer)
        return new
