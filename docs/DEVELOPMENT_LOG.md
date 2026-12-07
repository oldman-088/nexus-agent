# Development Log

## Session 1 — 2026-11-26 — Phase 0 (bounded setup research)

**Environment:** Ubuntu 24.04 (Linux 7.0.0-43), Python 3.12.3, Node v22.23.3, npm 10.9.9 (no pnpm), uv installed,
Docker 29.1.3 (usable without sudo), Docker Compose 2.40.3, Chrome and Firefox installed, network available (git, pip, npm all work).

**Work done:**
- The working directory was empty. I initialised a git repository and saved the specification as `docs/SPEC.md`.
- Shallow-cloned the 12 reference repositories plus `OpenHands/software-agent-sdk` into `research/repos/` (git-ignored). SHAs are in `ARCHITECTURE_RESEARCH.md`.
- Checked top-level and per-directory licenses. **AATM (`oldman-088/AATM`) has no LICENSE file, so its code must not be copied.**
- Verified the Phase 0 points for AATM, LangGraph, OpenHands and CAMEL, with file citations.
- Wrote ARCHITECTURE_RESEARCH, SOURCE_CODE_REUSE_AUDIT, DEPENDENCY_AUDIT, TECHNICAL_DECISIONS, SYSTEM_DESIGN and IMPLEMENTATION_STATUS.

**Decisions:** TD-001…TD-012 (npm + uv; pairing instead of embedded tokens; close codes; adapters as YAML; completion rule;
psycopg 3 for Postgres because of the LangGraph checkpointer; tool-declared risk for approvals; deterministic recovery; live-view spike; TS version check; dagre over elkjs; no AATM code copy).

**Reused code:** none. **New dependencies:** none installed (Phase 0 has no product code).

**Tests run:** none (Phase 0 has no product code). The DoD was checked manually: all documents exist, each repository claim cites a path, SHAs are recorded, and uninspected areas are listed.

**Known issues / open points:**
- AATM license: the owner may add one to allow reuse (TD-012).
- The OpenHands repository was restructured; the Appendix A GUI findings about it were not re-verified.
- TypeScript 7 and typescript-eslint compatibility must be checked in Phase 1 (TD-010).

**Next step:** Phase 1. Start with a spike on the live-view technique (TD-009), then the repository skeleton, `scripts/check.sh`, the mock provider and the bridge.

## Session 2 — 2026-11-26 — Phase 1 (foundation)

**Delivered:** local Browser Bridge, userscript with YAML adapters, mock provider, normalized responses, app shell (web + Electron) with ar/en/fa and
dark/light, Connection Manager with the 9-step wizard, Monaco adapter editor, Live Browser panel, command palette, `scripts/check.sh`, CI, docs.

**Verification (final run of `bash scripts/check.sh`, exit 0):** ruff lint + format, mypy strict, pytest (39), adapter schema check, ESLint with the custom
`no-physical-direction` / `no-hardcoded-color` rules, typecheck, vitest (userscript 38, web 11, desktop 5), builds, i18n parity (243 keys × 3 languages),
bridge startup + auth check, and **23 Playwright scenarios** against the mock provider: pair → stream (wizard and SSE), agent mode, layout change fixed by
editing YAML, session expired, rate limited, verification → takeover → Resume, bridge restart and reconnect, app offline/recovery, reload → `UNCERTAIN_SUBMISSION`
(never resent), duplicate idempotency key, one request at a time per tab, unauthorized origins/tokens/Host, device revocation, Electron shell, RTL/LTR screenshots
+ axe (ar dark/light, en, fa; wizard; live panel), keyboard (skip link, Ctrl+K, Escape).

