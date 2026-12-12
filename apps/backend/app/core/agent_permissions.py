"""What an AGENT may do (not to be confused with ``rbac.py``, which is what a USER may do).

Least privilege, decided in the backend at the moment of the action:

* An agent's action permissions come from the ROLE the owner gave it in the team it is working in (manager, leader,
  reviewer, or a worker role). Belonging to a team grants nothing beyond that role's own small set, and a worker role
  never includes review, merge, planning or team formation.
* The agent's own ``permissions`` setting can only NARROW that set (``deny``, ``allow``) and cap the risk of the tools
  it may use (``max_tool_risk``) or forbid single tools (``deny_tools``). It can never add an action the role lacks.
* Tools stay behind the agent's explicit tool list (``tools``): a tool is usable only when it is listed AND the
  permissions here do not forbid it.

A model's output cannot change any of this: the checks do not read what the model wrote.
"""

from __future__ import annotations

from typing import Any

MANAGER = frozenset({"mission.plan", "team.form", "task.delegate", "mission.summarize", "pr.merge"})
LEADER = frozenset({"task.brief", "support.request", "report.submit"})
REVIEWER = frozenset({"pr.review"})
WORKER = frozenset({"task.execute", "pr.open", "sandbox.exec"})

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {"manager": MANAGER, "leader": LEADER, "reviewer": REVIEWER}
ALL_ACTIONS = MANAGER | LEADER | REVIEWER | WORKER
RISKS = ("low", "medium", "high")


def role_permissions(role: str) -> frozenset[str]:
    """The role's own set. Every role that is not manager, leader or reviewer is a worker role."""
    return ROLE_PERMISSIONS.get(role, WORKER)


def clean(raw: Any) -> dict[str, Any]:
    """The stored ``permissions`` setting in its known shape. Unknown keys are dropped, bad values ignored."""
    out: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    if isinstance(raw.get("deny"), list):
        out["deny"] = sorted({str(x) for x in raw["deny"] if str(x) in ALL_ACTIONS})
    if isinstance(raw.get("allow"), list):
        out["allow"] = sorted({str(x) for x in raw["allow"] if str(x) in ALL_ACTIONS})
    if raw.get("max_tool_risk") in RISKS:
        out["max_tool_risk"] = raw["max_tool_risk"]
    if isinstance(raw.get("deny_tools"), list):
        out["deny_tools"] = sorted({str(x)[:60] for x in raw["deny_tools"] if str(x).strip()})
    return out


def validate(raw: dict[str, Any]) -> dict[str, Any]:
    """For saving: unknown action names or risk levels are mistakes the owner should hear about."""
    bad = [str(x) for k in ("deny", "allow") for x in (raw.get(k) or []) if str(x) not in ALL_ACTIONS]
    if bad:
        raise ValueError(f"unknown permission: {', '.join(sorted(set(bad)))}")
    if raw.get("max_tool_risk") not in (None, *RISKS):
        raise ValueError("max_tool_risk must be low, medium or high")
    return clean(raw)


def effective(role: str, setting: Any) -> frozenset[str]:
    """What this agent may do in this role: the role's set, narrowed by the agent's own ``allow`` and ``deny``."""
    cfg = clean(setting)
    granted = set(role_permissions(role))
    if "allow" in cfg:
        granted &= set(cfg["allow"])
    return frozenset(granted - set(cfg.get("deny", [])))


def narrowest(first: Any, second: Any) -> dict[str, Any]:
    """The setting that permits only what both permit."""
    a, b = clean(first), clean(second)
    out: dict[str, Any] = {}
    for key in ("deny", "deny_tools"):
        if key in a or key in b:
            out[key] = sorted({*a.get(key, []), *b.get(key, [])})
    allows = [set(x["allow"]) for x in (a, b) if "allow" in x]
    if allows:
        out["allow"] = sorted(set.intersection(*allows))
    caps = [x["max_tool_risk"] for x in (a, b) if "max_tool_risk" in x]
    if caps:
        out["max_tool_risk"] = min(caps, key=RISKS.index)
    return out


def tool_denied(setting: Any, tool: str, risk: str) -> str | None:
    """Why this agent may not use this tool, or None."""
    cfg = clean(setting)
    if tool in cfg.get("deny_tools", []):
        return f"The agent's permissions forbid the tool {tool!r}."
    cap = cfg.get("max_tool_risk")
    if cap is not None and RISKS.index(risk if risk in RISKS else "high") > RISKS.index(cap):
        return f"The agent's permissions allow tools up to {cap} risk; {tool!r} is {risk} risk."
    return None
