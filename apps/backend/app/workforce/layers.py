"""Prompt layers: shared rules + a team type's templates + team facts filled in by the program.

Templates live in ``app/prompts``; ``{{name}}`` marks a value the program fills. Sections are XML-tagged blocks.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "prompts"
ENABLED_TEAM_TYPES = frozenset({"coding"})  # "osint" has a template but is not enabled
MODES = {
    "parallel": (
        "Parallel: up to {{max_concurrent}} workers run at the same time. Make tasks as independent as possible; "
        "each task owns its files exclusively."
    ),
    "sequential": (
        "Sequential: one task runs at a time, in dependency order. Each task builds on the merged results of the "
        "tasks before it."
    ),
}


def _read(*parts: str) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def render(text: str, **values: str | int) -> str:
    """Fill every ``{{name}}``. A name without a value is a bug: raise rather than send a half-filled prompt."""

    def fill(m: re.Match[str]) -> str:
        name = m.group(1)
        if name not in values:
            raise KeyError(f"prompt placeholder {{{{{name}}}}} has no value")
        return str(values[name])

    return re.sub(r"\{\{(\w+)\}\}", fill, text)


def team_template(team_type: str, name: str) -> str:
    if team_type not in ENABLED_TEAM_TYPES:
        raise ValueError(f"team type {team_type!r} is not enabled")
    return _read("teams", team_type, f"{name}.md")


def section(text: str, tag: str) -> str:
    """The body of one ``<tag>…</tag>`` block ('' when absent)."""
    m = re.search(rf"<{tag}>\n(.*?)\n</{tag}>", text, re.S)
    return m.group(1).strip("\n") if m else ""


def shared_section(tag: str) -> str:
    return section(_read("shared.md"), tag)


def mode_text(mode: str, max_concurrent: int) -> str:
    return render(MODES[mode if mode in MODES else "parallel"], max_concurrent=max_concurrent)


def team_text(workers: list[tuple[str, list[str]]]) -> str:
    return "\n".join(f"- {role}: {', '.join(caps) or '-'}" for role, caps in workers) or "-"


def manager_text(
    workers: list[tuple[str, list[str]]], *, mode: str = "parallel", max_concurrent: int | None = None, tools: str = ""
) -> str:
    """The whole manager guidance: the team layer filled in, then the shared layer."""
    limit = max_concurrent if max_concurrent is not None else max(len(workers), 1)
    body = render(
        team_template("coding", "manager"),
        workers=team_text(workers),
        mode=mode_text(mode, limit),
        max_concurrent=limit,
        tools=tools or "-",
    )
    return f"{body.rstrip()}\n\n{_read('shared.md').strip()}"
