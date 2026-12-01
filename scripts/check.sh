#!/usr/bin/env bash
# One command that must pass before a phase is considered done.
#   bash scripts/check.sh          everything, including the browser end-to-end tests
#   bash scripts/check.sh --fast   skips the Playwright end-to-end suite
set -uo pipefail
cd "$(dirname "$0")/.."

FAST=0
[[ "${1:-}" == "--fast" ]] && FAST=1

PASSED=()
FAILED=()
SKIPPED=()

step() {
  local name="$1"; shift
  printf '\n\033[1m▶ %s\033[0m\n' "$name"
  if "$@"; then PASSED+=("$name"); else FAILED+=("$name"); fi
}
skip() { printf '\n\033[1m▶ %s\033[0m\n  skipped: %s\n' "$1" "$2"; SKIPPED+=("$1 ($2)"); }

# ---------------------------------------------------------------- Python (bridge)
step "python: ruff lint"        uv run ruff check .
step "python: ruff format"      uv run ruff format --check .
step "python: mypy (strict)"    uv run python -m mypy
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  step "sandbox: image builds" uv run python -c "import asyncio; from app.sandbox.docker import ensure_image; print(asyncio.run(ensure_image()))"
else
  skip "sandbox" "Docker is not available: sandbox tests are skipped, Phase 5 cannot be verified"
fi
step "python: pytest"           uv run python -m pytest -q
step "adapters: schema"         uv run python scripts/validate-adapters.py
step "events: generated types up to date" uv run python scripts/gen-event-types.py --check

# ---------------------------------------------------------------- Node (web, desktop, userscript)
step "workflows: generated validators up to date" node scripts/gen-workflow-validators.mjs --check
step "node: eslint (incl. RTL + colour rules)" npx eslint .
step "node: typecheck"          npm run typecheck --silent
step "node: unit tests"         npm run test --silent
step "node: build"              npm run build --silent
step "i18n: ar/en/fa parity"    node scripts/check-i18n.mjs

# ---------------------------------------------------------------- Database
# alembic upgrade head, downgrade -1 and upgrade head again, on an empty SQLite and an empty PostgreSQL 16.
migrate_cycle() {
  ( cd apps/backend && NEXUS_DATABASE_URL="$1" uv run python -m alembic upgrade head \
      && NEXUS_DATABASE_URL="$1" uv run python -m alembic downgrade -1 \
      && NEXUS_DATABASE_URL="$1" uv run python -m alembic upgrade head ) \
    && uv run python scripts/check-checkpointer.py "$1"
}
migrations_sqlite() {
  local d; d="$(mktemp -d)"
  migrate_cycle "sqlite+aiosqlite:///$d/check.db"; local rc=$?
  rm -rf "$d"; return $rc
}
migrations_postgres() {
  local name="nexus-pg-check-$$" port rc=1
  port="$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')"
  docker run -d --rm --name "$name" -e POSTGRES_PASSWORD=pw -e POSTGRES_DB=nexus -p "127.0.0.1:$port:5432" postgres:16-alpine >/dev/null || return 1
  # TCP readiness only becomes true after the image's init restart has finished.
  for _ in $(seq 1 60); do docker exec "$name" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep 1; done
  migrate_cycle "postgresql+psycopg://postgres:pw@127.0.0.1:$port/nexus" && rc=0
  docker rm -f "$name" >/dev/null 2>&1
  return $rc
}
step "migrations: SQLite (up, down -1, up)" migrations_sqlite
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  step "migrations: PostgreSQL 16 (up, down -1, up)" migrations_postgres
else
  skip "migrations: PostgreSQL" "Docker is not available on this machine"
fi

# ---------------------------------------------------------------- Startup
free_port() { python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()'; }
startup_check() {
  local bdir sdir bport sport ok=1
  bdir="$(mktemp -d)"; sdir="$(mktemp -d)"; bport="$(free_port)"; sport="$(free_port)"
  NEXUS_BRIDGE_PORT="$bport" NEXUS_BRIDGE_STATE_DIR="$bdir" uv run python -m nexus_bridge >/dev/null 2>&1 &
  local bpid=$!
  NEXUS_BACKEND_PORT="$sport" NEXUS_BACKEND_STATE_DIR="$sdir" NEXUS_BRIDGE_URL="http://127.0.0.1:$bport" NEXUS_BRIDGE_STATE_DIR="$bdir" uv run python -m app >/dev/null 2>&1 &
  local spid=$!
  for _ in $(seq 1 100); do
    if curl -fsS "http://127.0.0.1:$bport/health" >/dev/null 2>&1; then
      body="$(curl -fsS "http://127.0.0.1:$sport/api/v1/health" 2>/dev/null || true)"
      # backend reachable, database ok, a worker heartbeat seen, and the bridge reported healthy
      if python3 - "$body" <<'PY'
import json, sys
try:
    d = json.loads(sys.argv[1])
except Exception:
    sys.exit(1)
sys.exit(0 if d.get("status") == "ok" and d.get("database") and d.get("workers", 0) >= 1 and d.get("bridge") else 1)
PY
      then ok=0; break; fi
    fi
    sleep 0.3
  done
  # Authorization: the bridge and the backend must both refuse unauthenticated API calls.
  if [[ $ok -eq 0 ]]; then
    [[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$bport/v1/tabs")" == "401" ]] || { echo "bridge API open without a token"; ok=1; }
    [[ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$sport/api/v1/agents")" == "401" ]] || { echo "backend API open without a token"; ok=1; }
  else
    echo "startup check failed: last backend health: ${body:-none}"
  fi
  kill "$spid" "$bpid" 2>/dev/null; wait "$spid" "$bpid" 2>/dev/null
  rm -rf "$bdir" "$sdir"
  return $ok
}
step "startup: bridge + backend health, worker heartbeat, auth" startup_check

# ---------------------------------------------------------------- End-to-end
if [[ $FAST -eq 1 ]]; then
  skip "e2e (playwright)" "--fast"
else
  step "e2e: playwright (mock provider)" npx playwright test
fi

# ---------------------------------------------------------------- Summary
printf '\n\033[1m==== summary ====\033[0m\n'
for s in "${PASSED[@]}";  do printf '  \033[32mPASS\033[0m  %s\n' "$s"; done
for s in "${SKIPPED[@]}"; do printf '  \033[33mSKIP\033[0m  %s\n' "$s"; done
for s in "${FAILED[@]}";  do printf '  \033[31mFAIL\033[0m  %s\n' "$s"; done
if [[ ${#FAILED[@]} -gt 0 ]]; then printf '\n%d step(s) failed\n' "${#FAILED[@]}"; exit 1; fi
printf '\nall checks passed\n'
