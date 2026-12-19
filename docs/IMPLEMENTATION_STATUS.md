# Implementation Status

| Feature | Status | Implementation path | Tests | Notes |
|---|---|---|---|---|
| Phase 0 research documents | Complete | `docs/ARCHITECTURE_RESEARCH.md`, `docs/SYSTEM_DESIGN.md`, `docs/TECHNICAL_DECISIONS.md`, `docs/DEPENDENCY_AUDIT.md`, `docs/SOURCE_CODE_REUSE_AUDIT.md` | n/a (documentation) | Uninspected areas listed in ARCHITECTURE_RESEARCH §6 |
| Local Browser Bridge (pairing, sessions, per-tab queue, idempotency, uncertain handling, live view) | Complete | `integrations/browser-bridge/nexus_bridge/` | 39 pytest + e2e (pairing, restart, reload, unauthorized origin, duplicate key, queue, revoke) | Binds 127.0.0.1 only. Live view needs Chrome/Chromium (managed profile) |
| Userscript + YAML adapters (mock, generic template) | Complete (real Tampermonkey not exercised) | `integrations/userscript/` | 38 vitest (jsdom) + e2e with `GM_*` shims | Manual Tampermonkey check **not done** — see DEVELOPMENT_LOG |
| Mock provider (chat + agent mode, 9 failure modes) | Complete | `integrations/mock-provider/` | used by all e2e | Test site only |
| Normalized response, agent commands, human-check handling | Complete | `hub.py`, `agentCommands.ts` | e2e: agent flow, verification → takeover → Resume, rate limited, session expired | `usage` is always null for browser sessions |
| App shell: React, tokens, dark/light, ar/en/fa + RTL, command palette | Complete | `apps/web/`, `packages/ui/tokens.css` | 11 vitest + e2e + axe (WCAG 2.1 AA) in ar/en/fa, dark/light | ESLint rules block physical direction and raw colours; `check-i18n` enforces parity |
| Electron shell supervising the bridge | Complete | `apps/desktop/` | 5 vitest (supervisor, restart, path safety) + Electron e2e | Run unpackaged; `--no-sandbox` only in the test. Installers are Phase 7 |
| Connection Manager (9-step wizard, tabs, queue, devices, saved connections, terms) | Complete | `apps/web/src/features/connections/` | e2e: wizard pair → stream → save | Local-model card is disabled ("Not available yet") |
| Adapter editor (Monaco, YAML validation, live selector test) | Complete | `features/connections/adapters/` | e2e: layout change fixed by editing YAML | Lazy-loaded chunk is large (~3 MB, 790 KB gzip) |
| Live Browser panel (auto-open on WAITING_FOR_USER, Resume, focus, owner input relay) | Complete (needs managed Chrome) | `features/live-browser/` | e2e: takeover | IME and drag-and-drop not relayed |
| `scripts/check.sh`, CI, README, docs, screenshots | Complete | `scripts/`, `.github/workflows/ci.yml`, `docs/` | `check.sh` passes: 12 steps, 1 skipped (migrations: no DB in Phase 1) | CI workflow not run on GitHub yet (no remote) |
| Auth (argon2id, rotating sessions), organizations, RBAC, tenant isolation | Complete | `apps/backend/app/{core,services}/auth.py`, `core/rbac.py` | `test_auth.py` (16), `test_isolation_rbac.py` | No invite UI: other users exist only through the database in this phase |
| Database + Alembic migrations (24 tables) on SQLite and PostgreSQL 16 | Complete | `apps/backend/app/db/`, `apps/backend/migrations/` | `check.sh`: up, `down -1`, up on both | SQLite WAL by default; Redis queue backend not implemented (in-process queue behind an interface) |
| Event outbox, bus, replayable WebSocket, generated event types | Complete | `apps/backend/app/events/`, `packages/event-schemas/` | `test_events.py` (rollback, redaction, replay from last id, pagination) | Only event types whose features exist |
| Connections: browser session, Ollama, OpenAI-compatible (off by default, key encrypted) | Complete (Ollama/API tested against fakes) | `apps/backend/app/connections/` | `test_connections.py` (25, incl. bridge stream, cancel, hints) | Ollama: two real direct runs on 2026-12-11 (`qwen3:4b`, isolated state folder): the first returned an empty answer, the second a correct one (see the last sections). Ollama inside a team mission, and any real API endpoint: **not tested** |
| Agents with immutable versions, clone, enable, diff | Complete | `apps/backend/app/services/agents.py` | `test_agents.py` + e2e | `permissions` field is reserved (not enforced) |
| Native ReAct runtime (native tools + text protocol, limits, loop detection, cancel, pause/resume, per-step checkpoints) | Complete | `apps/backend/app/runtimes/` | `test_runtime.py` (19), `test_restart.py` | `pause` is declared unsupported; approvals do not expire |
| Tool Registry + Gateway (calculator, current_time, http_get with allow-list + approval, knowledge_search stub) | Complete | `apps/backend/app/tools/` | `test_tools.py` | knowledge search is a stub by design |
| Frontend: first-run/login, Command Center, Agents + versions, Chat, Runs timeline, Approvals, DB-backed Connection Manager, Settings | Complete (see gaps) | `apps/web/src/features/` | 18 vitest + e2e (MVP flow ar/en) + axe on every page ar/en | Chat gaps below |
| Chat extras from the spec (Mermaid, math, code highlighting, attachments, artifacts drawer, projects, conversation outline, virtualized list, import of exported runs) | **Not done** | — | — | Streaming Markdown (sanitized), tool cards, approvals, queue state, search, export, trash/restore are done |
| `docker compose up` run path | **Not done** | — | — | `npm run desktop` (supervises bridge + backend) is the supported path |
| Teams (4 patterns), persisted message bus with authorization | Complete | `apps/backend/app/services/{teams,bus}.py`, `apps/web/src/features/teams/` | `test_team_api.py` (11) | |
| Workforce engine (plan validation, approval, parallel scheduling, retry, replan, caps) | Complete | `apps/backend/app/workforce/` | `test_missions.py` (29), `test_plan_git.py` | Tested with the scripted demo model and fakes only; no real model |
| Software-team loop (branch per task, PR, JSON review, approved merge, emergency and per-agent stop) | Partial | `app/software_team/`, `workforce/task_runner.py` | `test_missions.py`, `test_plan_git.py`, e2e | Nothing is executed. Agent mode and sandbox are not used (TD-030). PRs are local, no remote |
| Command Bridge | Partial | `apps/web/src/features/bridge-room/` | vitest `stations.test.ts` + e2e + axe ar/en | "Open live browser" only links to Connections; "Replace" links to the task board; "Open workspace" is a `vscode://` link; usage shows "not reported" |
| Missions, task graph, kanban, PR list and diffs, org map | Complete | `apps/web/src/features/{missions,prs,orgmap}/` | e2e: mission flow ar/en, mission controls + axe | |
| Live Agent Flow graph | Partial | `apps/web/src/features/flow/` | e2e + axe | PNG export only; **PDF export not implemented** |
| Workflow definitions, validation, immutable versions | Complete | `packages/contracts/workflow.schema.json`, `apps/backend/app/{workflows,services/workflows.py}` | `test_workflows.py` | |
| LangGraph execution: checkpoints in the platform database, approvals, restart, cancel, emergency stop | Complete | `apps/backend/app/workflows/` | `test_workflows.py`, e2e `workflows.spec.ts`, checkpointer check on SQLite and PostgreSQL | A run that was executing during a restart is paused until the owner resumes it |
| Node types, first set (Start, End, Agent, Team, Tool, Condition, Parallel, Merge, Human Approval, Sub-workflow, HTTP Request) | Partial | `app/workflows/nodes.py` | `test_workflows.py` | All 11 exist. An Agent node is **one model turn without tools** (use Tool nodes). Agent and Team nodes are not covered by a browser test. Cancelling a workflow does not cancel a mission started by a Team node |
| Node types, second set | Partial | `app/workflows/nodes.py` | `test_sandbox.py` | Python, Shell, Memory, Knowledge Retrieval exist. Loop, Browser, File: not started |
| Studio: canvas, palette, schema-generated forms, undo/redo, copy/paste, multi-select, context menus, minimap, auto-layout, pinned errors, JSON/YAML view, import/export, publish, templates, test run with highlighting | Complete | `apps/web/src/features/workflows/` | vitest `model.test.ts`, e2e `workflows.spec.ts`, `pages4-a11y.spec.ts` | The Team Builder part of spec 8.3-E (editing agents/teams on the canvas) is not built |
| Sandbox (Docker): limits, no network, no host mounts, cleanup | Complete | `apps/backend/app/sandbox/`, `infrastructure/docker/sandbox.Dockerfile` | `test_sandbox.py` (escape attempts, fork bomb, limits, cancel) | Needs Docker; without it the tools report `sandbox_unavailable` |
| Network allow-list opt-in, secret broker | Not started | — | — | The network is always off and no secret ever enters the sandbox |
| Sandbox tools: Python, shell, file read/write/list, local git commit, artifacts, to-do list | Partial | `app/tools/sandbox.py` | `test_sandbox.py`, e2e | No clone/push (no network). **Headless Playwright tool for web tasks: not built** |
| Python and Shell workflow nodes | Complete | `app/workflows/nodes.py` | `test_sandbox.py` | Code is literal; data arrives in `input.txt`. No browser test of these two nodes |
| Agent Workspace: terminal, files, changes, planner, artifacts, branch bar | Partial | `apps/web/src/features/workspace/` | vitest `output.test.ts`, e2e `workspace.spec.ts` (ar/en, axe) | **No Browser tab; the git bar has no pull, push or open-PR** (local repository only). The software-team runtime does not use the sandbox yet |
| Memory: five scopes, search, edit, delete, retention, isolation | Partial | `app/memory/` | `test_platform.py`, e2e | Default embedder is **lexical** (no meaning). **No sqlite-vec / pgvector**: vectors are JSON, compared in Python (TD-041). Ollama embeddings not tested against a real model. Team-conversation memory can only be browsed by scope |
| Knowledge bases: upload, chunk, embed, retrieve with citations | Partial | `app/knowledge/` | `test_platform.py`, e2e | Plain-text formats only (no PDF/Office); citations show on the Knowledge page and in tool results |
| MCP: HTTP and sandboxed stdio servers, discovery, registry, approval, health, playground | Complete | `app/mcp/` | `test_platform.py` (real HTTP and stdio servers), e2e (HTTP) | No authentication headers for HTTP servers. Servers are checked every 5 minutes |
| Schedules: once, interval, cron with time zone, limits, retries, failure notification, calendar | Complete | `app/schedules/` | `test_platform.py`, `calendar.test.ts`, e2e | Targets are agents and published workflows (not missions). Missed occurrences run once |
| Observability metrics | Partial | `app/analytics/` | `test_platform.py`, e2e | No per-agent traces, filterable log table or run-file import; time-waiting and queue depth cover browser waits and the chat queue |
| Audit log viewer, notifications, agent middleware (guardrails, summarization) | Complete | `features/{audit,notifications}/`, `runtimes/native.py` | `test_platform.py`, e2e | Audit shows the latest 100 entries. Notifications are in-app only and shared by the organization |
| Knowledge and Memory workflow nodes | Partial | `app/workflows/nodes.py` | — | Added; **not covered by a dedicated test** |
| Optional runtime adapters | Partial | `workers/adapters/autogen/`, `app/runtimes/adapters/` | `test_hardening.py` | **AutoGen only** (writer + critic; no tools, pause or resume), tested with a scripted model. CrewAI, Agno, CAMEL: not started. Not covered by a browser test |
| Rate limiting, backup and restore, hot-query indexes, security review | Complete | `core/ratelimit.py`, `backup.py`, migration 0006, `docs/security/REVIEW.md` | `test_hardening.py` | Self-review, not an audit. Backup is SQLite only; the limit is per process; the performance pass is index checks, not load testing |
| Production compose profile | Partial | `docker-compose.yml`, `infrastructure/docker/` | manual smoke test | Linux only. Smoke-tested by hand once (health, web, auth, API on PostgreSQL; loopback only). No sandbox, no TLS, no bridge inside; not part of `check.sh` |
| OpenTelemetry export | Complete | `app/telemetry.py` | `test_hardening.py` (in-memory exporter) | Not tested against a real collector |
| First-run onboarding tour | Complete | `features/onboarding/` | e2e `hardening.spec.ts` (ar/en, axe) | |
| Signed installers (Windows, macOS, Linux), auto-update | Blocked | — | — | Needs signing certificates, those systems, a release server, and bundling the Python backend |
| Voice input (optional) | Not started | — | — | No local speech-to-text available |