**Bugs found by the end-to-end tests and fixed (not suppressed):**
1. Test-prompt component re-rendered in a loop (callback identity in an effect) → crashed the wizard. Fixed with a ref updated in an effect; added a route error screen.
2. A late HTTP reply ("queued") overwrote the WebSocket "running" status → status updates are now monotonic (unit-tested).
3. Escape inside the YAML editor closed the whole dialog and lost edits → the dialog ignores Escape from inside Monaco.
4. Monaco had no find/replace (only `editor.api` was loaded) → curated feature imports (TD-020).
5. Bridge did not exit on SIGTERM while sockets were open → `timeout_graceful_shutdown=2` (TD-021).
6. The editable install of `nexus_bridge` was missing from `.venv` after a sync → reinstalled with `uv sync --all-packages --reinstall-package nexus-bridge`.
Also fixed in the userscript during lint: unused initial assignments and an irregular-whitespace literal.

**Decisions:** TD-009 and TD-010 finalised; TD-013…TD-021 added (see `TECHNICAL_DECISIONS.md`).

**Reused code:** none. AATM has no license; no AATM code was copied (TD-012).
**Dependencies:** see "Installed in Phase 1" in `DEPENDENCY_AUDIT.md` (0 npm vulnerabilities; one MPL-2.0 dev-only package noted).

**Not done / partial / blocked (honest list):**
- **Manual Tampermonkey check: NOT done.** The automated tests inject the served script and shim `GM_*`; the real extension was not installed in this environment, so
  its sandbox, `@match` generation by a real manager and `GM_xmlhttpRequest` under `@connect` are unverified. Procedure for the owner: install Tampermonkey, open
  `http://127.0.0.1:4317/userscript/nexus.user.js`, install, open `http://127.0.0.1:4500/chat`, pair, send a prompt. Record the result here.
