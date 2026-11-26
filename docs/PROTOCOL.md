# Bridge protocol (v1)

Normative schemas: `packages/contracts/bridge-to-userscript.schema.json` and `adapter.schema.json`
(validated in `tests/test_contracts.py` and, at runtime, by the userscript).

The bridge listens on **127.0.0.1 only**, default port 4317. A request whose `Host` header is not
`127.0.0.1` or `localhost` is refused (DNS-rebinding defence).

## Endpoints

| Kind | Path | Auth |
|---|---|---|
| HTTP | `GET /health`, `GET /userscript/nexus.user.js` | none (no secrets in either) |
| HTTP | `/v1/*` | `Authorization: Bearer <api-token>` (file `~/.nexus/bridge/api-token`, mode 0600) |
| WS | `/v1/userscript` | `Origin` must be an enabled provider origin; paired credential |
| WS | `/v1/app/events` | `Origin` must be an app origin; first message `{"type":"auth","token":…}` |
| WS | `/v1/tabs/{id}/live` | same as app events |

## Userscript socket

1. Browser opens the socket. The bridge checks `Origin` against the origins of **usable** adapters
   (enabled, and for real providers a stored terms confirmation). Otherwise it closes with **4403**.
2. Script sends `hello` (`script_version`, `page_origin`, `page_url`, `page_title`, `tab_key`, and, when paired,
   `device_id` + `credential`, plus `inflight_request_id` after a reload). `page_origin` must equal the header.
3. Not paired: bridge answers `pairing_required`; script sends `pair {code}`; bridge answers `paired {device_id,
   credential}` or `pair_failed`. Codes are 8 characters (no ambiguous letters), single use, expire after 5 minutes, and
   allow 5 wrong attempts.
4. Paired: bridge answers `welcome {session_token, adapter, heartbeat_ms}`. The credential is stored only as a hash;
   the short-lived session token (120 s) is renewed by `heartbeat`/`heartbeat_ack`.
5. Bridge sends `prompt {request_id, text, timeout_ms}` or `command {request_id, name, args}`. The script replies with
   `delta {request_id, offset, text}` (offset-based, so a late or repeated delta cannot corrupt the text) and one
   `result {request_id, ok, content|data|error}`.
6. The script reports `state {condition, reason, agent_state, page_url, page_title}` whenever the page changes.
   `condition` is one of `ok`, `waiting_for_user`, `rate_limited`, `session_expired`, `provider_error`.

### Close codes

| Code | Meaning | Script behaviour |
|---|---|---|
| 4400 | Bad message | reconnect with backoff |
| 4401 | Bad credential / session token | drop stored credential if rejected at hello |
| 4403 | Origin refused (or no usable adapter) | show notice, retry slowly (60 s) |
| 4404 | Device not registered | clear credential, pair again |
| 4408 | Heartbeat timeout | reconnect |
| 4409 | Replaced by a newer socket for the same tab | stay idle (5 min) |
| 4410 | Device revoked | clear credential, show notice |
| 4426 | Script too old | show update link, stop |

## Tab states

`DISCONNECTED, PAIRING_REQUIRED, CONNECTING, CONNECTED, AUTHENTICATED, READY, BUSY, WAITING_FOR_USER, RATE_LIMITED,
SESSION_EXPIRED, PROVIDER_UNAVAILABLE, ERROR`.

`WAITING_FOR_USER`, `RATE_LIMITED` and `SESSION_EXPIRED` are **blocked** states. Only the owner clears them
(`POST /v1/tabs/{id}/resume`). While blocked, the queue does not run; only `read_last_reply`, `selector_test` and
`stop` are accepted. The request timeout clock is paused while a tab is blocked.

## Requests

- One in-flight request per tab; the rest wait in order (`POST /v1/tabs/{id}/queue/reorder` to reorder).
- `idempotency_key` (8–128 characters): the same key returns the same request (`duplicate: true`) and never submits twice.
- If the socket drops or the page reloads while a request runs, it becomes `uncertain` with error
  `UNCERTAIN_SUBMISSION`. It is **never resent**; the owner reads the last reply and decides.
- On timeout the bridge sends `stop`, then fails the request with `GENERATION_TIMEOUT`.

### Normalized response

```json
{
  "request_id": "…", "idempotency_key": "…", "connection_id": null,
  "kind": "browser_session", "provider_instance": "mock",
  "status": "completed", "content": "…", "data": null, "attachments": [],
  "usage": null, "error": null, "duration_ms": 1234
}
```

`usage` is always `null` for browser sessions: no token counts exist, and none are invented.

### Error codes

`SELECTOR_NOT_FOUND, SEND_FAILED, GENERATION_TIMEOUT, SESSION_EXPIRED, RATE_LIMITED, USER_ACTION_REQUIRED,
TOOL_CALL_LIMIT, UNCERTAIN_SUBMISSION` (the specification's list) plus four extensions: `PROVIDER_ERROR`,
`COMMAND_FAILED`, `CANCELLED`, `TAB_DISCONNECTED`.

### Agent commands

`new_session, submit, keep_working, stop, read_last_reply, selector_test, select_repo, create_pr, close_feedback`.
`repo` must match `owner/name` (letters, digits, `_ . -`) and may not contain `..`.

## App event stream

JSON envelopes `{type, ts, payload}`: `hello, tab.updated, tab.removed, request.updated, request.delta,
pairing.updated, device.updated, device.revoked, adapter.updated, connection.updated, browser.connected,
browser.disconnected, browser.waiting_for_user, browser.resumed, browser.session.expired`. The web app validates every
message with Zod and ignores unknown or malformed ones.

## Live view

Chrome started by the bridge (`POST /v1/browser/launch`) with its own profile and `--remote-debugging-port` bound to
127.0.0.1. The bridge finds the tab through a `data-nexus-tab` attribute that the userscript sets, streams
`Page.startScreencast` JPEG frames, and relays the **owner's** mouse, wheel, key and paste events with
`Input.dispatch*`. NEXUS itself never uses this channel to act. If the tab is not in the managed browser, the panel
says so and `POST /v1/tabs/{id}/focus` falls back to flashing the tab title.