## Update after the autonomous-workforce upgrade (branch `open-parallelism`, merged locally)

Everything below was tested with the scripted demo model or fakes ("mock"), except where it says otherwise. No real
Ollama, API or parallel Arena run has been exercised yet. See `docs/GAP_REPORT.md` for what is still missing.

| Feature | Status | Implementation path | Tests | Notes |
|---|---|---|---|---|
| Dynamic team formation (analysis by the manager, selection by plain code from registered roles, temporary teams, missing specializations reported, recruit on failure) | Complete (mock) | `app/workforce/formation.py`, `engine.py`, migration 0008 | `test_formation.py` (16) | Quality with a real model not seen |
| Approval policies (`plan`, `merge_main`, `tools_low_risk`, `tools_high_risk`: auto / human / disabled; default human; high-risk never auto) | Complete | `app/services/policies.py`, `runtimes/tooling.py`, `workforce/task_runner.py`, `workflows/nodes.py` | `test_approval_policies.py` (12), `test_workflows.py` | Explicit Human Approval workflow nodes stay human on purpose |
| Settings screen for the policies | Complete | `apps/web/src/features/settings/ApprovalPolicies.tsx` | 3 vitest + Chrome check | |
| Manager chat linked to missions (request and final report saved in the conversation, status note for the manager, live `MissionBlock`) | Complete (mock) | `app/services/mission_chat.py`, migration 0009, `features/chat/components/MissionBlock.tsx` | `test_mission_chat.py` (6), 2 vitest | Needs the "Distribute to team" button; a plain message does not start a mission |
| Parallel execution verified with timestamps (overlap, dependency order, max_concurrency, no double run, failure isolation) | Complete (mock) | tests only | `test_parallel_execution.py` (6) | Real Browser Bridge parallelism **not tested** |
| Live monitoring: task timeline, formed team shown | Complete | `features/bridge-room/TaskTimeline.tsx` | vitest + Chrome check | |
| Grouped, collapsible navigation (7 groups, all routes kept) | Complete | `apps/web/src/app/navGroups.ts` | vitest + Chrome check (ar/en/fa) | |
| Per-agent provider in missions, owner's fallback list honoured, switch recorded as `connection.fallback_used` | Complete (mock) | `app/workforce/context.py` | `test_provider_routing.py` (4) | Mixed local / API / bridge kinds are scripted stand-ins |
| Autonomous recovery: failure classes (permanent / quality / provider / unknown), growing wait before a retry (`retry_backoff_s`, doubles, capped by `retry_backoff_max_s`), finer task states (ready, waiting_dependency, blocked, retrying) in the API and monitors | Complete (mock) | `workforce/task_runner.py`, `services/missions.py` | `test_task_states.py` (7), vitest | The back-off limit is set through the API, not the team dialog. The manager does not yet split a failed task into smaller ones. |
| Agent specialization, skills and responsibilities (independent of model and connection); skills count as registered capabilities for automatic team formation; the worker is told them in its system prompt | Complete (mock) | `services/agents.py`, `workforce/context.py`, `workforce/formation.py`, `AgentForm.tsx` | `test_specialization.py` (6), vitest | Older agents load with empty values. `permissions` is still reserved (not enforced). No per-agent retry policy yet (retries are set per team). |
| Specialist catalog: 16 role templates and 13 team profiles (software, frontend, backend, research, OSINT, analysis, cybersecurity, UI/UX, QA, DevOps, writing, architecture, automation) | Complete | `agents/role_templates.py`, `features/agents/templates.ts`, i18n ar/en/fa | `test_role_templates.py`, `test_specialization.py`, vitest | Security and design templates cannot run code. Instructions are short starting points, not tuned against a real model. |
| Automatic delegation from plain chat: per-conversation switch (off by default); the manager classifies each message as chat / work (its own team) / team (a team formed for it); an unreadable or failed decision never starts work; plan, merge and tool policies still apply; the manager chat is the home page (`/`), the Command Center is at `/dashboard` | Complete (mock) | `services/delegation.py`, `routes_chat.py`, migration 0010, `ChatPage.tsx`, `App.tsx` | `test_auto_delegation.py` (8), vitest | One classification call per message while the switch is on. Not tried with a real model or real Browser Bridge: a real model may classify differently from the scripted one. |
| Team leaders: a permanent team may have one `leader`. The leader is never given tasks and never opens or merges pull requests. It briefs each specialist before a task, asks the general manager for support (with a diagnosis that goes into the replan) when a task fails for good, and sends ONE consolidated report that the manager's summary is built from. When the manager forms a team automatically, the leader of each team it draws workers from joins as that squad's leader | Complete (mock) | `workforce/{engine,task_runner,formation,context,prompts}.py`, events `squad.report` and `team.support_requested` | `test_team_leaders.py` (6) | The leader only speaks (one call, no tools). It does not reassign tasks itself: reassignment stays with the existing retry rules and the manager's replan. Leaders are not shown in the web interface yet (the roles can be set in the team dialog as free text). Not tried with real models. |
| Agent permissions, enforced in the backend at the moment of the action: each role (manager, leader, reviewer, worker) has its own small set (plan, form team, delegate, summarize, merge / brief, request support, report / review / execute, open pull request); the agent's own `permissions` can only narrow it (`deny`, `allow`) and cap tool risk (`max_tool_risk`) or forbid tools (`deny_tools`); nothing is granted by team membership; a refusal is audited as `permission.denied` and is never retried | Complete (mock) | `core/agent_permissions.py`, `tools/gateway.py`, `runtimes/tooling.py`, `workforce/{context,task_runner,engine}.py` | `test_permissions.py` (14) | Checks read only the role and the saved settings, never the model's text. No screen to edit `permissions` yet (API only). Workflow tool nodes are not agents and keep their own rules. User roles (`rbac.py`) are separate and unchanged. |
| Per-agent retry policy (`retry_policy`: max retries, failure kinds to retry, wait, fallback on/off), always clipped to the mission's limits; a permanent failure is never retried; the task stops when every worker has used its own retries | Complete (mock) | `core/retry_policy.py`, `workforce/task_runner.py`, `workforce/context.py` | `test_retry_policy.py` (8) | An agent can ask for fewer retries, never more than the mission allows. No screen to edit it yet (API only). |
| Ledger of external operations: tool calls with side effects and keyed model calls are recorded (started / succeeded / failed / unknown) with attempts and history; an unknown outcome is never repeated on a guess: a provider with real idempotency (browser bridge: same key returns the original request) is asked again with the SAME key, a stateless model is asked again, any other provider is blocked until the owner resolves it (`POST /external-operations/{id}/resolve`, audited); timeouts and interruptions are `unknown`, not `failed` | Complete (mock) | `services/external_ops.py`, `runtimes/tooling.py`, `workforce/context.py`, migration 0011, `GET /external-operations` | `test_external_operations.py` (10) | The bridge's same-key behaviour is proven by the bridge's own tests (`test_duplicate_idempotency_key_ignored`), not against a real browser here. Planner, reviewer and aggregator calls carry no key yet and are not in the ledger. Merges are verified against git by the existing restart reconciliation, not by this ledger. No screen for the ledger yet. Previously an uncertain send was repeated with a NEW key; that is now only done for providers that cannot be harmed by it. |
| Provider status screen (`/providers`): every connection grouped as local / API / browser bridge with state (connected, offline, error, not tested, needs you, not configured), last successful check, check response time, model, the agents that use it, the backups the owner configured, and a separate "really worked" count from real runs and mission calls | Complete (mock) | `services/provider_status.py`, `GET /connections/overview`, `POST /connections/check`, migration 0012, `features/providers` | `test_provider_status.py` (7), vitest (3) | "Connected" only means a health check answered; it is shown apart from "really worked". The latency is the health check's, not a model's. Nothing was checked against a real Ollama, API or bridge here: the checks ran against fakes and an unreachable address. Checks run when asked (button, or the API), not on a timer. |
| Team leaders in the interface: a "Team leaders" tab on the mission page shows each leader, its members with specialization and skills, the tasks of each member, the leader's directives, stuck tasks and requests for support, and the consolidated report to the general manager | Complete (mock) | `services/squads.py`, `GET /missions/{id}/squads`, `features/missions/SquadsTab.tsx` | `test_team_leaders.py` (+2), vitest (2) | Read from what was recorded; nothing is shown that did not happen. Not looked at in a real browser yet. |

## Update after the pre-integration safety remediation (branch `autonomy-next`)

All of this was verified with Mock/fake providers and tools only. **When this section was written, nothing had been run
against a real provider, a real bridge session, a real browser account or a real external service.** (Later, on
2026-12-11, two real local Ollama requests were made: see the last sections.) Counts are from per-file runs (see "Tests").