- No real provider was touched (by design). `generic.yaml` is a template with unverified capabilities.
- GitHub CI is written but has not run (no remote).
- The pytest run shows one third-party warning (Starlette's test client prefers `httpx2`); tests are unaffected.
- The Monaco chunk is large; it loads lazily only when an adapter is edited.
- Live view: IME and drag-and-drop are not relayed; frames are JPEG without audio.
- The Electron test uses `--no-sandbox` because the checkout's `chrome-sandbox` is not setuid-root.
- Rendering of provider HTML (DOMPurify) is not used yet: replies are shown as text; it is installed for Phase 2.

**Next step:** Phase 2 — backend (FastAPI + PostgreSQL), auth, agents and the ReAct runtime, tools, events and chat, using the bridge's normalized responses as the first
"browser session" provider.

## Session 3 — 2026-11-26 — Phase 2 (core platform, completes the MVP)

**Environment:** unchanged (Ubuntu 24.04, Python 3.12.3, Node 22.23.3, npm 10.9.9, uv, Docker 29 usable without sudo, network available). Ollama 0.x is installed on this machine but **not running and has no models**.

**Delivered:** `apps/backend` (FastAPI + SQLAlchemy 2 async + Alembic): owner account and sessions, organizations/roles/RBAC, 24 tables, event outbox + bus + replayable WebSocket,
three connection types, versioned agents, Tool Registry/Gateway, native ReAct runtime with a worker pool and restart recovery; the web app (first run/login, Command Center, Agents + version diff,
Chat with streaming and tool cards, Runs timeline, Approvals inbox, DB-backed Connection Manager, Settings); Electron supervises the backend too; the mock provider follows the text action protocol.

**Verification (`bash scripts/check.sh`):** ruff lint + format, mypy strict on all 65 backend + bridge files, pytest **143** (bridge 39 + backend 104), adapter schema, event types up to date, ESLint
(RTL + colour rules), typecheck, vitest (userscript 38, web 18, desktop 5), builds, i18n parity (566 keys × ar/en/fa), **migrations up / `down -1` / up on SQLite and on PostgreSQL 16 (Docker)**,
startup check (backend health, worker heartbeat, bridge reachable, both APIs refuse unauthenticated calls) and **27 Playwright tests**: the Phase 1 scenarios (now behind sign-in), the Electron shell with the backend, axe + RTL/LTR screenshots of
every Phase 2 page in Arabic and English, and the **MVP scenario in Arabic and in English**: first run → browser connection → agent → streamed chat → tool call → approval → result → history after reload → run timeline → agent version 2 with diff.

**Bugs found by tests and fixed (not suppressed):**
1. The "resumed" hint was skipped when the request was still queued after a person handled a verification (`browser.py`, found by `test_waiting_for_user_and_queue_hints`).
2. A login throttle stored in module state leaked between app instances/tests → moved onto the app container.
3. Test-prompt/approval update loops and a status race (Phase 1 carry-over) stayed fixed; new lint rule `react-hooks/rules-of-hooks` caught a hook called from a helper (`useSignedIn`).
4. Two `if True:` shims and a `join` trick I had written to get past lint were removed in favour of real fixes (dedent; a small exempt data file for avatar swatches).
5. A closure over an `except … as exc` variable (`tooling.py`) now captures the value explicitly.
6. `ruff format` had earlier rewritten code blocks inside `docs/SPEC.md`; `docs/` is excluded from ruff (spec restored verbatim in Phase 1) and this phase did not touch the spec.
7. Conversation titles in RTL showed a trailing "?" at the wrong end → `dir="auto"` on user-derived text.

**Decisions:** TD-022…TD-029 (events, sessions, versions, text protocol, recovery, honest capabilities, secrets, backend↔bridge link and test layout). **Reused code:** none (AATM remains uncopied, TD-012).
**Dependencies:** see "Added in Phase 2" in `DEPENDENCY_AUDIT.md`: psycopg is **LGPL-3.0** (unmodified package use); `npm audit` clean; **Python advisories were not scanned** (`pip-audit` not installed).

**Not done / partial / blocked (honest list):**
- **Real Ollama and a real OpenAI-compatible endpoint were not exercised.** Both are tested against in-process fakes (streaming, usage, tool calls, error mapping); on this machine the Ollama connection correctly reports *Unavailable*.
- **The manual Tampermonkey check from Phase 1 is still not done** (the e2e tests shim `GM_*`).
- **`docker compose up` is not provided**; `npm run desktop` (or the dev commands) is the run path. The Definition of Done allows either.
- Chat extras not built: Mermaid, math, code highlighting, attachments, artifacts drawer, projects, conversation outline, virtualized list; import of exported run files; per-agent traces beyond the run timeline.
- No invitation/user-management UI (roles are enforced; extra users are inserted directly in the database in tests).
- Approvals never expire; the in-process queue has no Redis backend yet; the agent `permissions` field is stored but not enforced; the runtime's `pause` is declared unsupported.
- Refresh token lives in `localStorage` (TD-023); two tabs refreshing together can invalidate each other.
- pytest shows one third-party warning (Starlette's test client prefers `httpx2`).
- The Monaco chunk is still ~3 MB (lazy).

**Next step:** Phase 3 — software team runtime, message bus, workforce and the Command Bridge screen, reusing the run/event/approval machinery and the agent `avatar_color`.

## Session 4 — 2026-11-26 / 2026-12-01 — Phase 3 (software team, message bus, workforce, Command Bridge)

**Environment:** Linux 7.0.0-43, Python 3.12.3, Node 22.23.3, uv 0.5.9, Docker 29.1.3. The Phase 3 session of 2026-11-26 stopped before the final gate and commit; the work was kept in a git stash and restored on 2026-12-01 onto branch `phase3` (from `512a0c6`). The project folder had been renamed, so `.venv` was rebuilt with `uv sync --all-packages --reinstall`.

**Delivered:** teams, persisted message bus, workforce engine, software-team loop over a NEXUS-owned git repository, emergency and per-agent stop, demo model, migration 0002, and the Teams, Missions, Command Bridge, Pull requests, Agent Flow and Org map screens in ar/en/fa.

**Verification (`bash scripts/check.sh`):** final run on 2026-12-01 passed all 15 steps: ruff, mypy strict (79 files), pytest **220**, adapter schema, event types, ESLint, typecheck, vitest (web 23, desktop 5, userscript 38), builds, i18n parity (816 keys × ar/en/fa), migrations on SQLite and PostgreSQL 16, startup check, **34** Playwright tests.
The first run on 2026-12-01 passed all tests but failed ruff lint, ruff format and ESLint (two long lines, one unformatted test file, two unused declarations in e2e tests). These were fixed and the whole gate was run again.

**Known issue, open: intermittent pytest hang.** On the second gate run pytest stopped making progress after 189 passed tests and was interrupted by hand. The interrupt output showed a pending task in SQLAlchemy's aiosqlite `_terminate_graceful_close`; the hung test was not identified and the cause is **not established**. It did not recur in 8 runs of `test_team_api.py`, 3 full pytest runs and the final gate. Nothing was changed to fix it. If it recurs, run `PYTEST_ADDOPTS="-v -o faulthandler_timeout=90" bash scripts/check.sh` to get the test name and a traceback.

**Decisions:** TD-030…TD-036. **Reused code:** none. **Dependencies:** see "Added in Phase 3" in `DEPENDENCY_AUDIT.md`.

**Not done / partial (honest list):**
- The Definition of Done was verified with the scripted **demo model** (a `custom` connection, no AI) and test fakes. No real model or provider was exercised.
- Nothing a model produces is executed; code is not run or tested (arrives with the Phase 5 sandbox). Agent-mode commands are not used by the team runtime.
- Command Bridge: "Open live browser" links to Connections, "Replace" links to the task board, "Open workspace" is a `vscode://` link.
- Agent Flow: no PDF export.
- Earlier open items remain: manual Tampermonkey check, real Ollama/API check, chat extras, `docker compose up`.
- CI has not run on GitHub.

**Next step:** Phase 4 — workflow engine and visual studio.

## Session 5 — 2026-12-01 — Phase 4 (workflow engine and Studio)

**Environment:** Linux 7.0.0-43, Python 3.12.3, Node 22.23.3, npm 10.9.9, uv 0.5.9, Docker 29.1.3, network available. Branch `phase4` (from `phase3`).

**Delivered:** workflow schema and templates in `packages/contracts`, migration 0003, validation and immutable versions, LangGraph execution with SQLite/PostgreSQL checkpoints, 11 node types, approvals, restart recovery, cancel and emergency stop, API, and the Workflows list and Studio screens in ar/en/fa.

**Verification (`bash scripts/check.sh`, 2026-12-01):** all 16 steps passed: ruff, mypy strict (86 files), pytest **243**, adapter schema, event types, workflow validators, ESLint, typecheck, vitest (web 29, desktop 5, userscript 38), builds, i18n parity (954 keys × ar/en/fa), migrations and checkpointer on SQLite and PostgreSQL 16, startup check, **38** Playwright tests. The Definition of Done is covered by `workflows.spec.ts` in English and Arabic: build in the Studio → publish → run → approval pause → backend restart → approve → completed → timeline shows each node. In the single-process desktop setup, backend restart and worker restart are the same restart.

**Found by tests and fixed:** the minimap covered nodes; the export menu stretched across the toolbar; open screens learned late that a run was waiting for approval.

**Data safety:** migration 0003 rebuilds `runs`; foreign keys are now off during migrations so approvals are not cascade-deleted (`test_migrations.py`).

**Decisions:** TD-037…TD-039. **Reused code:** none. **Dependencies:** see "Added in Phase 4" in `DEPENDENCY_AUDIT.md`.

**Not done / partial (honest list):**
- Second set of node types (Loop, Memory, Knowledge Retrieval, Python, Shell, Browser, File): not started.
- Agent nodes make one model turn and do not use the agent's tools. Tested with fake and demo models only; Agent and Team nodes have no browser test.
- Cancelling a workflow does **not** cancel a mission its Team node already started (the emergency stop does stop missions).
- The Approvals page shows no agent name for workflow approvals.
- The Studio does not edit teams or agents on the canvas (spec 8.3-E "Team Builder").
- `npm audit` reports one critical advisory in a development-only package (`cross-spawn`, via ESLint); not fixed.
- The intermittent pytest hang noted in session 4 did not recur here and is still unexplained.
- Earlier open items remain (real Tampermonkey, real Ollama/API, chat extras, `docker compose up`, CI never run on GitHub).

**Next step:** Phase 5 — sandboxed execution and the Agent Workspace.

## Session 6 — 2026-12-01 — Phase 5 (sandbox and Agent Workspace)

**Environment:** unchanged; Docker 29.1.3 with cgroup v2, seccomp and AppArmor. Branch `phase5` (from `phase4`).

**Delivered:** Docker sandbox, eight sandbox tools, artifacts, workspace API, migration 0004, Python and Shell workflow nodes, Agent Workspace screens in ar/en/fa, a scripted `[sandbox]` behaviour in the demo model.

**Verification (`bash scripts/check.sh`):** the full run on 2026-12-01 passed 15 of 16 steps (ruff, mypy, sandbox image, adapter schema, event types, workflow validators, ESLint, typecheck, unit tests, build, i18n, migrations and checkpointer on SQLite and PostgreSQL 16, startup, **40** Playwright tests). The pytest step failed on one outdated assertion (the tool registry list did not include the new sandbox tools). The test was updated and `uv run pytest` was run again: **262 passed**; ruff and mypy were re-run and pass. Only that test file changed, so the other steps were not repeated. No sandbox containers were left behind.

**Found by tests and fixed:** "kill everything" between commands also stopped the container (the keeper process is now PID 1); a shared e2e helper failed when a second status element appeared in the header.

**Decisions:** TD-040. **Reused code:** none. **Dependencies:** see "Added in Phase 5".

**Not done / partial (honest list):** network allow-list; secret broker; headless Playwright tool; Browser tab in the workspace; git pull/push/open PR (no remote); the software-team runtime still does not execute code; the Definition of Done was verified with the scripted demo model, not a real AI; no vulnerability scan of the image; earlier open items remain.

**Next step:** Phase 6 — memory, knowledge, MCP, schedules and observability.

## Session 7 — 2026-12-01 — Phase 6 (memory, knowledge, MCP, schedules, observability)

**Environment:** unchanged. Branch `phase6` (from `phase5`).

**Delivered:** scoped memory, knowledge bases, MCP (HTTP and sandboxed stdio) with playground, scheduler with calendar and notifications, metrics, audit viewer, guardrail and summarization middleware, Knowledge and Memory workflow nodes, migration 0005, screens in ar/en/fa.

**Verification (`bash scripts/check.sh`):** all 17 steps passed on 2026-12-01 in one run: ruff, mypy strict (108 files), sandbox image, pytest **279**, adapter schema, event types, workflow validators, ESLint, typecheck, vitest (web 32, desktop 5, userscript 38), builds, i18n parity (1201 keys × ar/en/fa), migrations and checkpointer on SQLite and PostgreSQL 16, startup check, **41** Playwright tests.

**Decisions:** TD-041…TD-043. **Reused code:** none. **Dependencies:** see "Added in Phase 6".

**Not done / partial:** sqlite-vec/pgvector (TD-041); PDF/Office documents; real embedding model untested; MCP HTTP authentication; schedules for missions; per-agent traces, log table and run import (spec 8.3-G); Knowledge/Memory nodes without dedicated tests; kanban/org-map items were delivered earlier; earlier open items remain.

**Next step:** Phase 7 — optional adapters, hardening and packaging.

## Session 8 — 2026-12-01 — Phase 7 (optional adapter, hardening, packaging)

**Environment:** unchanged; Docker Compose 2.40.3. Branch `phase7` (from `phase6`).

**Delivered:** AutoGen adapter in an isolated environment, rate limit, backup/restore, two hot-query indexes (migration 0006), compose profile, optional OpenTelemetry export, first-run tour, security review checklist. Fixed two earlier items: cancelling a workflow now cancels its Team node's mission, and workflow approvals show a name. Updated `cross-spawn` to clear the npm advisory.

**Verification (`bash scripts/check.sh`):** all 17 steps passed on 2026-12-01 in one run, with the AutoGen adapter installed: ruff, mypy strict (113 files), sandbox image, pytest **293**, adapter schema, event types, workflow validators, ESLint, typecheck, vitest (web 32, desktop 5, userscript 38), builds, i18n parity (1222 keys × ar/en/fa), migrations and checkpointer on SQLite and PostgreSQL 16, startup check, **43** Playwright tests.

**Compose (manual):** the first image build failed on a PyPI download timeout inside the container; `UV_HTTP_TIMEOUT=180` was added and the build succeeded. `up --wait` gave healthy services, web 200, unauthenticated API 401, API calls on PostgreSQL, ports on 127.0.0.1 only; then removed. A workflow started in that smoke test was checked too early by the script, so workflows were verified separately against PostgreSQL 16: parallel/merge, approval and condition templates all completed.

**Scans:** `npm audit` 0; `pip-audit` (locked packages and adapter environment) no known vulnerabilities; container images not scanned.

**Decisions:** TD-044, TD-045. **Reused code:** none.

**Not done:** CrewAI/Agno/CAMEL adapters; signed installers and auto-update (blocked); voice input; load testing; independent security review; earlier open items listed in `IMPLEMENTATION_STATUS.md`.

**Next step:** none planned by the specification. Suggested: try a real model (Ollama) and real Tampermonkey, then close the open items.

## Open issue: full backend test run stalls (2026-12-02)

`uv run python -m pytest apps/backend/backend_tests` (one process) stalled twice at
`test_hardening.py::test_autogen_runs_a_writer_and_a_critic_through_the_nexus_connection`, reached after `test_failover.py`; the first
run was killed after about an hour. The same test passes alone (about 9 s), and every one of the 23 test files passes when run on its own
(297 tests, no failures). Not reproduced on a clean checkout (the AutoGen test was skipped there), so it is **not known** whether it
predates the role-template changes, and the full suite must not be called clean until this is explained or fixed.
To bisect: run the files before it in order (`test_failover.py`, `test_hardening.py`) together, then add earlier files.

## 2026-12-07 — autonomous team operation

- Restart: missions interrupted by a restart now continue by themselves (`NEXUS_AUTO_RESUME=0` restores the old
  "pause and wait for the owner"). `WorkerPool.recover` no longer pauses mission runs (the workforce engine owns them).
- `WorkforceEngine._reconcile` runs when a mission engine starts: a task whose branch is already in `main` (process died
  after the merge) is completed instead of redone; an abandoned open PR is closed as `interrupted`.
- Stall watchdog: `limits.stall_s` (default 600 s). A running task with no model output for that long is cancelled
  (`task.failed`, code `STALLED`) and given out again; the attempt counts against the retry budget.
- Message bus: `status` (sent/delivered/acked), `dedup_key` (a retried send creates one message), `GET /messages/inbox`,
  `POST /messages/{id}/ack`. The engine sends one assignment per attempt (acked when the attempt ends) and the worker
  reports DONE/FAILED to the manager.
- Tests: `test_autonomy.py` (5), `test_restart.py` updated; real-process kill -9 check run 6/6.
- Known: `test_team_api.py` once hung for 25 min when 8 pytest processes ran together; it passes alone (see open test hang).
