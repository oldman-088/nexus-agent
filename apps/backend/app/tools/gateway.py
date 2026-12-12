"""Tool Gateway: allow-list, JSON Schema validation, approval flag, execution. Audit is done by the caller."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft7Validator
from jsonschema.validators import validator_for

from app.core.agent_permissions import tool_denied

from .registry import BUILTIN_TOOLS, ToolContext, ToolDef, ToolError
from .sandbox import SANDBOX_TOOLS

Extra = Mapping[str, ToolDef]


@dataclass(frozen=True)
class PreparedCall:
    tool: ToolDef
    input: dict[str, Any]
    config: dict[str, Any]
    requires_approval: bool


TOOLS = BUILTIN_TOOLS + SANDBOX_TOOLS


class ToolGateway:
    def __init__(self, tools: tuple[ToolDef, ...] = TOOLS) -> None:
        self._tools = {t.name: t for t in tools}
        self._validators = {t.name: Draft7Validator(t.input_schema) for t in tools}

    def add(self, tool: ToolDef) -> None:
        self._tools[tool.name] = tool
        self._validators[tool.name] = Draft7Validator(tool.input_schema)

    def all(self, extra: Extra | None = None) -> list[ToolDef]:
        return [*self._tools.values(), *(extra or {}).values()]

    def get(self, name: str, extra: Extra | None = None) -> ToolDef | None:
        return self._tools.get(name) or (extra or {}).get(name)

    def prepare(
        self,
        *,
        allowed: list[str],
        tool_config: dict[str, Any],
        approval_tools: list[str],
        name: str,
        arguments: Any,
        extra: Extra | None = None,
        permissions: Any = None,
    ) -> PreparedCall:
        """Check everything that can be checked before running. ``extra`` holds the organization's own tools
        (MCP). Raises ToolError."""
        tool = self.get(name, extra)
        if tool is None:
            raise ToolError("unknown_tool", f"There is no tool named {name!r}.")
        if name not in allowed:
            raise ToolError("not_allowed", f"This agent is not allowed to use {name!r}.")
        why = tool_denied(permissions, name, tool.risk)
        if why is not None:
            raise ToolError("permission_denied", why)
        if not isinstance(arguments, dict):
            raise ToolError("invalid_input", "Tool input must be a JSON object.")
        validator = self._validators.get(name) or validator_for(tool.input_schema, Draft7Validator)(tool.input_schema)
        errors = sorted(validator.iter_errors(arguments), key=lambda e: [str(p) for p in e.path])
        if errors:
            where = "/".join(str(p) for p in errors[0].path) or "input"
            raise ToolError("invalid_input", f"{where}: {errors[0].message}")
        return PreparedCall(
            tool, arguments, dict(tool_config.get(name, {})), tool.requires_approval or name in approval_tools
        )

    async def execute(self, call: PreparedCall, workspace: Any = None, platform: Any = None) -> dict[str, Any]:
        context = ToolContext(config=call.config, workspace=workspace, platform=platform)
        return await call.tool.handler(call.input, context)
