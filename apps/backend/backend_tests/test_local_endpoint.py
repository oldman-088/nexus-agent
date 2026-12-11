"""A "local" Ollama connection can only point at this machine, and that is decided before any request is made.

No request leaves the process: the transport is fake, and the refused cases never get as far as a transport."""

from __future__ import annotations

import socket
from typing import Any

import httpx
import pytest
from app.connections.base import ConnectionFailure
from app.connections.loopback import NotLocal, loopback_url
from app.connections.ollama import OllamaConnection
from app.db.models import ProviderConnection
from app.memory.embeddings import EmbeddingError, OllamaEmbedder

from .conftest import Env

LOCAL = {
    "http://localhost": "http://127.0.0.1",
    "http://localhost:11434": "http://127.0.0.1:11434",
    "http://LocalHost:11434/": "http://127.0.0.1:11434",
    "http://127.0.0.1": "http://127.0.0.1",
    "http://127.0.0.1:11434": "http://127.0.0.1:11434",
    "  http://127.0.0.1:11434/  ": "http://127.0.0.1:11434",
    "http://127.8.9.10:80": "http://127.8.9.10:80",
    "https://127.0.0.1:11434": "https://127.0.0.1:11434",
    "http://127.0.0.1:11434/ollama/": "http://127.0.0.1:11434/ollama",
    "http://[::1]": "http://[::1]",
    "http://[::1]:11434": "http://[::1]:11434",
    "http://[0:0:0:0:0:0:0:1]:11434": "http://[::1]:11434",
}

REFUSED = {
    "public ipv4": ["http://8.8.8.8:11434", "http://93.184.216.34"],
    "public ipv6": ["http://[2001:4860:4860::8888]:11434"],
    "private or special address": [
        "http://10.0.0.5:11434",
        "http://192.168.1.10:11434",
        "http://172.16.0.1",
        "http://169.254.169.254",
        "http://0.0.0.0:11434",
        "http://[::]:11434",
        "http://[::ffff:127.0.0.1]:11434",
        "http://[::ffff:8.8.8.8]",
    ],
    "remote name": [
        "http://example.com:11434",
        "http://ollama.internal",
        "http://host.docker.internal:11434",
        "http://localhost.example.com",
        "http://127.0.0.1.nip.io",
        "http://localhost.",
        "http://api.localhost",
        "http://[localhost]",
    ],
    "credentials": [
        "http://user:pass@127.0.0.1:11434",
        "http://user@localhost:11434",
        "http://127.0.0.1@example.com",
        "http://127.0.0.1:11434@example.com",
        "http://@127.0.0.1",
    ],
    "malformed": [
        "",
        "   ",
        "127.0.0.1:11434",
        "localhost",
        "//127.0.0.1",
        "ftp://127.0.0.1",
        "file:///etc/passwd",
        "http://",
        "http:///path",
        "http://:11434",
        "http://127.0.0.1:",
        "http://127.0.0.1:0",
        "http://127.0.0.1:65536",
        "http://127.0.0.1:abc",
        "http://[::1",
        "http://::1:11434",
        "http://[127.0.0.1]",
        "http://[::1%25eth0]",
        "http://[::1]example.com",
    ],
    "edge cases": [
        "http://2130706433",  # 127.0.0.1 as one number
        "http://127.1",
        "http://0x7f000001",
        "http://0177.0.0.1",
        "http://127.0.0.1\\@example.com",
        "http://example.com\\@127.0.0.1",
        "http://127.0.0.1 .example.com",
        "http://127.0.0.1/\r\nHost: example.com",
        "http://127.0.0.1\t",  # trimmed to a valid address: see below
        "http://example.com#@127.0.0.1",
        "http://example.com?@127.0.0.1",
        "http://127.0.0.1?x=1",
        "http://127.0.0.1#x",
        "http://127.0.0.1/%2e%2e",
        "http://127。0。0。1",  # full-width dots
        "http://ⓛocalhost",
    ],
}
REFUSED["edge cases"].remove("http://127.0.0.1\t")  # surrounding blank space is simply trimmed


