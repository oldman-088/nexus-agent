"""The real backend with the demo model taught to work in steps, for the browser test of the worker's activity.

Only two things are replaced: what the demo (mock) model answers to a worker who works in steps, and the sandbox, a
stand-in so that no Docker daemon is touched: not available the first time a change is checked, passing after that (an
unrun check is never accepted, so the gate needs the second answer). Never a real provider."""

from __future__ import annotations

import json
import re
from typing import Any

from app.__main__ import main
from app.connections.demo import DemoConnection
from app.workforce.verify import CommandResult, SandboxVerifier

original = DemoConnection._work


def work(self: DemoConnection, prompt: str) -> str:
    answer = original(self, prompt)
    if "You work in steps" not in prompt:
        return answer
    file = json.loads(answer)["files"][0]
    script = [
        ("list", {}),
        ("memory_search", {"query": "conventions"}),  # not granted: shown as refused
        ("write", file),
        ("run", {"commands": ["python3 -m unittest -q"]}),
    ]
    done = len(re.findall(r"^Step \d+:", prompt, re.M))
    if done >= len(script):
        return "FINAL: " + json.loads(answer)["summary"]
    tool, arguments = script[done]
    return "ACTION: " + json.dumps({"tool": tool, "input": arguments})


checked: set[str] = set()


async def stand_in(self: SandboxVerifier, ref: Any, workdir: str, files: Any, commands: Any) -> list[CommandResult]:
    if workdir not in checked:
        checked.add(workdir)
        return [CommandResult(c.text, False, reason="The sandbox is not available in this test.") for c in commands]
    return [CommandResult(c.text, True, 0, "OK (stand-in)") for c in commands]


DemoConnection._work = work  # type: ignore[method-assign]
SandboxVerifier.run = stand_in  # type: ignore[method-assign]
main()
