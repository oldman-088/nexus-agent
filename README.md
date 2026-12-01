# NEXUS AGENT OS

A local-first, multi-agent workspace. **Phase 7** adds an optional AutoGen runtime, rate limiting, backup/restore, a compose profile, optional OpenTelemetry and a first-run tour (signed installers are not provided). **Phase 6** adds scoped **memory**, **knowledge bases** with citations, **MCP** servers, **schedules**, observability and an audit viewer. **Phase 5** adds an isolated **sandbox** (Docker) where agents run code, and the **Agent Workspace** to see their terminal, files, changes and results. **Phase 4** adds **workflows**: build a process as a graph in the Studio, publish versions, and run it with approvals that survive restarts. **Phase 3** (this repository state) adds software **teams**: a manager plans a mission as a task graph, workers build in parallel on their own git branches, a reviewer checks every pull request, and nothing is merged until you approve it, all watched live on the **Command Bridge**. **Phase 2** completed the MVP: you create an owner account, connect a model
(a browser tab you are signed in to, a local Ollama model, or an opt-in OpenAI-compatible API), create **versioned agents**, **chat with them with streaming**,
let them use **safe tools behind your approval**, and see every run in a **timeline that survives a restart**. Underneath it is the Phase 1 Local Browser Bridge,
userscript and live-browser takeover. Software teams, workflows, the sandbox and memory arrive in later phases (see `docs/IMPLEMENTATION_STATUS.md`).

> The full specification is in `docs/SPEC.md`. The design is in `docs/SYSTEM_DESIGN.md`.

## What works today

- **First run:** create the owner account on this computer (email + password, argon2id). Organizations and roles (owner/admin/member/viewer) are enforced by the backend.
- **Connections:** browser session through the bridge (pairing, queue, human takeover), Ollama, and one OpenAI-compatible API (off until enabled; key stored encrypted). Each shows honest capabilities (unknown stays "not verified"; browser sessions report no token usage).
- **Agents:** create, edit, clone, enable/disable. Every save creates an immutable version with a field-by-field diff; runs record the version they used.
- **Chat:** streaming Markdown (sanitized), one card per tool call, inline approve/reject, queue/"needs you" states, cancel, search, export, trash with restore.
- **Safe tools:** `calculator`, `current_time`, `http_get` (allowed hosts only, always asks first), `knowledge_search` (a stub that says it is not configured).
- **Runs:** timeline of every persisted event with filters; an interrupted run is paused (never lost) and can be resumed; a browser prompt that may already have been delivered is **never resent** without your confirmation.
- **Teams and missions:** give a team an objective; the plan is validated (no cycles, real roles) and needs your approval; independent tasks run **in parallel**; a failing task is retried, then replanned around; every change is a pull request that is reviewed and **merged only after you approve**.
- **Command Bridge:** animated crew stations with live output, the plan → build → review → merge phases, a commander console (directives, inline approvals, emergency stop). Also a task graph, kanban board, live agent flow, PR diffs and an org map.
- **Safety:** global emergency stop, per-agent stop, hard caps on workers, parallelism, retries and time. Nothing a model produces is executed (see `docs/security/SECURITY.md`).
- Pair a browser tab with a one-time code, agent-mode commands, adapters as YAML with a live editor, and the Live Browser panel for taking over (Phase 1).
- Arabic (default, RTL), English and Persian; dark and light themes; keyboard-first (Ctrl/Cmd+K).

## Quick start

Requirements: Node 22+, Python 3.12, [uv](https://docs.astral.sh/uv/). Chrome/Chromium is needed for the live view and tests.

```bash
npm install
uv sync --all-packages
# Optional: the defaults work. Settings are plain environment variables (see .env.example).
npm run build                   # userscript bundle + web app + desktop shell

# Terminal 1: the bridge (127.0.0.1 only)
npm run dev:bridge
# Terminal 2: the backend (API, workers, events; creates its SQLite database and migrates it)
npm run dev:backend
# Terminal 3: the test site NEXUS can drive (no real provider needed)
npm run dev:mock
# Terminal 4: the app
npm run dev:web                 # http://127.0.0.1:5173 - the first screen creates the owner account
npm run bridge:token            # paste this token into the app once (only needed to manage the bridge)
```

Or run the desktop app, which starts and supervises the bridge **and the backend** for you and needs no token pasting:

```bash
npm run desktop
```

Then follow the in-app wizard (**Connections → Connect through your browser**). Details: `docs/INSTALL.md`.

## Checks

```bash
bash scripts/check.sh           # everything (about 2 minutes)
bash scripts/check.sh --fast    # without the browser end-to-end tests
```

It runs ruff, mypy (strict), pytest, ESLint (with the RTL and colour rules), TypeScript, unit tests, builds, the
translation parity check, event-type freshness, migrations on SQLite and PostgreSQL 16 (Docker), a startup check (backend + worker heartbeat + bridge), and the Playwright scenarios against the mock provider (including the full MVP flow in Arabic and English).

## Repository layout

| Path | What |
|---|---|
| `apps/backend/` | Python backend (FastAPI + SQLAlchemy + Alembic): auth, agents, connections, runtime, events |
| `apps/backend/app/workforce/`, `software_team/` | Mission engine (plans, scheduling, retries, replans) and the NEXUS-owned git layer |
| `apps/backend/app/workflows/`, `packages/contracts/` | Workflow engine (LangGraph) and the shared definition schema |
| `integrations/browser-bridge/` | Python local bridge (FastAPI): pairing, sessions, per-tab queue, live view |
| `integrations/userscript/` | TypeScript userscript + YAML adapters |
| `integrations/mock-provider/` | Local fake provider site used by every test |
| `apps/web/` | React app (Vite, Tailwind tokens, i18n) |
| `apps/desktop/` | Electron shell that supervises the bridge |
| `packages/contracts/` | JSON Schemas shared by bridge and userscript |
| `packages/event-schemas/` | Event payload schemas (generate Pydantic + Zod types) |
| `tests/e2e/` | Playwright scenarios |
| `docs/` | Specification, research, decisions, protocol, security |

## Safety rules (short)

Real-provider adapters are **off by default** and need your per-provider confirmation that the provider's terms allow
this use. NEXUS reads and types only through the visible page, never reads cookies, passwords or tokens, never
bypasses CAPTCHA, rate limits or sign-in, never rotates accounts or fingerprints, and never switches connection
silently. Full list: `docs/security/SECURITY.md`.
