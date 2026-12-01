# Dependency Audit

Latest versions were queried on 2026-11-26 with `npm view <pkg> version license` and `pip index versions <pkg>`.
They will be pinned exactly when each dependency is first installed. A dependency is added to the project only when a phase uses it.

## Python (backend, bridge, workers)

| Package | Latest | License* | Phase | Purpose / note |
|---|---|---|---|---|
| fastapi | 0.165.0 | MIT | 1 | API + bridge HTTP/WS |
| uvicorn | 0.54.0 | BSD-3 | 1 | ASGI server |
| websockets | 17.4 | BSD-3 | 1 | WS implementation |
| pydantic | 2.14.4 | MIT | 1 | Shared models |
| pyyaml | 6.0.4 | MIT | 1 | Adapter YAML |
| jsonschema | 4.26.0 | MIT | 1 | Adapter + event schema validation |
| httpx | 0.28.1 | BSD-3 | 1 | Clients (backend → bridge, Ollama) |
| sqlalchemy | 2.1.9 | MIT | 2 | ORM (async) |
| alembic | 1.20.1 | MIT | 2 | Migrations |
| aiosqlite | 0.22.1 | MIT | 2 | SQLite async driver |
| psycopg (v3) | 3.3.9 | LGPL-3.0 | 2 | PostgreSQL driver. Chosen over asyncpg because the LangGraph Postgres checkpointer requires psycopg 3 (TD-006). LGPL use as an unmodified library is fine |
| argon2-cffi | 25.1.0 | MIT | 2 | Password hashing |
| cryptography | 50.0.2 | Apache-2.0/BSD | 2 | Secret encryption at rest (Fernet/AES-GCM) |
| structlog | 26.1.0 | MIT/Apache-2.0 | 1 | JSON logs |
| langgraph | 1.2.24 | MIT | 4 | Workflow runtime |
| langgraph-checkpoint-sqlite | 3.1.3 | MIT | 4 | Pulls in aiosqlite and sqlite-vec |
| langgraph-checkpoint-postgres | 3.2.1 | MIT | 4 | psycopg 3 + psycopg-pool |
| sqlite-vec | 0.1.9 | MIT/Apache-2.0 | 6 | Vectors on SQLite |
| pgvector | 0.5.1 | MIT | 6 | Vectors on PostgreSQL |
| arq | 0.28.0 | MIT | optional | Redis job queue backend |
| redis | 8.2.0 | MIT | optional | Redis client |
| ruff | 0.17.6 | MIT | 1 | Lint/format |
| mypy | 2.4.1 | MIT | 1 | Types |
| pytest | 9.2.0 | MIT | 1 | Tests |
| pytest-asyncio | 1.5.0 | Apache-2.0 | 1 | Async tests |

Tooling: `uv` is installed and will manage Python environments and lock files.

## JavaScript / TypeScript (web, desktop, userscript, mock provider)

