"""The manager chat and the workforce meet here.

A mission started from a conversation keeps that conversation's id. From then on:

* the owner's request is saved in the conversation (so history, export and the manager's memory contain it);
* while the mission runs, a short status note is added to what the manager sees on the next chat message, so the owner
  can talk to the manager naturally during execution (a chat message never cancels or resets a mission: the mission has
  its own run, separate from the chat's runs);
* when the mission ends, a final report is saved in the conversation, exactly once.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_id
from app.core.rbac import AuthContext
from app.db.base import Database
from app.db.models import Agent, Conversation, Message, Mission, PullRequest, Task, TeamMember

from .errors import AppError, NotFound

TERMINAL = ("completed", "completed_with_warnings", "failed", "cancelled")
ICON = {
    "completed_with_warnings": "⚠️",
    "unresolved": "❔",
    "completed": "✅",
    "failed": "❌",
    "cancelled": "⏹",
    "running": "⏳",
    "pending": "⏳",
    "replaced": "↻",
}


async def check_conversation(session: AsyncSession, ctx: AuthContext, conversation_id: str) -> Conversation:
    conv = await session.get(Conversation, conversation_id)
    if conv is None or conv.organization_id != ctx.organization_id or conv.deleted_at is not None:
        raise NotFound("Conversation")
    return conv


async def save_request(session: AsyncSession, organization_id: str, mission: Mission) -> None:
    """The owner's request, as a message of the conversation (not tied to a chat run)."""
    assert mission.conversation_id
    session.add(
        Message(
            id=new_id("msg"),
            organization_id=organization_id,
            conversation_id=mission.conversation_id,
            run_id=None,
            role="user",
            content=mission.objective,
            meta={"kind": "mission_request", "mission_id": mission.id},
        )
    )


async def _names(session: AsyncSession, agent_ids: set[str]) -> dict[str, str]:
    if not agent_ids:
        return {}
    rows = (await session.execute(select(Agent.id, Agent.name).where(Agent.id.in_(agent_ids)))).all()
    return {a: n for a, n in rows}


async def build_report(session: AsyncSession, m: Mission) -> str:
    tasks = list(
        (await session.execute(select(Task).where(Task.mission_id == m.id).order_by(Task.created_at))).scalars()
    )
    prs = {
        p.task_id: p
        for p in (await session.execute(select(PullRequest).where(PullRequest.mission_id == m.id))).scalars()
    }
    members = list((await session.execute(select(TeamMember).where(TeamMember.team_id == m.team_id))).scalars())
    names = await _names(
        session, {x.agent_id for x in members} | {t.assigned_agent_id for t in tasks if t.assigned_agent_id}
    )
    lines = [f"## {m.title} · {ICON.get(m.status, '')} {m.status}"]
    if m.status in ("completed", "completed_with_warnings"):
        lines.append(m.summary or "")
    elif m.error:
        lines.append(f"{m.error.get('code', '')}: {m.error.get('message', '')}")
    if members:
        lines += ["", "### Team"] + [f"- {names.get(x.agent_id, x.agent_id)} ({x.role})" for x in members]
    shown = [t for t in tasks if t.status != "replaced"]
    if shown:
        lines += ["", "### Tasks"]
        for t in shown:
            who = names.get(t.assigned_agent_id or "", "")
            pr = prs.get(t.id)
            bits = [
                b
                for b in (
                    who,
                    f"PR #{pr.number} {pr.status}" if pr else "",
                    f"{t.attempts} attempt(s)" if t.attempts > 1 else "",
                )
                if b
            ]
            err = f" — {t.error.get('code')}" if t.status == "failed" and t.error else ""
            lines.append(
                f"- {ICON.get(t.status, '•')} {t.key}: {t.title}" + (f" ({', '.join(bits)})" if bits else "") + err
            )
    if m.replans:
        lines += ["", f"Replans: {m.replans}"]
    return "\n".join(x for x in lines if x is not None).strip()


async def post_report(db: Database, mission_id: str) -> bool:
    """Save the final report in the mission's conversation. Once only: a restart that finishes it again adds nothing."""
    async with db.session() as s:
        m = await s.get(Mission, mission_id)
        if m is None or not m.conversation_id or m.status not in TERMINAL:
            return False
        existing = (
            await s.execute(
                select(Message).where(Message.conversation_id == m.conversation_id, Message.role == "assistant")
            )
        ).scalars()
        if any(
            (x.meta or {}).get("kind") == "mission_report" and (x.meta or {}).get("mission_id") == m.id
            for x in existing
        ):
            return False
        s.add(
            Message(
                id=new_id("msg"),
                organization_id=m.organization_id,
                conversation_id=m.conversation_id,
                run_id=None,
                role="assistant",
                content=await build_report(s, m),
                meta={"kind": "mission_report", "mission_id": m.id, "status": m.status},
            )
        )
        await s.commit()
        return True


async def active_note(session: AsyncSession, conversation_id: str) -> str:
    """What the manager should know about this conversation's running missions (empty when there are none)."""
    missions = list(
        (
            await session.execute(
                select(Mission).where(Mission.conversation_id == conversation_id, Mission.status.notin_(TERMINAL))
            )
        ).scalars()
    )
    if not missions:
        return ""
    out = ["[Mission status, for your information. Answer the owner's message normally; do not restart these.]"]
    for m in missions:
        tasks = list((await session.execute(select(Task).where(Task.mission_id == m.id))).scalars())
        live = [t for t in tasks if t.status != "replaced"]
        done = sum(1 for t in live if t.status == "completed")
        running = [t.title for t in live if t.status == "running"]
        failed = [t.title for t in live if t.status == "failed"]
        line = f"- {m.title}: {m.status}, {done}/{len(live)} tasks done"
        if running:
            line += f"; working on: {', '.join(running[:4])}"
        if failed:
            line += f"; failed: {', '.join(failed[:4])}"
        unknown = [t.title for t in live if t.status == "unresolved"]
        if unknown:
            line += f"; outcome being checked: {', '.join(unknown[:4])}"
        if m.status in ("awaiting_clarification", "awaiting_plan_approval", "paused", "needs_intervention"):
            line += "; waiting for the owner"
        out.append(line)
    return "\n".join(out)


def check_link(conv: Conversation, agent_ids: set[str]) -> None:
    """A mission may be started from a chat with the team's manager (or any of its members)."""
    if conv.agent_id not in agent_ids:
        raise AppError("conversation_not_in_team", "This conversation is not with a member of the team.", 422)


__all__: list[Any] = ["active_note", "build_report", "check_conversation", "check_link", "post_report", "save_request"]
