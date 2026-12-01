# Technical Decisions

Format: context → options → decision → consequences. Decisions fixed by SPEC §4 are not repeated here unless they need detail.

## TD-001 Package managers
- **Context:** pnpm is not installed; npm 10 and uv are installed.
- **Decision:** npm workspaces for JS/TS; uv for Python (one `pyproject.toml` per Python app, with a uv workspace at the root).
- **Consequences:** no extra global tool is needed. Lockfiles: `package-lock.json` and `uv.lock`.

## TD-002 Bridge pairing and credentials (hardening AATM)
- **Context:** AATM embeds a long-lived per-profile token inside the generated userscript (`backend/app/browser/arena_connector.py`, `build_userscript`).
  Anyone who receives the script file gets the credential.
- **Options:** (a) keep the embedded token; (b) pairing code → device credential.
- **Decision:** (b). The userscript ships with **no secret**. The bridge shows a 6–8 character one-time code (5 min TTL, single use, attempt-limited).
  The userscript exchanges it for a random device credential, which is stored hashed (SHA-256) on the bridge and kept in Tampermonkey storage (`GM_setValue`) on the page side.
  Each WebSocket session gets a short-lived session token (e.g. 10 min) that is renewed over heartbeat. Revocation deletes the hash and closes the socket immediately.
- **Consequences:** the userscript needs `@grant GM_setValue/GM_getValue` (documented in PERMISSIONS.md). This is a larger grant than AATM's `@grant none`, justified so that no secret is stored in page-visible localStorage.