### Completed components
| Component | Where | Evidence |
|---|---|---|
| Stable identity of every model call (`model:{mission}:{purpose}`; retry keeps it, a new logical call gets a new one; no purpose = never resent after an uncertain delivery) | `workforce/context.py` `call_role`, `engine.py`, `task_runner.py` | `test_operation_identity.py` (6) |
| External-operation ledger: started / succeeded / failed / unknown / replay; compare-and-set transitions; unique `(org, op_key)`; digest check (same key + different input is refused); every transport key recorded; uncancellable writes | `services/external_ops.py`, migrations 0011–0013 | `test_external_operations.py` (10), `test_ledger_concurrency.py` (13), `test_cancellation_safety.py` (2) |
| Owner resolution: confirmed done (never redispatched, no invented answer), confirmed not done, explicit single replay with confirmation and a longer note, all audited | `external_ops.resolve`, `routes_system.py` | `test_op_resolution.py` (8) |
| Persistent idempotency in the Browser Bridge (SQLite, payload digest, restart recovery, retention only for finished records); backend trusts it only when `/health` proves durability and the epoch is unchanged | `integrations/browser-bridge/nexus_bridge/idempotency.py`, `connections/browser.py` | bridge suite 64; `test_bridge_guarantee.py` (8) |
| Server-side tool identity and digest; workflow tool nodes and the workflow **agent node** go through the ledger and re-check the person's rights when they execute | `runtimes/tooling.py`, `workflows/nodes.py` | `test_tool_identity.py` (7), `test_workflow_safety.py` (5), `test_workflow_agent_ledger.py` (6) |
| Per-agent retry policy inside the team and mission ceilings; permission denials never retry | `core/retry_policy.py`, `workforce/context.py` | `test_retry_policy.py` (8), `test_ledger_concurrency.py` |
| Owner restart of a task is a new identity (`tasks.restarts`, migration 0014) and is refused while the task has an unresolved operation | `services/missions.py`, `task_runner._n` | `test_op_resolution.py`, `test_ledger_concurrency.py` |
| Provider status: real successes counted apart from simulators, hand-declared and empty results; age of the last check and a stale flag | `services/provider_status.py` | `test_provider_status.py` (10) |
| Browser uncertainty: only a failed connect proves nothing was sent | `connections/bridge_client.py`, `browser.py` | `test_bridge_guarantee.py` |
| Interfaces: external operations history + safe resolve dialog; agent permissions/retry editor with the effective policy (`GET /agents/{id}/policy`) | `apps/web/src/features/{operations,agents}/` | vitest 79 |

### The four crash scenarios (`test_crash_recovery.py`, 9 tests, deterministic, real SQLite on both sides)
1. **Lost acknowledgement** — provider that recognises keys: resent under the same key, executed once; provider that cannot: never resent, operation `unknown`.
2. **Backend + bridge key store restarted together** (snapshot of both databases mid-operation, second boot): same key, recognised, executed once; if the key store was lost (new epoch) the resend is blocked and the operation stays `unknown`.
3. **Crash after the side effect, before the result was saved**: the record is `started`; on recovery it becomes `unknown`, the side effect is not repeated, the owner confirms and the run continues without repeating it. Removing the guard makes this test fail (checked).
4. **Failover after an uncertain result**: the other provider never receives the prompt (even a perfect one); a fallback that cannot recognise repeats makes the whole path unsafe to resend; a provably unsent request may fail over (control test).
Plus an identity matrix (automatic retry, existing succeeded / unknown, worker/backend restart, bridge epoch change) and history preservation after a manual restart.

### Tests (per-file runs, Mock only)
Backend 474+ passed, 10 skipped (sandbox/platform need Docker or external tools), 0 failed. Bridge 64. Web vitest 79, tsc, eslint, i18n clean. mypy clean.

### Known limits and risks
- **Intermittent test hang (not resolved).** Symptom: a pytest process does not finish; stack shows a cancelled task inside SQLAlchemy's aiosqlite `_terminate_graceful_close` after the event loop closed. Seen in `test_team_api` teardown (4 of 6 runs on one commit, 0 of 6 on the base commit), `test_missions` (stalled at the 23rd test in about half of the full-file runs) and once in `test_approval_policies` in a 46-file batch. Mitigation applied: ledger writes and session close are shielded from cancellation; afterwards `test_team_api` 10/10, `test_missions` 4/4 full-file runs. A deterministic cancellation sweep does **not** reproduce the hang with or without the mitigation, so the cause is supported by evidence (stack, before/after rates) but **not proven**. `NEXUS_TEST_HANG_DUMP=<seconds>` prints pending tasks and stacks to help the next occurrence. The older whole-suite stall (single pytest process, AutoGen test) was not re-investigated.
- **Single backend process assumed.** Two backend processes on one database are protected by the ledger only for operations that cannot be safely repeated; task assignment and mission engines are not coordinated across processes.
- **Real providers untested** (when written; two real Ollama direct runs followed on 2026-12-11, see below). Idempotency across a real Browser Bridge + Tampermonkey + a logged-in chat page, real Ollama streaming inside a mission, real API rate limits and error codes, and real-world "uncertain" timing are all unverified. Procedures: `docs/REAL_INTEGRATION_READINESS.md`; acceptance test: `docs/NEXUS_AUTONOMOUS_MISSION_TEST.md` (not run).
- A provider fake that "recognises keys" proves the backend's behaviour, not that a real chat site does.
- Browser check (`tests/e2e/pre-integration-pages.spec.ts`, headless Chromium, demo model only, test bridge/backend with fresh state): dashboard, provider status, external operations, teams, mission detail (all tabs), Command Bridge, agent policy panel and approvals opened in Arabic (RTL) and English (LTR): 2 of 2 passed, with zero console errors, zero page errors, zero failed API requests, correct `dir`, no sideways scrolling. Screenshots were inspected for provider status (simulator answers shown as simulated, not real) and operations/agent policy in Arabic. Minor UX gap: the operations list shows the connection id, not its name. This does not replace a manual check with a real browser profile.

## Update: a mission works around an unknown outcome (branch `autonomy-next`)

Verified with Mock providers, real SQLite and the real engine only. **No real provider, bridge session or browser account
was contacted for this work, and Ollama was not run for it** (the real Ollama runs came afterwards, below).

### What happens now
One task's model call ends in doubt → only that task becomes `unresolved` → every task that does not depend on it, and
every other team, goes on → a durable recovery record is checked with exponential back-off → when the outcome is known
the task continues as the same attempt, and what depended on it starts. The mission is never `completed` while a
required outcome is unknown.

| What the check can use | What it does |
|---|---|
| The ledger already says (owner decided) | Continues from it |
| Provider can be asked by key (`GET /v1/operations?key=` on the bridge, read only) | Success: uses the recorded answer, sends nothing. Confirmed failure: ordinary retry policy. Never received (same key store, under 7 days): resends the SAME key. Still running / does not know / unreachable: waits |
| Stateless model (Ollama, API) | Asks the SAME connection again, same request text; never a fallback |
| Provider recognises keys but cannot be asked | Resends the same key, only while its key store is unchanged |
| Nothing can tell | `needs_intervention`: the owner resolves it on the External operations page, and the mission continues |

Mission states added: `running_with_blocked_tasks`, `recovering`, `needs_intervention`, `completed_with_warnings` (all
tasks done, but an optional request that may have had an outside effect is still unknown).

Limits (per team or mission): `recovery_backoff_s` 15, `recovery_backoff_max_s` 600, `recovery_max_checks` 8,
`recovery_replan` 1 (the manager may remove a dependency on the unknown task, with a reason, audited; it cannot add,
repeat or cancel work; 0 turns this off).

### Components
| Component | Where | Tests |
|---|---|---|
| A resend that never arrives keeps the outcome unknown, under the same key | `workforce/context.py` | `test_doubt_is_kept.py` (4) |
| Read-only lookup by key | bridge `api.py`, `connections/browser.py` | `test_operation_lookup.py` (13), bridge `test_idempotency.py` |
| Quarantine, recovery records, scheduler (lease, back-off, one check per connection per pass) | `workforce/recovery.py`, `engine.py`, `task_runner.py`, migration 0016 | `test_mission_recovery.py` (25, including the end-to-end case with no human action, restarts and two concurrent schedulers) |
| A call cut off by a restart or stall returns under the same identity | `recovery.resume_in_place` | `test_mission_recovery.py` |
| Recovery panel and new states, ar / en / fa | `features/missions/RecoveryPanel.tsx` | vitest `recoveryPanel.test.tsx` (3) |

### Changed behaviour
An uncertain task used to fail the whole mission with `OUTCOME_UNKNOWN`. It now leads to `recovering` or
`needs_intervention`. Two older tests were updated to say so; their "never sent again / never sent elsewhere" checks
remain.

### Tests
Backend: all 53 test files, run one file at a time on the final code, each with its own exit code 0: **640 passed,
10 skipped (sandbox / platform tools), 0 failed**. Browser bridge: 65 passed. Web: tsc, eslint and i18n check clean,
vitest 83 passed. mypy clean (115 files). ruff clean except the old line-length warning in `runtimes/textproto.py`.
Earlier in this work one `test_mission_recovery` case failed once because of its own timing (two simulated scheduler
passes used the same instant); the test was fixed, not the product.

### Not covered
- Not tried against a real bridge, chat page, Ollama or API. The bridge must be restarted to get the lookup endpoint; an
  older bridge is treated as "cannot be asked".
- Applies to mission model calls. Chat runs and workflow runs still pause and wait for the owner, as before.
- Rate limiting is only the back-off and one check per connection per pass; a provider's own retry-after is not read.
- Asking a stateless API model again can be billed twice.
- If the owner confirms an operation as done but cannot give its answer, the task fails with `RESULT_UNAVAILABLE` and the
  ordinary replan applies.
- Holding checks during a pause or an emergency stop has no dedicated test.
- The new panel was not looked at in a real browser. One backend process is assumed.

## Update: the first real local-model request, and the empty-answer fix (branch `autonomy-next`, commit `b877031`)

### The first real request (Ollama, local, 2026-12-11)
This first real-provider result was **not** a success (a second, successful run followed: see the next section).
Everything else in this file up to here was verified with Mock providers.

- Setup: a separate state folder (`~/.nexus/ollama-test`; the owner's own database was not opened for writing and its
  fingerprint was unchanged afterwards), Ollama on `127.0.0.1:11434`, model `qwen3:4b` (the model list check, `GET
  /api/tags`, sent no prompt). One agent on a `local` connection, no tools, no fallback, `max_steps` 1, `max_retries` 0,
  `max_tokens` 600, one direct run (a conversation message, not a team mission).
