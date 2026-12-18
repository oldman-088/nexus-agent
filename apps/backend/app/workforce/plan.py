"""Plan parsing and validation (pure functions, no I/O)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.software_team.gitrepo import UnsafePath, safe_path

MAX_TASKS = 20
KEY_OK = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,19}$")
_FRONT = re.compile(r"\b(frontend|front-end|ui|react|css|web page|component|screen)\b", re.I)
_BACK = re.compile(r"\b(backend|back-end|api|server|database|endpoint|service)\b", re.I)
_CONTRACT = re.compile(r"\b(contract|schema|interface|openapi|spec(ification)?)\b", re.I)


# Roles of a software team. The frontend/backend contract hint and warning only make sense when one of them is present.
SOFTWARE_ROLES = frozenset({"coder", "frontend", "backend", "developer", "engineer"})


def is_software_team(roles: set[str] | list[str]) -> bool:
    return any(r in SOFTWARE_ROLES for r in roles)


class PlanError(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class PlanTask:
    key: str
    title: str
    description: str
    role: str
    depends_on: list[str] = field(default_factory=list)
    # Short, checkable "done when" statements. Optional; carried by the plan, not yet stored (needs a DB migration).
    acceptance: list[str] = field(default_factory=list)
    owns: list[str] = field(default_factory=list)  # the only files the task writes (empty: not limited)
    reads: list[str] = field(default_factory=list)  # files its worker has to see
    edits_tests: bool = False
    contracts: list[str] = field(default_factory=list)  # the text of the contracts this task needs


def _first_value(text: str) -> Any:
    start = min((i for i in (text.find("{"), text.find("[")) if i != -1), default=-1)
    if start == -1:
        raise ValueError("no JSON found")
    value, _end = json.JSONDecoder().raw_decode(text[start:])
    return value


def extract_json(text: str) -> Any:
    """First JSON value in a model reply (tolerates code fences and surrounding prose).

    The reply itself is read first: a JSON string may hold a ``` (a README with a code block), and taking the text
    between the first two fences would cut the value there. The fenced part is only a fallback for prose with braces
    before the fence. Only the first value of each candidate is taken, never a fragment found further in."""
    body = text.strip()
    candidates = [body]
    fence = re.search(r"```(?:json)?\s*(.*?)```", body, re.S | re.I)
    if fence:
        candidates.append(fence.group(1).strip())
    error: ValueError = ValueError("no JSON found")
    for candidate in candidates:
        try:
            return _first_value(candidate)
        except ValueError as exc:  # json.JSONDecodeError is a ValueError
            error = exc
    raise error


_FILE_HEAD = re.compile(r'"path"\s*:\s*"([^"\n]+)"\s*,\s*"content"\s*:\s*"')
_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "n": "\n", "r": "\r", "t": "\t"}


def lenient_worker_json(text: str) -> dict[str, Any] | None:
    """Rescue a worker reply whose JSON is broken, typically code with unescaped double quotes in ``content``.

    Reads ``summary`` and every ``{"path": ..., "content": ...}`` pair by their keys instead of by JSON syntax.
    Returns None when no file can be found, or when a file is not closed the way the format closes it (a reply cut
    off in the middle): a half file is refused, never merged.
    """
    body = text.strip()
    opening = re.match(r"```(?:json)?[ \t]*\n?", body, re.I)  # one fence around the whole reply, not a fence inside it
    if opening:
        body = body[opening.end() :]
        body = re.sub(r"\n?```\s*$", "", body)
    heads = list(_FILE_HEAD.finditer(body))
    if not heads:
        return None
    files: list[dict[str, str]] = []
    for i, h in enumerate(heads):
        last = i == len(heads) - 1
        seg = body[h.end() : heads[i + 1].start() if not last else len(body)].rstrip()
        closing = re.search(r'"\s*\}\s*\]\s*\}\s*$' if last else r'"\s*\}\s*,?\s*\{?\s*$', seg)
        if closing is None:
            return None
        seg = seg[: closing.start()]
        content = re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(0)), seg)
        files.append({"path": h.group(1), "content": content})
    summary = re.search(r'"summary"\s*:\s*"((?:[^"\\]|\\.)*)"', body)
    return {"summary": summary.group(1) if summary else "", "files": files}


def find_cycle(deps: dict[str, list[str]]) -> list[str] | None:
    """Kahn's algorithm. Returns the keys left in a cycle, or None when the graph is acyclic."""
    indegree = {k: 0 for k in deps}
    children: dict[str, list[str]] = {k: [] for k in deps}
    for k, ds in deps.items():
        for d in ds:
            if d in deps:
                indegree[k] += 1
                children[d].append(k)
    queue = [k for k, n in indegree.items() if n == 0]
    seen = 0
    while queue:
        k = queue.pop()
        seen += 1
        for c in children[k]:
            indegree[c] -= 1
            if indegree[c] == 0:
                queue.append(c)
    if seen == len(deps):
        return None
    return sorted(k for k, n in indegree.items() if n > 0)


