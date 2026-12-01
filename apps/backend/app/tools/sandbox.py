"""Tools that act inside the run's sandbox. Without Docker they report that they are unavailable."""

from __future__ import annotations

from typing import Any

from app.sandbox.docker import ExecResult, SandboxError
from app.sandbox.mirror import MirrorError

from .registry import ToolContext, ToolDef, ToolError

MODEL_OUTPUT = 8000
TOOL_TIMEOUT_S = 700.0  # covers a first-time image build; each command has its own much shorter limit


def _workspace(ctx: ToolContext) -> Any:
    if ctx.workspace is None:
        raise ToolError("sandbox_unavailable", "There is no sandbox for this call.")
    return ctx.workspace


def _result(r: ExecResult) -> dict[str, Any]:
    return {
        "exit_code": r.exit_code,
        "output": r.output[-MODEL_OUTPUT:],
        "truncated": r.truncated or len(r.output) > MODEL_OUTPUT,
        "timed_out": r.timed_out,
    }


async def _guard(awaitable: Any) -> Any:
    try:
        return await awaitable
    except SandboxError as exc:
        raise ToolError(exc.code, exc.message) from exc
    except MirrorError as exc:
        raise ToolError("invalid_path", str(exc)) from exc


async def python_exec(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    ws = _workspace(ctx)
    code = str(args["code"])
    return _result(await _guard(ws.manager.execute(ws.ref, "python", ["python3", "-u", "-"], code, code)))


async def shell(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    ws = _workspace(ctx)
    command = str(args["command"])
    return _result(await _guard(ws.manager.execute(ws.ref, "shell", ["bash", "-s"], command, command)))


async def file_write(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    ws = _workspace(ctx)
    path = await _guard(ws.manager.write(ws.ref, str(args["path"]), str(args["content"])))
    return {"path": path, "chars": len(str(args["content"]))}


async def file_read(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    ws = _workspace(ctx)
    try:
        data, size = ws.manager.read(ws.ref, str(args["path"]))
    except MirrorError as exc:
        raise ToolError("not_found", str(exc)) from exc
    text = data.decode("utf-8", "replace")
    return {"content": text[:MODEL_OUTPUT], "size": size, "truncated": len(text) > MODEL_OUTPUT or size > len(data)}


async def file_list(_args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    ws = _workspace(ctx)
    return {"files": ws.manager.listing(ws.ref.run_id)[:200]}


async def git_commit(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    ws = _workspace(ctx)
    return _result(await _guard(ws.manager.commit(ws.ref, str(args["message"]))))


async def artifact_save(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    ws = _workspace(ctx)
    return await _guard(ws.manager.save_artifact(ws.ref, str(args["path"])))  # type: ignore[no-any-return]


async def todo_update(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    ws = _workspace(ctx)
    items = [{"text": str(i["text"]), "done": bool(i.get("done", False))} for i in args["items"]]
    await ws.manager.set_todos(ws.ref, items)
    return {"items": len(items)}


def _schema(**props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_PATH = {"type": "string", "minLength": 1, "maxLength": 300}


def _tool(name: str, description: str, schema: dict[str, Any], handler: Any, risk: str = "low") -> ToolDef:
    return ToolDef(name, description, schema, handler, risk=risk, timeout_s=TOOL_TIMEOUT_S)


SANDBOX_TOOLS: tuple[ToolDef, ...] = (
    _tool(
        "python_exec",
        "Run Python code in the isolated sandbox (no network). The working directory is the workspace.",
        _schema(code={"type": "string", "minLength": 1, "maxLength": 50_000}),
        python_exec,
        "medium",
    ),
    _tool(
        "shell",
        "Run a bash script in the isolated sandbox (no network). The working directory is the workspace.",
        _schema(command={"type": "string", "minLength": 1, "maxLength": 20_000}),
        shell,
        "medium",
    ),
    _tool(
        "file_write",
        "Create or replace a text file in the workspace.",
        _schema(path=_PATH, content={"type": "string", "maxLength": 100_000}),
        file_write,
    ),
    _tool("file_read", "Read a file of the workspace.", _schema(path=_PATH), file_read),
    _tool("file_list", "List the files of the workspace.", _schema(), file_list),
    _tool(
        "git_commit",
        "Commit all workspace changes to the workspace's local git repository.",
        _schema(message={"type": "string", "minLength": 1, "maxLength": 500}),
        git_commit,
    ),
    _tool(
        "artifact_save",
        "Publish a workspace file as a result of this run, so the owner can open and download it.",
        _schema(path=_PATH),
        artifact_save,
    ),
    _tool(
        "todo_update",
        "Replace your visible to-do list.",
        _schema(
            items={
                "type": "array",
                "maxItems": 30,
                "items": {
                    "type": "object",
                    "properties": {"text": {"type": "string", "maxLength": 200}, "done": {"type": "boolean"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
            }
        ),
        todo_update,
    ),
)