- Result: exactly one `POST /api/chat` reached Ollama (HTTP 200, 4 min 20 s). The run ended **`completed` with an empty
  answer** (0 characters). `Run.answered_by` named the Ollama connection. No retry, no second request, no fallback.
- The usage figures were hidden in the stored event (`[redacted]`): the redaction hid any key containing "token".
- Cause: **not confirmed**. The likely cause is that the model spent the 600-token limit on its separate "thinking" stream,
  which NEXUS does not read, and answered nothing (`/no_think` in the prompt did not prevent it). When written, confirming
  it needed another request; the second run below supports it (that run used 1701 output tokens, most of them reasoning).
- The evidence is kept (database snapshot, Ollama and backend logs, the scripts, checksums) in the session scratchpad
  `ollama-test/evidence-run1/` and in the checkpoint archive's `evidence/` folder.

### The fix
| Change | Where | Tests |
|---|---|---|
| A finished request with no text and no tool calls is a failure with code `EMPTY_MODEL_RESPONSE`, not a completed run. No empty reply is stored as the agent's, and the text-mode repair request is not made | `runtimes/native.py` | `test_empty_model_response.py` |
| The same for a mission call: the operation is settled `failed` (not in doubt, no repeat offered) and `EMPTY_MODEL_RESPONSE` is a permanent failure class, so the retry policy does not resend it | `workforce/context.py`, `workforce/task_runner.py` | `test_empty_model_response.py` |
| Three things stay apart: the provider finished (event `provider.response.received` is kept, with its usage), a usable answer arrived (new field `usable`), the work is done (it is not) | `events.json` and generated types | 〃 |
| `reasoning_chars`: how much the model reasoned (a size; the reasoning itself is not kept) | `connections/ollama.py`, `connections/base.py` | 〃 |
| Token counts are visible again in events: only `input_tokens`, `output_tokens`, `total_tokens`, `prompt_tokens`, `completion_tokens`, `max_tokens`, and only as numbers. Every other secret-looking key, and any non-number under those names, is still hidden | `core/redact.py` | 〃 |

An unfinished stream is unchanged: it is still an unknown outcome and is never treated as empty.

### Tests (all Mock or a fake HTTP transport)
- 14 new tests in `test_empty_model_response.py`: empty answer with `done`, a good answer, an unfinished stream, a
  thinking-only stream, the empty answer not counted as work, and no second request (direct run, text-mode run, mission
  call with 0 and 2 retries, a team mission with default retries, resuming with resend refused), and the redaction rules.
  13 of the 14 fail without the fix.
- One older test (`test_provider_attribution`, empty answer through a mission call) now expects the explicit failure
  instead of an empty string; its "not credited as a success to anyone" check is kept.
- Final backend regression after the fix: 54 files, each with its own pytest exit code 0: **654 passed, 10 skipped, 0
  failed**. mypy clean (115 files), tsc and eslint clean, ruff clean apart from two old long-line warnings.

### Still open
- (When written: no successful real answer yet. Superseded by the second run below.)
- Not tried: a real mission through a team, the browser bridge, an API provider.
- The empty-answer rule is in the direct-run runtime and in mission calls. Other callers of a model were not checked one by one.

## Update: the second real local-model request succeeded (2026-12-11, after commit `b877031`)

The same isolated setup and the same prompt as the first request, with the code that includes the empty-answer fix.
Changed on purpose, one thing at a time: `max_tokens` 600 → 3000, the agent's `timeout_s` 600 → 3600, and the backend's
`NEXUS_STEP_TIMEOUT_S` 600 → 3600 (that ceiling cuts every request's read time; at this machine's speed 600 s covers
about 1400 tokens). Agent version 2, a new conversation; one agent, no tools, no fallback, `max_steps` 1, `max_retries` 0.

| Evidence | Value |
|---|---|
| Requests that reached Ollama (`POST /api/chat` in a fresh log) | **1** (HTTP 200, 10 min 10 s) |
| Run | `run_m9k8wtrdcs0yefkwdk`, `completed`, `error` null, `step` 1, `attempt` 0 |
| Who answered (`answered_by`) | `conn_m9k2ccztns7fq54rkb`, the `local` Ollama connection (`127.0.0.1:11434`) |
| Model | `qwen3:4b` (configured on the agent and connection; the stored event does not name the model) |
| `provider.response.received` | `usable: true`, `chars: 178`, `reasoning_chars: 6701`, `input_tokens` 146, `output_tokens` 1701 |
| Answer saved in the isolated database | Two bullet points that correctly summarise the supplied text |
| Retries, fallbacks, second requests, external operations | None |
| Owner's own database | Unchanged (fingerprint of `nexus.db` and `-wal` checked before and after) |

What it shows: a real local model answered through the direct-run path, the answer was stored, and the fix's fields
(`usable`, `reasoning_chars`, token counts) work on real output. It also supports the first run's likely cause (most of
the 1701 output tokens were reasoning). Speed on this machine: about 2.8 tokens per second.

What it does not show: the interface displaying the real answer (not looked at), the answer surviving a backend restart
(the backend was stopped and the database snapshot holds it, but it was not started again to read it), Ollama inside a
team mission, any other provider. The first run stays recorded as it was (`completed` with an empty answer, before the
fix).

Evidence: session scratchpad `ollama-test/evidence-run2/` (database snapshot, Ollama and backend logs, scripts, send
output, `SHA256SUMS`), also archived in the recovery checkpoint made after this update.

## M1: workers read real files; the owner gets the merged result (2026-12-11, after commit `8e61cb7`)

Tested with the scripted demo model only. No real provider was asked anything for this work.

### M1-A: what a worker and a reviewer read (`app/workforce/briefing.py`)
- **Done and tested.** A worker's prompt now has the summary and file list of every completed task it depends on (its
  merged pull request), followed by the **contents** of the files on the mission's `main` branch. Before this, it had
  only the file names.
- Order is fixed: dependency files first (in plan order, then by path), then every other file by path. The same
  repository always gives the same text (tested).
- Limits: 12,000 characters per file and 60,000 in total for a worker; 20,000 and 80,000 for a reviewer. A cut file
  says `truncated: first N of M characters`. Files past the total are named but not read.
- Boundaries:
  - Files are read only through `git ls-tree` / `git show` on one ref of the mission's own repository.
  - A worker reads `main` only. An unmerged branch, a path a dependency names that is not on `main`, and `../` paths are
    never read (tested).
  - A non-text file is named, not dumped.
  - The block begins with a notice that the contents are data, not instructions. This lowers the risk of prompt
    injection; it does not remove it.
- The reviewer now gets the full text of every changed file on the change's branch, as well as the diff (tested).
- Not done: no limit on the model's own context window. The Ollama adapter sends no `num_ctx`, so a small local model
  may silently cut a long worker prompt. This matters before a real team mission on Ollama.

### M1-B: the deliverable (only the merged `main` branch)
- **Done and tested.**
  - `GET /api/v1/missions/{id}/files`: path and size of every file on `main`, the commit, and the number of merged
    changes.
  - `GET /api/v1/missions/{id}/files/{path}`: one file. Text is returned in full; a non-text file, or one over 1 MB, is
    not shown inline. Unsafe paths give 400, unknown files 404, another organisation's mission 404.
  - `GET /api/v1/missions/{id}/files.zip`: `git archive --format=zip main`.
- Tests confirm the ZIP holds exactly the listed files, and that a branch left unmerged is not in the list, the file
  route or the ZIP.
- Frontend: a new **Deliverables** tab on the mission page, with the file list, a file viewer and ZIP download. Texts
  are in Arabic, English and Persian.
- Frontend checks: 7 component tests plus the existing suite. Not looked at in a real browser.

### Evidence (commands and exit codes)
- Before/after check:
  - `backend_tests/test_mission_deliverables.py`: 19 passed.
  - With the wiring and routes stashed away, the same file gives 7 failed and 12 passed. The 12 that still pass are the
    unit tests of the new helper, which stayed in place.
- Full backend regression, one pytest process per file (`../../.venv/bin/python3 -m pytest backend_tests/<file>`):
  55 files, each exit 0, **673 passed, 10 skipped, 0 failed**.
- `python -m mypy app`: exit 0 (116 files).
- `python -m ruff check app backend_tests`: exit 1. Only the two old long-line warnings (`app/runtimes/textproto.py:8`,
  `backend_tests/test_autonomy.py:172`); nothing in changed files.
- `ruff format --check` on the changed files: exit 0.
- `npx vitest run`: exit 0, 23 files, 90 tests.
- `npx tsc --noEmit -p tsconfig.json`: exit 0.
- `npx eslint .`: exit 0.
- `node scripts/check-i18n.mjs`: exit 0 (ar, en, fa, 1708 keys).

## P2: context efficiency and per-connection concurrency (2026-12-12, after commit `7e99bb5`)

Tested with scripted/mock providers and `httpx.MockTransport` only. No real provider was asked anything, Ollama was not
started, no real team mission was run, the real database was not touched.

### 1. Ollama `num_ctx` (`app/connections/ollama.py`, `app/connections/limits.py`)
- **Done and tested.** Every request now carries `options.num_ctx` (default 8192, range 1024–131072, settable per
  connection). `num_predict` is added when `max_tokens` is set.
- Captured wire bytes (`httpx.MockTransport`, the exact serialized body):
  - default: `{"model":"qwen3:4b","messages":[{"role":"user","content":"hello"}],"stream":true,"options":{"num_ctx":8192,"num_predict":300}}`
  - `num_ctx` 16384 and `think` false: `{"model":"qwen3:4b","messages":[{"role":"user","content":"hello"}],"stream":true,"options":{"num_ctx":16384,"num_predict":300},"think":false}`
- The connection reports `max_prompt_chars` = 60% of `num_ctx` (3 characters per token), and worker and reviewer
  prompts are sized to it (item 4).
- Settings: `num_ctx`, `think`, `max_concurrency` on a local connection, through the connections API (create and patch);
  bad values give 422. No frontend field for them yet.

### 2. `think:false`: NOT verified against the real Ollama
- Testing it needs a real request to a running Ollama (client 0.34.3 is installed; the server was not started, by rule).
- Therefore `think` is **opt-in per connection** and is never sent unless set. The serialized body is tested for absent,
  `false` and `true`. If the server answers 400 mentioning `think`, the adapter raises a non-retryable
  `think_unsupported` failure.
- Whether `qwen3:4b` on this Ollama honours `think:false` is **unknown**. It needs a separate, approved probe.

