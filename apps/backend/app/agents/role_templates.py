"""Role templates and team profiles: the data that makes an agent or a team specialised.

The backend is the source of truth for *what a role may do* (its tools and limits) and for which roles make up a team.
The words shown to people (name, goal, instructions) stay in the interface's translations.
Tool names here are only requests: saving an agent still checks every tool against the registered tools
(``services.agents._check_refs``), and the runtime enforces them, so a template can never grant more than exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.tools.sandbox import SANDBOX_TOOLS

# These tools act inside a run's sandbox workspace and report "sandbox_unavailable" when Docker is not usable.
SANDBOX_TOOL_NAMES = frozenset(t.name for t in SANDBOX_TOOLS)


@dataclass(frozen=True)
class RoleTemplate:
    id: str
    color: str
    tools: tuple[str, ...] = ()
    limits: dict[str, int] = field(default_factory=dict)

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "color": self.color,
            "tools": list(self.tools),
            "limits": dict(self.limits),
            # Informational: the tools are only requests, and these ones fail cleanly (not silently) without a sandbox.
            "requires_sandbox": any(t in SANDBOX_TOOL_NAMES for t in self.tools),
        }


@dataclass(frozen=True)
class TeamProfile:
    """A kind of team: which template fills the manager, the workers and the reviewer, and the worker's team role."""

    id: str
    manager: str
    worker: str
    reviewer: str
    worker_role: str

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "manager": self.manager,
            "worker": self.worker,
            "reviewer": self.reviewer,
            "worker_role": self.worker_role,
        }


# The first six are the original templates, unchanged.
TEMPLATES: dict[str, RoleTemplate] = {
    t.id: t
    for t in (
        RoleTemplate("blank", "#6aa6ff"),
        RoleTemplate("manager", "#f5a524", ("todo_update",), {"max_steps": 30, "max_tool_calls": 30}),
        RoleTemplate(
            "coder",
            "#6aa6ff",
            ("file_read", "file_write", "python_exec", "shell", "git_commit", "todo_update"),
            {"max_steps": 50, "max_tool_calls": 60, "timeout_s": 3600},
        ),
        RoleTemplate("reviewer", "#a78bfa", ("file_read", "todo_update"), {"max_steps": 30, "max_tool_calls": 30}),
        RoleTemplate(
            "researcher", "#34d399", ("http_get", "current_time", "calculator"), {"max_steps": 30, "max_tool_calls": 40}
        ),
        RoleTemplate("writer", "#f472b6", ("file_write",), {"max_steps": 20, "max_tool_calls": 20}),
        # Added for non-software teams.
        RoleTemplate(
            "analyst",
            "#22d3ee",
            ("file_read", "file_write", "python_exec", "calculator"),
            {"max_steps": 40, "max_tool_calls": 50, "timeout_s": 1800},
        ),
        RoleTemplate(
            "operator",
            "#fb923c",
            ("file_read", "file_write", "shell", "todo_update"),
            {"max_steps": 40, "max_tool_calls": 50, "timeout_s": 1800},
        ),
        # Specialists (the interface has the texts for these; see apps/web templates).
        RoleTemplate(
            "architect", "#818cf8", ("file_read", "file_write", "todo_update"), {"max_steps": 30, "max_tool_calls": 30}
        ),
        RoleTemplate(
            "frontend",
            "#38bdf8",
            ("file_read", "file_write", "python_exec", "shell", "git_commit", "todo_update"),
            {"max_steps": 50, "max_tool_calls": 60, "timeout_s": 3600},
        ),
        RoleTemplate(
            "backend",
            "#4ade80",
            ("file_read", "file_write", "python_exec", "shell", "git_commit", "todo_update"),
            {"max_steps": 50, "max_tool_calls": 60, "timeout_s": 3600},
        ),
        RoleTemplate(
            "osint", "#fbbf24", ("http_get", "current_time", "file_write"), {"max_steps": 30, "max_tool_calls": 40}
        ),
        RoleTemplate("security", "#f87171", ("file_read", "todo_update"), {"max_steps": 30, "max_tool_calls": 30}),
        RoleTemplate("designer", "#e879f9", ("file_write",), {"max_steps": 20, "max_tool_calls": 20}),
        RoleTemplate(
            "qa",
            "#2dd4bf",
            ("file_read", "python_exec", "shell", "todo_update"),
            {"max_steps": 40, "max_tool_calls": 50, "timeout_s": 1800},
        ),
        RoleTemplate(
            "devops",
            "#a3e635",
            ("file_read", "file_write", "shell", "todo_update"),
            {"max_steps": 40, "max_tool_calls": 50, "timeout_s": 1800},
        ),
    )
}

PROFILES: dict[str, TeamProfile] = {
    p.id: p
    for p in (
        TeamProfile("software", "manager", "coder", "reviewer", "coder"),
        TeamProfile("research", "manager", "researcher", "reviewer", "researcher"),
        TeamProfile("analysis", "manager", "analyst", "reviewer", "analyst"),
        TeamProfile("automation", "manager", "operator", "reviewer", "operator"),
        TeamProfile("frontend", "manager", "frontend", "reviewer", "frontend"),
        TeamProfile("backend", "manager", "backend", "reviewer", "backend"),
        TeamProfile("osint", "manager", "osint", "reviewer", "osint"),
        TeamProfile("cybersecurity", "manager", "security", "reviewer", "cybersecurity"),
        TeamProfile("design", "manager", "designer", "reviewer", "designer"),
        TeamProfile("qa", "manager", "qa", "reviewer", "qa"),
        TeamProfile("devops", "manager", "devops", "reviewer", "devops"),
        TeamProfile("writing", "manager", "writer", "reviewer", "writer"),
        TeamProfile("architecture", "manager", "architect", "reviewer", "architect"),
    )
}


def catalog() -> dict[str, Any]:
    return {
        "templates": [t.view() for t in TEMPLATES.values()],
        "team_profiles": [p.view() for p in PROFILES.values()],
    }
