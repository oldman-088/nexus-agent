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
