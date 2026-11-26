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
step "python: mypy (strict)"    uv run mypy
step "python: pytest"           uv run pytest -q
step "adapters: schema"         uv run python scripts/validate-adapters.py

# ---------------------------------------------------------------- Node (web, desktop, userscript)
step "node: eslint (incl. RTL + colour rules)" npx eslint .
step "node: typecheck"          npm run typecheck --silent
step "node: unit tests"         npm run test --silent
step "node: build"              npm run build --silent
step "i18n: ar/en/fa parity"    node scripts/check-i18n.mjs

# ---------------------------------------------------------------- Database
skip "migrations" "no database in Phase 1 (the backend with PostgreSQL arrives in Phase 2)"

# ---------------------------------------------------------------- Startup
startup_check() {
  local dir port
  dir="$(mktemp -d)"
  port="$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')"
  NEXUS_BRIDGE_PORT="$port" NEXUS_BRIDGE_STATE_DIR="$dir" uv run python -m nexus_bridge >/dev/null 2>&1 &
  local pid=$!
  local ok=1
  for _ in $(seq 1 50); do
    if curl -fsS "http://127.0.0.1:$port/health" >/dev/null 2>&1; then ok=0; break; fi
    sleep 0.2
  done
  # The API must refuse requests without the token.
  if [[ $ok -eq 0 ]]; then
    code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/v1/tabs")"
    [[ "$code" == "401" ]] || { echo "expected 401 without token, got $code"; ok=1; }
  fi
  kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
  rm -rf "$dir"
  return $ok
}
step "startup: bridge /health + auth" startup_check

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
