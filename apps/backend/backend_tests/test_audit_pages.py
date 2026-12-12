"""The audit log is read a page at a time: nothing is skipped or repeated, and older entries are announced."""

from __future__ import annotations

from app.db.models import AuditLog

from .conftest import Env, add_user, owner_org_id


async def test_every_entry_is_reachable_a_page_at_a_time_even_with_equal_times(env: Env) -> None:
    org = await owner_org_id(env)
    async with env.c.db.session() as s:
        s.add_all(
            AuditLog(id=f"aud_{n:04d}", organization_id=org, action=f"test.{n}", created_at=5.0) for n in range(25)
        )
        await s.commit()
    seen: list[str] = []
    before = ""
    while True:
        page = (await env.api("GET", f"/audit?limit=7{before}")).json()
        seen += [e["id"] for e in page["entries"]]
        if page["next"] is None:
            break
        assert len(page["entries"]) == 7
        before = f"&before={page['next']}"
    everything = (await env.api("GET", "/audit?limit=500")).json()
    assert seen == [e["id"] for e in everything["entries"]] and everything["next"] is None
    assert len(seen) == len(set(seen)) >= 25


async def test_the_cursor_of_another_organization_is_refused(env: Env) -> None:
    async with env.c.db.session() as s:
        s.add(AuditLog(id="aud_mine", organization_id=await owner_org_id(env), action="test.mine"))
        await s.commit()
    other = await add_user(env, email="other@example.com", role="owner")
    r = await env.client.get(f"/api/v1/audit?before=aud_mine", headers=other)
    assert r.status_code == 404
