"""All tables. Every tenant-scoped table carries ``organization_id`` (indexed)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.ids import now_ts

from .base import Base


def _id() -> Mapped[str]:
    return mapped_column(String(40), primary_key=True)


def _org() -> Mapped[str]:
    return mapped_column(String(40), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)


def _created() -> Mapped[float]:
    return mapped_column(Float, default=now_ts)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = _id()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(120), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[float] = _created()


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[str] = _id()
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # e.g. {"api_connections_enabled": true}
    created_at: Mapped[float] = _created()


class Role(Base):
    __tablename__ = "roles"
    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    description: Mapped[str] = mapped_column(String(200), default="")


class Permission(Base):
    __tablename__ = "permissions"
    code: Mapped[str] = mapped_column(String(60), primary_key=True)


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role: Mapped[str] = mapped_column(String(20), ForeignKey("roles.name", ondelete="CASCADE"), primary_key=True)
    permission: Mapped[str] = mapped_column(
        String(60), ForeignKey("permissions.code", ondelete="CASCADE"), primary_key=True
    )


class OrganizationMember(Base):
    __tablename__ = "organization_members"
    __table_args__ = (UniqueConstraint("organization_id", "user_id"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20), ForeignKey("roles.name"))
    created_at: Mapped[float] = _created()


class UserSession(Base):
    __tablename__ = "user_sessions"
    id: Mapped[str] = _id()
    user_id: Mapped[str] = mapped_column(String(40), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[str] = _org()
    access_hash: Mapped[str] = mapped_column(String(64), index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64), index=True)
    access_expires_at: Mapped[float] = mapped_column(Float)
    refresh_expires_at: Mapped[float] = mapped_column(Float)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[float] = _created()


class Credential(Base):
    """Encrypted secret (for example an API key). The plaintext is never stored or returned."""

    __tablename__ = "credentials"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(40))
    ciphertext: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = _created()


class Provider(Base):
    __tablename__ = "providers"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    kind: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[float] = _created()


class ProviderConnection(Base):
    __tablename__ = "provider_connections"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    provider_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("providers.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(30))  # browser_session | local | api
    name: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    credential_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True
    )
    terms_confirmed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[float] = _created()
    updated_at: Mapped[float] = mapped_column(Float, default=now_ts, onupdate=now_ts)


class BrowserDevice(Base):
    __tablename__ = "browser_devices"
    __table_args__ = (UniqueConstraint("organization_id", "bridge_device_id"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    bridge_device_id: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(120), default="")
    last_seen_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[float] = _created()


class BrowserProfile(Base):
    __tablename__ = "browser_profiles"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="normal")  # managed | normal
    created_at: Mapped[float] = _created()


class BrowserSession(Base):
    __tablename__ = "browser_sessions"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    device_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("browser_devices.id", ondelete="SET NULL"), nullable=True
    )
    profile_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("browser_profiles.id", ondelete="SET NULL"), nullable=True
    )
    connection_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("provider_connections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    bridge_tab_id: Mapped[str] = mapped_column(String(80), index=True)
    adapter_id: Mapped[str] = mapped_column(String(60))
    state: Mapped[str] = mapped_column(String(30), default="DISCONNECTED")
    last_seen_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class Adapter(Base):
    __tablename__ = "adapters"
    __table_args__ = (UniqueConstraint("organization_id", "adapter_id"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    adapter_id: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(120))
    real_provider: Mapped[bool] = mapped_column(Boolean, default=False)
    terms_confirmed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Agent(Base):
    __tablename__ = "agents"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    avatar_color: Mapped[str] = mapped_column(String(9), default="#6aa6ff")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()
    updated_at: Mapped[float] = mapped_column(Float, default=now_ts, onupdate=now_ts)
    deleted_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class AgentVersion(Base):
    """Immutable snapshot of an agent's configuration. Runs reference a version."""

    __tablename__ = "agent_versions"
    __table_args__ = (UniqueConstraint("agent_id", "version"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    agent_id: Mapped[str] = mapped_column(String(40), ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    spec: Mapped[dict[str, Any]] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    agent_id: Mapped[str] = mapped_column(String(40), ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()
    updated_at: Mapped[float] = mapped_column(Float, default=now_ts)
    deleted_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    conversation_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(12))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[float] = _created()


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (Index("ix_runs_org_status", "organization_id", "status"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    agent_id: Mapped[str] = mapped_column(String(40), ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    agent_version_id: Mapped[str] = mapped_column(String(40), ForeignKey("agent_versions.id"))
    conversation_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    connection_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    input: Mapped[str] = mapped_column(Text, default="")
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # per-step checkpoint (no hidden second store)
    last_sequence: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    heartbeat_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class Event(Base):
    """Authoritative execution history (outbox). ``id`` is the replay cursor."""

    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_run_sequence", "run_id", "sequence"),
        Index("ix_events_org_id", "organization_id", "id"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(40), unique=True)
    event_version: Mapped[int] = mapped_column(Integer, default=1)
    organization_id: Mapped[str] = _org()
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    source_runtime: Mapped[str] = mapped_column(String(30), default="native")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[float] = _created()


class Tool(Base):
    """Registry row for a built-in tool (global; not tenant-scoped)."""

    __tablename__ = "tools"
    name: Mapped[str] = mapped_column(String(60), primary_key=True)
    description: Mapped[str] = mapped_column(Text)
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSON)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    risk: Mapped[str] = mapped_column(String(10), default="low")


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_org_status", "organization_id", "status"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    run_id: Mapped[str] = mapped_column(String(40), ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[str] = mapped_column(String(40))
    tool_name: Mapped[str] = mapped_column(String(60))
    tool_input: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    requested_at: Mapped[float] = _created()
    decided_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    decided_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(String(500), default="")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    actor_user_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    actor_agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    target_type: Mapped[str] = mapped_column(String(40), default="")
    target_id: Mapped[str] = mapped_column(String(60), default="")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[float] = _created()
