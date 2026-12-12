from __future__ import annotations

import ast
import math
import operator
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx


class ToolError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ToolContext:
    """What a tool may know: its per-agent configuration and, for sandbox tools, the run's workspace.
    No database and no secrets."""

    config: dict[str, Any]
    workspace: Any = None
    platform: Any = None


READ_ONLY_TOOLS = frozenset(
    {
        "calculator",
        "current_time",
        "http_get",
        "knowledge_search",
        "memory_search",
        "file_read",
        "file_list",
        "browser_read",
    }
)

Handler = Callable[[dict[str, Any], ToolContext], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Handler
    requires_approval: bool = False
    risk: str = "low"  # low | medium | high
    timeout_s: float = 30.0

    @property
    def read_only(self) -> bool:
        """Only these built-in tools change nothing outside NEXUS, so repeating them is harmless. Everything else
        (shell, file writes, MCP tools, ...) is treated as having side effects and goes through the ledger."""
        return self.name in READ_ONLY_TOOLS


# ---------------------------------------------------------------------------- calculator
_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_FUNCS: dict[str, Callable[..., float]] = {"abs": abs, "round": round, "min": min, "max": max, "sqrt": math.sqrt}
_MAX_EXPONENT = 1000


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ToolError("invalid_input", "The exponent is too large.")
        return _BIN[type(node.op)](left, right)  # type: ignore[no-any-return]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        value = _eval(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    raise ToolError(
        "invalid_input", "Only numbers, + - * / // % **, parentheses and abs/round/min/max/sqrt are allowed."
    )


async def calculator(args: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
    expr = str(args["expression"])
    if len(expr) > 200:
        raise ToolError("invalid_input", "The expression is too long.")
    try:
        result = _eval(ast.parse(expr, mode="eval").body)
    except ZeroDivisionError as exc:
        raise ToolError("math_error", "Division by zero.") from exc
    except (SyntaxError, ValueError, OverflowError, TypeError) as exc:
        raise ToolError("invalid_input", "That is not a valid arithmetic expression.") from exc
    return {"expression": expr, "result": result}


# ---------------------------------------------------------------------------- current time
async def current_time(args: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
    name = str(args.get("timezone") or "UTC")
    try:
        now = datetime.now(ZoneInfo(name))
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ToolError("invalid_input", f"Unknown timezone: {name}") from exc
    return {"iso": now.isoformat(timespec="seconds"), "timezone": name, "unix": int(now.astimezone(UTC).timestamp())}


# ---------------------------------------------------------------------------- HTTP GET (allow-list)
_MAX_BODY = 20_000


async def http_get(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    allowed = [str(h).lower() for h in ctx.config.get("allowed_hosts", [])]
    if not allowed:
        raise ToolError("not_allowed", "This agent has no allowed hosts for HTTP requests.")
    url = str(args["url"])
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolError("invalid_input", "Only http(s) URLs are allowed.")
    host = parsed.hostname.lower()
    hostport = f"{host}:{parsed.port}" if parsed.port else host
    if hostport not in allowed and host not in allowed:
        raise ToolError("not_allowed", f"{hostport} is not in this agent's allowed hosts.")
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=10.0) as client:
            resp = await client.get(url, headers={"User-Agent": "NEXUS-agent/0.2"})
    except httpx.HTTPError as exc:
        raise ToolError("request_failed", "The request failed.") from exc
    ctype = resp.headers.get("content-type", "")
    if not (ctype.startswith("text/") or "json" in ctype or "xml" in ctype):
        return {
            "status": resp.status_code,
            "content_type": ctype,
            "body": "",
            "truncated": False,
            "note": "non-text content omitted",
        }
    text = resp.text
    return {
        "status": resp.status_code,
        "content_type": ctype,
        "body": text[:_MAX_BODY],
        "truncated": len(text) > _MAX_BODY,
    }


# ---------------------------------------------------------------------------- knowledge and memory
async def _platform(ctx: ToolContext, method: str, *args: Any) -> dict[str, Any]:
    from .platform import PlatformError

    try:
        return await getattr(ctx.platform, method)(*args)  # type: ignore[no-any-return]
    except PlatformError as exc:
        raise ToolError(exc.code, exc.message) from exc


async def knowledge_search(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    bases = [str(x) for x in ctx.config.get("knowledge_bases", [])]
    if ctx.platform is None or not bases:
        return {
            "configured": False,
            "query": str(args["query"]),
            "results": [],
            "message": "Knowledge search is not configured.",
        }
    return await _platform(ctx, "retrieve", bases, str(args["query"]))


async def memory_save(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    if ctx.platform is None:
        raise ToolError("unavailable", "Memory is not available here.")
    return await _platform(ctx, "save", str(args["scope"]), str(args["content"]))


async def memory_search(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    if ctx.platform is None:
        raise ToolError("unavailable", "Memory is not available here.")
    return await _platform(ctx, "recall", str(args["query"]))


BUILTIN_TOOLS: tuple[ToolDef, ...] = (
    ToolDef(
        "calculator",
        "Evaluate an arithmetic expression exactly.",
        {
            "type": "object",
            "properties": {"expression": {"type": "string", "maxLength": 200}},
            "required": ["expression"],
            "additionalProperties": False,
        },
        calculator,
    ),
    ToolDef(
        "current_time",
        "Get the current date and time, optionally in an IANA timezone (default UTC).",
        {
            "type": "object",
            "properties": {"timezone": {"type": "string", "maxLength": 60}},
            "additionalProperties": False,
        },
        current_time,
    ),
    ToolDef(
        "http_get",
        "Fetch a text page over HTTP GET. Only hosts allowed for this agent can be reached.",
        {
            "type": "object",
            "properties": {"url": {"type": "string", "maxLength": 2000}},
            "required": ["url"],
            "additionalProperties": False,
        },
        http_get,
        requires_approval=True,
        risk="medium",
    ),
    ToolDef(
        "knowledge_search",
        "Search the knowledge bases granted to you. Cite the source document of what you use.",
        {
            "type": "object",
            "properties": {"query": {"type": "string", "maxLength": 500}},
            "required": ["query"],
            "additionalProperties": False,
        },
        knowledge_search,
    ),
    ToolDef(
        "memory_save",
        "Remember a short fact for later (for this conversation, for yourself, or about the user).",
        {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "enum": ["conversation", "agent", "user"]},
                "content": {"type": "string", "minLength": 1, "maxLength": 4000},
            },
            "required": ["scope", "content"],
            "additionalProperties": False,
        },
        memory_save,
    ),
    ToolDef(
        "memory_search",
        "Search what has been remembered and that you are allowed to see.",
        {
            "type": "object",
            "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 500}},
            "required": ["query"],
            "additionalProperties": False,
        },
        memory_search,
    ),
)
