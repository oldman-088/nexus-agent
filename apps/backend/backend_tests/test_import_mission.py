"""A mission started from an existing project: nothing excluded reaches the model, the owner must read the list
before approving, and the result is written back as a new branch."""

from __future__ import annotations

from pathlib import Path

from .conftest import Env
from .team_helpers import detail, drive, make_team, new_mission
from .test_import_project import FAKE_KEY, git, project
from .test_missions import use_func


async def test_an_imported_project_reaches_the_team_without_its_secrets_and_comes_back_as_a_branch(
    env: Env, tmp_path: Path
) -> None:
    root = project(tmp_path / "p")
    head = git(root, "rev-parse", "HEAD")
    conn = use_func(env, lambda _u, _s: None)  # the scripted demo model answers; every prompt is recorded
    t = await make_team(env, coders=1)
    m = await new_mission(env, t["team"]["id"], auto_approve_plan=True, import_path=str(root))
    shown = (await detail(env, m["id"]))["mission"]["import"]
    assert shown["files"] == 2 and {e["path"] for e in shown["excluded"]} >= {
        ".env",
        "key.pem",
        "config.py",
        "logo.png",
    }

    # exclusions: the plan is NOT approved by itself, and approving needs the owner's acknowledgement
    d = await drive(env, m["id"], until=("awaiting_plan_approval",), approve_plan=False)
    assert d["mission"]["status"] == "awaiting_plan_approval"
    refused = await env.api("POST", f"/missions/{m['id']}/approve-plan")
    assert refused.status_code == 409 and "excluded_not_acknowledged" in refused.text
    ok = await env.api("POST", f"/missions/{m['id']}/approve-plan", json={"acknowledge_excluded": True})
    assert ok.status_code == 200, ok.text
    d = await drive(env, m["id"], approve_plan=False)
    assert d["mission"]["status"] == "completed", d["mission"]["error"]

    # nothing that was left out was ever sent to a model, whatever the role
    sent = "\n".join(conn.prompts)
    assert FAKE_KEY not in sent and "PRIVATE KEY" not in sent and "SQLite format" not in sent
    assert (
        "app.py" in sent and "key.pem" not in sent and "data.sqlite3" not in sent
    )  # the planner saw the allowed files only

    out = (await env.api("POST", f"/missions/{m['id']}/export")).json()
    assert out["kind"] == "branch" and out["branch"] == "nexus/greeter"
    assert (
        git(root, "rev-parse", "HEAD") == head and git(root, "status", "--porcelain") == ""
    )  # the owner's work is as it was
    assert git(root, "show", "nexus/greeter:.env").startswith("API_KEY=")  # their secrets stay theirs, untouched
    assert (await env.api("POST", f"/missions/{m['id']}/export")).status_code == 409  # a branch is never overwritten


async def test_a_project_with_unsaved_changes_is_refused_when_the_mission_is_created(env: Env, tmp_path: Path) -> None:
    root = project(tmp_path / "p")
    (root / "app.py").write_text("changed\n")
    t = await make_team(env, coders=1)
    r = await env.api(
        "POST", "/missions", json={"team_id": t["team"]["id"], "title": "x", "objective": "y", "import_path": str(root)}
    )
    assert r.status_code == 422 and "uncommitted_changes" in r.text