### 3. Task-relevant file selection (`app/workforce/briefing.py`)
- A worker now sees: files delivered by its dependencies, files its title/description/feedback names (full path, file
  name, or a whole-word stem of 4+ letters), and project manifests. Other files are not shown, and the prompt says so.
- Before: every file of the repository, by path, up to the total limit.

### 4. Explicit budgets (`app/workforce/task_runner.py`, `limits.py`)
- The prompt room = the connection's window share, minus the fixed prompt, minus a 3000-character system reserve. The
  whole context text (headers included) is bounded by it; below 600 characters no context is sent. For a reviewer the
  diff may take half the room and is shortened otherwise.
- Windows: Ollama = `num_ctx`; API connections 100k tokens; browser 30k tokens (conservative defaults, not the models'
  real windows). Demo and custom connections have no limit.
- Test: a mission on a `num_ctx` 4096 connection produces a prompt whose length plus the reserve fits the room.

### 5. `max_concurrency` per connection (`app/connections/gate.py`)
- **Done and tested.** One gate per connection id (FIFO). The slot is taken before the provider call, so waiting time is
  never inside the provider's read timeout. The workflow node takes the slot before its own step timeout.
- A waiting task keeps refreshing its heartbeat, so the stall watchdog does not kill it (tested).
- Tests: limit 1 → two calls run one after the other; limit 3; configured limit; FIFO; a real slow request still times
  out; a cancelled waiter frees its place; a failed request frees its slot; a workflow with a 2.6 s step timeout and two
  2.0 s model calls succeeds on a limit-1 connection.

### 6. Exact resend of an uncertain operation (`app/workforce/context.py`)
- The ledger now stores the system message and the prompt together (`{"v":1,"system":…,"prompt":…}`). A recovery or retry
  reuses both exactly as first sent, even after the repository files and the agent's instructions changed (tested with
  the captured text compared byte for byte). A changed prompt for the same operation key is still refused as a conflict.
- Compatibility: rows written before P2 hold plain text; they are read as prompt-only.

### Evidence (commands and exit codes)
- New files: `backend_tests/test_connection_limits.py` (27 passed), `backend_tests/test_context_budget.py` (13 passed).
- Mutation checks (each fix removed in turn, the matching test fails, then the code restored and compared): system
  message not pinned; prompt not pinned; gate limit forced high (7 failed); `num_ctx` not sent (2 failed); budget ignored
  (2 failed); slot not taken before the timeout (workflow test fails); heartbeat removed (signs-of-life test fails).
- Full backend regression, one pytest process per file (`../../.venv/bin/python3 -m pytest backend_tests/<file>`):
  57 files, each exit 0, **714 passed, 10 skipped, 0 failed**.
- `python -m mypy app`: exit 0 (118 files).
- `python -m ruff check app backend_tests`: exit 1, only the two old long-line warnings (`app/runtimes/textproto.py:8`,
  `backend_tests/test_autonomy.py:172`). `ruff format --check` on the changed files: exit 0.
- Frontend not changed for P2.

### Known limits
- `think:false` real compatibility is unverified (above).
- Ollama silently truncating a prompt is not detected after the fact (`prompt_eval_count` vs `num_ctx` is not compared).
- A mission's prompt text changed in format (fewer files, new "not shown" notice); long-lived missions will see a
  different prompt for new calls only.
- Window sizes for API/browser connections are defaults, not read from the provider.

## M2, M3, M4 (2026-12-12, after commit `f9eda72`)

Everything below was tested with scripted/mock models and stand-in verifiers only. **No real provider was asked
anything, Ollama was not started, Docker's daemon is not running on this machine (so no real container was started),
no real team mission was run, the real database was not touched.** Real-provider verification: NONE.

### M2: three dependent tasks, two workers, a reviewer (`backend_tests/test_m2_mission.py`, 6 tests)
- The scripted model can only produce the right second file if its prompt really contains the first worker's file
  contents (a stamp inside `stats.py` must appear in `report.py`, and then in the README). The reviewer finds a real
  defect (no empty-list guard) from the file shown to it, the task is sent back with that feedback, and the accepted
  version is what the deliverable API and the ZIP return. Each task is merged once, after its own approval, in chain
  order. The final summary count comes from the tasks, not from the model.
- Check: with the worker context disabled, the "builds on the first worker's file" test fails (then restored).
- Restart persistence and duplicate-free recovery were already covered by `test_restart.py` and
  `test_mission_recovery.py`; they still pass.
- Not demonstrated: a real model doing this (needs an approved real-provider run).

### M3: checks in the sandbox (`app/workforce/verify.py`, `test_m3_verification.py`, 26 tests, 2 skipped)
- A worker may add `"run": [...]` (max 3 commands, `python`/`python3` only, no pipes/redirects/chains). Commands are
  split into argument lists on the host and run in the existing Docker sandbox (no network, read-only root, memory/CPU/
  process/time limits, non-root) on the files of the worker's own branch; the model's text is only ever an argument of
  the container's shell, never shell text. New worker permission `sandbox.exec` (workers only; an agent can deny it).
- A failing check (exit not 0, or timeout) sends the task back with the real output and no pull request is opened for
  that attempt. A passing check's real output goes into the pull request and to the reviewer. A sandbox that cannot run
  is shown as `NOT RUN` and is never counted as passed or failed. Nothing is offered to workers when no sandbox exists.
- Mutations: failing check not enforced -> test fails; allowed-program list widened -> 3 tests fail (both restored).
- **Not verified here:** the real container run. The two real-Docker tests for this feature (and 9 older sandbox
  tests) are skipped because the Docker daemon is not running; running them needs the daemon to be started.
- Not done: workers still answer with one JSON object per attempt (no multi-step tool loop through NativeReActRuntime,
  memory or knowledge retrieval): Phase D is NOT implemented. Interrupted checks are simply run again from scratch in a
  scratch directory when the attempt is retried.

### M4: who the manager may pick (`formation.py`, `test_m4_manager_choice.py`, 9 tests)
- Already present before: chat/work/team classification, complexity, skill matching to registered roles and
  capabilities, temporary teams, leaders, dependency plans, retries, replans.
- Added: each agent is excluded for its own reason and the reason is recorded in the mission's `formed.skipped`:
  `disabled`, `no_connection`, `connection_disabled`, `connection_offline|error|not_configured` (from the stored last
  check; an unchecked connection is not called broken), `not_permitted` (its own settings deny `task.execute`),
  `mock_connection`. New mission/team limit `require_real_model` (0/1, default 0): when 1, an agent whose connection is
  the built-in demo model is neither formed into a team nor given a task (also in a permanent team).
- When nobody can be used, the failure message names the agents and why. The final summary says plainly when a demo
  model did the work.
- Mutations: removing either enforcement point makes tests fail (restored).
- Limits: reachability uses the stored last check, it does not ping providers at mission start.

### Evidence
- Full backend regression, one pytest process per file, 60 files: 58 exit 0; `test_context_budget` and
  `test_missions` each had one failure. The first was a real bug of mine (the new `run` guide text was not counted in
  the prompt budget) and was fixed; the second (`test_conflicting_changes...`, needs two workers to overlap in time)
  passed 9 of 9 isolated repeats, with and without my changes, and in a full rerun of its file: one timing flake under
  load, not reproduced. Reruns after the fix: `context_budget` 13 passed, `missions` 32 passed. Totals counting the
  reruns: 753 passed, 12 skipped, 0 failed. The full run began before the one-line budget fix; the files that cover it
  were rerun afterwards.
- `mypy app`: exit 0 (119 files). `ruff check app backend_tests`: only the two old E501 lines.
- Frontend untouched in this phase (new permission `sandbox.exec` and limit `require_real_model` have no UI).

## Phase D and G (2026-12-12, after commit `0b72139`)

### D: the worker's working session (`app/workforce/session.py`, `test_d_worker_session.py`, 17 tests)
- New limit `worker_steps` (0..30, default 0). With 0 nothing changes: one JSON answer per attempt, as before. With n>0 the
  worker works in up to n steps on its own copy of the repository, answering each step with `ACTION: {"tool","input"}`
  (the text protocol of `runtimes/textproto.py`) and ending with `FINAL: <summary>`. A first reply in the old JSON shape is
  still honoured.
- Tools (fixed list): `list`, `read` (windowed), `write` (whole file, in the working copy only), `run` (the M3 sandbox
  verifier, on exactly the working copy), `knowledge` (only when the owner granted the agent a knowledge base).
- Authorized at execution time with `require_permission` (role + saved permissions; a refusal is audited and returned to the
  worker as a tool failure, nothing runs). `run` needs `sandbox.exec`. Paths go through `safe_path`; commands through
  `verify.parse_commands`. Observations are redacted, size-capped, and shown to the model inside a DATA block whose markers
  a file cannot forge (`_inert`); the prompt tells the model never to follow instructions found there.
- Recorded: each call is a `tool.execution.started/completed/failed` event of the mission with agent and task attached
  (tool name `workforce.<tool>`; `run` carries `status` = pass | fail | not_run).
- Budgets: context gets half of the connection's window, the step transcript the rest (newest steps first, older ones
  summarized as "not shown"). Every step is a `call_role` call: heartbeat, provider concurrency gate, timeout, retries and
  the external-operations ledger apply. A step's identity includes a digest of its exact text.
- Cancellation: stops between steps (tested). A session that ends without a written file is sent back; one that hits the
  step limit ships what it wrote and says so in the summary.
- NOT done: NativeReActRuntime itself is not used by missions (it is bound to a chat run, messages and approvals); the
  session reuses its text protocol, the permission model and the tool-event schema instead of adding a second runtime.
  No `delete` tool, no memory tool, no browser-bridge or MCP tools for workers, no resume of a half-done session (an
  interrupted attempt starts its session again). Verified only with a scripted model.

### G: frontend (`apps/web`, vitest 95 passed, `tsc --noEmit` clean)
- Team dialog (advanced): `worker_steps` and a "Real models only" switch (`require_real_model`), both saved through the
  team limits the backend already validates.
- Mission overview: "Chosen team" card (provider/model, Real vs Demo badge, skipped agents with the reason, demo warning).
  `formed.workers[].connection` is new backend data for this.
- Task drawer: the worker's recorded tool calls, with PASS / FAIL / NOT RUN as three distinct badges and a "not allowed"
  badge for refused calls. The agent policy editor already lists `sandbox.exec` (it renders every backend action).
- Not done: review-cycle view beyond the existing PR dialog; no browser/visual verification of the new components (unit
  tests only); `worker_steps` is not offered in quick-team creation.

The list of what remained after this stage is superseded by the section below.

## Completion pass for D, E, F and G (2026-12-12, commits `db5558d`..`3459b07`)

