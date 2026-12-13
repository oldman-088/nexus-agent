from __future__ import annotations

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from nexus_bridge.app import create_app
from nexus_bridge.config import Settings
from nexus_bridge.protocol import CloseCode
from starlette.websockets import WebSocketDisconnect

from .conftest import MOCK_ORIGIN, connect_tab, hello, hub_of, open_page, pair, recv_until


def wait_for(fn: Any, timeout: float = 5.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("condition not met in time")


def request_status(client: TestClient, request_id: str) -> str:
    return str(client.get(f"/v1/requests/{request_id}").json()["request"]["status"])


def close_code(ws: Any) -> int:
    with pytest.raises(WebSocketDisconnect) as info:
        for _ in range(10):
            ws.receive_json()
    return int(info.value.code)


# ---------------------------------------------------------------- auth / pairing


def test_api_requires_token(client: TestClient) -> None:
    resp = client.get("/v1/tabs", headers={"Authorization": "Bearer wrong"})
    assert resp.status_code == 401
    assert client.get("/health").json()["status"] == "ok"


def test_untrusted_host_header_rejected(client: TestClient) -> None:
    resp = client.get("/health", headers={"Host": "evil.example"})
    assert resp.status_code == 400


def test_pairing_success_and_code_is_single_use(client: TestClient) -> None:
    code = client.post("/v1/pairing/code").json()["code"]
    assert 6 <= len(code) <= 8
    with open_page(client) as ws:
        ws.send_json(hello("pairtab0001"))
        assert ws.receive_json()["type"] == "pairing_required"
        ws.send_json({"type": "pair", "code": code})
        paired = ws.receive_json()
        assert paired["type"] == "paired" and paired["credential"]
        # Reusing the same code fails.
        ws.send_json({"type": "pair", "code": code})
        assert ws.receive_json() == {"type": "pair_failed", "reason": "no_active_code"}
    devices = client.get("/v1/devices").json()["devices"]
    assert [d["device_id"] for d in devices] == [paired["device_id"]]
    # Only the hash is stored.
    state = (hub_of(client).store.path).read_text()
    assert paired["credential"] not in state


def test_pairing_code_expires(client: TestClient) -> None:
    hub = hub_of(client)
    code = client.post("/v1/pairing/code").json()["code"]
    real_now = hub.pairing.now
    hub.pairing.now = lambda: real_now() + 301  # type: ignore[method-assign]
    with open_page(client) as ws:
        ws.send_json(hello("pairtab0002"))
        ws.receive_json()
        ws.send_json({"type": "pair", "code": code})
        assert ws.receive_json()["reason"] == "no_active_code"


def test_pairing_code_dies_after_too_many_wrong_attempts(client: TestClient) -> None:
    code = client.post("/v1/pairing/code").json()["code"]
    with open_page(client) as ws:
        ws.send_json(hello("pairtab0003"))
        ws.receive_json()
        for _ in range(5):
            ws.send_json({"type": "pair", "code": "WRONG123"})
            assert ws.receive_json()["reason"] == "bad_code"
        ws.send_json({"type": "pair", "code": code})
        assert ws.receive_json()["reason"] == "no_active_code"


def test_origin_rejected(client: TestClient) -> None:
    with open_page(client, origin="https://evil.example") as ws:
        assert close_code(ws) == CloseCode.ORIGIN_REFUSED


def test_page_origin_must_match_header(client: TestClient) -> None:
    device_id, credential = pair(client)
    with open_page(client) as ws:
        ws.send_json(hello(device_id=device_id, credential=credential, page_origin="http://localhost:4500"))
        assert close_code(ws) == CloseCode.ORIGIN_REFUSED


def test_bad_credential_rejected(client: TestClient) -> None:
    device_id, _ = pair(client)
    with open_page(client) as ws:
        ws.send_json(hello(device_id=device_id, credential="not-the-credential"))
        assert close_code(ws) == CloseCode.BAD_CREDENTIAL


def test_unknown_device_gets_not_registered(client: TestClient) -> None:
    with open_page(client) as ws:
        ws.send_json(hello(device_id="dev_unknown", credential="x" * 20))
        assert close_code(ws) == CloseCode.NOT_REGISTERED


def test_old_script_refused(client: TestClient) -> None:
    device_id, credential = pair(client)
    with open_page(client) as ws:
        ws.send_json(hello(device_id=device_id, credential=credential, script_version="0.1.9"))
        assert close_code(ws) == CloseCode.SCRIPT_TOO_OLD


def test_bad_first_message_closes(client: TestClient) -> None:
    with open_page(client) as ws:
        ws.send_text("not json")
        assert close_code(ws) == CloseCode.BAD_MESSAGE


def test_revocation_closes_socket_immediately(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), _ = connect_tab(client, device_id, credential)
    try:
        assert client.post(f"/v1/devices/{device_id}/revoke").json()["revoked"] is True
        assert close_code(ws) == CloseCode.REVOKED
    finally:
        ctx.__exit__(None, None, None)
    with open_page(client) as ws2:
        ws2.send_json(hello(device_id=device_id, credential=credential))
        assert close_code(ws2) == CloseCode.NOT_REGISTERED


def test_heartbeat_renews_and_bad_token_closes(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    try:
        ws.send_json({"type": "heartbeat", "session_token": welcome["session_token"]})
        ack = recv_until(ws, "heartbeat_ack")
        assert ack["session_token"] != welcome["session_token"]
        ws.send_json({"type": "heartbeat", "session_token": "forged-token"})
        assert close_code(ws) == CloseCode.BAD_CREDENTIAL
    finally:
        ctx.__exit__(None, None, None)


def test_newer_tab_connection_replaces_old(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx1, ws1), _ = connect_tab(client, device_id, credential)
    (ctx2, _ws2), _ = connect_tab(client, device_id, credential)
    try:
        assert close_code(ws1) == CloseCode.REPLACED
    finally:
        ctx2.__exit__(None, None, None)
        ctx1.__exit__(None, None, None)


# ---------------------------------------------------------------- queue


def test_queue_concurrency_one_and_order(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    tab_id = welcome["tab_id"]
    try:
        ids = [
            client.post("/v1/requests", json={"tab_id": tab_id, "text": f"p{i}"}).json()["request"]["request_id"]
            for i in range(3)
        ]
        first = recv_until(ws, "prompt")
        assert first["request_id"] == ids[0]
        tab = client.get(f"/v1/tabs/{tab_id}").json()
        assert tab["state"] == "BUSY" and tab["queue"] == ids[1:]
        # Reorder the waiting requests.
        assert (
            client.post(f"/v1/tabs/{tab_id}/queue/reorder", json={"request_ids": [ids[2], ids[1]]}).status_code == 200
        )
        ws.send_json({"type": "delta", "request_id": ids[0], "offset": 0, "text": "Hel"})
        ws.send_json({"type": "delta", "request_id": ids[0], "offset": 3, "text": "lo"})
        ws.send_json({"type": "result", "request_id": ids[0], "ok": True, "content": "Hello"})
        second = recv_until(ws, "prompt")
        assert second["request_id"] == ids[2]
        resp = client.get(f"/v1/requests/{ids[0]}").json()["response"]
        assert resp["status"] == "completed" and resp["content"] == "Hello"
        assert resp["usage"] is None and resp["kind"] == "browser_session" and resp["provider_instance"] == "mock"
    finally:
        ctx.__exit__(None, None, None)


def test_request_timeout_sends_stop(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    try:
        rid = client.post("/v1/requests", json={"tab_id": welcome["tab_id"], "text": "x", "timeout_ms": 1000}).json()[
            "request"
        ]["request_id"]
        recv_until(ws, "prompt")
        stop = recv_until(ws, "command")
        assert stop["name"] == "stop"
        body = client.get(f"/v1/requests/{rid}").json()["response"]
        assert body["status"] == "failed" and body["error"]["code"] == "GENERATION_TIMEOUT"
    finally:
        ctx.__exit__(None, None, None)


def test_cancel_queued_and_running(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    tab_id = welcome["tab_id"]
    try:
        running = client.post("/v1/requests", json={"tab_id": tab_id, "text": "a"}).json()["request"]["request_id"]
        queued = client.post("/v1/requests", json={"tab_id": tab_id, "text": "b"}).json()["request"]["request_id"]
        recv_until(ws, "prompt")
        assert client.post(f"/v1/requests/{queued}/cancel").json()["request"]["status"] == "cancelled"
        assert client.post(f"/v1/requests/{running}/cancel").json()["request"]["status"] == "cancelled"
        assert recv_until(ws, "command")["name"] == "stop"
        wait_for(lambda: client.get(f"/v1/tabs/{tab_id}").json()["state"] == "READY")
        assert client.get(f"/v1/tabs/{tab_id}").json()["queue"] == []
    finally:
        ctx.__exit__(None, None, None)


def test_duplicate_idempotency_key_ignored(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    try:
        body = {"tab_id": welcome["tab_id"], "text": "hi", "idempotency_key": "key-12345678"}
        first = client.post("/v1/requests", json=body).json()
        second = client.post("/v1/requests", json=body).json()
        assert second["duplicate"] is True and second["request"]["request_id"] == first["request"]["request_id"]
        recv_until(ws, "prompt")
        assert client.get(f"/v1/tabs/{welcome['tab_id']}").json()["queue"] == []
    finally:
        ctx.__exit__(None, None, None)


def test_waiting_for_user_blocks_queue_but_allows_read_only_and_stop(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    tab_id = welcome["tab_id"]
    try:
        ws.send_json({"type": "state", "condition": "waiting_for_user", "reason": "human check"})
        wait_for(lambda: client.get(f"/v1/tabs/{tab_id}").json()["state"] == "WAITING_FOR_USER")
        prompt_id = client.post("/v1/requests", json={"tab_id": tab_id, "text": "hi"}).json()["request"]["request_id"]
        submit = client.post(f"/v1/tabs/{tab_id}/commands", json={"name": "submit", "args": {"text": "go"}}).json()
        read = client.post(f"/v1/tabs/{tab_id}/commands", json={"name": "read_last_reply"}).json()
        stop = client.post(f"/v1/tabs/{tab_id}/commands", json={"name": "stop"}).json()
        seen = [recv_until(ws, "command"), recv_until(ws, "command")]
        assert sorted(m["name"] for m in seen) == ["read_last_reply", "stop"]
        for m in seen:
            ws.send_json({"type": "result", "request_id": m["request_id"], "ok": True, "data": {"text": "last"}})
        wait_for(lambda: request_status(client, read["request"]["request_id"]) == "completed")
        wait_for(lambda: request_status(client, stop["request"]["request_id"]) == "completed")
        assert request_status(client, prompt_id) == "queued"
        assert request_status(client, submit["request"]["request_id"]) == "queued"
        # The owner resolves the check and presses Resume: the queue continues in order.
        client.post(f"/v1/tabs/{tab_id}/resume")
        assert recv_until(ws, "resumed")["type"] == "resumed"
        nxt = recv_until(ws, "prompt")
        assert nxt["request_id"] == prompt_id
    finally:
        ctx.__exit__(None, None, None)


def test_disconnect_while_running_marks_uncertain_and_never_resends(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    tab_id = welcome["tab_id"]
    rid = client.post("/v1/requests", json={"tab_id": tab_id, "text": "a"}).json()["request"]["request_id"]
    recv_until(ws, "prompt")
    ctx.__exit__(None, None, None)
    wait_for(lambda: request_status(client, rid) == "uncertain")
    body = client.get(f"/v1/requests/{rid}").json()["response"]
    assert body["status"] == "uncertain" and body["error"]["code"] == "UNCERTAIN_SUBMISSION"
    listed = client.get("/v1/requests", params={"status": "uncertain"}).json()["requests"]
    assert [r["request_id"] for r in listed] == [rid]
    (ctx2, ws2), _ = connect_tab(client, device_id, credential)
    try:
        ws2.send_json({"type": "heartbeat", "session_token": "x"})  # forces a reply/close so nothing else is pending
        with pytest.raises(WebSocketDisconnect):
            while True:
                msg = ws2.receive_json()
                assert msg["type"] != "prompt", "an uncertain request must never be resent"
    finally:
        ctx2.__exit__(None, None, None)


def _grace_client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(replace(settings, resume_grace_s=30.0))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.headers["Authorization"] = f"Bearer {app.state.hub.api_token}"
        yield c


def test_reloaded_page_resumes_its_accepted_request(settings: Settings) -> None:
    for client in _grace_client(settings):
        device_id, credential = pair(client)
        (ctx, ws), welcome = connect_tab(client, device_id, credential)
        tab_id = welcome["tab_id"]
        rid = client.post("/v1/requests", json={"tab_id": tab_id, "text": "a"}).json()["request"]["request_id"]
        recv_until(ws, "prompt")
        ctx.__exit__(None, None, None)  # the page reloads while the answer is being written
        assert request_status(client, rid) == "running"  # not uncertain: the page may come back
        ctx2 = open_page(client)
        ws2 = ctx2.__enter__()
        try:
            ws2.send_json(
                hello("tabkey0001", device_id=device_id, credential=credential, inflight_request_id=rid, resuming=True)
            )
            assert ws2.receive_json()["type"] == "welcome"
            ws2.send_json({"type": "result", "request_id": rid, "ok": True, "content": "the answer"})
            wait_for(lambda c=client, r=rid: request_status(c, r) == "completed")
            assert client.get(f"/v1/requests/{rid}").json()["response"]["content"] == "the answer"
        finally:
            ctx2.__exit__(None, None, None)


def test_reload_without_resuming_ends_the_request_as_uncertain(settings: Settings) -> None:
    for client in _grace_client(settings):
        device_id, credential = pair(client)
        (ctx, ws), welcome = connect_tab(client, device_id, credential)
        rid = client.post("/v1/requests", json={"tab_id": welcome["tab_id"], "text": "a"}).json()["request"][
            "request_id"
        ]
        recv_until(ws, "prompt")
        ctx.__exit__(None, None, None)
        ctx2 = open_page(client)
        ws2 = ctx2.__enter__()
        try:
            ws2.send_json(hello("tabkey0001", device_id=device_id, credential=credential, inflight_request_id=rid))
            assert ws2.receive_json()["type"] == "welcome"
            wait_for(lambda c=client, r=rid: request_status(c, r) == "uncertain")
        finally:
            ctx2.__exit__(None, None, None)


def test_command_validation(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, _ws), welcome = connect_tab(client, device_id, credential)
    try:
        tab_id = welcome["tab_id"]
        assert client.post(f"/v1/tabs/{tab_id}/commands", json={"name": "rm_rf"}).status_code == 422
        bad = client.post(f"/v1/tabs/{tab_id}/commands", json={"name": "select_repo", "args": {"repo": "../etc"}})
        assert bad.status_code == 422
        too_big = client.post("/v1/requests", json={"tab_id": tab_id, "text": "x" * 120_001})
        assert too_big.status_code == 422
    finally:
        ctx.__exit__(None, None, None)


# ---------------------------------------------------------------- adapters, terms, userscript


def test_adapter_update_is_validated_and_pushed(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    try:
        assert welcome["adapter"]["selectors"]["input"] == "#composer"
        yaml_text = client.get("/v1/adapters/mock").json()["yaml"]
        invalid = client.put("/v1/adapters/mock", json={"yaml": "id: mock\nname: x\n"})
        assert invalid.status_code == 422 and invalid.json()["detail"]["errors"]
        new_yaml = yaml_text.replace('input: "#composer"', 'input: "#composer-v2, #composer"')
        resp = client.put("/v1/adapters/mock", json={"yaml": new_yaml}).json()
        assert resp["overridden"] is True and resp["pushed_to_tabs"] == 1
        pushed = recv_until(ws, "adapter")
        assert pushed["adapter"]["selectors"]["input"] == "#composer-v2, #composer"
        reset = client.delete("/v1/adapters/mock/override").json()
        assert reset["overridden"] is False
    finally:
        ctx.__exit__(None, None, None)


def test_real_provider_origin_needs_terms_confirmation(client: TestClient) -> None:
    yaml_text = client.get("/v1/adapters/generic").json()["yaml"]
    new_yaml = yaml_text.replace("origins: []", "origins:\n  - https://chat.example.com")
    assert client.put("/v1/adapters/generic", json={"yaml": new_yaml}).status_code == 200
    with open_page(client, origin="https://chat.example.com") as ws:
        assert close_code(ws) == CloseCode.ORIGIN_REFUSED
    confirmed = client.post("/v1/adapters/generic/terms", json={"confirmed": True}).json()
    assert confirmed["terms_confirmed_at"] is not None
    assert "https://chat.example.com" in client.get("/v1/diagnostics").json()["allowed_page_origins"]


def test_confirming_the_terms_also_turns_a_shipped_off_adapter_on(client: TestClient) -> None:
    """The app's button says "confirm and enable"; arena ships switched off and there is no other switch."""
    before = client.get("/v1/adapters/arena").json()
    assert before["enabled"] is False and before["usable"] is False
    after = client.post("/v1/adapters/arena/terms", json={"confirmed": True}).json()
    assert after["enabled"] is True and after["usable"] is True
    assert "https://arena.ai" in client.get("/v1/diagnostics").json()["allowed_page_origins"]
    # only the switch changed: the file keeps its comments and every other line
    assert after["yaml"] == before["yaml"].replace("\nenabled: false\n", "\nenabled: true\n")


def test_withdrawing_the_terms_leaves_the_adapter_unusable(client: TestClient) -> None:
    client.post("/v1/adapters/arena/terms", json={"confirmed": True})
    withdrawn = client.post("/v1/adapters/arena/terms", json={"confirmed": False}).json()
    assert withdrawn["usable"] is False
    assert "https://arena.ai" not in client.get("/v1/diagnostics").json()["allowed_page_origins"]


def test_userscript_served_with_generated_metadata(client: TestClient) -> None:
    text = client.get("/userscript/nexus.user.js").text
    assert "// @version      0.3.0" in text
    assert f"// @match        {MOCK_ORIGIN}/*" in text
    assert "// @connect      127.0.0.1" in text
    assert "ws://127.0.0.1:4317/v1/userscript" in text
    assert "@grant        none" not in text


def test_app_event_socket_requires_token_and_origin(client: TestClient) -> None:
    with client.websocket_connect("ws://127.0.0.1/v1/app/events", headers={"origin": "https://evil.example"}) as ws:
        assert close_code(ws) == CloseCode.ORIGIN_REFUSED
    with client.websocket_connect("ws://127.0.0.1/v1/app/events", headers={"origin": "http://127.0.0.1:5173"}) as ws:
        ws.send_json({"type": "auth", "token": "nope"})
        assert close_code(ws) == CloseCode.BAD_CREDENTIAL
    token = hub_of(client).api_token
    with client.websocket_connect("ws://127.0.0.1/v1/app/events", headers={"origin": "http://127.0.0.1:5173"}) as ws:
        ws.send_json({"type": "auth", "token": token})
        assert ws.receive_json()["type"] == "hello"
        client.post("/v1/pairing/code")
        assert recv_until(ws, "pairing.updated")["payload"]["active"] is True


def test_live_view_reports_unavailable_without_managed_browser(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, _ws), welcome = connect_tab(client, device_id, credential)
    try:
        token = hub_of(client).api_token
        with client.websocket_connect(
            f"ws://127.0.0.1/v1/tabs/{welcome['tab_id']}/live", headers={"origin": "http://127.0.0.1:5173"}
        ) as live:
            live.send_json({"type": "auth", "token": token})
            assert live.receive_json() == {"type": "unavailable", "reason": "no_managed_browser"}
        # Focus falls back to the in-page attention signal.
        assert client.post(f"/v1/tabs/{welcome['tab_id']}/focus").json()["method"] == "attention"
    finally:
        ctx.__exit__(None, None, None)


def test_an_uncertain_answer_is_recovered_from_the_page_and_the_prompt_is_not_sent_again(client: TestClient) -> None:
    device_id, credential = pair(client)
    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    body = {"tab_id": welcome["tab_id"], "text": "Please plan the **news** app", "idempotency_key": "key-recover-1"}
    first = client.post("/v1/requests", json=body).json()["request"]["request_id"]
    recv_until(ws, "prompt")
    ctx.__exit__(None, None, None)  # the tab goes away while the request is running
    wait_for(lambda: request_status(client, first) == "uncertain")

    (ctx, ws), welcome = connect_tab(client, device_id, credential)
    ask = {**body, "tab_id": welcome["tab_id"]}
    try:
        for page, code in (
            ({"found": True, "text": "about something else", "question": "another question"}, "reply_not_found"),
            (
                {"found": True, "text": "half", "question": "Please plan the news app", "generating": True},
                "reply_not_finished",
            ),
            ({"found": True, "text": "the plan", "question": "Please plan the news app", "generating": False}, None),
        ):
            with ThreadPoolExecutor() as pool:
                pending = pool.submit(client.post, "/v1/requests/recover", json=ask)
                command = recv_until(ws, "command")
                assert command["name"] == "read_last_reply"  # nothing is ever submitted to the page
                ws.send_json({"type": "result", "request_id": command["request_id"], "ok": True, "data": page})
                answer = pending.result(timeout=10)
            if code:
                assert answer.status_code == 409 and answer.json()["detail"]["code"] == code, answer.text
                assert request_status(client, first) == "uncertain"
        assert answer.json()["response"]["status"] == "completed" and answer.json()["response"]["content"] == "the plan"
        # the same key now returns the recovered answer, still without reaching the page
        again = client.post("/v1/requests", json=ask).json()
        assert again["duplicate"] is True and again["request"]["status"] == "completed"
    finally:
        ctx.__exit__(None, None, None)
