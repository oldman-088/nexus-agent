"""M2: one manager, two workers and a reviewer carry three dependent tasks to a delivered result.

MOCK model only. The model here is a scripted function of the prompt it is sent: it can only produce the right files if
the prompt really contains the earlier worker's file contents, and it only approves a change when the changed file
contents it is shown are right. The git repositories, the pull requests and the approvals are real."""

from __future__ import annotations

import io
import json
import zipfile
from typing import Any

from app.workforce import prompts as P

from .conftest import Env
from .fakes_team import FuncConnection
from .team_helpers import detail, drive, events, make_team, new_mission

STATS_V1 = 'STAMP = "k7f3"\n\n\ndef mean(xs):\n    return sum(xs) / len(xs)\n'
STATS_V2 = (
    'STAMP = "k7f3"\n\n\ndef mean(xs):\n    if not xs:\n        raise ValueError("mean() of an empty list")\n'
    "    return sum(xs) / len(xs)\n"
)
PLAN = {
    "tasks": [
        {"id": "t1", "title": "Write stats.py", "description": "A mean() helper.", "role": "coder", "depends_on": []},
        {
            "id": "t2",
            "title": "Write report.py on top of stats.py",
            "description": "A report that uses the mean() helper from stats.py.",
            "role": "coder",
            "depends_on": ["t1"],
        },
        {
            "id": "t3",
            "title": "Write the README for stats.py and report.py",
            "description": "Explain both files.",
            "role": "coder",
            "depends_on": ["t2"],
        },
    ]
}


def reply(files: list[tuple[str, str]], summary: str) -> str:
    return json.dumps({"summary": summary, "files": [{"path": p, "content": c} for p, c in files]})


class Model:
    """A scripted 'model' that reasons from what the prompt actually contains."""

    def __init__(self) -> None:
        self.worker_prompts: dict[str, list[str]] = {}
        self.review_prompts: list[str] = []

    def __call__(self, user: str, _system: str) -> str | None:
        first = user.splitlines()[0]
        if first == P.PLANNER:
            return json.dumps(PLAN)
        if first == P.WORKER:
            key = P.field(user, "Task key")
            self.worker_prompts.setdefault(key, []).append(user)
            return self.work(key, user)
        if first == P.REVIEWER:
            self.review_prompts.append(user)
            return self.review(user)
        return None

    def work(self, key: str, prompt: str) -> str:
        if key == "t1":
            # the first attempt forgets the empty list; it fixes it only when the review feedback says so
            fixed = "empty list" in prompt and "Review feedback:" in prompt
            return reply([("stats.py", STATS_V2 if fixed else STATS_V1)], "mean helper")
        if key == "t2":
            stamp = "k7f3" if 'STAMP = "k7f3"' in prompt and "def mean(xs):" in prompt else "MISSING"
            body = f"from stats import mean\n\n# built on stats {stamp}\nprint(mean([1, 2, 3]))\n"
            return reply([("report.py", body)], "report using mean")
        stamp = "k7f3" if "from stats import mean" in prompt and 'STAMP = "k7f3"' in prompt else "MISSING"
        return reply([("README.md", f"# Stats\n\nstats.py has mean(); report.py prints it. ({stamp})\n")], "readme")

    def review(self, prompt: str) -> str:
        if "def mean(xs):" in prompt and "if not xs" not in prompt:
            comments = ["mean() fails on an empty list: it divides by zero."]
            return json.dumps({"verdict": "request_changes", "summary": "Bug.", "comments": comments})
        return json.dumps({"verdict": "approve", "summary": "Fine.", "comments": []})


async def run_mission(env: Env) -> tuple[dict[str, Any], Model, dict[str, Any]]:
    team = await make_team(env, coders=2, delay=5)
    model = Model()
    conn = FuncConnection(model, 5)

    async def build(_s: Any, _row: Any) -> FuncConnection:
        return conn

    env.c.workforce.d.build_connection = build
    m = await new_mission(env, team["team"]["id"], objective="Build a small statistics helper with a report")
    d = await drive(env, m["id"], approve_plan=True)
    return d, model, team


