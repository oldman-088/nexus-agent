"""The agent policy view: the role's maximum, what the agent's own settings narrow it to, why a tool is refused, and the
retry policy after the team's ceiling. It shows what the backend enforces; it grants nothing (MOCK)."""

from __future__ import annotations

from .conftest import Env, add_user, owner_org_id
from .team_helpers import make_team


async def test_the_view_shows_the_role_maximum_the_narrowing_and_the_reason_a_tool_is_refused(env: Env) -> None:
    t = await make_team(env, coders=1, limits={"max_retries": 1})
    coder = next(m for m in t["members"] if m["role"] == "coder") if "members" in t else None
    agent_id = coder["agent_id"] if coder else t["coders"][0]["id"]
    spec = (await env.api("GET", f"/agents/{agent_id}")).json()["spec"]
    spec = {
        **spec,
        "tools": ["calculator", "http_get"],
        "permissions": {"deny": ["pr.open"], "deny_tools": ["http_get"], "max_tool_risk": "low"},
        "retry_policy": {"max_retries": 9, "retry_on": ["provider"]},
    }
    assert (await env.api("PUT", f"/agents/{agent_id}", json={"spec": spec})).status_code == 200
    view = (await env.api("GET", f"/agents/{agent_id}/policy")).json()
    [team] = view["teams"]
    assert team["role"] == "coder" and team["role_maximum"] == ["pr.open", "sandbox.exec", "task.execute"]
    assert team["effective"] == ["sandbox.exec", "task.execute"] and team["narrowed_away"] == ["pr.open"]
    tools = {x["name"]: x for x in view["tools"]}
    assert tools["calculator"]["allowed"] is True
    assert tools["http_get"]["allowed"] is False and "forbid" in tools["http_get"]["denied_because"]
    # asking for 9 retries does nothing beyond what the team allows
    assert team["retry"]["max_retries"] == 1 and team["retry"]["team_max_retries"] == 1
    assert team["retry"]["retry_on"] == ["provider"]


async def test_no_setting_can_widen_a_role_and_the_view_reflects_that(env: Env) -> None:
    t = await make_team(env, coders=1)
    coder = next(m for m in t["members"] if m["role"] == "coder") if "members" in t else None
    agent_id = coder["agent_id"] if coder else t["coders"][0]["id"]
    spec = (await env.api("GET", f"/agents/{agent_id}")).json()["spec"]
    # an 'allow' naming manager powers does not give a coder those powers
    rejected = await env.api(
        "PUT", f"/agents/{agent_id}", json={"spec": {**spec, "permissions": {"allow": ["pr.merge", "task.execute"]}}}
    )
    assert rejected.status_code == 200
    [team] = (await env.api("GET", f"/agents/{agent_id}/policy")).json()["teams"]
    assert "pr.merge" not in team["effective"] and team["effective"] == ["task.execute"]


async def test_a_viewer_can_read_the_view_and_an_unknown_agent_is_404(env: Env) -> None:
    t = await make_team(env, coders=1)
    coder = next(m for m in t["members"] if m["role"] == "coder") if "members" in t else None
    agent_id = coder["agent_id"] if coder else t["coders"][0]["id"]
    org = await owner_org_id(env)
    other = await add_user(env, email="v@example.com", role="viewer", org_id=org)
    ok = await env.api("GET", f"/agents/{agent_id}/policy", headers=other)
    assert ok.status_code == 200  # a viewer may read agents; reading grants nothing
    assert (await env.api("GET", "/agents/agent_nope/policy")).status_code == 404