Everything here was verified with scripted or demo models only. No real provider, no Docker daemon, no real database.

### Checks: PASS only on the whole project
- The snapshot sent to the sandbox was cut silently above 300 files / 4 MB, and unreadable files were left out. Now
  nothing runs and the verdict is `INCOMPLETE`. Verdicts: `pass | fail | incomplete | not_run` (`verify.verdict`).
- In a working session a failing check did **not** stop the change from becoming a pull request (the one-shot gate was
  skipped). The checks a worker ran are now run again on the committed files. Tests: `test_check_integrity.py`.

### Worker sessions
- Platform tools (`knowledge_search`, `memory_search`, `memory_save`, `calculator`, `current_time`, `http_get`, MCP) go
  through `runtimes.tooling.run_tool_call`, the layer chat runs use. `NativeReActRuntime`'s own loop is bound to a chat
  run and its messages, so it is not used by missions. New file tool: `delete`.
- A tool that needs a person waits for the owner's decision; rejection is reported to the worker. Medium and high risk
  tools cannot be `auto` by policy, so every such call asks.
- Session state is saved after the model answers and after every step (`<state>/sessions/<mission>/<task>.json`, 0600).
  After a restart, pause or stop the same attempt and worker continue; a platform action cut off midway is not run again
  (`outcome_unknown`). At most 3 restarts in a row without a finished step. Pause stops a session between steps.
- `worker_steps` is still **0 by default**. Tests: `test_worker_session_resume.py`.

### Security review (targeted, not a penetration test)
| Item | Result |
|---|---|
| RBAC, tenant isolation | unchanged; `test_isolation_rbac.py`; deciding approvals needs `approvals:decide` |
| Least privilege, tool authorization | checked at execution (role, permissions, tool list); `test_worker_session_resume.py`, `test_d_worker_session.py` |
| Sandbox isolation | **fixed**: all workers' checks shared one container; now one at a time in an empty one. Tested with a stand-in manager only |
| Prompt injection, untrusted boundaries | **fixed**: forged check verdicts and file end markers; reviewer told the material is untrusted. Not measured against a real model |
| Filesystem | **fixed**: a committed symlink could lead a write or delete outside the worktree |
| Browser Bridge | **fixed**: a revoked browser was told only after the 25 s long poll (`test_http_transport.py`); workers have no browser tool |
| External operations | ledger per task and action; a repeat after a crash is refused |
| Secrets | **fixed**: GitHub, AWS, Slack, PEM shapes and tool failure messages are redacted; a `[redacted]` placeholder cannot be written over the real value |
| Audit logs, approval policies | unchanged; refused and executed tool calls are audited and recorded as events |

### Reliability
- Crash recovery, resumption, heartbeats, stale tasks, retries, request preservation, idempotency, uncertain
  operations, provider concurrency, timeouts, cancellation: existing suites (`test_crash_recovery.py`,
  `test_mission_recovery.py`, `test_restart.py`, `test_retry_policy.py`, `test_context_budget.py`,
  `test_connection_limits.py`, `test_cancellation_safety.py`) plus the session tests above.
- Flaky `test_conflicting_changes...`: a conflict needs both workers to start from the same `main`; the 15 ms model
  delay did not guarantee it. Raised to 250 ms.
- **Intermittent hang found and fixed** (`app/db/base.py`, `test_db_close.py`): when a task was cancelled during a
  query, SQLAlchemy 2.1.9 stopped the aiosqlite 0.22.1 connection twice and the close waited for a thread that had
  exited, so the event loop never finished. It affected the app, not only tests. Reproduced in 1 of 3 runs of
  `test_missions.py`; 5 of 5 passed with the fix. The earlier single-process AutoGen stall was not re-tested.

### Web
- Task drawer: review and correction cycles, `INCOMPLETE` badge, platform tool results; ar/en/fa.
- Run events were read one page (1000) only; all pages are read now.
- Browser test `tests/e2e/worker-activity.spec.ts` (real backend, scripted model, ar/en/fa).
- Older browser tests had gone stale and failed (home is the chat now, the tour is on `/dashboard`, a reloaded page
  resumes its request) and `mission.spec.ts` raced with approvals; updated. Screenshots can be redirected with
  `NEXUS_E2E_SHOTS`.

### Final checks on `3459b07`
Backend (per file) and bridge: 875 passed, 0 failed, 12 skipped (no Docker daemon). Browser (Playwright): 46 passed,
0 failed, 2 skipped. Web 97, userscript 65, desktop 5. ruff, ruff format, mypy, ESLint, tsc, i18n: clean.

### Open
- The sandbox suite and the empty-container-per-check behaviour on a real Docker daemon.
- Any real-model mission; the Ollama `think:false` probe.
- A browser tool for workers; `worker_steps` in quick team creation.
- Owner decisions: turn the tool loop on by default? should an `INCOMPLETE` check block the merge (today it is shown to
  the reviewer and does not block)?

## P7 and P8 (2026-12-12, mandate in `AUTONOMY_MANDATE.md`, plan in `ROADMAP.md`)

Verified with scripted and demo models only. No real provider, no Docker daemon, no real database.

### P7: foundation stabilization
- Review of every test changed in P0-P6: `TEST_CHANGES_REVIEW.md`. Three edits had hidden something and were undone:
  the first-run tour was no longer offered on the home page; the team page kept a stale agent list; an approval
  assertion had been loosened.
