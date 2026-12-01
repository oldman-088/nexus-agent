"""Talking to MCP servers with the official SDK. HTTP servers are contacted directly; stdio servers are Python
programs that run inside the same restricted container as agent code (no network, no host mounts)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from app.db.models import McpServer
from app.sandbox import docker
from app.sandbox.docker import Limits

TIMEOUT_S = 40.0
MAX_TEXT = 20_000


class McpError(Exception):
    pass


@asynccontextmanager
async def connect(server: McpServer) -> AsyncIterator[Client]:
    container = ""
    if server.transport == "stdio":
        reason = await docker.unavailable_reason()
        if reason:
            raise McpError(f"stdio servers need the sandbox: {reason}")
        image = await docker.ensure_image()
        container = f"nexus-mcp-{uuid.uuid4().hex[:12]}"
        # same restrictions as a workspace, but attached to our pipes and removed on exit
        args = docker.run_args(container, "mcp", image, Limits(workspace_mb=16))
        args = ["run", "--rm", "-i", *args[2 : args.index(image)], image, "python3", "-u", "-c", server.code]
        target: Any = StdioServerParameters(command="docker", args=args)
    else:
        target = server.url
    try:
        async with asyncio.timeout(TIMEOUT_S):
            async with Client(target, read_timeout_seconds=TIMEOUT_S, cache=None) as client:
                yield client
    except McpError:
        raise
    except TimeoutError as exc:
        raise McpError("The server did not answer in time.") from exc
    except Exception as exc:  # the SDK raises many types, often grouped; none of them may crash a run
        raise McpError(f"The server could not be reached or answered incorrectly ({_root(exc)}).") from exc
    finally:
        if container:
            await asyncio.shield(docker.run(["rm", "-f", container], timeout_s=20))


def _root(exc: BaseException) -> str:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return type(exc).__name__


def _dump(items: list[Any]) -> list[dict[str, Any]]:
    return [i.model_dump(mode="json", by_alias=True, exclude_none=True) for i in items]


async def discover(server: McpServer) -> dict[str, list[dict[str, Any]]]:
    async with connect(server) as client:
        out: dict[str, list[dict[str, Any]]] = {"tools": _dump((await client.list_tools()).tools)}
        for key, call in (("resources", client.list_resources), ("prompts", client.list_prompts)):
            try:
                out[key] = _dump(getattr(await call(), key))
            except Exception:  # the server does not offer this kind
                out[key] = []
    return out


def _text(blocks: list[Any]) -> str:
    parts = [str(getattr(b, "text", "") or f"[{getattr(b, 'type', 'content')} omitted]") for b in blocks]
    return "\n".join(parts)[:MAX_TEXT]


async def call_tool(server: McpServer, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    async with connect(server) as client:
        result = await client.call_tool(name, arguments)
    return {"is_error": bool(result.is_error), "text": _text(list(result.content))}


async def read_resource(server: McpServer, uri: str) -> str:
    async with connect(server) as client:
        result = await client.read_resource(uri)
    return "\n".join(str(getattr(c, "text", "[binary omitted]")) for c in result.contents)[:MAX_TEXT]


async def get_prompt(server: McpServer, name: str, arguments: dict[str, str]) -> str:
    async with connect(server) as client:
        result = await client.get_prompt(name, arguments)
    return "\n\n".join(f"{m.role}: {_text([m.content])}" for m in result.messages)[:MAX_TEXT]
