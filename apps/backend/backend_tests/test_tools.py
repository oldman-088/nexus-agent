from __future__ import annotations

import httpx
import pytest
from app.tools.gateway import ToolGateway
from app.tools.registry import ToolContext, ToolError, calculator, current_time, http_get, knowledge_search

CTX = ToolContext(config={})


@pytest.mark.parametrize(
    ("expr", "want"),
    [
        ("2+3*4", 14),
        ("(1+2)**3", 27),
        ("-5 + 2", -3),
        ("10 // 3", 3),
        ("sqrt(16)", 4.0),
        ("max(1, 9, 3)", 9),
        ("7 % 4", 3),
    ],
)
async def test_calculator_computes(expr: str, want: float) -> None:
    assert (await calculator({"expression": expr}, CTX))["result"] == want


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('id')",
        "open('/etc/passwd')",
        "1; 2",
        "a+1",
        "[1,2]",
        "2**100000",
        "lambda: 1",
        "(1).__class__",
        "'a'*10",
        "True+1",
    ],
)
async def test_calculator_refuses_anything_but_arithmetic(expr: str) -> None:
    with pytest.raises(ToolError) as err:
        await calculator({"expression": expr}, CTX)
    assert err.value.code in ("invalid_input",)


async def test_calculator_division_by_zero_and_length() -> None:
    with pytest.raises(ToolError) as err:
        await calculator({"expression": "1/0"}, CTX)
    assert err.value.code == "math_error"
    with pytest.raises(ToolError):
        await calculator({"expression": "1+" * 200 + "1"}, CTX)


async def test_current_time_and_unknown_timezone() -> None:
    out = await current_time({"timezone": "Asia/Riyadh"}, CTX)
    assert out["timezone"] == "Asia/Riyadh" and out["iso"].endswith("+03:00")
    assert "unix" in await current_time({}, CTX)
    with pytest.raises(ToolError):
        await current_time({"timezone": "Mars/Base"}, CTX)


async def test_knowledge_search_is_a_stub_that_says_so() -> None:
    out = await knowledge_search({"query": "anything"}, CTX)
    assert out["configured"] is False and out["results"] == [] and "not configured" in out["message"]


@pytest.fixture
def fake_http(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    real = httpx.AsyncClient
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"location": "http://evil.example/"})
        if request.url.path == "/big":
            return httpx.Response(200, text="x" * 50_000, headers={"content-type": "text/plain"})
        if request.url.path == "/bin":
            return httpx.Response(200, content=b"\x00\x01", headers={"content-type": "application/octet-stream"})
        return httpx.Response(200, json={"ok": True}, headers={"content-type": "application/json"})

    monkeypatch.setattr(
        "app.tools.registry.httpx.AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )
    return seen


async def test_http_get_only_reaches_allowed_hosts(fake_http: list[httpx.Request]) -> None:
    ctx = ToolContext(config={"allowed_hosts": ["api.example.com", "127.0.0.1:4500"]})
    assert (await http_get({"url": "https://api.example.com/x"}, ctx))["status"] == 200
    assert (await http_get({"url": "http://127.0.0.1:4500/x"}, ctx))["status"] == 200
    for url in (
        "https://evil.example/x",
        "http://127.0.0.1:9999/x",
        "http://api.example.com.evil.net/",
        "https://sub.api.example.com/",
    ):
        with pytest.raises(ToolError) as err:
            await http_get({"url": url}, ctx)
        assert err.value.code == "not_allowed"
    assert len(fake_http) == 2  # nothing was sent to the refused hosts


async def test_http_get_input_rules(fake_http: list[httpx.Request]) -> None:
    with pytest.raises(ToolError) as err:
        await http_get({"url": "https://api.example.com/"}, ToolContext(config={}))
    assert err.value.code == "not_allowed"  # no allowed hosts configured at all
    ctx = ToolContext(config={"allowed_hosts": ["api.example.com"]})
    for bad in ("ftp://api.example.com/", "file:///etc/passwd", "javascript:alert(1)", "not a url"):
        with pytest.raises(ToolError) as e2:
            await http_get({"url": bad}, ctx)
        assert e2.value.code == "invalid_input"


async def test_http_get_does_not_follow_redirects_truncates_and_skips_binary(fake_http: list[httpx.Request]) -> None:
    ctx = ToolContext(config={"allowed_hosts": ["api.example.com"]})
    redirect = await http_get({"url": "https://api.example.com/redirect"}, ctx)
    assert redirect["status"] == 302 and len(fake_http) == 1  # evil.example was never contacted
    big = await http_get({"url": "https://api.example.com/big"}, ctx)
    assert big["truncated"] is True and len(big["body"]) == 20_000
    binary = await http_get({"url": "https://api.example.com/bin"}, ctx)
    assert binary["body"] == "" and "non-text" in binary["note"]


def test_gateway_checks_allow_list_schema_and_approval_flags() -> None:
    g = ToolGateway()
    kw = {"tool_config": {}, "approval_tools": []}
    with pytest.raises(ToolError, match="no tool named"):
        g.prepare(allowed=["calculator"], name="rm", arguments={}, **kw)
    with pytest.raises(ToolError, match="not allowed"):
        g.prepare(allowed=["calculator"], name="current_time", arguments={}, **kw)
    with pytest.raises(ToolError, match="JSON object"):
        g.prepare(allowed=["calculator"], name="calculator", arguments=["x"], **kw)
    with pytest.raises(ToolError, match="expression"):
        g.prepare(allowed=["calculator"], name="calculator", arguments={}, **kw)
    with pytest.raises(ToolError):
        g.prepare(
            allowed=["calculator"], name="calculator", arguments={"expression": "1", "extra": 1}, **kw
        )  # additionalProperties: false
    assert (
        g.prepare(allowed=["calculator"], name="calculator", arguments={"expression": "1"}, **kw).requires_approval
        is False
    )
    assert (
        g.prepare(
            allowed=["calculator"],
            name="calculator",
            arguments={"expression": "1"},
            tool_config={},
            approval_tools=["calculator"],
        ).requires_approval
        is True
    )
    assert (
        g.prepare(allowed=["http_get"], name="http_get", arguments={"url": "http://x"}, **kw).requires_approval is True
    )  # declared by the tool


async def test_tools_endpoint_lists_the_registry(env) -> None:  # type: ignore[no-untyped-def]
    tools = {t["name"]: t for t in (await env.api("GET", "/tools")).json()["tools"]}
    sandbox = {
        "python_exec",
        "shell",
        "file_write",
        "file_read",
        "file_list",
        "git_commit",
        "artifact_save",
        "todo_update",
    }
    assert set(tools) == {"calculator", "current_time", "http_get", "knowledge_search"} | sandbox | {
        "memory_save",
        "memory_search",
    }
    assert tools["http_get"]["requires_approval"] is True and tools["http_get"]["risk"] == "medium"
    assert tools["calculator"]["input_schema"]["required"] == ["expression"]
