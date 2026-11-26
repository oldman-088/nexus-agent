# NEXUS AGENT OS

A local-first, multi-agent workspace. **Phase 1** (this repository state) delivers the foundation: a local
**Browser Bridge** that connects AI provider tabs you are already signed in to, a **userscript** that works through
the visible page only, an Arabic/English/Persian **app** (web + Electron) with a Connection Manager, and a **Live
Browser** panel for taking over when a site asks for a person. Agents, the ReAct runtime, workflows and the sandbox
arrive in later phases (see `docs/IMPLEMENTATION_STATUS.md`).

> The full specification is in `docs/SPEC.md`. The design is in `docs/SYSTEM_DESIGN.md`.

## What works today

- Pair a browser tab with a one-time code, send prompts, and stream the reply (one request at a time per tab).
- Agent-mode commands on the mock site: select repo, submit, keep working, create PR, close feedback, new session.
- Adapters are YAML. When a site changes its layout, edit the YAML in the app (Monaco editor) and test selectors live.
- Anything that needs a person (CAPTCHA, verification, login) stops NEXUS. The Live Browser panel opens by itself;
  you handle it and press **Resume**. NEXUS never solves or bypasses it.
- Survives bridge restarts and page reloads. An interrupted request becomes `UNCERTAIN_SUBMISSION` and is **never resent**.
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
# Terminal 2: the test site NEXUS can drive (no real provider needed)
npm run dev:mock
# Terminal 3: the app
npm run dev:web                 # http://127.0.0.1:5173
npm run bridge:token            # paste this token into the app once
```

Or run the desktop app, which starts and supervises the bridge for you and needs no token pasting:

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
translation parity check, a bridge startup check, and 23 Playwright scenarios against the mock provider.

## Repository layout

| Path | What |
|---|---|
| `integrations/browser-bridge/` | Python local bridge (FastAPI): pairing, sessions, per-tab queue, live view |
| `integrations/userscript/` | TypeScript userscript + YAML adapters |
| `integrations/mock-provider/` | Local fake provider site used by every test |
| `apps/web/` | React app (Vite, Tailwind tokens, i18n) |
| `apps/desktop/` | Electron shell that supervises the bridge |
| `packages/contracts/` | JSON Schemas shared by bridge and userscript |
| `tests/e2e/` | Playwright scenarios |
| `docs/` | Specification, research, decisions, protocol, security |

## Safety rules (short)

Real-provider adapters are **off by default** and need your per-provider confirmation that the provider's terms allow
this use. NEXUS reads and types only through the visible page, never reads cookies, passwords or tokens, never
bypasses CAPTCHA, rate limits or sign-in, never rotates accounts or fingerprints, and never switches connection
silently. Full list: `docs/security/SECURITY.md`.
