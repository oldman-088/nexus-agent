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
| Connections: browser session, Ollama, OpenAI-compatible (off by default, key encrypted) | Complete (Ollama/API tested against fakes) | `apps/backend/app/connections/` | `test_connections.py` (25, incl. bridge stream, cancel, hints) | **Not tested against a real Ollama** (installed here, not running, no model) or a real API endpoint |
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
| Workflows + Studio | Not started | — | — | Phase 4 |
| Sandbox + Agent Workspace | Not started | — | — | Phase 5 (Docker is available) |
| Memory, knowledge, MCP, schedules, observability | Not started | — | — | Phase 6 |
| Optional adapters, hardening, packaging | Not started | — | — | Phase 7 |