| Package | Latest | License | Phase | Note |
|---|---|---|---|---|
| react | 19.3.1 | MIT | 1 | |
| react-router | 8.5.3 | MIT | 1 | Major v8: verify API before use |
| vite | 8.4.0 | MIT | 1 | |
| typescript | 7.0.2 | Apache-2.0 | 1 | **Risk:** TS 7 is the native (Go) compiler. Check typescript-eslint support in Phase 1; if missing, pin the newest 5.x/6.x supported (TD-010) |
| tailwindcss | 4.3.5 | MIT | 1 | |
| @radix-ui/* (via shadcn/ui) | e.g. react-dialog 1.3.1 | MIT | 1 | shadcn components are generated into the repo (MIT) |
| lucide-react | 1.81.0 | ISC | 1 | Pinned (avoid CrewAI's `@latest` CDN mistake) |
| @tanstack/react-query | 5.108.4 | MIT | 1 | |
| zustand | 5.1.0 | MIT | 1 | |
| zod | 4.6.7 | MIT | 1 | |
| i18next / react-i18next | 27.2.9 / 18.0.3 | MIT | 1 | |
| @monaco-editor/react | 4.7.0 | MIT | 1 | Adapter YAML editor |
| dompurify | 3.5.0 | MPL-2.0 OR Apache-2.0 | 1 | Used under Apache-2.0 |
| esbuild | 0.28.2 | MIT | 1 | Userscript bundle |
| electron | 45.5.0 | MIT | 1 | Desktop shell |
| vitest | 5.1.2 | MIT | 1 | |
| @playwright/test | 1.65.1 | Apache-2.0 | 1 | Browsers must be installed (`npx playwright install chromium`) |
| @axe-core/playwright | 4.14.1 | MPL-2.0 | 1 | Dev-only, unmodified: acceptable |
| ajv | 8.20.0 | MIT | 1/4 | JSON Schema in the browser |
| eslint | 10.15.0 | MIT | 1 | Custom RTL / palette rules |
| streamdown | 2.8.1 | Apache-2.0 | 2 | Markdown streaming |
| @xterm/xterm | 6.0.0 | MIT | 5 | |
| react-diff-view | 3.3.3 | MIT | 5 | |
| framer-motion / motion | 14.14.0 | MIT | 3 | `motion` is the current package name |
| @xyflow/react | 13.0.3 | MIT | 3/4 | |
| @dagrejs/dagre | 3.1.4 | MIT | 3 | **Preferred** layout engine |
| elkjs | 0.12.2 | **EPL-2.0 OR GPL-3.0+** | — | Not adopted by default: weak copyleft. Use dagre; revisit only if needed (TD-011) |

\* Python licenses come from the projects' metadata as commonly published; each will be re-checked with `pip-licenses` once installed.
JS licenses come from `npm view`.

## Environment (2026-11-26)

Ubuntu 24.04 (kernel 7.0.0), Python 3.12.3, Node v22.23.3, npm 10.9.9 (no pnpm), uv installed, Docker 29.1.3 (usable without sudo),
Docker Compose 2.40.3, Google Chrome and Firefox installed, network available.

## Installed in Phase 1 (verified from the installed packages, 2026-11-26)

**Python (bridge)** — all permissive: fastapi 0.165.0 (MIT), uvicorn 0.54.0 (BSD-3), websockets 17.4 (BSD-3), pydantic 2.14.4 (MIT),
pyyaml 6.0.4 (MIT), jsonschema 4.26.0 (MIT), httpx 0.28.1 (BSD-3); dev: ruff 0.17.6 (MIT), mypy 2.4.1 (MIT), pytest 9.2.0 (MIT), pytest-asyncio 1.5.0 (Apache-2.0).
Pinned exactly in `integrations/browser-bridge/pyproject.toml`; `uv.lock` is committed.

**JavaScript** (exact versions pinned; `package-lock.json` committed):

| Package | Version | License | Kind |
|---|---|---|---|
| @axe-core/playwright | 4.14.1 | MPL-2.0 | dev |
| @eslint/js | 10.0.1 | MIT | dev |
| @fontsource/ibm-plex-sans-arabic | 5.3.0 | OFL-1.1 | runtime |
| @fontsource/jetbrains-mono | 5.3.0 | OFL-1.1 | runtime |
| @monaco-editor/react | 4.7.0 | MIT | runtime |
| @playwright/test | 1.65.1 | Apache-2.0 | dev |
| @radix-ui/react-dialog | 1.3.1 | MIT | runtime |
| @radix-ui/react-tabs | 1.2.1 | MIT | runtime |
| @radix-ui/react-tooltip | 1.4.1 | MIT | runtime |
| @tailwindcss/vite | 4.3.5 | MIT | dev |
| @tanstack/react-query | 5.108.4 | MIT | runtime |
| @testing-library/dom | 10.4.2 | MIT | dev |
| @testing-library/react | 16.3.3 | MIT | dev |
| @testing-library/user-event | 14.6.13 | MIT | dev |
| @types/node | 22.20.7 | MIT | dev |
| @types/react | 19.3.3 | MIT | dev |
| @types/react-dom | 19.3.0 | MIT | dev |
| @vitejs/plugin-react | 6.3.0 | MIT | dev |
| ajv | 8.20.0 | MIT | dev |
| cmdk | 1.1.1 | MIT | runtime |
| dompurify | 3.5.0 | (MPL-2.0 OR Apache-2.0) | runtime |
| electron | 45.5.0 | MIT | dev |
| esbuild | 0.28.2 | MIT | dev |
| eslint | 10.15.0 | MIT | dev |
| eslint-plugin-react-hooks | 7.1.1 | MIT | dev |
| globals | 17.14.0 | MIT | dev |
| i18next | 27.2.9 | MIT | runtime |
| jsdom | 31.0.1 | MIT | dev |
| lucide-react | 1.81.0 | ISC | runtime |
| monaco-editor | 0.58.0 | MIT | runtime |
| react | 19.3.1 | MIT | runtime |
| react-dom | 19.3.1 | MIT | runtime |
| react-i18next | 18.0.3 | MIT | runtime |
| react-router | 8.5.3 | MIT | runtime |
| tailwindcss | 4.3.5 | MIT | dev |
| typescript | 6.0.3 | Apache-2.0 | dev |
| typescript-eslint | 8.74.0 | MIT | dev |
| vite | 8.4.0 | MIT | dev |
| vitest | 5.1.2 | MIT | dev |
| yaml | 2.9.1 | ISC | dev |
| zod | 4.6.7 | MIT | runtime |
| zustand | 5.1.0 | MIT | runtime |

**Licence notes**
- `@axe-core/playwright` is **MPL-2.0** (weak, file-level copyleft). It is a dev/test dependency only, unmodified, and not shipped in the app, so there is no obligation on NEXUS code.
- `dompurify` is dual-licensed (MPL-2.0 OR Apache-2.0); NEXUS uses it under Apache-2.0. It is installed for Phase 2 rendering and not imported yet in Phase 1 (replies are rendered as text).
- Fonts are OFL-1.1 (self-hosted through Fontsource; the licence permits bundling).
- Electron 45.5.0 (MIT) bundles Chromium; its third-party notices ship with the binary.
- No GPL/AGPL/EPL package is installed. `elkjs` stays excluded (TD-011).
- `npm audit`: 0 known vulnerabilities at install time.

## Added in Phase 2 (verified from installed packages, 2026-11-26)

| Package | Version | License | Use |
|---|---|---|---|
| sqlalchemy (asyncio) | 2.1.9 | MIT | ORM and async engine |
| alembic | 1.20.1 | MIT | migrations (tested on SQLite and PostgreSQL 16) |
| aiosqlite | 0.22.1 | MIT | SQLite driver (WAL) |
| psycopg + psycopg-binary | 3.3.9 | **LGPL-3.0-only** | PostgreSQL driver |
| argon2-cffi | 25.1.0 | MIT | password hashing |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | Fernet encryption of API keys |
| marked | 14.0.0 | MIT | Markdown to HTML (always sanitized by DOMPurify, now in use) |

- **psycopg is LGPL-3.0** (weak copyleft). It is used unmodified as a dynamically-installed package dependency, which the project's licensing rule prefers over copying; nothing from it is copied or modified. Recorded earlier in TD-006.
- `npm audit`: 0 vulnerabilities. A Python vulnerability scanner (`pip-audit`) is not installed here; Python advisories were **not** scanned.
- Ollama (MIT) is an optional external program, not a dependency.

## Added in Phase 3 (verified from installed packages, 2026-11-26)

| Package | Version | License | Use |
|---|---|---|---|
| @xyflow/react | 13.0.3 | MIT | task graph, agent flow, org map canvases |
| @dagrejs/dagre | 3.1.4 | MIT | graph layout (TD-011) |
| html-to-image | 1.11.13 | MIT | PNG export of the agent flow |
| @fontsource/orbitron | 5.3.0 | OFL-1.1 | display face for the Command Bridge only |

- Git 2.43 (GPL-2.0) is an external program the backend runs with fixed arguments; it is **not** linked or bundled.
- No new Python dependency in Phase 3. `npm audit`: 0 vulnerabilities. Python advisories are still **not** scanned (no `pip-audit`).


## Added in Phase 4 (verified from installed packages, 2026-12-01)

| Package | Version | License | Use |
|---|---|---|---|
| langgraph | 1.2.24 | MIT | workflow execution |
| langgraph-checkpoint-sqlite | 3.1.3 | MIT | checkpoints (SQLite) |
| langgraph-checkpoint-postgres | 3.2.1 | MIT | checkpoints (PostgreSQL) |
| ajv (web) | 8.20.0 | MIT | precompiled node config validators |
| yaml (web) | 2.9.1 | ISC | JSON/YAML view and import |

- Transitive Python packages include langchain-core, langsmith, langgraph-sdk, orjson, ormsgpack, sqlite-vec, xxhash, zstandard (MIT/Apache-2.0/BSD) and **psycopg-pool (LGPL-3.0, unmodified package use, like psycopg)**.
- LangSmith tracing is a library feature that is off unless its environment variables are set; NEXUS sets none. A user who sets them in the environment would send traces to LangSmith.
- `npm audit` (2026-12-01): **1 critical advisory** in `cross-spawn` 7.0.6 (GHSA-ghv9-86vm-4v8m, Windows batch files), pulled in by ESLint, a development tool only. It was already in the lock file before this phase and is **not fixed** here. Python advisories are still not scanned.

## Added in Phase 5 (2026-12-01)

| Package | Version | License | Use |
|---|---|---|---|
| @xterm/xterm | 6.0.0 | MIT | read-only sandbox terminal |
| @xterm/addon-fit | 0.11.0 | MIT | terminal sizing |

- Container image: `python:3.12-slim` (PSF and Debian package licences) plus Debian `git` (GPL-2.0), used as separate programs inside the sandbox; not linked or distributed with NEXUS. The image was **not** scanned for vulnerabilities.
- No new Python dependency: Docker is driven through its command-line client.

## Added in Phase 6 (2026-12-01)

| Package | Version | License | Use |
|---|---|---|---|
| mcp (and mcp-types) | 2.3.0 | MIT | MCP client; also installed in the sandbox image for stdio servers |
| croniter | 7.0.0 | MIT | cron evaluation |
| types-croniter (dev) | 6.2.4.20261122 | Apache-2.0 | typing |

Transitive dependencies of `mcp` were not individually re-audited here, and Python advisories are still not scanned.

## Added in Phase 7 (2026-12-01)

| Package | Version | License | Use |
|---|---|---|---|
| autogen-agentchat, autogen-core (isolated environment) | 0.7.5 | MIT (code) | optional runtime |
| opentelemetry-sdk, opentelemetry-exporter-otlp-proto-http (extra `otel`) | 1.45.3 | Apache-2.0 | optional export |
| nginx (container image) | 1.29-alpine | BSD-2-Clause | compose web server |

Vulnerability scans on this date: `npm audit` 0 (the `cross-spawn` advisory is fixed at 7.1.2); `pip-audit` on the locked packages and on the adapter environment: no known vulnerabilities. Container images were not scanned.
