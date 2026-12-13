#!/bin/sh
# The backend for the first real run (docs/FIRST_REAL_RUN_AR.md): its own state folder, so the real database is
# never opened, and no automatic resume, so stopping the process really stops the spending.
set -eu
cd "$(dirname "$0")/.."
unset NEXUS_DATABASE_URL
export NEXUS_BACKEND_STATE_DIR="$HOME/.nexus-trial/backend"
export NEXUS_AUTO_RESUME=0
export NEXUS_BROWSER_TOOL=0
# The Claude SDK reads these from the shell: one would send your key somewhere else, another would be used instead
# of your key (another account, outside the spend limit you set). Only the connection made in NEXUS counts.
unset ANTHROPIC_BASE_URL ANTHROPIC_AUTH_TOKEN ANTHROPIC_API_KEY ANTHROPIC_CUSTOM_HEADERS
# Rehearsal without a provider: NEXUS_TRIAL_MOCK_PORT=4600 talks to scripts/trial_mock_provider.py on this machine.
if [ -n "${NEXUS_TRIAL_MOCK_PORT:-}" ]; then
  case "$NEXUS_TRIAL_MOCK_PORT" in
    *[!0-9]*) echo "NEXUS_TRIAL_MOCK_PORT must be a port number" >&2; exit 2 ;;
  esac
  export ANTHROPIC_BASE_URL="http://127.0.0.1:$NEXUS_TRIAL_MOCK_PORT"
  echo "REHEARSAL: every model call goes to $ANTHROPIC_BASE_URL, not to a real model." >&2
fi
exec .venv/bin/python3 -m app
