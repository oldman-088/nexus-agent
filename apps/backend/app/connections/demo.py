"""Demo model: a deterministic, scripted stand-in for a model (NO AI).

It exists so a whole team can be demonstrated and tested end to end, including real parallelism, without several
browser tabs or a local model. It is always labelled as a demo in the UI. Markers inside a mission objective or a
task title make it misbehave on purpose: ``[fail-once]``, ``[fail-always]``, ``[conflict]``, ``[request-changes]``,
``[bad-verdict]``, ``[ambiguous]``.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

from app.workforce import prompts as P

from .base import (
    ConnectionCapabilities,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    collect,
)

MARKERS = ("[fail-once]", "[fail-always]", "[conflict]", "[request-changes]", "[bad-verdict]")
CHUNK = 24
_SCRIPT = (
    "values = [3, 5, 7, 11]\n"
    "report = f'# Report\\n\\nSum: {sum(values)}\\n'\n"
    "open('report.md', 'w').write(report)\n"
    "print('sum =', sum(values))\n"
)
SANDBOX_SCRIPT: tuple[tuple[str, dict[str, Any]], ...] = (
    ("todo_update", {"items": [{"text": "Write the script"}, {"text": "Run it"}, {"text": "Publish the report"}]}),
    ("file_write", {"path": "analyze.py", "content": _SCRIPT}),
    ("shell", {"command": "python3 analyze.py"}),
    ("artifact_save", {"path": "report.md"}),
    ("git_commit", {"message": "Add the analysis script and report"}),
    (
        "todo_update",
        {"items": [{"text": t, "done": True} for t in ("Write the script", "Run it", "Publish the report")]},
    ),
)


def _slug(text: str) -> str:
    s = re.sub(r"\[[^\]]*\]", "", text.lower())
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:24] or "task"


def _marks(objective: str) -> set[str]:
    return {m for m in MARKERS if m in objective.lower()}


class DemoConnection:
    kind: ConnectionKind = "custom"
    delivery = "stateless"  # asking a model again is not a second action in the outside world

    def __init__(self, id: str, delay_ms: int = 60) -> None:
        self.id = id
        self.delay = max(0, delay_ms) / 1000

    async def capabilities(self) -> ConnectionCapabilities:
        return ConnectionCapabilities(
            streaming="supported",
            native_tool_calling="unsupported",
            structured_output="partial",
            multimodal_input="unsupported",
            usage_reporting="unsupported",
            agent_mode="unsupported",
            max_concurrency=8,
            max_prompt_chars=200_000,
        )

    async def health(self) -> ConnectionHealth:
        return ConnectionHealth(state="ok", detail="demo")

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        return await collect(self.stream(request))

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        started = time.monotonic()
        user = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
        system = request.messages[0].content if request.messages and request.messages[0].role == "system" else ""
        text = self._sandbox_step(request, system) or self._reply(user, system)
        for i in range(0, len(text), CHUNK):
            if self.delay:
                await asyncio.sleep(self.delay)
            yield GenerationChunk(text=text[i : i + CHUNK])
        yield GenerationChunk(
            result=GenerationResult(content="", duration_ms=int((time.monotonic() - started) * 1000), model="demo")
        )

    # ------------------------------------------------------------------ scripted behaviour
    def _sandbox_step(self, request: GenerationRequest, system: str) -> str | None:
        """For a chat message containing ``[sandbox]``: a fixed sequence of sandbox tool calls (no AI)."""
        if "[NEXUS-ACTION-PROTOCOL v1]" not in system or "- python_exec:" not in system:
            return None
        asked = [i for i, m in enumerate(request.messages) if m.role == "user" and "[sandbox]" in m.content]
        if not asked:
            return None
        done = sum(
            1 for m in request.messages[asked[-1] :] if m.role == "assistant" and m.content.startswith("ACTION:")
        )
        if done >= len(SANDBOX_SCRIPT):
            return "FINAL: Demo: the script ran in the sandbox and report.md is saved as an artifact."
        tool, args = SANDBOX_SCRIPT[done]
        return "ACTION: " + json.dumps({"tool": tool, "input": args})

    def _reply(self, user: str, system: str) -> str:
        first = user.splitlines()[0].strip() if user else ""
        if first == P.PLANNER:
            return self._plan(user)
        if first == P.REPLAN:
            return self._replan(user)
        if first == P.FORMATION:
            return self._formation(user)
        if first == P.WORKER:
            return self._work(user)
        if first == P.REVIEWER:
            return self._review(user)
        if first == P.AGGREGATOR:
            n = len([ln for ln in user.splitlines() if ln.startswith("- ")])
            return f"Demo summary: {n} task(s) finished. " + P.field(user, "Objective")
        if first == P.SELECTOR:
            m = re.search(r"^- (\S+) \|", user, re.M)
            return json.dumps({"agent_id": m.group(1) if m else ""})
        if "[NEXUS-ACTION-PROTOCOL v1]" in system:
            return "FINAL: Demo reply to: " + user[-200:].strip()
        return "Demo reply to: " + user[-300:].strip()

    def _formation(self, prompt: str) -> str:
        """Scripted analysis: one worker of the first registered role (a scripted model cannot judge the objective)."""
        m = re.search(r"^- ([a-z0-9_-]+):", prompt, re.M)
        role = m.group(1) if m else "coder"
        return json.dumps(
            {"complexity": "moderate", "needs": [{"role": role, "skills": [], "workers": 2, "reason": "demo"}]}
        )

    def _plan(self, prompt: str) -> str:
        objective = P.field(prompt, "Objective")
        marks = _marks(objective)
        if "[ambiguous]" in objective.lower() and "A:" not in prompt:
            return json.dumps({"clarification": "Which language should it be written in?"})

        def tag(*names: str) -> str:
            return " " + " ".join(m for m in names if m in marks) if any(m in marks for m in names) else ""

        conflict = "[conflict]" in marks
        tasks: list[dict[str, Any]] = [
            {
                "id": "t1",
                "title": "Write the core module" + tag("[conflict]", "[request-changes]"),
                "description": "Implement the main logic.",
                "role": "coder",
                "depends_on": [],
            },
            {
                "id": "t2",
                "title": ("Write the tests" if not conflict else "Write the core module copy")
                + tag("[conflict]", "[fail-once]", "[fail-always]"),
                "description": "Cover the main logic with tests.",
                "role": "coder",
                "depends_on": [],
            },
            {
                "id": "t3",
                "title": "Write the README" + tag("[bad-verdict]"),
                "description": "Document how to use it.",
                "role": "coder",
                "depends_on": ["t1", "t2"],
            },
        ]
        return json.dumps({"tasks": tasks})

    def _replan(self, prompt: str) -> str:
        failed = P.field(prompt, "Failed task").split("|")
        title = re.sub(r"\[[^\]]*\]", "", failed[1] if len(failed) > 1 else "task").strip()
        role = failed[2].replace("role=", "").strip() if len(failed) > 2 else "coder"
        return json.dumps(
            {
                "replacements": [
                    {
                        "id": "r1",
                        "title": f"{title} (simplified)",
                        "description": "Do the same goal in a simpler way.",
                        "role": role,
                        "depends_on": [],
                    }
                ]
            }
        )

    def _work(self, prompt: str) -> str:
        title, key, attempt = (
            P.field(prompt, "Task title"),
            P.field(prompt, "Task key"),
            int(P.field(prompt, "Attempt") or 1),
        )
        low = title.lower()
        if "[fail-always]" in low or ("[fail-once]" in low and attempt == 1):
            return "I am sorry, I could not complete this task."
        revised = "\nrevised after review feedback" if "Review feedback:" in prompt else ""
        if "[conflict]" in low:
            path = "shared.txt"
        elif "readme" in low:
            path = "README.md"
        elif "test" in low:
            path = f"tests/test_{_slug(title)}.py"
        else:
            path = f"src/{_slug(title)}.py"
        body = f"# {title}\n# task {key}, attempt {attempt}\ndef run():\n    return {title!r}\n{revised}\n"
        if path == "README.md":
            body = f"# Demo project\n\n{title}\n\nUsage: run the module.{revised}\n"
        return json.dumps({"summary": f"Implemented: {title}", "files": [{"path": path, "content": body}]})

    def _review(self, prompt: str) -> str:
        pr = re.search(r"^Pull request #\d+: (.*)$", prompt, re.M)
        title = pr.group(1).lower() if pr else ""
        if "[bad-verdict]" in title and "strict json" not in prompt.lower():
            return "Looks good to me, nice work!"
        if "[request-changes]" in title and "revised after review feedback" not in prompt:
            return json.dumps(
                {
                    "verdict": "request_changes",
                    "summary": "Needs a small change.",
                    "comments": ["Please handle the edge case."],
                }
            )
        return json.dumps({"verdict": "approve", "summary": "Looks good.", "comments": []})
