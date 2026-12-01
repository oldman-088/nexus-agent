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

---

# Phase 3: teams, missions, pull requests, message bus, safety

Same base URL, auth and error format as above. New permissions: `missions:read` (viewer+), `missions:write` (member+), `system:emergency_stop` (admin, owner).

## Teams
`GET/POST /teams`, `GET/PUT/DELETE /teams/{id}`. A team has a `pattern` (`sequential | hierarchical | parallel | selector`), `limits`
(`max_workers, max_concurrency, max_retries, max_replans, timeout_s`, each with a hard cap) and ordered `members` `{agent_id, role, capabilities}`.
A team that has missions cannot be deleted (409).

## Missions
`GET/POST /missions` (`{team_id, title, objective, auto_approve_plan, limits}`; 422 if the team lacks a manager, reviewer or worker, a member is disabled or has no connection; 423 while the emergency stop is engaged),
`GET /missions/{id}` (mission, tasks with `depends_on`, pull requests, `live`).
Owner actions: `POST /missions/{id}/approve-plan | reject-plan {reason} | answer {answer} | pause | resume | cancel`,
`POST /missions/{id}/tasks/{task}/retry | reassign {agent_id}`.

Mission states: `planning → (awaiting_clarification) → (awaiting_plan_approval) → running → aggregating → completed`, plus `paused`, `failed`, `cancelled`.
Task states: `pending, running, completed, failed, replaced, cancelled`. A mission is also a run (`run_id`): its timeline is `GET /runs/{run_id}/events`.

## Pull requests
`GET /pull-requests?mission_id=&status=`, `GET /pull-requests/{id}` (the diff, shortened at 40,000 characters, and the reviews).
PR states: `open` (in review), `approved`, `changes_requested`, `merged`, `closed`, `conflict`. Merge approvals appear in `/approvals` with `tool = "merge_pr"` (an unreadable reviewer verdict: `review_verdict`).

## Message bus
`POST /messages {kind, content, recipient_agent_id?, topic?, mission_id?, correlation_id?}` (as the owner side; the engine posts as agents) and
`GET /messages?mission_id=&agent_id=&topic=&after=&limit=`. See TD-033 for the authorization rules.

## Safety
`GET/POST /system/emergency-stop {engaged, reason}`, `POST /agents/{id}/stop` (returns how many tasks and runs were interrupted), `GET /org-map`.
`GET /dashboard` now also returns `missions_total`, `missions_by_status`, `pull_requests_open`, `pull_requests_merged`.

## Connections
`kind: "custom"` with `config: {"engine": "demo", "delay_ms": 0..2000}` creates the scripted demo model (TD-035).


---

# Phase 4: workflows

Permissions: `workflows:read` (viewer+), `workflows:write` (member+).

| Method and path | What |
|---|---|
| `GET /workflows`, `POST /workflows` | list; create `{name, description?, definition?}` |
| `GET /workflows/{id}` | workflow, draft, version list |
| `PUT /workflows/{id}` | save draft `{name, description, definition, revision}`; `409 stale_draft` |
| `DELETE /workflows/{id}` | soft delete |
| `POST /workflows/validate` | `{definition, workflow_id?}` → `{issues:[{code,message,node_id,edge_id}]}` |
| `POST /workflows/{id}/publish` | immutable version; `422 invalid_workflow` |
| `GET /workflows/{id}/versions/{n}` | one version |
| `GET /workflows/{id}/runs`, `POST /workflows/{id}/runs` | list; start `{input, version}` (`null` = saved draft); `423` while the emergency stop is engaged |
| `GET /workflow-runs/{run_id}` | status, output, per-node state, definition |
| `GET /workflow-templates` | built-in templates |

Cancel, resume, events and approvals use the existing run and approval endpoints. A workflow approval has `tool = "workflow_approval"` (or the tool's name) and an empty `agent_id`.


---

# Phase 5: sandbox and workspaces (`runs:read`)

| Method and path | What |
|---|---|
| `GET /system/sandbox` | availability, reason, limits |
| `GET /workspaces` | runs that used a sandbox |
| `GET /workspaces/{run_id}` | terminal transcript, to-do list, git state, files, artifacts |
| `GET /workspaces/{run_id}/file?path=` | one file as text (`binary`, `truncated`) |
| `GET /artifacts/{id}/content` | download |

New events: `artifact.created`, and the extensions `workspace.updated` and `sandbox.output` (live, not stored).


---

# Phase 6: platform

| Area | Endpoints |
|---|---|
| Memory | `GET/POST /memories`, `PUT/DELETE /memories/{id}`, `POST /memories/search`, `GET/PUT /memory-settings` |
| Knowledge | `GET/POST /knowledge-bases`, `DELETE /knowledge-bases/{id}`, `GET/POST /knowledge-bases/{id}/documents`, `POST /knowledge-bases/{id}/search`, `GET /documents/{id}/chunks`, `DELETE /documents/{id}` |
| MCP | `GET/POST /mcp/servers`, `POST /mcp/servers/{id}/{check,toggle,call,resource,prompt}`, `DELETE /mcp/servers/{id}` |
| Schedules | `GET/POST /schedules`, `POST /schedules/{id}/toggle`, `DELETE /schedules/{id}`, `GET /schedule-calendar?start=&end=` |
| Other | `GET /notifications`, `POST /notifications/read`, `GET /metrics?days=` |

New event: `notification.created`.
