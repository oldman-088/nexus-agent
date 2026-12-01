"""Pure workflow-definition logic: schema validation, graph rules, templates and sub-workflow expansion.

The contract (``packages/contracts/workflow.schema.json``) is shared with the Studio, which builds its forms from it.
A definition is a directed acyclic graph. Loops are not supported yet.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft7Validator

CONTRACTS = Path(__file__).resolve().parents[4] / "packages" / "contracts"
SCHEMA: dict[str, Any] = json.loads((CONTRACTS / "workflow.schema.json").read_text(encoding="utf-8"))
NODE_TYPES: dict[str, dict[str, Any]] = SCHEMA["x-node-types"]
TEMPLATES: list[dict[str, Any]] = json.loads((CONTRACTS / "workflow-templates.json").read_text(encoding="utf-8"))

_GRAPH = Draft7Validator(SCHEMA)
_CONFIG = {name: Draft7Validator(spec["config"]) for name, spec in NODE_TYPES.items()}
_REF = re.compile(r"\{\{\s*([A-Za-z0-9_\-.]+)\s*\}\}")
MAX_NODES = 100
MAX_DEPTH = 3
MAX_RENDERED = 100_000
SEP = "/"  # joins a sub-workflow node id to the ids inside it (node ids themselves cannot contain it)

Definition = dict[str, Any]


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    node_id: str | None = None
    edge_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "node_id": self.node_id, "edge_id": self.edge_id}


def refs_in(value: Any) -> set[str]:
    if isinstance(value, str):
        return {m.split(".")[0] for m in _REF.findall(value)}
    if isinstance(value, dict):
        return set().union(*(refs_in(v) for v in value.values()), set())
    if isinstance(value, list):
        return set().union(*(refs_in(v) for v in value), set())
    return set()


def ancestors(edges: list[dict[str, Any]], node_id: str) -> set[str]:
    parents: dict[str, list[str]] = {}
    for e in edges:
        parents.setdefault(e["target"], []).append(e["source"])
    seen: set[str] = set()
    stack = list(parents.get(node_id, []))
    while stack:
        n = stack.pop()
        if n not in seen:
            seen.add(n)
            stack.extend(parents.get(n, []))
    return seen


def cyclic_nodes(ids: list[str], edges: list[dict[str, Any]]) -> set[str]:
    """Kahn's algorithm: whatever cannot be ordered is on, or behind, a cycle."""
    degree = {i: 0 for i in ids}
    out: dict[str, list[str]] = {i: [] for i in ids}
    for e in edges:
        if e["source"] in degree and e["target"] in degree:
            out[e["source"]].append(e["target"])
            degree[e["target"]] += 1
    queue = [i for i, d in degree.items() if d == 0]
    while queue:
        n = queue.pop()
        degree.pop(n)
        for m in out[n]:
            degree[m] -= 1
            if degree[m] == 0:
                queue.append(m)
    return set(degree)


def validate(definition: Any) -> list[Issue]:
    """Everything that can be checked without the database."""
    errors = sorted(_GRAPH.iter_errors(definition), key=lambda e: [str(p) for p in e.path])
    if errors:
        out = []
        for err in errors[:20]:
            path = list(err.path)
            node_id = edge_id = None
            if len(path) >= 2 and path[0] in ("nodes", "edges"):
                item = definition[path[0]][path[1]]
                found = item.get("id") if isinstance(item, dict) else None
                node_id, edge_id = (found, None) if path[0] == "nodes" else (None, found)
            where = "/".join(str(p) for p in path) or "definition"
            out.append(Issue("schema", f"{where}: {err.message}", node_id, edge_id))
        return out

    issues: list[Issue] = []
    nodes: list[dict[str, Any]] = definition["nodes"]
    edges: list[dict[str, Any]] = definition["edges"]
    by_id: dict[str, dict[str, Any]] = {}
    for n in nodes:
        if n["id"] in by_id:
            issues.append(Issue("duplicate_id", f"Two nodes use the id {n['id']}.", n["id"]))
        by_id[n["id"]] = n
        if n["id"] in ("input", "previous"):
            issues.append(Issue("reserved_id", f"{n['id']} is a reserved name.", n["id"]))
    starts = [n for n in nodes if n["type"] == "start"]
    if len(starts) != 1:
        issues.append(Issue("start_count", "A workflow needs exactly one Start node."))
    if not any(n["type"] == "end" for n in nodes):
        issues.append(Issue("no_end", "A workflow needs at least one End node."))

    seen_edges: set[str] = set()
    seen_links: set[tuple[str, str, str | None]] = set()
    for e in edges:
        eid = e["id"]
        if eid in seen_edges:
            issues.append(Issue("duplicate_edge", f"Two connections use the id {eid}.", edge_id=eid))
        seen_edges.add(eid)
        src, dst = by_id.get(e["source"]), by_id.get(e["target"])
        if src is None or dst is None:
            issues.append(Issue("dangling_edge", "A connection points to a missing node.", edge_id=eid))
            continue
        branches = NODE_TYPES[src["type"]]["branches"]
        branch = e.get("branch")
        if branches and branch not in branches:
            issues.append(Issue("bad_branch", f"Connect from one of: {', '.join(branches)}.", src["id"], eid))
        if not branches and branch:
            issues.append(Issue("bad_branch", "This node has a single output.", src["id"], eid))
        if dst["type"] == "start":
            issues.append(Issue("into_start", "Nothing can lead into Start.", dst["id"], eid))
        if src["type"] == "end":
            issues.append(Issue("from_end", "End has no output.", src["id"], eid))
        link = (e["source"], e["target"], branch)
        if link in seen_links:
            issues.append(Issue("duplicate_edge", "These nodes are already connected.", src["id"], eid))
        seen_links.add(link)

    for nid in sorted(cyclic_nodes(list(by_id), edges)):
        issues.append(Issue("cycle", "This node is part of a loop, which is not supported yet.", nid))

    incoming = {e["target"] for e in edges}
    outgoing = {e["source"] for e in edges}
    reachable = {s["id"] for s in starts} | {n for n in by_id if any(s["id"] in ancestors(edges, n) for s in starts)}
    for n in by_id.values():
        nid, kind = n["id"], n["type"]
        for err in _CONFIG[kind].iter_errors(n["config"]):
            field = "/".join(str(p) for p in err.path)
            issues.append(Issue("config", f"{field}: {err.message}" if field else err.message, nid))
        if kind != "start" and nid not in incoming:
            issues.append(Issue("no_input", "Nothing leads into this node.", nid))
        elif starts and nid not in reachable:
            issues.append(Issue("unreachable", "Start does not lead to this node.", nid))
        if kind != "end" and nid not in outgoing:
            issues.append(Issue("no_output", "This node leads nowhere.", nid))
        if kind == "merge" and sum(1 for e in edges if e["target"] == nid) < 2:
            issues.append(Issue("merge_inputs", "Merge needs at least two incoming connections.", nid))
        unknown = refs_in(n["config"]) - {"input", "previous"} - ancestors(edges, nid)
        for ref in sorted(unknown):
            issues.append(Issue("unknown_ref", f"{{{{{ref}}}}} does not refer to an earlier node.", nid))
    return issues


