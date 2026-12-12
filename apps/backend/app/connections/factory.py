"""Builds a live ``ModelConnection`` from a stored ``ProviderConnection`` row."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import SecretBox
from app.db.models import Credential, Organization, ProviderConnection, Run

from .base import ConnectionFailure, ModelConnection, StateHint
from .bridge_client import BridgeClient
from .browser import BrowserSessionConnection
from .claude import DEFAULT_MODEL, AnthropicConnection
from .demo import DemoConnection
from .gate import ConnectionGate, GatedConnection
from .limits import DEFAULT_NUM_CTX
from .ollama import DEFAULT_URL, OllamaConnection
from .openai_compat import OpenAICompatibleConnection


class ConnectionFactory:
    def __init__(self, bridge: BridgeClient, secrets: SecretBox, gate: ConnectionGate | None = None) -> None:
        self.bridge = bridge
        self.secrets = secrets
        self.gate = gate or ConnectionGate()

    async def build(
        self, session: AsyncSession, row: ProviderConnection, on_state: StateHint | None = None
    ) -> ModelConnection:
        """The live connection, behind the gate that keeps simultaneous requests within the connection's limit."""
        conn = await self._build(session, row, on_state)
        limit = (row.config or {}).get("max_concurrency")
        return GatedConnection(conn, self.gate, int(limit) if limit else None)

    async def _build(
        self, session: AsyncSession, row: ProviderConnection, on_state: StateHint | None = None
    ) -> ModelConnection:
        cfg = row.config or {}
        if row.kind == "browser_session":
            return BrowserSessionConnection(
                row.id,
                self.bridge,
                str(cfg["tab_id"]),
                str(cfg["adapter_id"]),
                on_state,
                str(cfg["profile_id"]) if cfg.get("profile_id") else None,
            )
        if row.kind == "local":
            return OllamaConnection(
                row.id,
                str(cfg.get("model", "")),
                str(cfg.get("base_url") or DEFAULT_URL),
                bool(cfg.get("native_tools")),
                num_ctx=int(cfg.get("num_ctx") or DEFAULT_NUM_CTX),
                think=cfg["think"] if isinstance(cfg.get("think"), bool) else None,
            )
        if row.kind == "api":
            org = await session.get(Organization, row.organization_id)
            if not (org and (org.settings or {}).get("api_connections_enabled")):
                raise ConnectionFailure("api_disabled", "API connections are turned off in Settings.")
            cred = await session.get(Credential, row.credential_id) if row.credential_id else None
            key = self.secrets.decrypt(cred.ciphertext) if cred else None
            if not key:
                raise ConnectionFailure("no_credential", "This connection has no usable API key.")
            if cfg.get("provider") == "anthropic":
                return AnthropicConnection(row.id, str(cfg.get("model") or DEFAULT_MODEL), key)
            return OpenAICompatibleConnection(
                row.id, str(cfg["base_url"]), str(cfg.get("model", "")), key, bool(cfg.get("native_tools"))
            )
        if row.kind == "custom" and cfg.get("engine") == "demo":
            return DemoConnection(row.id, int(cfg.get("delay_ms", 60)))
        raise ConnectionFailure("unsupported_kind", f"Unsupported connection kind: {row.kind}")

    async def for_connection_id(
        self, session: AsyncSession, run: Run, connection_id: str, on_state: StateHint | None = None
    ) -> ModelConnection:
        """A connection of the run's organization by id (used for fallback connections)."""
        row = await session.get(ProviderConnection, connection_id)
        if row is None or row.organization_id != run.organization_id or not row.enabled:
            raise ConnectionFailure("no_connection", "A fallback connection is missing or disabled.")
        return await self.build(session, row, on_state)

    async def for_run(self, session: AsyncSession, run: Run, on_state: StateHint) -> ModelConnection:
        if not run.connection_id:
            raise ConnectionFailure("no_connection", "This agent has no connection assigned.")
        row = await session.get(ProviderConnection, run.connection_id)
        if row is None or row.organization_id != run.organization_id:
            raise ConnectionFailure("no_connection", "The agent's connection no longer exists.")
        if not row.enabled:
            raise ConnectionFailure("connection_disabled", "The agent's connection is disabled.")
        return await self.build(session, row, on_state)
