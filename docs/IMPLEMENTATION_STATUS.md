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
| Auth, DB, agents, ReAct runtime, tools, events, chat | Not started | — | — | Phase 2 |
| Software team, workforce, Command Bridge | Not started | — | — | Phase 3 |
| Workflows + Studio | Not started | — | — | Phase 4 |
| Sandbox + Agent Workspace | Not started | — | — | Phase 5 (Docker is available) |
| Memory, knowledge, MCP, schedules, observability | Not started | — | — | Phase 6 |
| Optional adapters, hardening, packaging | Not started | — | — | Phase 7 |
