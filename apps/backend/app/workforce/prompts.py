"""Prompts for the team roles. Each call is single-turn and asks for ONE JSON object (or plain text for the summary).

The ``[NEXUS-ROLE …]`` first line lets scripted demo connections recognise the role; real models just read the instructions.
"""

from __future__ import annotations

import re

from .plan import is_software_team

PLANNER = "[NEXUS-ROLE planner]"
REPLAN = "[NEXUS-ROLE planner replan]"
WORKER = "[NEXUS-ROLE worker]"
REVIEWER = "[NEXUS-ROLE reviewer]"
AGGREGATOR = "[NEXUS-ROLE aggregator]"
SELECTOR = "[NEXUS-ROLE selector]"
STRICT_JSON = (
    "Your last reply was not valid JSON. Reply again with one JSON object only, no prose, inside ONE ```json code fence."
)

PLAN_FORMAT_BASE = (
    'Reply with ONLY a JSON object: either {"clarification": "<one short question>"} when the objective is too ambiguous to plan, '
    'or {"parallel": <optional: how many tasks should run at the same time>, '
    '"tasks": [{"id": "t1", "title": "...", "description": "...", "role": "<a team role or capability>", "depends_on": ["<task id>"]}]}. '
    "Tasks that do not depend on each other run in parallel."
)
CONTRACT_HINT = "If frontend and backend work are both needed, include a task that defines their shared contract."
PLAN_FORMAT = f"{PLAN_FORMAT_BASE} {CONTRACT_HINT}"  # the software team's wording, unchanged


def planner_prompt(
    objective: str, clarifications: list[dict[str, str]], team: list[tuple[str, list[str]]], max_tasks: int
) -> str:
    lines = [PLANNER, f"Objective: {objective}"]
    if clarifications:
        lines.append("Clarifications:")
        lines += [f"- Q: {c['question']} A: {c['answer']}" for c in clarifications]
    lines.append("Team (role: capabilities):")
    lines += [f"- {role}: {', '.join(caps) or '-'}" for role, caps in team]
    lines.append(f"Use at most {max_tasks} tasks.")
    software = is_software_team([r for r, _caps in team] + [c for _r, caps in team for c in caps])
    lines.append(PLAN_FORMAT if software else PLAN_FORMAT_BASE)
    return "\n".join(lines)


def replan_prompt(
    objective: str, failed: tuple[str, str, str, str], done: list[str], team: list[tuple[str, list[str]]]
) -> str:
    key, title, role, reason = failed
    lines = [
        REPLAN,
        f"Objective: {objective}",
        f"Failed task: {key} | {title} | role={role} | reason={reason}",
        f"Completed tasks: {', '.join(done) or '-'}",
    ]
    lines.append("Team (role: capabilities):")
    lines += [f"- {r}: {', '.join(c) or '-'}" for r, c in team]
    lines.append(
        'The failed task could not be done after retries. Reply with ONLY {"replacements": [{"id": "r1", "title": "...", "description": "...", "role": "...", "depends_on": []}]}: '
        "new tasks (new ids) that achieve the same goal another way."
    )
    return "\n".join(lines)


def worker_prompt(
    objective: str, key: str, title: str, description: str, attempt: int, files: list[str], feedback: str | None
) -> str:
    lines = [
        WORKER,
        f"Objective: {objective}",
        f"Task key: {key}",
        f"Task title: {title}",
        f"Task description: {description}",
        f"Attempt: {attempt}",
    ]
    lines.append(f"Files already in the repository: {', '.join(files) or '-'}")
    if feedback:
        lines.append(f"Review feedback: {feedback}")
    lines.append(
        'Reply with ONLY a JSON object: {"summary": "...", "files": [{"path": "relative/path.ext", "content": "full file text"}]}. Relative paths only; at most 20 files. Inside "content" escape double quotes as \\" and line breaks as \\n. Put the whole JSON object inside ONE ```json code fence (the chat page turns __name__ into bold text outside a code fence, which breaks Python code).'
    )
    return "\n".join(lines)


def reviewer_prompt(number: int, title: str, body: str, diff: str, strict: bool = False) -> str:
    lines = [REVIEWER, f"Pull request #{number}: {title}", f"Description: {body}", "Diff:", diff]
    lines.append(
        'Reply with ONLY a JSON object: {"verdict": "approve" | "request_changes", "summary": "...", "comments": ["..."]}.'
    )
    if strict:
        lines.append(STRICT_JSON)
    return "\n".join(lines)


def aggregator_prompt(objective: str, results: list[str]) -> str:
    return "\n".join(
        [
            AGGREGATOR,
            f"Objective: {objective}",
            "Results:",
            *[f"- {r}" for r in results],
            "Write a short summary of what was done for the owner.",
        ]
    )


def selector_prompt(title: str, candidates: list[tuple[str, str, str]]) -> str:
    lines = [SELECTOR, f"Task: {title}", "Candidates (agent_id | name | role):"]
    lines += [f"- {a} | {n} | {r}" for a, n, r in candidates]
    lines.append('Reply with ONLY {"agent_id": "<one of the ids above>"}.')
    return "\n".join(lines)


def field(text: str, name: str) -> str:
    """Value of a ``Name: value`` line in one of the prompts above (used by the scripted demo model)."""
    m = re.search(rf"^{re.escape(name)}:\s*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""
