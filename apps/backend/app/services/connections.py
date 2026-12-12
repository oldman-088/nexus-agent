"""Provider connections stored in the database (browser session, local model, OpenAI-compatible)."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connections.base import ConnectionFailure
from app.connections.bridge_client import BridgeClient, BridgeError, BridgeUnavailable
from app.connections.limits import clean_local_options
from app.connections.loopback import NotLocal, loopback_url
from app.core.crypto import SecretBox
from app.core.ids import new_id
from app.core.rbac import AuthContext, require
from app.db.models import (
    Adapter,
    Agent,
    AgentVersion,
    BrowserDevice,
    BrowserSession,
    Credential,
    Organization,
    Provider,
    ProviderConnection,
)

from .audit import audit
from .errors import AppError, NotFound


class ConnectionBody(BaseModel):
    kind: str = Field(pattern="^(browser_session|local|api|custom)$")
    name: str = Field(min_length=1, max_length=120)
    config: dict[str, Any] = Field(default_factory=dict)
    api_key: str | None = Field(default=None, max_length=500)
    terms_confirmed: bool = False


class ConnectionPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    enabled: bool | None = None
    config: dict[str, Any] | None = None
    api_key: str | None = Field(default=None, max_length=500)


def _http_url(value: Any, what: str) -> str:
    url = str(value or "").strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise AppError("invalid_url", f"{what} must be an http(s) URL.", 422)
    return url


def _local_url(value: Any) -> str:
    """The Ollama address as the owner wrote it, once it is shown to be on this machine."""
    try:
        loopback_url(str(value or ""))
    except NotLocal as exc:
        raise AppError("endpoint_not_local", str(exc), 422) from exc
    return str(value).strip().rstrip("/")


async def api_enabled(session: AsyncSession, org_id: str) -> bool:
    org = await session.get(Organization, org_id)
    return bool(org and (org.settings or {}).get("api_connections_enabled"))


async def set_api_enabled(session: AsyncSession, ctx: AuthContext, enabled: bool) -> None:
    require(ctx, "settings:write")
    org = await session.get(Organization, ctx.organization_id)
    assert org is not None
    org.settings = {**(org.settings or {}), "api_connections_enabled": enabled}
    await audit(
        session, ctx.organization_id, "settings.api_connections", user_id=ctx.user_id, details={"enabled": enabled}
    )
    await session.commit()


async def _provider(session: AsyncSession, org_id: str, kind: str, name: str) -> Provider:
    row = (
        await session.execute(
            select(Provider).where(Provider.organization_id == org_id, Provider.kind == kind, Provider.name == name)
        )
    ).scalar_one_or_none()
    if row is None:
        row = Provider(id=new_id("prov"), organization_id=org_id, kind=kind, name=name)
        session.add(row)
        await session.flush()
    return row


async def create_connection(
    session: AsyncSession, ctx: AuthContext, body: ConnectionBody, bridge: BridgeClient, secrets: SecretBox
) -> ProviderConnection:
    require(ctx, "connections:write")
    org = ctx.organization_id
    cfg: dict[str, Any] = {}
    terms_at: float | None = None
    credential_id: str | None = None
    tab_state = ""
    provider_name = body.kind

    if body.kind == "browser_session":
        tab_id = str(body.config.get("tab_id") or "")
        try:
            tabs = await bridge.tabs()
        except BridgeUnavailable as exc:
            raise AppError("bridge_unavailable", "The browser bridge is not reachable.", 503) from exc
        tab = next((t for t in tabs if t.get("tab_id") == tab_id), None)
        if tab is None:
            raise AppError("tab_not_found", "That browser tab is not connected to the bridge.", 422)
        adapter_id = str(tab["adapter_id"])
        tab_state = str(tab["state"])
        try:
            adapter = await bridge.adapter(adapter_id)
        except BridgeError as exc:
            raise AppError("adapter_not_found", "The adapter for this tab is unknown.", 422) from exc
        if adapter.get("real_provider"):
            confirmed = adapter.get("terms_confirmed_at")
            if not confirmed or not body.terms_confirmed:
                raise AppError(
                    "terms_required", "Confirm that the provider's terms allow this use before connecting.", 422
                )
            terms_at = float(confirmed)
        cfg = {
            "tab_id": tab_id,
            "adapter_id": adapter_id,
            "bridge_device_id": tab["device_id"],
            "page_url": tab.get("page_url", ""),
        }
        profile_id = str(body.config.get("profile_id") or "").strip()
        if profile_id:
            # The profile must hold this tab, so "open the profile" really brings this connection back.
            try:
                profiles = await bridge.profiles()
            except (BridgeUnavailable, BridgeError) as exc:
                raise AppError("bridge_unavailable", "The browser bridge is not reachable.", 503) from exc
            mine = next((p for p in profiles if p.get("id") == profile_id), None)
            if mine is None or tab_id not in (mine.get("tab_ids") or []):
                raise AppError("tab_not_in_profile", "That tab is not in the chosen browser profile.", 422)
            cfg["profile_id"] = profile_id
        provider_name = str(adapter.get("name") or adapter_id)
        device = (
            await session.execute(
                select(BrowserDevice).where(
                    BrowserDevice.organization_id == org, BrowserDevice.bridge_device_id == tab["device_id"]
                )
            )
        ).scalar_one_or_none()
        if device is None:
            device = BrowserDevice(
                id=new_id("bdev"),
                organization_id=org,
                bridge_device_id=str(tab["device_id"]),
                name="Browser",
                last_seen_at=time.time(),
            )
            session.add(device)
            await session.flush()
        ad = (
            await session.execute(
                select(Adapter).where(Adapter.organization_id == org, Adapter.adapter_id == adapter_id)
            )
        ).scalar_one_or_none()
        if ad is None:
            session.add(
                Adapter(
                    id=new_id("adp"),
                    organization_id=org,
                    adapter_id=adapter_id,
                    name=provider_name,
                    real_provider=bool(adapter.get("real_provider")),
                    terms_confirmed_at=terms_at,
                )
            )
    elif body.kind == "local":
        model = str(body.config.get("model") or "").strip()
        if not model:
            raise AppError("model_required", "Choose a model name.", 422)
        cfg = {
            "base_url": _local_url(body.config.get("base_url") or "http://127.0.0.1:11434"),
            "model": model,
            "native_tools": bool(body.config.get("native_tools")),
            **_options(body.config),
        }
        provider_name = "Ollama"
    elif body.kind == "custom":
        if body.config.get("engine") != "demo":
            raise AppError(
                "unsupported_engine", "Only the scripted demo model is available as a custom connection.", 422
            )
        delay = int(body.config.get("delay_ms", 60))
        if not 0 <= delay <= 2000:
            raise AppError("invalid_delay", "delay_ms must be between 0 and 2000.", 422)
        cfg = {"engine": "demo", "delay_ms": delay}
        provider_name = "Demo model (scripted, no AI)"
    else:  # api
        if not await api_enabled(session, org):
            raise AppError("api_disabled", "Turn on API connections in Settings first.", 409)
        model = str(body.config.get("model") or "").strip()
        if not model or not body.api_key:
            raise AppError("api_fields_required", "An API key and a model name are required.", 422)
        if body.config.get("provider") == "anthropic":
            cfg = {"provider": "anthropic", "model": model, "native_tools": False}
        else:
            cfg = {
                "base_url": _http_url(body.config.get("base_url"), "The endpoint"),
                "model": model,
                "native_tools": bool(body.config.get("native_tools")),
            }
        cred = Credential(
            id=new_id("cred"),
            organization_id=org,
            name=f"{body.name} key",
            kind="api_key",
            ciphertext=secrets.encrypt(body.api_key),
        )
        session.add(cred)
        await session.flush()
        credential_id = cred.id
        provider_name = "Anthropic (Claude)" if cfg.get("provider") == "anthropic" else "OpenAI-compatible"

    provider = await _provider(session, org, body.kind, provider_name)
    row = ProviderConnection(
        id=new_id("conn"),
        organization_id=org,
        provider_id=provider.id,
        kind=body.kind,
        name=body.name.strip(),
        enabled=True,
        config=cfg,
        credential_id=credential_id,
        terms_confirmed_at=terms_at,
    )
    session.add(row)
    await session.flush()
    if body.kind == "browser_session":
        session.add(
            BrowserSession(
                id=new_id("bses"),
                organization_id=org,
                connection_id=row.id,
                bridge_tab_id=cfg["tab_id"],
                adapter_id=cfg["adapter_id"],
                state=tab_state,
                last_seen_at=time.time(),
            )
        )
    await audit(
        session,
        org,
        "connection.create",
        user_id=ctx.user_id,
        target_type="connection",
        target_id=row.id,
        details={"kind": body.kind},
    )
    await session.commit()
    return row


async def get_connection(session: AsyncSession, ctx: AuthContext, connection_id: str) -> ProviderConnection:
    row = await session.get(ProviderConnection, connection_id)
    if row is None or row.organization_id != ctx.organization_id:
        raise NotFound("Connection")
    return row


async def list_connections(session: AsyncSession, ctx: AuthContext) -> list[ProviderConnection]:
    require(ctx, "connections:read")
    rows = await session.execute(
        select(ProviderConnection)
        .where(ProviderConnection.organization_id == ctx.organization_id)
        .order_by(ProviderConnection.created_at)
    )
    return list(rows.scalars())


def _options(raw: dict[str, Any]) -> dict[str, Any]:
    """num_ctx / think / max_concurrency of a connection, checked; a bad value is a 422, never stored."""
    try:
        return {k: v for k, v in clean_local_options(raw).items() if v is not None}
    except ConnectionFailure as exc:
        raise AppError(exc.code, exc.message, 422) from exc


async def update_connection(
    session: AsyncSession, ctx: AuthContext, connection_id: str, patch: ConnectionPatch, secrets: SecretBox
) -> ProviderConnection:
    require(ctx, "connections:write")
    row = await get_connection(session, ctx, connection_id)
    if patch.name is not None:
        row.name = patch.name.strip()
    if patch.enabled is not None:
        row.enabled = patch.enabled
    if patch.config is not None and row.kind in ("local", "api"):
        allowed = ("base_url", "model", "native_tools", "num_ctx", "think", "max_concurrency")
        merged = {**row.config, **{k: v for k, v in patch.config.items() if k in allowed}}
        tuned = {k: v for k, v in patch.config.items() if k in ("num_ctx", "think", "max_concurrency")}
        merged.update(_options(tuned))
        for unset in [
            k for k in ("num_ctx", "think", "max_concurrency") if k in patch.config and patch.config[k] is None
        ]:
            merged.pop(unset, None)
        if "base_url" in patch.config:
            url = merged["base_url"]
            merged["base_url"] = _local_url(url) if row.kind == "local" else _http_url(url, "The address")
        row.config = merged
    if patch.api_key and row.kind == "api":
        cred = await session.get(Credential, row.credential_id) if row.credential_id else None
        if cred is None:
            cred = Credential(
                id=new_id("cred"),
                organization_id=ctx.organization_id,
                name=f"{row.name} key",
                kind="api_key",
                ciphertext="",
            )
            session.add(cred)
            await session.flush()
            row.credential_id = cred.id
        cred.ciphertext = secrets.encrypt(patch.api_key)
    await audit(
        session,
        ctx.organization_id,
        "connection.update",
        user_id=ctx.user_id,
        target_type="connection",
        target_id=row.id,
    )
    await session.commit()
    return row


async def delete_connection(session: AsyncSession, ctx: AuthContext, connection_id: str) -> None:
    require(ctx, "connections:write")
    row = await get_connection(session, ctx, connection_id)
    agents = (
        (
            await session.execute(
                select(Agent).where(Agent.organization_id == ctx.organization_id, Agent.deleted_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    for agent in agents:
        spec = (
            await session.execute(
                select(AgentVersion.spec).where(
                    AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version
                )
            )
        ).scalar_one()
        if spec.get("connection_id") == row.id:
            raise AppError("in_use", f"The agent “{agent.name}” still uses this connection.", 409)
    if row.credential_id:
        cred = await session.get(Credential, row.credential_id)
        if cred is not None:
            await session.delete(cred)
    await session.delete(row)
    await audit(
        session,
        ctx.organization_id,
        "connection.delete",
        user_id=ctx.user_id,
        target_type="connection",
        target_id=connection_id,
    )
    await session.commit()


def public_view(row: ProviderConnection) -> dict[str, Any]:
    """Never includes the credential or its ciphertext."""
    return {
        "id": row.id,
        "kind": row.kind,
        "name": row.name,
        "enabled": row.enabled,
        "config": row.config,
        "has_credential": row.credential_id is not None,
        "terms_confirmed_at": row.terms_confirmed_at,
        "created_at": row.created_at,
    }


__all__ = [
    "ConnectionBody",
    "ConnectionFailure",
    "ConnectionPatch",
    "api_enabled",
    "create_connection",
    "delete_connection",
    "get_connection",
    "list_connections",
    "public_view",
    "set_api_enabled",
    "update_connection",
]