## TD-003 Close codes
- **Decision:** a distinct code per reason (extends AATM's 4400/4401/4404/4409/4410):
  4400 bad hello/schema, 4404 not registered yet, 4401 bad credential, 4403 origin refused, 4426 script too old, 4410 revoked, 4409 replaced by a newer tab.
  The final list goes in `docs/PROTOCOL.md` in Phase 1.

## TD-004 Adapters as data
- **Decision:** `integrations/userscript/adapters/<provider>.yaml`, validated by a JSON Schema in `packages/contracts/adapter.schema.json`
  (with ajv in the userscript and jsonschema in the bridge). The bridge serves the active adapter in `config`, as AATM already does with `dom`/`stop_selectors`.
  Only `mock` and `generic` are enabled. Real providers are scaffolded disabled with `not_verified` capabilities.

## TD-005 Completion detection
- **Decision:** reuse AATM's proven rule as a configurable adapter field: generating indicator absent **and** text stable for `stable_ms`
  (default 1000), with a hard `timeout_ms`. Agent mode uses an idle double-check (`idle_ms`, default 5000) and a tool-limit settle period, as in AATM `computeState`.

## TD-006 LangGraph checkpointer and the database driver
- **Context:** the LangGraph checkpointers manage their own tables (`checkpoints`, `writes` on SQLite; `checkpoint_*` on Postgres) through
  aiosqlite / **psycopg 3**, not SQLAlchemy.
- **Decision:** use the same database file or database for both. On PostgreSQL, SQLAlchemy uses the `postgresql+psycopg` (async) dialect, so only one driver is needed (not asyncpg).
  Alembic's `include_object` excludes the LangGraph tables. Their schema is created by the checkpointer's `setup()`, which is called at worker startup.
- **Consequences:** "no second hidden state store" holds: everything lives in one database. Nodes that call `interrupt()` must be idempotent before the interrupt, because they re-run on resume.

## TD-007 Approval policy model
- **Decision:** follow the OpenHands `ConfirmationPolicyBase` shape (`always | never | risky(threshold)`). Risk comes from the **tool's declared metadata**
  in the Tool Registry, not from the model's self-report. A rejection becomes an `approval.rejected` event and an observation for the runtime.

## TD-008 Workforce recovery
- **Decision (Phase 3):** use explicit strategies like CAMEL's `RecoveryStrategy` (retry, replan, reassign), applied deterministically
  (retry up to N, then replan once, then escalate to the owner), with a pending-task cap similar to CAMEL's `MAX_PENDING_TASKS_LIMIT`.
  Plan validation reproduces the AATM semantics (unknown, self or cyclic dependencies; shared-contract warning; ambiguity question) in fresh code, because AATM has no license.

## TD-009 Live view technique (decided in Phase 1)
- **Decision:** a managed Chrome profile started by the bridge with `--remote-debugging-port` on 127.0.0.1. The bridge streams `Page.startScreencast` frames and relays the **owner's** input with `Input.dispatch*`. The tab is found by a `data-nexus-tab` attribute the userscript sets. Fallback when the tab is not in the managed browser: the app says so and `POST /tabs/{id}/focus` flashes the tab title ("attention").
- **Why not a companion extension:** a second extension to install, review and keep in step with the userscript, for the same result.
- **Verified:** e2e `takeover.spec.ts` (frames, owner click through the picture, Resume) with real Chromium.
- **Limitations:** needs Chrome/Chromium; the debugging port is reachable by local processes (documented in `security/SECURITY.md`); screencast is JPEG at about the page's viewport size; IME and drag-and-drop are not relayed.

## TD-010 TypeScript version (result)
- npm latest is TypeScript 7.x, but `typescript-eslint` 8.74 supports TypeScript below 6.1 only. **Pinned `typescript@6.0.3`** across the workspace. Revisit when typescript-eslint adds support.

## TD-011 Graph layout
- **Decision:** `@dagrejs/dagre` (MIT). `elkjs` is EPL-2.0/GPL-3.0+, so it is not adopted unless a strong need appears.

## TD-012 AATM code reuse
- **Context:** `oldman-088/AATM` has no LICENSE file.
- **Decision:** no AATM code is copied (SPEC §3.4). NEXUS re-implements its ideas. If the owner adds a permissive license to AATM, record it and reconsider.

## TD-013 Bridge API types in the web app
- **Decision:** the web app validates every bridge response and event with Zod at runtime (`features/bridge/api/schemas.ts`); no OpenAPI client generation for the bridge. Client generation applies to the Phase 2 backend.
- **Why:** the bridge API is small and local; runtime validation also protects against a mismatched bridge version.

## TD-014 Wizard order
- **Decision:** choose provider and open its tab → pair → select tab. The pairing code is typed into a panel inside the provider tab, so the tab must exist before pairing.

## TD-015 Bridge token in the web app
- **Decision:** Electron's preload passes the token (read from `~/.nexus/bridge/api-token` by the main process). In a normal browser the owner pastes it once (`npm run bridge:token`); it is kept in `sessionStorage` only.

## TD-016 Extra error codes
- `PROVIDER_ERROR`, `COMMAND_FAILED`, `CANCELLED`, `TAB_DISCONNECTED` extend the specification's list (documented in `PROTOCOL.md`).

## TD-017 Userscript validators and storage
- Validators are generated with Ajv standalone (no `eval`, works under strict CSP; the generated `require` is replaced by an inline function and the build fails if any remains).
- Credentials live in `GM_*` storage (unreadable by the page); the tab key and in-flight request id live in `sessionStorage` (not secret). Without `GM_*` the credential is memory-only.

## TD-018 Served userscript
- The bridge serves `/userscript/nexus.user.js`; `@match` lines are generated from usable adapters and the bridge URL is substituted at serve time.

## TD-019 Time and interruption semantics
- The request timeout clock pauses while a tab is blocked on a human. A disconnect or reload during a request marks it `uncertain` and it is never resent.

## TD-020 Self-hosted Monaco with a curated feature set
- **Decision:** the YAML editor loads Monaco from the app bundle (no CDN), lazily, with only the YAML language and the find/replace, clipboard, comment, bracket, folding, multi-cursor and line-operation features (not every language). Escape inside the editor does not close the dialog.

## TD-021 Bounded shutdown
- uvicorn runs with `timeout_graceful_shutdown=2` so open sockets cannot delay a stop. Found by an e2e teardown timeout.

## TD-022 Events: outbox, cursor and live-only streams (Phase 2)
- A global integer `events.id` is the replay cursor; `sequence` is per run. Publishing happens in a SQLAlchemy `after_commit` hook that reads the bus from the session, so two app instances never cross-publish and a rollback drops queued events.
- `agent.stream` chunks are validated and published without being stored. A fresh page subscribes with `after: -1` ("from now") because it loads its state over REST.
- A slow subscriber's queue overflows into a `resync` message instead of blocking the server.

## TD-023 Accounts and sessions
- argon2id (argon2-cffi defaults, rehash on login). Sessions are opaque random tokens stored only as SHA-256 hashes: access 15 min, refresh 30 days, **rotated on every use**; reusing a refresh token revokes that session. Login throttling is per email and per app instance.
- The web app keeps the refresh token in `localStorage` and the access token in `sessionStorage` (it must survive reloads and desktop restarts). Risk: script injection would expose it; mitigated by DOMPurify, no `dangerouslySetInnerHTML` outside one component, and the Electron CSP. Two tabs refreshing at once can invalidate each other (single-flight only inside one tab).

## TD-024 Agent versions
- `agent_versions.spec` is the full configuration snapshot (JSON). A save with an identical canonical JSON creates no version. Enabling or disabling an agent is not a configuration change.
- The model options field is named `model_settings` (`model_config` is reserved by Pydantic).

## TD-025 Text action protocol
- For connections without native tool calling (every browser session) the runtime uses `ACTION: {"tool":…,"input":…}` or `FINAL: …` on the first line, parsed strictly, with at most 2 repair requests and then `PROTOCOL_ERROR`. Only a `FINAL:` answer is streamed to the UI. With native tool calling (owner-verified), the normal tool-call path is used. An agent without tools gets plain chat with no protocol.
- The mock provider imitates a model that follows this protocol (a test fixture, not a model).

## TD-026 Run recovery and time accounting
- On start, `running` and `waiting_approval` runs become `paused` (`worker_restart`) and `queued` runs are re-enqueued: nothing is lost and nothing is sent twice. A pending approval stays pending and is not requested again after resume.
- Time spent waiting for a person (approval, a verification on the provider page) is not counted against the run's time limit.
- A resend after an uncertain submission uses a new idempotency key (`run:step:attempt`).

## TD-027 Honest capabilities
- Browser sessions: native tool calling `unsupported`, usage reporting `unsupported`, concurrency 1. Ollama/OpenAI-compatible report native tools `supported` only when the owner says they verified it, otherwise `not_verified`; usage is reported only when the provider returns it.

## TD-028 Secrets and settings
- API keys are encrypted with Fernet; the key lives in `secret.key` (mode 0600) beside the database. Organization settings are a JSON column; `api_connections_enabled` defaults to off.

## TD-029 Backend ↔ bridge link and test layout
- The backend talks to the bridge over loopback HTTP with the bridge's bearer token (file `api-token`) and consumes its SSE stream; a request is cancelled on the bridge if the consumer stops. The stored connection holds the bridge `tab_id`.
- Tests: a migrated SQLite template is copied per test; `--import-mode=importlib`; the backend test package is `backend_tests` (a second `tests` package collides with the bridge's). `check.sh` runs the migration cycle on SQLite and PostgreSQL 16 (Docker) and keeps mypy strict on the whole backend.

## TD-030 Software team without a sandbox: NEXUS-owned git, workers never get a shell (Phase 3)
- The spec lets a worker use "agent mode or the sandbox (Phase 5)". Neither exists for this loop yet, so a worker's model **returns file contents as JSON** and NEXUS writes them: a repository per mission under `~/.nexus/backend/repos/<mission>`, one **worktree and branch per task attempt**, a commit, a pull request row, a review, and a merge into the protected `main`.
- Only a fixed set of git commands is run (argument lists, no shell), with hooks and global/system configuration disabled, no network, a private `HOME`, relative paths validated (no absolute paths, `..`, `.git*`), at most 20 files / 100 KB each / 400 KB total. Test: a pre-commit hook in the repository never runs.
- Consequence: nothing a model produces is executed in Phase 3. Running code, tests and a real terminal arrive with the Phase 5 sandbox; agent-mode commands on a provider site (keep working, create PR) are not used by this runtime.

## TD-031 A mission is a run of the `software_team` runtime
- Creating a mission creates a `runs` row (the manager's agent and version) and every mission event carries that `run_id`, the worker's `agent_id` and the task's `task_id`, with `source_runtime = "software_team"`. The run timeline, approvals inbox, replay and audit therefore work for missions without new machinery.
- The engine is **database-driven**: mission and task rows are the state, so a restart only pauses the mission (`worker_restart`), resets running tasks to pending, expires approvals nobody can answer, and a resume re-reads the state. A merge that was already done is never repeated (tested).

## TD-032 Workforce engine policies
- **Plan:** one JSON call to the manager; validated (ids, titles, roles that a worker really has, unknown or self dependencies, Kahn cycle check, at most 20 tasks); an invalid plan is sent back once with the reasons, then the mission fails with `PLAN_INVALID`. A `clarification` answer parks the mission until the owner answers. Frontend and backend tasks without a shared-contract task or a dependency between the sides produce a `missing_shared_contract` **warning** (shown, not blocking).
- **Approval:** a plan, including a replan, needs the owner unless `auto_approve_plan`. A **merge into `main` always needs an approval**, even with auto-approve.
- **Scheduling:** tasks whose dependencies are done run concurrently up to `min(max_concurrency, max_workers, workers)`; `sequential` forces 1; `selector` asks the manager to pick the worker (falls back to the rule); otherwise role/capability match with least load. Merges are serialized behind one lock.
- **Failure:** each task gets `1 + max_retries` attempts; the next attempt starts from the latest `main` (so a merge conflict is redone, not "resolved" by guessing). When attempts run out, new work stops, running tasks finish, and the manager is asked for replacement tasks (new ids; dependents are rewired to them) up to `max_replans`; after that the mission fails with the reason. The owner can retry or reassign a failed task by hand.
- **Review:** the reviewer's answer must be a JSON verdict; if not parsable it is retried once with a strict-JSON prompt; if still not parsable the owner decides (never a silent default). A request for changes sends the feedback to the next attempt and consumes the retry budget.
- **Caps:** workers 8, concurrency 8, retries 5, replans 3, time 4 h; the time limit does not run while waiting for the owner.
- **Known limit:** a replan starts when running tasks have finished, and those may be waiting for a merge approval, so the owner must answer pending approvals for it to proceed (the Command Bridge console shows both).

## TD-033 Message bus authorization
- `agent_messages` (direct, topic, broadcast) with a correlation id (the mission id by default). Agents may only message agents they share a team with; topics are `mission:<id>` and only that mission's team (or the owner side with `missions:write`) can post; broadcasts need a mission. Reading needs `runs:read` and every filter id must belong to the organization. `message.sent` is an **extension** beyond the spec's event list (listed in `docs/EVENTS.md`).
- Owner directives posted to the mission topic are added to the next worker prompts ("Owner directives").

## TD-034 Emergency stop and per-agent stop
- The global stop is an organization setting plus an event: it cancels live missions' tasks and chat runs at once, blocks new missions and runs (HTTP 423), and **clearing it never restarts anything** (the owner resumes). It needs `system:emergency_stop` (admin, owner). A per-agent stop cancels what one agent is doing; its task returns to the pool and that agent is excluded from it (a stop does not use up the retry budget).

## TD-035 Demo model (custom connection)
- `kind: custom` with `engine: demo` is a deterministic scripted stand-in (no AI) that follows the role prompts and can misbehave on purpose through markers in the objective or task title (`[fail-once]`, `[fail-always]`, `[conflict]`, `[request-changes]`, `[bad-verdict]`, `[ambiguous]`). It exists so a full team and real parallelism can be shown and tested without several browser tabs; the UI always labels it as a demo. Its capabilities are honest (no tools, no usage numbers, no agent mode).

## TD-036 Graph screens
- `@xyflow/react` for canvases and `@dagrejs/dagre` for layout (TD-011), top-to-bottom so the layout reads the same in RTL and LTR; canvases are LTR islands; colours come from tokens through xyflow's CSS variables. The two graph screens are lazy-loaded. PNG export uses `html-to-image`; **PDF export is not implemented**.
- The Command Bridge uses a self-hosted display face (Orbitron, OFL) for that screen only, SVG robots whose state is also written as text, animation only when motion is allowed and the page is visible, and a station list on narrow screens.


## TD-037 Workflow graphs on LangGraph (Phase 4)
- A definition is a **DAG**. Every node runs exactly once after all its predecessors; a node whose incoming connections are all inactive is **skipped** and passes that on. Conditions and approvals therefore need no LangGraph conditional edges and a join after a branch cannot deadlock. Loops would need a different model and are not built.
- Sub-workflows are **inlined** at run start (pinned published versions, at most 3 levels), so one checkpoint history and one timeline cover the whole run.
- Checkpoints: `AsyncSqliteSaver` / `AsyncPostgresSaver` on the platform database; LangGraph creates its own tables with `setup()` (outside Alembic). The `runs` and `events` tables stay authoritative for what the owner sees.
- An approval is a database row plus `interrupt()`. A waiting run survives a restart. A run executing during a restart is paused; resume re-executes only unfinished nodes. A model prompt keeps its idempotency key across a crash; after an uncertain delivery the run pauses and a resume (the owner's confirmation) uses a new key.
- A node executing during a crash is executed again on resume. For tool nodes this repeats an HTTP GET or a calculation (the built-in tools have no side effects); side-effecting tools will need their own idempotency.

## TD-038 Workflow runs are platform runs
- `runs.agent_id` and `agent_version_id` became nullable; `workflow_runs` holds the immutable definition snapshot, the expanded graph, pinned agent versions and per-node state. Events use `source_runtime = "langgraph"` and the new `workflow.node.*` types.
- **Migrations run with SQLite foreign keys off**: rebuilding `runs` with enforcement on would cascade-delete approvals. `test_migrations.py` checks that rows survive upgrade and downgrade. Downgrading removes workflow runs.
- The Agent node makes one model turn with the agent's pinned instructions; it does not run the agent's tool loop. Tools are explicit Tool nodes behind the Tool Gateway.

## TD-039 Studio forms
- Node config schemas live in `workflow.schema.json` (`x-node-types`); forms are generated from them. Ajv validators are **precompiled** (`scripts/gen-workflow-validators.mjs`) because the desktop CSP forbids `eval`. Graph-level and data-dependent checks come from the server (`/workflows/validate`).

## TD-040 Sandbox: a disposable container per run, files copied out (Phase 5)
- `/workspace` and `/tmp` are size-limited **tmpfs** mounts, so the disk limit is enforced by the kernel and there is **no host mount at all** (stricter than the spec's per-workspace volume). Root file system read-only, `--network none`, all capabilities dropped, `no-new-privileges`, non-root user, memory (no swap), CPU, process and open-file limits, per-command time and output limits.
- PID 1 is a waiting shell. After every command all other processes are killed, then the files are streamed out as a tar and unpacked into the host copy, keeping **regular files and folders only** (links, devices, escaping paths dropped; count and size bounded). If that fails, the container is destroyed and the previous copy is kept.
- **Git runs only inside the sandbox.** A repository from a sandbox can carry hostile configuration; the host never runs git on it. The UI shows status, commits and diffs collected inside.
- The container is removed when the run completes, fails, is cancelled or pauses, and on shutdown; leftovers of the same installation are removed at startup. At most 4 containers; idle ones are recreated on demand.
- The image (`python:3.12-slim` + git) is built on first use (needs the network once; about two minutes here) and tagged by the Dockerfile's hash. The base tag is not pinned by digest.
- Sandbox tools do not require approval by default; an agent's `approval_tools` or a node's `require_approval` can demand it.

## TD-041 Vectors without a vector extension (Phase 6)
- The spec names sqlite-vec and pgvector. This version stores embeddings as JSON and compares them in Python, so the same code runs on both databases without installing database extensions. Searches are capped (5,000 memories, 20,000 chunks) and will not scale beyond that. Moving to the extensions stays open work.
- The default embedder is built-in and **lexical** (hashed words and trigrams, with Arabic/Persian letter folding), because no embedding model is available out of the box. The UI says so. A local Ollama model can be selected; vectors are tagged with their embedder and never compared across embedders.

## TD-042 MCP
- Official `mcp` SDK 2.3.0. HTTP servers are contacted from the backend (owner/admin configures the URL). A stdio server is a Python program run with the sandbox restrictions (no network, no mounts) and `docker run -i`; the sandbox image therefore includes the `mcp` package.
- MCP tools are per organization, appear in the registry as `mcp__<server>__<tool>` and **always require approval**.

## TD-043 Scheduler
- A one-second in-process loop over database state. A due schedule is claimed with a conditional update; attempts are rows, so retries and outcomes survive restarts. A run starts with the permissions of the schedule's creator. Occurrences missed while the application was off fire once.

## TD-044 AutoGen as the first optional adapter (Phase 7)
- Chosen for its small dependency set (autogen-agentchat/core 0.7.5, MIT code) and a model-client interface that can be implemented without credentials. It runs in its own virtual environment as a child process; every model call returns to NEXUS over JSON lines, so connections, limits, events and guardrails stay in the platform.
- Declared unsupported: tools, pause, resume, checkpoints. The AutoGen project is in maintenance mode; treat the adapter as optional.

## TD-045 Hardening choices
- Rate limit: in-memory sliding window per session token hash (or address); health is exempt.
- Backup: SQLite online backup plus key, repositories and sandbox files; restore refuses a non-empty folder.
- Compose uses **host networking** so the loopback-only rule holds inside containers; the sandbox is unavailable there on purpose (no Docker socket).

## TD-046 Open parallelism, chosen by the manager (owner's request, 2026-12-01)
- The low parallelism limits were raised to machine safety ceilings in `app/core/capacity.py`: 64 parallel mission workers (`NEXUS_MAX_PARALLEL`), 64 concurrent agent runs (`NEXUS_CHAT_WORKERS`), 16 sandboxes (`NEXUS_MAX_SANDBOXES`).
- The manager may set `parallel` in its plan; the engine uses it, bounded by the team's limits and worker count. Without it every worker may be used.
- Ceilings remain because the specification requires hard limits on autonomous loops (section 3.2). One request per browser tab, approvals and step/time limits are unchanged.
