# Development

- Python 3.12 + [uv](https://docs.astral.sh/uv/) for the bridge; Node 22 + npm workspaces for everything else (TD-001).
- `uv sync --all-packages` installs the bridge in editable mode. `npm install` installs all JS workspaces (including Electron).
- Run everything: `bash scripts/check.sh`. Quick loop: `--fast`.

## Commands

| Task | Command |
|---|---|
| Bridge | `npm run dev:bridge` |
| Backend | `npm run dev:backend` (migrates its database on start) |
| Mock provider | `npm run dev:mock` (port 4500) |
| Web app | `npm run dev:web` (port 5173) |
| Desktop | `npm run desktop` |
| Python tests (bridge + backend) | `uv run pytest` |
| New migration | `cd apps/backend && NEXUS_DATABASE_URL=sqlite+aiosqlite:///tmp.db uv run alembic revision --autogenerate -m "…"` (then check it also runs on PostgreSQL) |
| Regenerate event types | `uv run python scripts/gen-event-types.py` (edit `packages/event-schemas/events.json` first) |
| Userscript / web / desktop unit tests | `npm test` |
| End-to-end | `npx playwright test` (needs `npm run build` first; the web preview runs on 4173) |
| Print the bridge API token | `npm run bridge:token` |

## Conventions

- **Direction:** use logical utilities (`ms-`, `pe-`, `text-start`, `inset-inline-*`). ESLint rule `nexus/no-physical-direction` blocks `left/right`.
  Wrap code, URLs, ids and selectors in `<Ltr>`. Directional icons carry `nx-flip-rtl`.
- **Colour:** tokens only (`bg-nx-surface`, `text-nx-muted`). Rule `nexus/no-hardcoded-color` blocks palette classes and raw colours; the Tailwind palette is removed from the theme.
- **Text:** every user-facing string comes from `apps/web/src/i18n/locales/{ar,en,fa}.json`. `npm run i18n:check` enforces key parity, plural forms, variables and no literal JSX text.
- **Logging:** ids, lengths, durations and states only. Never prompts, replies, credentials or tokens.
- Files stay small (about 300 lines or fewer). Bridge types are checked with mypy strict; bridge responses are validated with Zod in the web app.

## End-to-end tests

Each test starts a real bridge (free port, temporary state dir) and injects the served userscript into the mock provider.
Tampermonkey's `GM_*` APIs are replaced by small shims in `tests/e2e/fixtures.ts` (the real extension is not used in CI).
The takeover test launches Chromium with a debugging port and `NEXUS_CDP_URL` so the live view has a real target.
`NEXUS_E2E_DEBUG=1` shows bridge output.

## Backend conventions

- Layers: `api/` (thin routes) → `services/` (RBAC, business rules, audit) → `db/` (models). Every service function takes the caller's `AuthContext` and checks a permission; every query is scoped by `organization_id`.
- New state change that matters → write an **event in the same transaction** (`append_event`), never after the commit.
- mypy is strict on the whole backend. Ruff skips `docs/` (the spec contains code blocks that must stay verbatim) and the generated event models.
- Tests use `ScriptedConnection` (a fake model) from `backend_tests/fakes.py`; the database is a migrated SQLite template copied per test.
- Never log prompts, replies, tokens or API keys; ids, lengths, durations and states only.

## Teams and missions (Phase 3)

- Engine: `app/workforce/` (`engine.py` lifecycle and scheduling, `task_runner.py` one task end to end, `plan.py` pure validation, `prompts.py` the role prompts shared with the demo model). Git: `app/software_team/gitrepo.py`.
- Tests use the demo model and `FuncConnection` (`backend_tests/fakes_team.py`) to script a planner/worker/reviewer reply per prompt. `team_helpers.drive` plays the owner (approves the plan and every merge).
- Real concurrency is asserted from the **event order** (`task.started` of independent tasks before the first `task.completed`), not from timing.
- A changed prompt contract must be changed in `prompts.py` **and** `connections/demo.py` (their tests check they agree).
- e2e helpers: `tests/e2e/team.ts` (seed a demo team through the API) and `mission.spec.ts` (the full flow through the UI).

