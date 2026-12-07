from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from nexus_bridge.config import Settings


def test_default_profile_always_listed(client: TestClient) -> None:
    body = client.get("/v1/browser/profiles").json()
    assert [p["id"] for p in body["profiles"]] == ["default"]
    assert body["profiles"][0]["is_default"] is True
    assert body["profiles"][0]["running"] is False


def test_create_rename_and_remove_profile(client: TestClient) -> None:
    created = client.post("/v1/browser/profiles", json={"name": "  Agent   one "})
    assert created.status_code == 201
    pid = created.json()["id"]
    assert created.json()["name"] == "Agent one"
    assert created.json()["port"] != 9333

    second = client.post("/v1/browser/profiles", json={"name": "Agent two"}).json()
    assert second["port"] != created.json()["port"]  # every profile has its own debugging port

    assert client.post("/v1/browser/profiles", json={"name": "agent ONE"}).status_code == 409
    assert client.put(f"/v1/browser/profiles/{pid}", json={"name": "Writer"}).json()["name"] == "Writer"

    names = {p["id"]: p["name"] for p in client.get("/v1/browser/profiles").json()["profiles"]}
    assert names[pid] == "Writer"
    assert client.delete(f"/v1/browser/profiles/{pid}").json() == {"removed": True}
    assert pid not in {p["id"] for p in client.get("/v1/browser/profiles").json()["profiles"]}


def test_default_profile_can_be_renamed_and_removed(client: TestClient) -> None:
    assert client.put("/v1/browser/profiles/default", json={"name": "Worker 12"}).json()["name"] == "Worker 12"
    assert client.delete("/v1/browser/profiles/default").json() == {"removed": True}
    assert client.get("/v1/browser/profiles").json()["profiles"] == []
    assert client.delete("/v1/browser/profiles/default").status_code == 404
    assert client.put("/v1/browser/profiles/default", json={"name": "x"}).status_code == 404
    assert client.delete("/v1/browser/profiles/nope").status_code == 404
    assert client.post("/v1/browser/profiles/nope/launch", json={}).status_code == 404


def test_launch_refuses_non_http_urls(client: TestClient) -> None:
    pid = client.post("/v1/browser/profiles", json={"name": "A"}).json()["id"]
    assert client.post(f"/v1/browser/profiles/{pid}/launch", json={"url": "file:///etc/passwd"}).status_code == 422


def test_profile_list_survives_restart(settings: Settings, tmp_path: Path) -> None:
    from nexus_bridge.app import create_app

    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers["Authorization"] = f"Bearer {app.state.hub.api_token}"
        pid = c.post("/v1/browser/profiles", json={"name": "Keep me"}).json()["id"]
    again = create_app(settings)
    with TestClient(again, base_url="http://127.0.0.1") as c:
        c.headers["Authorization"] = f"Bearer {again.state.hub.api_token}"
        ids = [p["id"] for p in c.get("/v1/browser/profiles").json()["profiles"]]
    assert pid in ids


def test_profiles_need_the_api_token(client: TestClient) -> None:
    client.headers.pop("Authorization")
    assert client.get("/v1/browser/profiles").status_code == 401