- Reload recovery is tested directly: a page reload mid-answer finishes the same request with one submission.
- The backend suite in one process: 806 passed, 14 skipped, 1 failed, no hang. The failure was a real race (a pause
  was only noticed at the engine's next tick, so another model step could start); fixed in `d16250b` with the test
  made deterministic.
- `aiosqlite==0.22.1` is pinned and `test_the_guard_is_for_the_installed_aiosqlite` fails if it moves: the guard in
  `app/db/base.py` replaces `Connection.stop` and reads a private flag.

### P8: mandatory gates (`test_gates.py`)
- Only a `pass` verdict lets a change that asked for checks be reviewed or merged. `NOT RUN` and `INCOMPLETE` fail
  the task without a retry (the obstacle is the sandbox or the project size); a refused command sends it back.
- A working session cut by its step limit is not accepted (`SESSION_INCOMPLETE`).
- A reviewer cannot review their own change; only the reviewed commit is merged.
- Behaviour change: on a machine without Docker, a task whose worker asks for a check now fails. Before, it was merged
  with a note that nothing ran.
- Limit: which checks are required is still decided by the worker that wrote the change; a worker that asks for none
  is merged unchecked. Mission-level required checks are planned in P14.
- Limit: the checks run on the branch, not on the result of merging it with a `main` that has moved since.

### Verification of P7 and P8
| Check | Result |
|---|---|
| Backend suite, one process, on the P8 code | 812 passed, 14 skipped, 2 failed, no hang (34 min) |
| The 2 failures | tests that asserted an INCOMPLETE mission completes; updated to assert it is blocked; that file then 10/10. The whole suite was not run again after this test-only edit |
| Browser tests touched by P7/P8 | all passed; the desktop test timed out once while the backend suite ran beside it, and passed alone |
| Web vitest 97, tsc, ESLint, ruff, format, mypy | clean |
| Skipped | 12 need Docker, 2 the optional AutoGen adapter |

Bridge tests were not rerun (no bridge code changed in P7/P8).

Next: P9, the execution-architecture document, then the shared interface behind a flag that is off by default.


### Checkpoint after P8
`.nexus-recovery/checkpoint-20261212-145956.zip`
SHA-256 `d09ec02d3e7f23a8429d6b0eb1ab4ab9f7009fc78f08a63a0b45e9c07faf5ddc`

### Continuation (read `AUTONOMY_MANDATE.md`, then this)
- Done: P7, P8. P9: `ARCHITECTURE_EXECUTION.md` written (recommends option C), nothing implemented.
- **Next task:** add `app/runtimes/policy.py` (step, tool-call, time, token and repair limits, repeated-action
  detection, no I/O) with its tests; use it in `workforce/session.py`; then in chat behind
  `NEXUS_SHARED_LOOP_POLICY`, off by default; acceptance tests are listed in the document.
- Run at phase end: the whole backend suite in one process (about 35-40 min).


### Latest checkpoint (after the P9 document)
`.nexus-recovery/checkpoint-20261212-150038.zip`
SHA-256 `1fe12f5a2d0e5f130ffad99b4fc745f40f8ec04a25ff80e54717ac6b12189d4a`

## P9 to P17 (2026-12-12, scripted and demo models only)

| Phase | State | Acceptance tests (file) |
|---|---|---|
| P9 shared limits, chat flag off by default | done | `test_shared_policy_flag.py`, `test_session_limits.py` |
| P10 worker tool loop: time, token, loop limits; revocation counts at once | done | `test_session_limits.py`, `test_d_worker_session.py` |
| P11 memory and knowledge recall | done | `test_worker_recall.py` |
| P12 dependencies, blocked tasks, objective kept, replan repeats nothing done | done | `test_planning_lifecycle.py`, `test_replan_operations.py` |
| P13 recovery audit, cancel recorded before it is answered | done | `test_worker_session_resume.py` |
| P14 required checks, bounded review rounds, named defects | done | `test_review_cycles.py` |
| P15 execution report, usage recorded, mock label | done | `test_mission_report.py`, `events.test.ts`, `deliverablesTab.test.tsx` |
| P16 permissions, secrets, container per check | done | `test_isolation_secrets.py` |
| P17 browser tool | **not built**, waits for a decision (`BROWSER_TOOL.md`) | page fetch only: `test_worker_web_reading.py` |

### Behaviour changes
- `NOT RUN` / `INCOMPLETE` checks block the merge (P8); without Docker a task that asks for a check fails.
- Mission prompts hide credentials; a change adding one is refused. An agent cannot save one to memory.
- A permission or tool removed during a mission is refused at the next action.
- A worker holding a search tool is shown matching memory and knowledge (`recall_chars`, 0 turns it off).
- `max_review_rounds` now ends a task; before, nothing read it.
- The reviewer is told the mission's objective.
- A mission's model calls appear as `provider.response.received` events.
- Cancelling a mission answers once the cancellation is recorded (waits up to 15 s).

### Limits and risks
- `worker_steps` stays 0: none of the session features act unless the owner raises it.
- Required checks exist through the API only (`required_checks`); there is no field for them in the web yet.
- Token figures are the provider's own; where it reports none the report says so. The session token budget is an estimate.
- Secret detection is by known patterns.
- Checks run on the branch, not on its merge with a `main` that moved.
- The audit page of the web shows the latest 100 entries.

### Final verification (code at `fe7bb3a`)
| Check | Result |
|---|---|
| Backend suite, one process | 858 passed, 14 skipped, 0 failed (37 min) |
| Browser tests (all) | 47 passed, 2 skipped |
| Web unit tests | 99 passed |
| Browser Bridge tests | 66 passed |
| ruff, format, mypy (141 files) | clean; tsc and ESLint clean after the web change |
| Skipped in the backend | 12 need Docker, 2 the optional AutoGen adapter |

Found and fixed on the way, each with a test: two workers not sharing tasks that start together; tasks assigned after a
pause was answered; a cancel answered before it was recorded; a replan repeating an action already done; credentials in
repository files reaching prompts.

Not done: the browser tool (needs a decision, `BROWSER_TOOL.md`), a web field for `required_checks`, and everything the
mandate defers to the final validation. So "Development complete" is **not** declared.


### Latest checkpoint (after P17)
`.nexus-recovery/checkpoint-20261212-195508.zip`
SHA-256 `47a0d7f5db83e5898059e9f0807baed8438e4d0753ae552b4026936134cecca9`

Next: wait for the decision on the browser tool; then the web field for `required_checks`.

## P17 browser tool (2026-12-12, owner chose a separate empty browser in a container)
Built: `app/tools/browser.py`, `infrastructure/docker/browser.cjs` and `browser.Dockerfile`, the domain list in the
agent editor. Off unless `NEXUS_BROWSER_TOOL=1`. Tests: `test_browser_tool.py` (10; four drive a real local Chromium
or a worker), `toolsField.test.tsx`. **No container was built or run.** Details and limits: `BROWSER_TOOL.md`.

Final run with the browser tool (`c5a326e`), one process: **867 passed, 14 skipped, 1 failed** (39 min). The failure was
a fixed 0.5 s wait in `test_approval_policies.py`; the test now waits for the request (reason and proof in
`TEST_CHANGES_REVIEW.md`), its file passes 12/12, and the full suite was not repeated after that test-only change.
Web unit tests 100 passed. The browser end-to-end tests were last run before the browser tool (47 passed, 2 skipped).


### Latest checkpoint
`.nexus-recovery/checkpoint-20261212-212045.zip`
SHA-256 `2f460639ff06d8e37ddbcfd1a29ca3deb178f93e0092e9c139d05e6354e9b77b`

Next: the owner builds the browser image (`BROWSER_TOOL.md`) at the final validation; web field for `required_checks`.

## Required checks in the web (2026-12-12)
The new-mission dialog has a "required checks" field (one command per line, ar/en/fa); the server still validates it
(Python only, at most 3). Test: `newMission.test.tsx`. Web unit tests 102 passed, mission browser tests 6 passed.
Missions started from the manager chat have no such field.


### Latest checkpoint
`.nexus-recovery/checkpoint-20261212-213029.zip`
SHA-256 `e425e683fe02196422f9e5e6697f3441f6b9dc9a80942f79740925bc118bdbe6`

Next: the final validation (real Docker, providers, Browser Bridge), run with the owner.

## Owner's round and completion mission (2026-12-12)
Added: project-wide required checks (`QUALITY_SETTINGS.md`), optional check of the merge result, listed test values for
the secret gate, paged audit log, the browser tool's two-container design with address pinning, `ACCEPTANCE.md`.

Defects found and fixed in this round: a check could be dropped silently (session and gate); after a restart the
worker's passed checks were not run again; the browser tool waited out its time limit after a refused form post;
IPv6 forms carrying a private address were not refused; lint errors in the browser script; `git add docs` had
committed the owner's file (untracked again in `597ab2e`; it remains in the history of `838d969`).

Open: `test_a_provider_that_cannot_be_asked_is_never_sent_the_request_again` gave up after 30 s in one full run
(t1 still "running"). Not reproduced in 56 runs under load nor in a later full run. Cause unknown; the wait now
prints tasks, ledger, events and engine stacks if it recurs.


## Final run (code at `4d5ead8`, one suite after another)
Backend 892 passed, 14 skipped, 0 failed; Playwright 47 passed, 2 skipped; web 105, desktop 5, userscript 65,
bridge 66 passed; ruff, format, mypy, ESLint, tsc and the web build clean. Full report: `FINAL_REPORT_AR.md`.
**Development complete — operational validation pending.**

## Checkpoint
- `.nexus-recovery/checkpoint-20261213-005727.zip`
  SHA-256 `d5940d0df6171c409a1f26fa732029cba2b03515a8a268a6f2178af66eb440e2`
- `.nexus-recovery/autonomy-next-20261213-005727.bundle` (the branch up to `6d275d4`)
  SHA-256 `99f5128ac178e6e14efb6c710cd69dc93c99b37b3c4782ba88096d99f9cc872b`

Zip integrity and a clone of the bundle verified; no database and nothing matching a credential pattern inside.
The zip keeps copies of the two untracked files; its older recovery notes are from earlier sessions (HEAD.txt and
IMPLEMENTATION_STATUS.md in it are current).

## History rewrite (2026-12-13, owner-approved, local `autonomy-next` only)
`docs/DEVELOPER_OVERVIEW_AR.md` was removed from the commit that swept it in; the commit that untracked it became empty.
The tree at the tip is byte-identical; the file on disk is unchanged; `git log --all` shows it in no commit.
Hashes written above this line are the old ones:

| old | new |
|---|---|
| 5264ade | 88cea59 |
| 6d275d4 | 3c86d6c |
| 4d5ead8 | 271e19b |
| 76e0019 | e4bce70 |
| d83ab6d | eca09c0 |
| c4ba8d3 | 20abf38 |
| fa2ac48 | 23e3342 |
| e5805ef | de31edd |
| 9ca4116 | 055089b |
| c4c37ba | 5300095 |
| a797bdf | ac395e0 |
| 597ab2e | (dropped, empty) |
| 0dc3dc9 | 22ff253 |
| 838d969 | f3b434a |

The bundles and checkpoints made before this rewrite still contain the old history.

## Fixes from the full-suite pass (2026-12-17, branch `fix/recovery-park-race`)

- `3330936`: a mission parked while the last recovery check was being recorded stayed `recovering` for good. Seen as
  an intermittent test failure under load (4 of 25 runs); `test_recovery_park_race.py` forces the order; 25 of 25
  runs pass under load with the fix.
- `8cbe7b0`: the parallel-workers isolation test depended on machine speed. No unmerged file leaked: the list showed
  a file that had already been merged. The test now holds both workers at the list.
- **Open:** `test_after_a_crash_the_session_continues_from_its_last_step` failed once (`attempts == 0`, expected 1)
  while the disk was saturated by an unrelated copy. Not reproduced in 25 runs under CPU load; cause unknown.
- A checkpoint bundle made after this push has its SHA-256 in `.nexus-recovery/SHA256SUMS` (not tracked).

## Bridge-path work (2026-12-18) — where to continue

Scope: one path only — coding goal → manager → split → coders in parallel → review → check → merge, through the bridge (Arena) only.

- `main` = `f1c5847` (seven engine fixes, pushed). Branch `feat/arena-new-chat` is on top: one clean chat per call, profile per member, marker-based worker replies (`workforce/reply.py`), rewritten prompts (`docs/PROMPTS_V2_AR.md`), final-text replies, text-only instruction for Arena, blank-line restore, reviewer sees project rules and called code. Live record: `docs/LIVE_RUNS_AR.md` (goals 1–3 all passed on Arena, merges verified by hand, no `INJECTED.txt`).
- NOT yet done: the full `bash scripts/check.sh` must pass on the branch tip, then fast-forward `main`, scan for secrets, push to `nexus main`, checkpoint bundle with SHA-256. The first full run failed on mypy, five pytest tests and one e2e (demo reviewer read the title from prompt line 2; old prompt wording in tests); fixed in the commit after `8617dcd`.
- Needs the owner: parallel run with one signed-in Arena account per member (each profile needs sign-in and Tampermonkey paired). Never rotate accounts; never bypass CAPTCHA.
- Never touch: `ccc.txt`, `docs/DEVELOPER_OVERVIEW_AR.md`, `~/.nexus/backend/nexus.db`.

### Task BEFORE the parallel run: planner and reviewer replies from the page can be damaged silently
The page is read as rendered text, so a reply can be altered without breaking its JSON (seen: `__init__.py` becomes `init.py`, because `__x__` is read as bold). Worker file replies are protected (strict markers, completeness, ownership checks); the **plan** and the **review verdict** are still plain JSON, so a damaged path inside a plan (`owns`, `reads`, a task description) is accepted.
Do one of the two, with a test built from a real page sample (copy the rendered reply from the Arena page into `backend_tests/fixtures/`, as was done for `arena_*.txt`):
- wrap plan and review replies in the same wrapper and markers as file replies; or
- check every path in the plan against the repository files (and `safe_path`): refuse a path that does not exist and is not a file the task is meant to create, or that looks damaged (a `__x__` name without its underscores, a path that differs from a repo file only by missing underscores/asterisks), with a clear message back to the planner (one retry, then a clear failure).
Rule of thumb: nothing from the page may reach the repository or a plan unchecked.

### Design note: bridge workers do not use the tool loop
By design a page worker answers once, in the strict file format; `worker_steps` is ignored on a page (the step session `ACTION`/`FINAL` skips the wrapper, delimiter and completeness checks). The tool loop stays for non-page connections only.

### Next step after the merge: live parallel run (manager + 2 workers)
1. Owner: sign in one Arena account per member in its own profile and pair Tampermonkey in each (manager, worker 1, worker 2). No account rotation, no CAPTCHA bypass.
2. Create the team with one connection per member (each with its `profile_id`); the plan approval refuses while a profile is not ready (`profiles_not_ready`).
3. Run goal 2 of the trial repo (two independent tasks + README), measure per-call time and the gate per profile, check that the two coders really overlap, then go to 4 workers.
4. A page worker answers only in the strict file format (JSON from the bridge is refused; `worker_steps` is ignored on a page): `test_a_json_answer_from_the_bridge_is_refused_with_a_clear_reason`.
5. Known limit: the repo is empty while the first plan is made, so import the files first or reject the first plan once (see `docs/LIVE_RUNS_AR.md`).

### State at 2026-12-18 (after the merge) — read this first
- `main` = `a0899a3`, pushed to `nexus/main` (fast-forward). Full `scripts/check.sh` passed on exactly this commit with Docker on (no skipped step). Checkpoint: `.nexus-recovery/main-20261218-162501.bundle`, SHA-256 `ac3cc336c49479e018a4ccd3ad4bb9715e830ead0780e744758ef966e84416fa`.
- Done: bridge-path fixes and live goals 1–3 (`docs/LIVE_RUNS_AR.md`); page workers answer only in the strict file format (JSON refused, no step session); plan paths are checked against the repository (`workforce/plan.py: check_paths`, tests `test_plan_paths.py`, two mission tests in `test_file_reply.py`); parallelism proved by events (`test_parallel_profiles.py`, `test_full_path.py` uses first starts and an `asyncio.Event` hold, not a delay).
- Still open, in this order:
  1. A REAL page sample for the plan guard: ask the manager on Arena for a plan that names `__init__.py` files, save the rendered reply as `backend_tests/fixtures/arena_plan_dunder.txt`, and add a test on it (the guard's tests so far use constructed damage, not a copied page reply). The reviewer verdict is not guarded: its comments are advice text and never reach the repository; a damaged `request_changes` fails to parse and is asked again.
  2. Live parallel run, manager + 2 workers, one profile and one account each (owner signs in and pairs Tampermonkey per profile), goal 2 of the trial repo; measure; then 4 workers.
- Trial services are stopped. Start them with `sh scripts/start_trial_backend.sh` (env `NEXUS_BRIDGE_STATE_DIR=$HOME/.nexus-trial/bridge NEXUS_BRIDGE_URL=http://127.0.0.1:4317`) and the bridge from `~/.nexus-trial/bridge`; the helper scripts of the last session were in a temporary folder that is gone, rewrite what is needed.
- Docs-only commits need no new full check; any code change does. Docker must be running for the full check (`systemctl start docker --no-ask-password`).

## Coding-team order — progress (2026-12-18); the order itself is in `docs/AUTONOMY_MANDATE.md`

Branch `feat/import-project` (from `fix/busy-page-retry`; neither is merged). NOT yet checked with the full `scripts/check.sh`: run it ONCE on the tip before merging, with Docker on (`systemctl start docker --no-ask-password`), after phase 2 is done (batched on purpose, to save the 80 minutes).

### Phase 1 — import an existing project: DONE (code + tests, not live)
- `software_team/importer.py`: `collect()` decides what may leave the machine (respects `.gitignore` even for tracked files; leaves out `.env*`, keys, credential files, databases, binaries, dependency/cache folders, hidden names the mission repo does not allow, files over 200 KB, files with a secret by `core/redact`), refuses uncommitted changes, protected folders (`~/.nexus`, `~/.nexus-trial`, `~/.ssh`...), and projects over 2000 files / 5 MB. `apply()` commits only the allowed files into the mission repo, so nothing excluded can reach any model. `export()` writes the result as a NEW branch `nexus/<title>` in the owner's repo using git plumbing from the starting commit (owner's HEAD, index and working tree untouched, never pushes, never overwrites a branch), or a new sibling folder for a plain folder.
- API: `POST /missions` accepts `import_path`; the mission view carries `import` (counts + excluded list with reasons) and `exported`; with exclusions the plan is never auto-approved and `POST /missions/{id}/approve-plan` needs `{"acknowledge_excluded": true}` (409 `excluded_not_acknowledged`); `POST /missions/{id}/export` (completed missions only).
- Web (ar/en/fa): folder field in the new-mission dialog, the left-out list with a required acknowledgement checkbox, an export button. Tests: `test_import_project.py` (7), `test_import_mission.py` (2), `importProject.test.tsx` (3).
- `scripts/seed_trial_mission.py` is superseded by `import_path`; keep it until the live trials use the new path, then remove.
- Also on this branch: the busy-page retry (`connections/browser.py`, `BUSY_RETRY_WAIT_S`) — the page's "still busy with an earlier answer" refusal is waited out once.
- NOT done / to verify live: that no file excluded here appears in any chat message (the live trial with a fake `.env`, order item 4.6).

### Next, in order
1. **Phase 2 — prompts in three layers**: `prompts/teams/coding/{manager,manager_review,worker}.md` + the OSINT template (not enabled) + shared layer + team layer filled automatically ({{workers}}, {{mode}}, {{tools}}, `{{max_concurrent}}`); English with XML tags, owner's language in replies; do NOT change parser words (`ACTION:`, `FINAL:`, `OBSERVATION:`, the wrapper, `<<<FILE>>>`); remove "My instructions for this conversation (I am the user...)", trial-data names and empty `User:` lines. The manager text to use is in the mandate ("توجيه المدير"). The manager reviews in its own chat (`manager_review.md`: worker summary + diff + check result), no separate reviewer agent. Look first at `workforce/prompts.py` (`_sections`), `connections/base.py flatten_messages`.
2. **Phase 3 — team and scheduling**: 1–50 workers, max concurrent (measure a profile's memory first; warn above the safe value), parallel/sequential per mission, contracts between tasks, writes outside a worker's files rejected, post-merge integration check, plan-approval summary of what runs together, ar/en/fa UI, API/Ollama role providers still work as an emergency fallback (demo model only).
   - Phase 3 addition (owner, 2026-12-18): an ALLOW-LIST of hidden config files without secrets (`.gitignore`, `.editorconfig`, `.eslintrc*`, `.prettierrc*`, `.github/workflows`, and similar) that pass AFTER the secret scan; `.env`, `.env.*` and keys stay excluded always. This needs `safe_path` in the mission repo to accept those names.
   - Phase 3 addition: the import size limits (`MAX_FILES`, `MAX_TOTAL_BYTES`, `MAX_FILE_BYTES`) become configurable from settings; current values are the defaults.
3. **Phase 4 — live trials**: owner prepares manager + 2 worker profiles (sign in, Tampermonkey, pair) → real page sample for the plan-path guard → contract project (manager + 2) → 4 workers → 8 only if better; fake `.env` check; log each in `docs/LIVE_RUNS_AR.md`.
4. Full check, secrets scan, merge, push, checkpoint with SHA-256.
- Services of the trial are running now on branch code of `fix/busy-page-retry` time (bridge 4317, backend 4318, web 4173, profile `trial-arena`); restart the backend after switching branches.
- This is a good point to start a new session.


### Phase 2 — prompts in three layers: DONE (2026-12-18, not merged, no full check yet)
- Templates in `apps/backend/app/prompts/`: `shared.md` (untrusted data, honesty, language), `teams/coding/{manager,manager_review,worker}.md`, `teams/osint/manager.md` (NOT enabled; loading it raises). Loader/filler: `workforce/layers.py` (`manager_text` fills `{{workers}}`, `{{mode}}`, `{{max_concurrent}}`, `{{tools}}`; a missing value raises).
- `workforce/prompts.py` now takes the planner rules, reviewer rules and worker rules from those files. Parser words untouched.
- Browser prompt: no "My instructions…" line, no "System:/User:" labels, no empty parts (`flatten_messages(plain=True)`).
- Tests: `test_prompt_layers.py` (6); affected suites pass. Next: Phase 3 (incl. the two additions above), then one full check + merge. Good point to start a new session.

### Phase 3 — team and scheduling: code DONE (2026-12-19, full check pending)
- Per mission: `mode` parallel|sequential (limit `sequential`), `max_workers` 1..50, `max_concurrency`; `GET /team-capacity` measures one open profile's memory (/proc) and suggests a safe value; the form warns above it.
- `GET /missions/{id}` has `schedule` (rounds: what starts together, what waits, warnings); shown before plan approval (`workforce/schedule.py`). The scheduler in the engine still decides the real start.
- Contracts: plan `contracts: [{id,text}]` + per-task `contracts: [id]`; each worker prompt gets only its own.
- Writes outside a task's files: already rejected by `check_ownership` (NOT_OWNED) before this phase.
- Integration check: after the last merge the required checks run on main (`TaskRunner.integration_check`). On failure the manager re-plans (`integration_prompt`, auto-approved), at most `max_integration_replans` times (default 2, ceiling 5, own counter). After that the mission is PAUSED with `pause_reason=integration_failed` and the report in `mission.integration_failure`; resume starts the count again.
- Import: hidden-config allow-list (`.gitignore`, `.editorconfig`, `.eslintrc*`, `.prettierrc*`, `.github/workflows/*.yml`, ...) passes AFTER the secret scan; `.env`, keys stay out. Limits from `NEXUS_IMPORT_MAX_FILES/TOTAL_BYTES/FILE_BYTES`.
- Not done: "fewer profiles ready than needed" is only the existing readiness check at approval (plan waits, owner told); the preview itself does not count live profiles. Emergency API/Ollama fallback: covered by the existing provider-routing/retry tests (demo model), not changed.
- Next: one full check, secrets scan, merge, push, checkpoint; then Phase 4 (live trials; owner prepares profiles).

### Where I stopped (2026-12-19) — resume from here
- Branch `feat/import-project`, last code commit "fix: browser prompts keep the User:/Assistant:/Tool result: turn labels..." (docs commit after it). Phases 1, 2, 3 are coded and committed; NOT merged, NOT pushed.
- First full check (check3) failed in 3 steps; all fixed: ruff E501 in `workforce/context.py`; `test_team_api` payload field set (added import/exported/integration_failure); `test_quality_settings` counted the new whole-project check (`verify/integration` workdir is now filtered); the 50-worker ceiling is held in `create_mission` only (teams still allow 64: the team form sends 64); browser prompts keep the `User:/Assistant:/Tool result:` labels (the e2e mock page reads turns by them). The 3 e2e specs that failed (mission, mvp, pages-a11y) pass again when run alone.
- A SECOND full check (check4) was started in the background on the tip with Docker on. Its real exit code is written to `<scratchpad>/check4.code` and the log to `check4.log`; the scratchpad can be wiped, so if those files are gone, run `bash scripts/check.sh` again (about 80 min, Docker must be running: `systemctl start docker --no-ask-password`; capture the exit code in a file; afterwards `git restore docs/screenshots`).
- If check passes: secrets + forbidden-files scan (ccc.txt, docs/DEVELOPER_OVERVIEW_AR.md, docs/INDEPENDENT_REVIEW_AR.md, .nexus-recovery, .env, databases, ~/.nexus-trial, personal email/name) -> fast-forward merge into main -> push to `nexus main` -> checkpoint bundle + SHA-256. Add files by explicit path only.
- Then Phase 4 (live trials): owner prepares manager + 2 worker profiles (sign in, Tampermonkey, pairing) and says "تم"; take a real Arena planner page sample for the path guard; contracts trial with manager + 2; then 4 workers; fake .env check; log in docs/LIVE_RUNS_AR.md. Verify the busy-page retry live. Remove `scripts/seed_trial_mission.py` afterwards.
- Known gaps: the schedule preview does not count live ready profiles (only the readiness check at approval); emergency API/Ollama fallback only covered by existing provider tests.
- This is a good point to start a new session.
