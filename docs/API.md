# Backend API (v1)

Base URL `http://127.0.0.1:4318/api/v1` (loopback only; foreign `Host` headers are refused; CORS only for the app origins).
Everything except `/health`, `/auth/status`, `/auth/setup`, `/auth/login` and `/auth/refresh` needs `Authorization: Bearer <access token>`.
Errors are `{"detail": {"code": "...", "message": "..."}}` with a stable `code`.

Every tenant-scoped query is filtered by the caller's organization: another organization's ids answer **404**, never 403, so their existence is not revealed.

## Auth
| Method | Path | Notes |
|---|---|---|
| GET | `/auth/status` | `{needs_setup}` |
| POST | `/auth/setup` | first run only: creates owner + organization (409 afterwards). Password ≥ 10 characters, stored as argon2id |
| POST | `/auth/login` | 5 failures per email in 5 minutes → 429. Unknown user and wrong password give the same error |
| POST | `/auth/refresh` | rotates the refresh token; reuse of an old one ends the session |
| POST | `/auth/logout`, GET `/auth/me` | `me` returns role and permissions |

Roles: `owner`, `admin`, `member`, `viewer` (permission table in `app/core/rbac.py`, also stored in the `roles`/`permissions` tables).
`viewer` reads; `member` builds agents, chats, cancels runs, decides approvals; `admin` adds connections, settings, audit; `owner` has everything.

## Agents
`GET/POST /agents`, `GET/PUT/DELETE /agents/{id}`, `POST /agents/{id}/clone`, `POST /agents/{id}/enabled`,
`GET /agents/{id}/versions`, `GET /agents/{id}/diff?a=&b=`.
Every `PUT` that changes the configuration creates an immutable version; an identical save creates none. Runs store the version they used.
Spec fields: `name, description, role, goal, instructions, runtime ("native"), connection_id, model_settings{model,max_tokens}, tools[], tool_config{}, approval_tools[], limits{max_steps,timeout_s,max_tool_calls}, permissions{}, avatar_color`.

## Connections
`GET/POST /connections`, `PATCH/DELETE /connections/{id}`, `GET /connections/{id}/status` (live health + capabilities),
`PUT /connections/settings/api` (API connections are **off** until an admin turns them on), `GET /connections/bridge/tabs`,
`GET /connections/local/models`, `POST /connections/local/pull`.
Kinds: `browser_session` (through the Local Browser Bridge), `local` (Ollama), `api` (one OpenAI-compatible endpoint, key stored encrypted and never returned).
A real-provider browser adapter needs the terms confirmation (on the bridge and acknowledged in the request).

## Chat and runs
`POST/GET /conversations`, `GET /conversations/{id}`, `POST /conversations/{id}/messages` (202, starts a run; one active run per conversation),
`POST /conversations/{id}/trash|restore`, `GET /conversations/{id}/export`, `GET /conversations?q=` (title and message search).
`GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/events?after=&limit=`, `POST /runs/{id}/cancel`, `POST /runs/{id}/resume {resend}`.
`GET /approvals?status=`, `POST /approvals/{id}/approve|reject`.
`GET /dashboard` (real counts), `GET /tools`, `GET /audit`, `GET /health` (public: database, worker heartbeats, bridge reachability).

### Run states
`queued → running → completed | failed | cancelled`, with `waiting_approval` while a tool waits for a person and `paused` when a run was interrupted
(restart, expired provider session, rate limit, an uncertain browser submission). `resume` continues a paused run; if a browser prompt may already have been
delivered (`uncertain_submission`) it refuses until the caller sends `resend: true`, and then uses a **new** idempotency key.

## Event stream
`WS /events/ws`: send `{"type":"auth","token"}`, then `{"type":"subscribe","after":<last seq>}` (`-1` = from now, `run_id` optional).
The server replays persisted events after `after`, sends `{"type":"ready"}`, then live events. High-frequency `agent.stream` chunks are live only (`seq: null`).
See `docs/EVENTS.md`.