async def test_three_dependent_tasks_end_with_the_accepted_files(env: Env) -> None:
    d, _model, _team = await run_mission(env)
    assert d["mission"]["status"] == "completed", d["mission"]
    assert [t["key"] for t in d["tasks"]] == ["t1", "t2", "t3"]
    assert all(t["status"] == "completed" for t in d["tasks"])
    m = d["mission"]["id"]
    listing = (await env.api("GET", f"/missions/{m}/files")).json()
    assert {"stats.py", "report.py", "README.md"} <= {f["path"] for f in listing["files"]}
    stats = (await env.api("GET", f"/missions/{m}/files/stats.py")).json()
    assert stats["content"] == STATS_V2  # the accepted version, not the first attempt


async def test_the_second_worker_builds_on_the_first_workers_actual_file(env: Env) -> None:
    d, model, _team = await run_mission(env)
    assert d["mission"]["status"] == "completed"
    p2 = model.worker_prompts["t2"][0]
    assert 'STAMP = "k7f3"' in p2 and "def mean(xs):" in p2  # the real contents, not only the file name
    m = d["mission"]["id"]
    report = (await env.api("GET", f"/missions/{m}/files/report.py")).json()["content"]
    assert "built on stats k7f3" in report and "MISSING" not in report
    readme = (await env.api("GET", f"/missions/{m}/files/README.md")).json()["content"]
    assert "(k7f3)" in readme  # the third task saw both earlier files


async def test_the_reviewer_sees_the_changed_contents_finds_the_bug_and_the_fix_is_what_ships(env: Env) -> None:
    d, model, _team = await run_mission(env)
    t1 = next(t for t in d["tasks"] if t["key"] == "t1")
    assert t1["attempts"] == 2
    prs = [p for p in d["pull_requests"] if p["task_id"] == t1["id"]]
    assert [p["status"] for p in prs] == ["changes_requested", "merged"]
    first = (await env.api("GET", f"/pull-requests/{prs[0]['id']}")).json()["reviews"][0]
    assert first["verdict"] == "request_changes" and "empty list" in first["comments"][0]
    assert any("def mean(xs):" in p for p in model.review_prompts)  # whole file contents were in front of the reviewer
    assert "empty list" in model.worker_prompts["t1"][1] and "Review feedback:" in model.worker_prompts["t1"][1]


async def test_the_deliverable_can_be_listed_viewed_and_downloaded_and_matches(env: Env) -> None:
    d, _model, _team = await run_mission(env)
    m = d["mission"]["id"]
    zipped = await env.api("GET", f"/missions/{m}/files.zip")
    assert zipped.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zipped.content)) as z:
        assert z.testzip() is None
        assert z.read("stats.py").decode() == STATS_V2
        assert "report.py" in z.namelist() and "README.md" in z.namelist()


async def test_each_task_is_merged_once_and_only_after_the_owner_approved_it(env: Env) -> None:
    d, _model, _team = await run_mission(env)
    evs = await events(env, d["mission"]["run_id"])
    merged = [e for e in evs if e["event_type"] == "pr.merged"]
    assert len(merged) == 3 and len({e["payload"]["number"] for e in merged}) == 3
    approvals = [e for e in evs if e["event_type"] == "approval.requested" and e["payload"]["tool"] == "merge_pr"]
    assert len(approvals) == 3
    order = {x["key"]: x["id"] for x in d["tasks"]}
    started = {e["task_id"]: e["sequence"] for e in evs if e["event_type"] == "task.started"}
    done = {e["task_id"]: e["sequence"] for e in evs if e["event_type"] == "task.completed"}
    assert done[order["t1"]] < started[order["t2"]] and done[order["t2"]] < started[order["t3"]]  # a real chain


async def test_the_final_report_says_what_happened_and_nothing_else(env: Env) -> None:
    d, _model, _team = await run_mission(env)
    summary = d["mission"]["summary"] or ""
    assert "3 task(s) finished" in summary  # the count comes from the tasks, not from the model
    assert "failed" not in summary.lower()
    again = await detail(env, d["mission"]["id"])
    assert again["mission"]["status"] == "completed"