def _reachable(deps: dict[str, list[str]], start: str) -> set[str]:
    out: set[str] = set()
    stack = [start]
    while stack:
        k = stack.pop()
        for d in deps.get(k, []):
            if d not in out:
                out.add(d)
                stack.append(d)
    return out


def contract_warning(tasks: list[PlanTask]) -> bool:
    """True when frontend and backend tasks exist, none is about a contract and none depends on the other side."""
    text = {t.key: f"{t.role} {t.title} {t.description}" for t in tasks}
    front = [t.key for t in tasks if t.role == "frontend" or _FRONT.search(text[t.key])]
    back = [t.key for t in tasks if t.role == "backend" or _BACK.search(text[t.key])]
    front, back = [k for k in front if k not in back], [k for k in back if k not in front]
    if not front or not back:
        return False
    if any(_CONTRACT.search(f"{t.title} {t.description}") for t in tasks):
        return False
    deps = {t.key: t.depends_on for t in tasks}
    linked = any(_reachable(deps, f) & set(back) for f in front) or any(_reachable(deps, b) & set(front) for b in back)
    return not linked


def read_contracts(raw: Any) -> dict[str, str]:
    """The plan's shared contracts: ``[{"id": "c1", "text": "..."}]`` -> {id: text}. Bad entries are errors."""
    if raw in (None, []):
        return {}
    if not isinstance(raw, list):
        raise PlanError(["contracts must be a list of {id, text}"])
    out: dict[str, str] = {}
    for i, c in enumerate(raw):
        cid = str(c.get("id") or "") if isinstance(c, dict) else ""
        text = str(c.get("text") or "").strip() if isinstance(c, dict) else ""
        if not KEY_OK.match(cid) or not text or cid in out:
            raise PlanError([f"contract {i + 1}: a unique id and a text are required"])
        out[cid] = text[:3000]
    return out


def validate_tasks(
    raw: Any,
    roles: set[str],
    *,
    existing: set[str] | None = None,
    max_tasks: int = MAX_TASKS,
    contracts: dict[str, str] | None = None,
) -> tuple[list[PlanTask], list[str]]:
    """Validate a list of task dicts. ``existing`` are keys of tasks already in the mission (for replans)."""
    problems: list[str] = []
    if not isinstance(raw, list) or not raw:
        raise PlanError(["the plan needs a non-empty list of tasks"])
    if len(raw) > max_tasks:
        raise PlanError([f"too many tasks ({len(raw)} > {max_tasks})"])
    existing = existing or set()
    tasks: list[PlanTask] = []
    keys: set[str] = set()
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            problems.append(f"task {i + 1} is not an object")
            continue
        key = str(item.get("id") or item.get("key") or "")
        title = str(item.get("title") or "").strip()
        if not KEY_OK.match(key):
            problems.append(f"task {i + 1}: bad id {key!r}")
            continue
        if key in keys or key in existing:
            problems.append(f"duplicate task id {key}")
            continue
        if not title or len(title) > 200:
            problems.append(f"{key}: a title of 1 to 200 characters is required")
            continue
        role = str(item.get("role") or "").strip().lower()
        deps = item.get("depends_on") or []
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            problems.append(f"{key}: depends_on must be a list of task ids")
            continue
        acc_raw = item.get("acceptance") or []
        if isinstance(acc_raw, str):
            acc_raw = [acc_raw]
        if not isinstance(acc_raw, list) or not all(isinstance(a, str) for a in acc_raw):
            problems.append(f"{key}: acceptance must be a list of short statements")
            continue
        acceptance = [a.strip()[:300] for a in acc_raw if a.strip()][:8]
        paths: dict[str, list[str]] = {}
        for name in ("owns", "reads"):
            raw_paths = item.get(name) or []
            if not isinstance(raw_paths, list) or not all(isinstance(p, str) for p in raw_paths):
                problems.append(f"{key}: {name} must be a list of file paths")
                raw_paths = []
            paths[name] = list(dict.fromkeys(p.strip() for p in raw_paths if p.strip()))[:30]
            for p in paths[name]:
                try:
                    safe_path(p)
                except UnsafePath:
                    problems.append(f"{key}: {name}: {p!r} is not an allowed relative file path")
        wanted = item.get("contracts") or []
        if not isinstance(wanted, list) or not all(isinstance(c, str) for c in wanted):
            problems.append(f"{key}: contracts must be a list of contract ids")
            wanted = []
        known = contracts or {}
        problems += [f"{key}: unknown contract {c}" for c in wanted if c not in known]
        if role not in roles:
            problems.append(
                f"{key}: no team member has the role or capability {role!r} (available: {', '.join(sorted(roles))})"
            )
        keys.add(key)
        tasks.append(
            PlanTask(
                key,
                title,
                str(item.get("description") or "")[:4000],
                role,
                list(dict.fromkeys(deps)),
                acceptance,
                paths["owns"],
                paths["reads"],
                item.get("edits_tests") is True,
                [known[c] for c in dict.fromkeys(wanted) if c in known],
            )
        )
    for t in tasks:
        for d in t.depends_on:
            if d == t.key:
                problems.append(f"{t.key} depends on itself")
            elif d not in keys and d not in existing:
                problems.append(f"{t.key} depends on unknown task {d}")
    if not problems:
        cycle = find_cycle({t.key: [d for d in t.depends_on if d in keys] for t in tasks})
        if cycle:
            problems.append(f"the task graph has a cycle involving: {', '.join(cycle)}")
    if not problems:
        order = {t.key: t.depends_on for t in tasks}
        for i, a in enumerate(tasks):
            for b in tasks[i + 1 :]:
                shared = sorted(set(a.owns) & set(b.owns))
                if shared and b.key not in _reachable(order, a.key) and a.key not in _reachable(order, b.key):
                    problems.append(
                        f"{a.key} and {b.key} can run at the same time but both own {', '.join(shared)}: "
                        "give it to one of them, or make one depend on the other"
                    )
    if problems:
        raise PlanError(problems)
    warnings = ["missing_shared_contract"] if is_software_team(roles) and contract_warning(tasks) else []
    return tasks, warnings


