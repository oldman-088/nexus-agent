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
    # The last health check (see services/provider_status.py). Reachable is not the same as "worked on a real task".
    last_check_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_ok_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_detail: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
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
    # Per-conversation switches. auto_delegate: the manager decides whether a message is work for the team.
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")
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
    __table_args__ = (
        Index("ix_runs_org_status", "organization_id", "status"),
        Index("ix_runs_org_created", "organization_id", "created_at"),
    )
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    # null for workflow runs: they are not one agent's run
    agent_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("agents.id", ondelete="CASCADE"), index=True, nullable=True
    )
    agent_version_id: Mapped[str | None] = mapped_column(String(40), ForeignKey("agent_versions.id"), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    connection_id: Mapped[str | None] = mapped_column(String(40), nullable=True)  # the primary connection
    # the connection that produced the final answer (a fallback may differ from the primary); NULL on old rows
    answered_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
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
        Index("ix_events_org_type_created", "organization_id", "event_type", "created_at"),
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


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    pattern: Mapped[str] = mapped_column(
        String(20), default="hierarchical"
    )  # sequential|hierarchical|parallel|selector
    limits: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # permanent: made and kept by the owner.
    # temporary: formed by the manager for one mission (mission_id) and never edited by hand.
    kind: Mapped[str] = mapped_column(String(12), default="permanent", server_default="permanent")
    mission_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()


class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "agent_id"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    team_id: Mapped[str] = mapped_column(String(40), ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[str] = mapped_column(String(40), ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(30))  # manager | reviewer | coder | ...
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    position: Mapped[int] = mapped_column(Integer, default=0)


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (Index("ix_missions_org_status", "organization_id", "status"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    team_id: Mapped[str] = mapped_column(String(40), ForeignKey("teams.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    objective: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="planning")
    auto_approve_plan: Mapped[bool] = mapped_column(Boolean, default=False)
    limits: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    plan_warnings: Mapped[list[str]] = mapped_column(JSON, default=list)
    plan_revision: Mapped[int] = mapped_column(Integer, default=0)
    clarification: Mapped[str | None] = mapped_column(Text, nullable=True)
    clarifications: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list)
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    # The manager chat this mission was started from. Its progress and final report are shown in that conversation.
    conversation_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    repo_path: Mapped[str] = mapped_column(String(400), default="")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    pause_reason: Mapped[str | None] = mapped_column(String(60), nullable=True)
    replans: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index("ix_tasks_mission_status", "mission_id", "status"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    mission_id: Mapped[str] = mapped_column(String(40), ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    role: Mapped[str] = mapped_column(String(30), default="coder")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    assigned_agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    excluded_agents: Mapped[list[str]] = mapped_column(JSON, default=list)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    restarts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # owner restarts (attempts go to 0)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    branch: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pr_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    generation: Mapped[int] = mapped_column(Integer, default=0)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[float] = _created()
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    task_id: Mapped[str] = mapped_column(String(40), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    depends_on_task_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[str] = _org()


class PullRequest(Base):
    __tablename__ = "pull_requests"
    __table_args__ = (UniqueConstraint("mission_id", "number"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    mission_id: Mapped[str] = mapped_column(String(40), ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str] = mapped_column(String(40), index=True)
    number: Mapped[int] = mapped_column(Integer)
    branch: Mapped[str] = mapped_column(String(120))
    base: Mapped[str] = mapped_column(String(60), default="main")
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")
    additions: Mapped[int] = mapped_column(Integer, default=0)
    deletions: Mapped[int] = mapped_column(Integer, default=0)
    files: Mapped[list[str]] = mapped_column(JSON, default=list)
    verdict: Mapped[str | None] = mapped_column(String(20), nullable=True)
    merge_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    author_agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()
    merged_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    pr_id: Mapped[str] = mapped_column(String(40), ForeignKey("pull_requests.id", ondelete="CASCADE"), index=True)
    reviewer_agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    verdict: Mapped[str] = mapped_column(String(20))  # approve | request_changes | escalated
    summary: Mapped[str] = mapped_column(Text, default="")
    comments: Mapped[list[str]] = mapped_column(JSON, default=list)
    round: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[float] = _created()


class AgentMessage(Base):
    """Message bus: direct, topic and broadcast messages between agents (and owner directives)."""

    __tablename__ = "agent_messages"
    __table_args__ = (
        Index("ix_agent_messages_org_created", "organization_id", "created_at"),
        Index("uq_agent_messages_dedup", "organization_id", "dedup_key", unique=True),
    )
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    kind: Mapped[str] = mapped_column(String(10))  # direct | topic | broadcast
    sender_agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sender_user_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    recipient_agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    topic: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    mission_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    correlation_id: Mapped[str] = mapped_column(String(60))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = _created()
    # delivery tracking: sent -> delivered (the recipient took it) -> acked (the recipient confirmed it)
    status: Mapped[str] = mapped_column(String(12), default="sent", server_default="sent")
    delivered_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    acked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    # a sender that retries with the same key never creates a second message
    dedup_key: Mapped[str | None] = mapped_column(String(120), nullable=True)


class Workflow(Base):
    __tablename__ = "workflows"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    draft: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    revision: Mapped[int] = mapped_column(Integer, default=1)  # optimistic concurrency for the draft
    latest_version: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()
    updated_at: Mapped[float] = _created()
    deleted_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class WorkflowVersion(Base):
    """A published definition. Never updated."""

    __tablename__ = "workflow_versions"
    __table_args__ = (UniqueConstraint("workflow_id", "version"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    workflow_id: Mapped[str] = mapped_column(String(40), ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[float] = _created()


class WorkflowNode(Base):
    __tablename__ = "workflow_nodes"
    version_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("workflow_versions.id", ondelete="CASCADE"), primary_key=True
    )
    node_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    organization_id: Mapped[str] = _org()
    type: Mapped[str] = mapped_column(String(30))
    label: Mapped[str] = mapped_column(String(80), default="")
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class WorkflowEdge(Base):
    __tablename__ = "workflow_edges"
    version_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("workflow_versions.id", ondelete="CASCADE"), primary_key=True
    )
    edge_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    organization_id: Mapped[str] = _org()
    source: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(40))
    branch: Mapped[str | None] = mapped_column(String(20), nullable=True)


class WorkflowRun(Base):
    """What a workflow run executes (an immutable snapshot) and the state of each node, for the UI."""

    __tablename__ = "workflow_runs"
    run_id: Mapped[str] = mapped_column(String(40), ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    organization_id: Mapped[str] = _org()
    workflow_id: Mapped[str] = mapped_column(String(40), ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)  # null: a test run of the draft
    definition: Mapped[dict[str, Any]] = mapped_column(JSON)
    graph: Mapped[dict[str, Any]] = mapped_column(JSON)  # the expanded graph that actually runs
    agent_versions: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    nodes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[float] = _created()


class Workspace(Base):
    """The record of a run's sandbox workspace (the files themselves are kept next to the database)."""

    __tablename__ = "workspaces"
    run_id: Mapped[str] = mapped_column(String(40), ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    organization_id: Mapped[str] = _org()
    terminal: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    git: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    todos: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[float] = _created()
    updated_at: Mapped[float] = _created()


class Artifact(Base):
    __tablename__ = "artifacts"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    run_id: Mapped[str] = mapped_column(String(40), ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(400))
    name: Mapped[str] = mapped_column(String(200))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    content_type: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[float] = _created()


class Memory(Base):
    __tablename__ = "memories"
    __table_args__ = (Index("ix_memories_org_scope", "organization_id", "scope", "scope_id"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    scope: Mapped[str] = mapped_column(String(20))  # conversation | agent | team | user | organization
    scope_id: Mapped[str] = mapped_column(String(40))
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(JSON, default=list)
    embedder: Mapped[str] = mapped_column(String(120))
    source: Mapped[str] = mapped_column(String(20), default="owner")
    created_at: Mapped[float] = _created()
    updated_at: Mapped[float] = _created()
    expires_at: Mapped[float | None] = mapped_column(Float, nullable=True)


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = _created()


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    knowledge_base_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("knowledge_bases.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    chars: Mapped[int] = mapped_column(Integer)
    chunk_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = _created()


class Chunk(Base):
    __tablename__ = "chunks"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    knowledge_base_id: Mapped[str] = mapped_column(String(40), index=True)
    document_id: Mapped[str] = mapped_column(String(40), ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(JSON, default=list)
    embedder: Mapped[str] = mapped_column(String(120))


class McpServer(Base):
    __tablename__ = "mcp_servers"
    __table_args__ = (UniqueConstraint("organization_id", "slug"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(20))
    transport: Mapped[str] = mapped_column(String(10))  # http | stdio
    url: Mapped[str] = mapped_column(String(500), default="")
    code: Mapped[str] = mapped_column(Text, default="")  # stdio: a Python program run inside the sandbox
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(12), default="unknown")
    detail: Mapped[str] = mapped_column(String(300), default="")
    tools: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    checked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[float] = _created()


class Schedule(Base):
    __tablename__ = "schedules"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10))  # once | interval | cron
    cron: Mapped[str] = mapped_column(String(120), default="")
    interval_s: Mapped[int] = mapped_column(Integer, default=0)
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    start_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_runs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retry_max: Mapped[int] = mapped_column(Integer, default=0)
    retry_delay_s: Mapped[int] = mapped_column(Integer, default=60)
    notify_on_failure: Mapped[bool] = mapped_column(Boolean, default=True)
    target_type: Mapped[str] = mapped_column(String(10))  # agent | workflow
    target_id: Mapped[str] = mapped_column(String(40))
    input: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    next_run_at: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[float] = _created()


class ScheduleRun(Base):
    __tablename__ = "schedule_runs"
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    schedule_id: Mapped[str] = mapped_column(String(40), ForeignKey("schedules.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(12), index=True)  # running | completed | failed | retry
    error: Mapped[str] = mapped_column(String(500), default="")
    due_at: Mapped[float] = mapped_column(Float)  # when this attempt should start (retries wait)
    created_at: Mapped[float] = _created()


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_org_created", "organization_id", "created_at"),)
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    kind: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    link: Mapped[str] = mapped_column(String(200), default="")
    read_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[float] = _created()


class ExternalOperation(Base):
    """One action that reaches outside NEXUS and may not be repeated blindly (see services/external_ops.py)."""

    __tablename__ = "external_operations"
    __table_args__ = (
        UniqueConstraint("organization_id", "op_key", name="uq_external_operations_key"),
        Index("ix_external_operations_org_kind_status", "organization_id", "kind", "status", "target"),
    )
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    op_key: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20))  # tool_call | model_call
    target: Mapped[str] = mapped_column(String(200), default="")  # the tool name or the PRIMARY connection id
    # model calls: the connection that really produced a recorded success; NULL on old rows and on non-successes
    answered_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    mission_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # started: running or interrupted; succeeded: confirmed done; failed: confirmed NOT done; unknown: may have happened
    status: Mapped[str] = mapped_column(String(12))
    idempotency: Mapped[str] = mapped_column(String(16), default="none")  # provider | stateless | none
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    settled: Mapped[bool] = mapped_column(Boolean, default=False)  # a recorded success has been used by its caller
    input_digest: Mapped[str] = mapped_column(String(64), default="")
    epoch: Mapped[str | None] = mapped_column(String(40), nullable=True)  # the provider key store, first attempt
    # every key this operation was really sent under (the base key, then any derived one), in order
    transport_keys: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    output_chars: Mapped[int] = mapped_column(Integer, default=0)  # size of a recorded success (0: empty or none)
    output: Mapped[Any] = mapped_column(JSON, nullable=True)
    error: Mapped[Any] = mapped_column(JSON, nullable=True)
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    resolved_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # mission model calls: the exact text sent, kept until the answer is used, so a repeat is the same request
    request: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[float] = _created()
    updated_at: Mapped[float] = mapped_column(Float, default=now_ts)


class OperationRecovery(Base):
    """What NEXUS is doing about one operation whose outcome a mission does not know (see workforce/recovery.py)."""

    __tablename__ = "operation_recoveries"
    __table_args__ = (
        UniqueConstraint("operation_id", name="uq_operation_recoveries_operation"),
        Index("ix_operation_recoveries_state_next", "state", "next_check_at"),
    )
    id: Mapped[str] = _id()
    organization_id: Mapped[str] = _org()
    operation_id: Mapped[str] = mapped_column(String(40))
    op_key: Mapped[str] = mapped_column(String(300))
    mission_id: Mapped[str] = mapped_column(String(40), ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True)  # NULL: the mission's own planning call
    connection_id: Mapped[str | None] = mapped_column(String(40), nullable=True)  # the only one a repeat may go to
    # waiting | checking | released (the work goes on) | needs_intervention | closed (the mission ended)
    state: Mapped[str] = mapped_column(String(20), default="waiting")
    decision: Mapped[str | None] = mapped_column(String(40), nullable=True)
    checks: Mapped[int] = mapped_column(Integer, default=0)
    max_checks: Mapped[int] = mapped_column(Integer, default=8)
    next_check_at: Mapped[float] = mapped_column(Float, default=now_ts)
    last_checked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(40), nullable=True)
    lease_until: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_error: Mapped[Any] = mapped_column(JSON, nullable=True)
    history: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[float] = _created()
    updated_at: Mapped[float] = mapped_column(Float, default=now_ts)