# ---------------------------------------------------------------------------- templates
def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def render(template: str, values: dict[str, Any]) -> str:
    """Replace ``{{name}}`` / ``{{name.key}}``. Plain substitution: nothing is evaluated. Missing values are empty."""

    def sub(m: re.Match[str]) -> str:
        head, *path = m.group(1).split(".")
        value = values.get(head)
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        return "" if value is None else _text(value)

    return _REF.sub(sub, template)[:MAX_RENDERED]


def render_deep(value: Any, values: dict[str, Any]) -> Any:
    if isinstance(value, str):
        return render(value, values)
    if isinstance(value, dict):
        return {k: render_deep(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [render_deep(v, values) for v in value]
    return value


# ---------------------------------------------------------------------------- sub-workflows
class ExpansionError(Exception):
    def __init__(self, issue: Issue) -> None:
        super().__init__(issue.message)
        self.issue = issue


def expand(definition: Definition, children: dict[tuple[str, int], Definition]) -> Definition:
    """Inline every sub-workflow so the whole run is one graph (one checkpoint history, visible node by node).

    A sub-workflow node ``s`` becomes ``s/…``: an entry node holding the rendered input, the child's nodes, and an
    exit node that keeps the id ``s`` so later references to ``{{s}}`` read the child's result. Each flat node has a
    ``scope`` prefix that its template references are resolved in.
    """
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def walk(d: Definition, prefix: str, input_from: str | None, depth: int, owner: str | None) -> None:
        for n in d["nodes"]:
            fid = prefix + n["id"]
            label = n.get("label") or ""
            if n["type"] != "subworkflow":
                flat = {"id": fid, "type": n["type"], "label": label, "config": n["config"], "scope": prefix}
                if prefix and n["type"] == "start":
                    flat.update(type="sub_start", input_from=input_from)
                if prefix and n["type"] == "end":
                    flat.update(type="sub_end")
                nodes.append(flat)
                continue
            top = owner or fid
            key = (n["config"]["workflow_id"], n["config"]["version"])
            child = children.get(key)
            if child is None:
                raise ExpansionError(
                    Issue("unknown_subworkflow", "That published workflow version was not found.", top)
                )
            if depth >= MAX_DEPTH:
                raise ExpansionError(Issue("too_deep", f"Sub-workflows nest at most {MAX_DEPTH} levels.", top))
            entry = fid + SEP + "__in"
            nodes.append({"id": entry, "type": "sub_input", "label": label, "config": n["config"], "scope": prefix})
            inner = fid + SEP
            walk(child, inner, entry, depth + 1, top)
            nodes.append({"id": fid, "type": "sub_output", "label": label, "config": {}, "scope": prefix})
            start = next(c for c in child["nodes"] if c["type"] == "start")
            edges.append({"source": entry, "target": inner + start["id"], "branch": None})
            for c in child["nodes"]:
                if c["type"] == "end":
                    edges.append({"source": inner + c["id"], "target": fid, "branch": None})
        subs = {n["id"] for n in d["nodes"] if n["type"] == "subworkflow"}
        for e in d["edges"]:
            target = prefix + e["target"] + (SEP + "__in" if e["target"] in subs else "")
            edges.append({"source": prefix + e["source"], "target": target, "branch": e.get("branch")})

    walk(definition, "", None, 0, None)
    if len(nodes) > MAX_NODES * 2:
        raise ExpansionError(Issue("too_large", "The workflow is too large once sub-workflows are included."))
    return {"nodes": nodes, "edges": edges}


def subworkflow_keys(definition: Definition) -> set[tuple[str, int]]:
    return {
        (n["config"]["workflow_id"], n["config"]["version"])
        for n in definition.get("nodes", [])
        if n.get("type") == "subworkflow" and "version" in n.get("config", {}) and "workflow_id" in n["config"]
    }