_FILE_WORD = re.compile(
    r"(?<![\w./-])[\w][\w./-]*\.(?:py|pyi|js|jsx|ts|tsx|md|json|toml|ya?ml|txt|html|css|sh|cfg|ini)\b"
)
_SQUEEZE = re.compile(r"[_*]")


def _squeezed(path: str) -> str:
    return _SQUEEZE.sub("", path).lower()


def check_paths(tasks: list[PlanTask], repo_files: list[str]) -> list[str]:
    """What a chat page can do to a plan without breaking its JSON: ``__init__.py`` is read as bold and comes back as
    ``init.py``. Every path a plan names (owned, read, or written in a description) is compared with the repository's
    files and with the plan's own paths; a path that is the same name but for its underscores or asterisks is refused
    with the name it was probably meant to be, and a file the plan reads must exist or be created by a task."""
    known = set(repo_files)
    planned = {p for t in tasks for p in t.owns}
    everything = known | planned
    squeezed: dict[str, set[str]] = {}
    for path in everything:
        squeezed.setdefault(_squeezed(path), set()).add(path)
        squeezed.setdefault(_squeezed(path.rsplit("/", 1)[-1]), set()).add(path)
    problems: list[str] = []

    def damaged(owner: str, path: str) -> bool:
        if path in known:
            return False  # a file that is in the repository is never "damaged"
        base = path.rsplit("/", 1)[-1]
        near = sorted((squeezed.get(_squeezed(path), set()) | squeezed.get(_squeezed(base), set())) - {path})
        if base == "init.py":
            near = near or [path.rsplit("/", 1)[0] + "/__init__.py" if "/" in path else "__init__.py"]
        if near:
            problems.append(
                f"{owner}: {path!r} looks damaged (the page drops underscores and asterisks); "
                f"did you mean {near[0]!r}? Write the exact name"
            )
        return bool(near)

    for t in tasks:
        for name, paths in (("owns", t.owns), ("reads", t.reads)):
            for path in paths:
                if not damaged(f"{t.key}: {name}", path) and name == "reads" and path not in everything:
                    problems.append(f"{t.key}: reads {path!r}, which is not in the repository and no task creates it")
        text = "\n".join([t.title, t.description, *t.acceptance])
        for word in dict.fromkeys(_FILE_WORD.findall(text)):
            damaged(f"{t.key}: description", word)
    return list(dict.fromkeys(problems))


def parse_planner_reply(
    text: str, roles: set[str], *, existing: set[str] | None = None
) -> tuple[str | None, list[PlanTask], list[str]]:
    """Returns (clarification question, tasks, warnings). A clarification means: ask the owner before planning."""
    try:
        data = extract_json(text)
    except ValueError as exc:
        raise PlanError(["the reply was not valid JSON"]) from exc
    if not isinstance(data, dict):
        raise PlanError(["the reply must be a JSON object"])
    question = data.get("clarification")
    if isinstance(question, str) and question.strip():
        return question.strip()[:1000], [], []
    tasks, warnings = validate_tasks(
        data.get("tasks", data.get("replacements")),
        roles,
        existing=existing,
        contracts=read_contracts(data.get("contracts")),
    )
    return None, tasks, warnings