@pytest.mark.parametrize(("given", "used"), LOCAL.items())
def test_a_local_address_is_accepted(given: str, used: str) -> None:
    assert loopback_url(given) == used


@pytest.mark.parametrize("url", [u for group in REFUSED.values() for u in group])
def test_anything_else_is_refused_and_no_client_is_ever_built(url: str) -> None:
    with pytest.raises(NotLocal):
        loopback_url(url)
    with pytest.raises(ConnectionFailure) as exc:
        OllamaConnection("o", "m", url)
    assert exc.value.code == "endpoint_not_local" and not exc.value.uncertain and not exc.value.retryable


def test_no_name_is_ever_looked_up(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("DNS was asked")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "gethostbyname", forbidden)
    assert loopback_url("http://localhost:11434") == "http://127.0.0.1:11434"
    with pytest.raises(NotLocal):
        loopback_url("http://example.com")


async def test_localhost_is_connected_to_as_the_loopback_address_itself() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"models": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    await OllamaConnection("o", "m", "http://localhost:11434", client=client).list_models()
    assert seen == ["http://127.0.0.1:11434/api/tags"]


def test_a_proxy_from_the_environment_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.com:3128")
    assert OllamaConnection("o", "m")._client.trust_env is False


async def test_the_embedding_model_address_is_held_to_the_same_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    async def forbidden(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a request was made")

    monkeypatch.setattr(httpx.AsyncClient, "send", forbidden)
    with pytest.raises(EmbeddingError):
        await OllamaEmbedder("http://example.com:11434", "m").embed(["private note"])


async def test_the_api_refuses_a_remote_address_and_changes_nothing(env: Env) -> None:
    def body(url: str) -> dict[str, Any]:
        return {"kind": "local", "name": "x", "config": {"model": "m", "base_url": url}}

    before = (await env.api("GET", "/connections")).json()["connections"]
    for url in ("http://example.com:11434", "http://8.8.8.8", "http://u:p@127.0.0.1"):
        r = await env.api("POST", "/connections", json=body(url))
        assert r.status_code == 422 and r.json()["detail"]["code"] == "endpoint_not_local", r.text
    assert (await env.api("GET", "/connections")).json()["connections"] == before

    made = await env.api("POST", "/connections", json=body("http://localhost:11434"))
    assert made.status_code == 201 and made.json()["config"]["base_url"] == "http://localhost:11434"  # kept as written
    cid = made.json()["id"]
    changed = await env.api("PATCH", f"/connections/{cid}", json={"config": {"base_url": "http://example.com"}})
    assert changed.status_code == 422
    rows = (await env.api("GET", "/connections")).json()["connections"]
    assert next(r for r in rows if r["id"] == cid)["config"]["base_url"] == "http://localhost:11434"

    assert (await env.api("GET", "/connections/local/models?base_url=http://example.com")).status_code == 422
    pull = await env.api("POST", "/connections/local/pull", json={"name": "m", "base_url": "http://example.com"})
    assert pull.status_code == 422


async def test_a_remote_address_saved_earlier_is_refused_when_used(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    body = {"kind": "local", "name": "old", "config": {"model": "m"}}
    cid = (await env.api("POST", "/connections", json=body)).json()["id"]
    async with env.c.db.session() as s:
        row = await s.get(ProviderConnection, cid)
        assert row is not None
        row.config = {**row.config, "base_url": "http://example.com:11434"}
        await s.commit()
    checked = (await env.api("POST", f"/connections/{cid}/check")).json()
    assert checked["state"] == "offline" and checked["detail"] == "endpoint_not_local"
    agent = await env.make_agent(name="Asker", connection_id=cid)
    _, run_id = await env.chat(agent["id"], "hello")
    run = await env.wait_run(run_id)
    assert run["status"] == "failed" and run["error"]["code"] == "endpoint_not_local"
    async with env.c.db.session() as s:
        row = await s.get(ProviderConnection, cid)
        assert row is not None and row.config["base_url"] == "http://example.com:11434"  # never rewritten
