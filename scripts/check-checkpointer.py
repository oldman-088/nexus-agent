"""Interrupt and resume a tiny workflow graph with the real checkpointer of the given database URL."""

from __future__ import annotations

import asyncio
import sys
import uuid
from typing import Any

from app.workflows.compiler import compile_graph
from app.workflows.engine import open_checkpointer
from langgraph.types import Command, interrupt


async def main(url: str) -> None:
    flat = {
        "nodes": [{"id": i, "type": "parallel", "label": "", "config": {}, "scope": ""} for i in ("a", "b")],
        "edges": [{"source": "a", "target": "b", "branch": None}],
    }

    async def execute(node: dict[str, Any], _values: dict[str, Any]) -> tuple[Any, str | None]:
        return (interrupt("wait") if node["id"] == "b" else "a"), None

    async def skip(_node: dict[str, Any]) -> None:
        return None

    config = {"configurable": {"thread_id": uuid.uuid4().hex}}
    async with open_checkpointer(url) as saver:
        graph = compile_graph(flat, execute, skip, saver)
        await graph.ainvoke({"input": "", "outputs": {}, "branches": {}, "skipped": {}}, config)
    async with open_checkpointer(url) as saver:  # a new connection, as after a restart
        graph = compile_graph(flat, execute, skip, saver)
        assert (await graph.aget_state(config)).next, "the interrupt was not persisted"
        result = await graph.ainvoke(Command(resume="ok"), config)
    assert result["outputs"] == {"a": "a", "b": "ok"}, result
    print("checkpointer: interrupt persisted and resumed")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
