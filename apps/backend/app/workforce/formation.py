"""Dynamic team formation: the manager analyses a mission, then a temporary team is built from agents that really exist.

Two separate steps keep this honest:

1. The manager (a model) *analyses* the objective: complexity and which specializations it needs. It only proposes.
2. ``select_workers`` (plain code) matches those needs against what is *registered*: the roles and capabilities the
   owner gave each agent in the permanent teams, and the tools in each agent's saved configuration. A skill nobody
   registered is never assumed; a need without a registered match is reported as missing.

Permanent teams are only read, never changed. The chosen workers join a temporary team owned by the mission.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agent_permissions import effective
from app.core.ids import new_id
from app.db.models import Agent, AgentVersion, ProviderConnection, Task, Team, TeamMember
from app.services.provider_status import is_mock

from .plan import PlanError, extract_json

COMPLEXITY = ("simple", "moderate", "complex")
# How many workers a mission of each size may use at most (the team's own max_workers is a second ceiling).
COMPLEXITY_CAP = {"simple": 1, "moderate": 3, "complex": 8}
LEADERS = ("manager", "reviewer", "leader")
WORD = re.compile(r"[^a-z0-9_-]+")


def _word(text: str) -> str:
    return WORD.sub("-", text.strip().lower()).strip("-")[:30]


@dataclass
class Candidate:
    """What the owner registered about one agent. Nothing here is guessed."""

    agent_id: str
    name: str
    roles: set[str] = field(default_factory=set)  # roles in permanent teams (manager/reviewer are not worker roles)
    capabilities: set[str] = field(default_factory=set)  # capabilities in permanent teams
    tools: set[str] = field(default_factory=set)  # tools in the agent's saved configuration
    role_text: str = ""  # the agent's free-text role; a weak hint only
    available: bool = True  # enabled, has a connection and that connection is enabled
    busy: int = 0  # tasks it is running right now (used to prefer the least busy)
    home_roles: set[str] = field(default_factory=set)  # roles in the mission's own team
    mock: bool = False  # its connection is the built-in demo model, not a real provider
    state: str = "untested"  # the last stored health check of its connection (connected, offline, error, ...)
    can_execute: bool = True  # its own permissions leave it the right to carry out tasks
    why_not: str = ""  # why it cannot be given work now ("" when it can): disabled, no_connection, offline, ...
    provider: str = ""  # the kind of its connection (ollama, openai, custom, ...)
    model: str = ""  # the model named in its connection ("" when none is named)


@dataclass
class Need:
    role: str
    skills: list[str]
    workers: int
    reason: str = ""


@dataclass
class Analysis:
    complexity: str
    needs: list[Need]


@dataclass
class Pick:
    agent_id: str
    name: str
    role: str  # the role it works under in the temporary team (one it is registered for)
    capabilities: list[str]
    for_need: str
    score: int


UNREACHABLE = frozenset({"offline", "error", "not_configured"})


def exclusion(c: Candidate, require_real: bool) -> str:
    """Why this agent must not be given work right now ("" if it may). Exists, enabled, connection, reachable, allowed:
    each is its own reason, so the owner can see which one is missing. An unchecked connection is not called broken."""
    if c.why_not or not c.available:
        return c.why_not or "unavailable"
    if require_real and c.mock:
        return "mock_connection"
    if c.state in UNREACHABLE:
        return "connection_" + c.state
    if not c.can_execute:
        return "not_permitted"
    return ""


@dataclass
class Selection:
    picks: list[Pick] = field(default_factory=list)
    missing: list[dict[str, str]] = field(default_factory=list)  # needs nobody registered can cover
    shortfall: list[dict[str, Any]] = field(default_factory=list)  # asked for more workers than exist
    skipped: list[dict[str, str]] = field(default_factory=list)  # agents that fit a need but may not be used, and why


# --- the analysis (a model's reply)
def parse_analysis(text: str, max_workers: int) -> Analysis:
    try:
        data = extract_json(text)
    except ValueError as exc:
        raise PlanError(["the reply was not valid JSON"]) from exc
    if not isinstance(data, dict):
        raise PlanError(["the reply must be a JSON object"])
    problems: list[str] = []
    complexity = str(data.get("complexity", "")).strip().lower()
    if complexity not in COMPLEXITY:
        problems.append(f"complexity must be one of {', '.join(COMPLEXITY)}")
    raw = data.get("needs")
    needs: list[Need] = []
    if not isinstance(raw, list) or not raw:
        problems.append("needs must be a non-empty list")
    else:
        for i, item in enumerate(raw[:12]):
            if not isinstance(item, dict):
                problems.append(f"need {i + 1} is not an object")
                continue
            role = _word(str(item.get("role", "")))
            if not role:
                problems.append(f"need {i + 1} has no role")
                continue
            skills_raw = item.get("skills") or []
            skills = (
                [_word(str(s)) for s in skills_raw if isinstance(s, str) and _word(s)]
                if isinstance(skills_raw, list)
                else []
            )
            n = item.get("workers", 1)
            if isinstance(n, bool) or not isinstance(n, int) or n < 1:
                n = 1
            needs.append(
                Need(
                    role,
                    list(dict.fromkeys(skills))[:10],
                    min(n, max(1, max_workers)),
                    str(item.get("reason", ""))[:300],
                )
            )
    if problems:
        raise PlanError(problems)
    return Analysis(complexity, needs)


# ----------------------------------------------------------------------------------------- matching (plain code)
def match_score(c: Candidate, need: Need) -> int:
    """0 = not qualified. A registered role or capability counts most, a tool a little; free text never qualifies."""
    strong = 0
    if need.role in c.roles:
        strong += 10
    if need.role in c.capabilities:
        strong += 6
    strong += 3 * sum(1 for s in need.skills if s in c.capabilities)
    strong += 1 * sum(1 for s in need.skills if s in c.tools)
    if strong == 0:
        return 0
    weak = 1 if (need.role and need.role in c.role_text.lower()) else 0
    return strong + weak


def _worker_role(c: Candidate, need: Need) -> str:
    if need.role in c.roles:
        return need.role
    registered = sorted(r for r in c.roles if r not in LEADERS)
    return registered[0] if registered else need.role


def select_workers(
    analysis: Analysis,
    pool: list[Candidate],
    *,
    max_workers: int,
    exclude: set[str] | None = None,
    require_real: bool = False,
) -> Selection:
    """Pick the fewest suitable workers: within the size cap and ``max_workers``, one worker per agent."""
    cap = min(COMPLEXITY_CAP[analysis.complexity], max(1, max_workers))
    taken: set[str] = set(exclude or ())
    out = Selection()
    why = {c.agent_id: exclusion(c, require_real) for c in pool}
    for need in analysis.needs:
        for c in pool:  # an agent that would fit but may not be used is reported, never silently passed over
            if why[c.agent_id] and c.agent_id not in taken and match_score(c, need) > 0:
                entry = {"agent_id": c.agent_id, "name": c.name, "reason": why[c.agent_id], "for": need.role}
                if entry not in out.skipped:
                    out.skipped.append(entry)
        ranked = sorted(
            ((match_score(c, need), c) for c in pool if not why[c.agent_id] and c.agent_id not in taken),
            key=lambda sc: (-sc[0], sc[1].busy, sc[1].name),
        )
        ranked = [(s, c) for s, c in ranked if s > 0]
        if not ranked and not any(p.for_need == need.role for p in out.picks):
            out.missing.append({"role": need.role, "reason": "no_registered_agent"})
            continue
        want = need.workers
        got = 0
        for score, c in ranked:
            if got >= want or len(out.picks) >= cap:
                break
            taken.add(c.agent_id)
            out.picks.append(Pick(c.agent_id, c.name, _worker_role(c, need), sorted(c.capabilities), need.role, score))
            got += 1
        if got < want and got > 0:
            out.shortfall.append({"role": need.role, "asked": want, "got": got})
        if got == 0 and ranked:
            out.shortfall.append({"role": need.role, "asked": want, "got": 0, "reason": "size_cap"})
    return out


# --- the registered pool (database)
async def load_pool(session: AsyncSession, organization_id: str, *, home_team_id: str) -> list[Candidate]:
    """Every agent that is a member of a permanent team, with the roles/capabilities/tools the owner registered."""
    rows = (
        await session.execute(
            select(TeamMember, Team)
            .join(Team, Team.id == TeamMember.team_id)
            .where(Team.organization_id == organization_id, Team.kind == "permanent")
        )
    ).all()
    by_agent: dict[str, Candidate] = {}
    by_agent_skills: dict[str, set[str]] = {}
    spec_of: dict[str, dict[str, Any]] = {}
    for member, team in rows:
        agent = await session.get(Agent, member.agent_id)
        if agent is None or agent.deleted_at is not None:
            continue
        c = by_agent.get(agent.id)
        if c is None:
            spec = (
                await session.execute(
                    select(AgentVersion.spec).where(
                        AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version
                    )
                )
            ).scalar_one_or_none() or {}
            conn_id = spec.get("connection_id")
            conn = await session.get(ProviderConnection, conn_id) if conn_id else None
            busy = len(
                (
                    await session.execute(
                        select(Task.id).where(Task.assigned_agent_id == agent.id, Task.status == "running")
                    )
                ).all()
            )
            spec_of[agent.id] = spec
            by_agent_skills[agent.id] = {str(x).lower() for x in (spec.get("skills") or [])}
            c = Candidate(
                agent.id,
                agent.name,
                tools=set(spec.get("tools") or []),
                role_text=str(spec.get("role") or ""),
                available=bool(agent.enabled and conn is not None and conn.enabled),
                busy=busy,
                mock=conn is not None and is_mock(conn),
                provider=conn.kind if conn is not None else "",
                model=str((conn.config or {}).get("model") or "") if conn is not None else "",
                state=(conn.last_state if conn is not None else None) or "untested",
                can_execute=True,
                why_not=(
                    "disabled"
                    if not agent.enabled
                    else "no_connection"
                    if conn is None
                    else "connection_disabled"
                    if not conn.enabled
                    else ""
                ),
            )
            by_agent[agent.id] = c
        if member.role not in LEADERS:
            if "task.execute" not in effective(member.role, (spec_of.get(agent.id) or {}).get("permissions")):
                c.can_execute = False
            c.roles.add(member.role)
            c.capabilities.update(member.capabilities or [])
            c.capabilities.update(by_agent_skills.get(agent.id, ()))  # skills the owner registered on the agent
        if team.id == home_team_id:
            c.home_roles.add(member.role)
    return list(by_agent.values())


@dataclass
class Squad:
    """The workers of one permanent team that a mission uses, and the leader that team registered."""

    leader_agent_id: str
    leader_name: str
    team_id: str
    team_name: str
    capabilities: list[str]
    worker_ids: list[str]

    def view(self) -> dict[str, Any]:
        return {
            "leader_agent_id": self.leader_agent_id,
            "leader_name": self.leader_name,
            "team_id": self.team_id,
            "team_name": self.team_name,
            "workers": list(self.worker_ids),
        }


async def find_squads(
    session: AsyncSession, organization_id: str, picks: list[Pick], *, exclude: set[str]
) -> list[Squad]:
    """For each picked worker, the leader of the (oldest) permanent team it works in. Only an enabled leader with an
    enabled connection counts; a worker whose team has no usable leader reports straight to the general manager."""
    squads: dict[str, Squad] = {}
    claimed: set[str] = set()
    for p in picks:
        rows = (
            await session.execute(
                select(Team)
                .join(TeamMember, TeamMember.team_id == Team.id)
                .where(
                    Team.organization_id == organization_id,
                    Team.kind == "permanent",
                    TeamMember.agent_id == p.agent_id,
                )
                .order_by(Team.created_at)
            )
        ).scalars()
        for team in rows:
            leader = (
                await session.execute(
                    select(TeamMember).where(TeamMember.team_id == team.id, TeamMember.role == "leader")
                )
            ).scalar_one_or_none()
            if leader is None or leader.agent_id in exclude or leader.agent_id in {x.agent_id for x in picks}:
                continue
            agent = await session.get(Agent, leader.agent_id)
            if agent is None or agent.deleted_at is not None or not agent.enabled:
                continue
            spec = (
                await session.execute(
                    select(AgentVersion.spec).where(
                        AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version
                    )
                )
            ).scalar_one_or_none() or {}
            conn = await session.get(ProviderConnection, spec.get("connection_id") or "")
            if conn is None or not conn.enabled:
                continue
            sq = squads.setdefault(
                leader.agent_id,
                Squad(agent.id, agent.name, team.id, team.name, list(leader.capabilities or []), []),
            )
            sq.worker_ids.append(p.agent_id)
            claimed.add(p.agent_id)
            break
    return list(squads.values())


def registered_specializations(pool: list[Candidate]) -> list[tuple[str, list[str], int]]:
    """(role, capabilities, agents) for the analysis prompt: only what is really registered and usable."""
    roles: dict[str, tuple[set[str], int]] = {}
    for c in pool:
        if not c.available:
            continue
        for r in c.roles:
            caps, n = roles.get(r, (set(), 0))
            roles[r] = (caps | c.capabilities, n + 1)
    return [(r, sorted(caps), n) for r, (caps, n) in sorted(roles.items())]


async def create_temporary_team(
    session: AsyncSession,
    *,
    home: Team,
    team_id: str,
    mission_id: str,
    title: str,
    manager: TeamMember,
    reviewer: TeamMember | None,
    picks: list[Pick],
    leaders: list[tuple[str, list[str]]] | None = None,
) -> Team:
    """A team owned by the mission. The owner's permanent team is not touched."""
    team = Team(
        id=team_id,
        organization_id=home.organization_id,
        name=f"Mission team · {title}"[:120],
        description=f"Formed by the manager for mission {mission_id}.",
        pattern=home.pattern,
        limits=dict(home.limits or {}),
        kind="temporary",
        mission_id=mission_id,
        created_by=home.created_by,
    )
    session.add(team)
    await session.flush()
    pos = 0

    def add(agent_id: str, role: str, caps: list[str]) -> None:
        nonlocal pos
        session.add(
            TeamMember(
                id=new_id("tmem"),
                organization_id=home.organization_id,
                team_id=team.id,
                agent_id=agent_id,
                role=role,
                capabilities=caps,
                position=pos,
            )
        )
        pos += 1

    add(manager.agent_id, "manager", list(manager.capabilities or []))
    for p in picks:
        add(p.agent_id, p.role, p.capabilities)
    for leader_id, caps in leaders or []:
        add(leader_id, "leader", caps)
    if reviewer is not None:
        add(reviewer.agent_id, "reviewer", list(reviewer.capabilities or []))
    await session.flush()
    return team


async def add_member(session: AsyncSession, team_id: str, organization_id: str, pick: Pick) -> None:
    last = (
        (
            await session.execute(
                select(TeamMember.position).where(TeamMember.team_id == team_id).order_by(TeamMember.position.desc())
            )
        )
        .scalars()
        .first()
    )
    session.add(
        TeamMember(
            id=new_id("tmem"),
            organization_id=organization_id,
            team_id=team_id,
            agent_id=pick.agent_id,
            role=pick.role,
            capabilities=pick.capabilities,
            position=(last or 0) + 1,
        )
    )


def now() -> float:
    return time.time()
