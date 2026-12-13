#!/bin/sh
# The backend for the first real run (docs/FIRST_REAL_RUN_AR.md): its own state folder, so the real database is
# never opened, and no automatic resume, so stopping the process really stops the spending.
set -eu
cd "$(dirname "$0")/.."
unset NEXUS_DATABASE_URL
export NEXUS_BACKEND_STATE_DIR="$HOME/.nexus-trial/backend"
export NEXUS_AUTO_RESUME=0
export NEXUS_BROWSER_TOOL=0
exec .venv/bin/python3 -m app
