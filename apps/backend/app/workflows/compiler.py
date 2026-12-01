"""Definition -> LangGraph ``StateGraph``.

Every node runs exactly once, after all of its predecessors. A node whose incoming connections are all inactive
(the other branch of a condition or approval) is marked *skipped* and passes that on. Joins therefore never
deadlock and parallel branches run concurrently in the same LangGraph step.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph


def _merge(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {**left, **right}


class WorkflowState(TypedDict):
    input: str
    outputs: Annotated[dict[str, Any], _merge]
    branches: Annotated[dict[str, str], _merge]
    skipped: Annotated[dict[str, bool], _merge]


# (node, template values, active inputs) -> (output, chosen branch or None)
Execute = Callable[[dict[str, Any], dict[str, Any]], Awaitable[tuple[Any, str | None]]]
Skip = Callable[[dict[str, Any]], Awaitable[None]]


def _values(state: WorkflowState, node: dict[str, Any], active: list[str]) -> dict[str, Any]:
    """What ``{{…}}`` can refer to from inside ``node`` (names are local to the node's sub-workflow scope)."""
    scope = node["scope"]
    outputs = state["outputs"]
    local = {k[len(scope) :]: v for k, v in outputs.items() if k.startswith(scope) and "/" not in k[len(scope) :]}
    if scope:
        local["input"] = outputs.get(scope + "__in", "")
    else:
        local["input"] = state["input"]
    previous = {k.removeprefix(scope): outputs.get(k) for k in active}
    local["previous"] = next(iter(previous.values())) if len(previous) == 1 else previous
    return local


def _node_fn(
    node: dict[str, Any], incoming: list[dict[str, Any]], execute: Execute, skip: Skip
) -> Callable[[WorkflowState], Awaitable[dict[str, Any]]]:
    nid = node["id"]

    async def run(state: WorkflowState) -> dict[str, Any]:
        active = [
            e["source"]
            for e in incoming
            if not state["skipped"].get(e["source"])
            and (e.get("branch") is None or state["branches"].get(e["source"]) == e["branch"])
        ]
        if incoming and not active:
            await skip(node)
            return {"skipped": {nid: True}}
        values = _values(state, node, active)
        if node["type"] == "sub_output":
            # the result of a sub-workflow is what its End node(s) produced
            results = [state["outputs"][s] for s in active]
            values["previous"] = results[0] if len(results) == 1 else results
        if node["type"] == "sub_start":
            values["previous"] = state["outputs"].get(node["input_from"], "")
        output, branch = await execute(node, values)
        update: dict[str, Any] = {"outputs": {nid: output}}
        if branch is not None:
            update["branches"] = {nid: branch}
        return update

    return run


def compile_graph(flat: dict[str, Any], execute: Execute, skip: Skip, checkpointer: Any) -> Any:
    graph: Any = StateGraph(WorkflowState)
    incoming: dict[str, list[dict[str, Any]]] = {n["id"]: [] for n in flat["nodes"]}
    sources: set[str] = set()
    for e in flat["edges"]:
        incoming[e["target"]].append(e)
        sources.add(e["source"])
    # LangGraph reserves some characters in node names, so nodes are named by position.
    names = {n["id"]: f"n{i}" for i, n in enumerate(flat["nodes"])}
    for n in flat["nodes"]:
        graph.add_node(names[n["id"]], _node_fn(n, incoming[n["id"]], execute, skip))
    for n in flat["nodes"]:
        preds = sorted({names[e["source"]] for e in incoming[n["id"]]})
        if not preds:
            graph.add_edge(START, names[n["id"]])
        elif len(preds) == 1:
            graph.add_edge(preds[0], names[n["id"]])
        else:
            graph.add_edge(preds, names[n["id"]])  # waits for all of them
        if n["id"] not in sources:
            graph.add_edge(names[n["id"]], END)
    return graph.compile(checkpointer=checkpointer)
