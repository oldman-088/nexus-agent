#!/usr/bin/env bash
# Install an optional runtime adapter into its own virtual environment.   bash scripts/install-adapter.sh autogen
set -euo pipefail
cd "$(dirname "$0")/.."
name="${1:?usage: install-adapter.sh <name>}"
dir="workers/adapters/$name"
[[ -f "$dir/requirements.txt" ]] || { echo "unknown adapter: $name" >&2; exit 1; }
uv venv --python 3.12 "$dir/.venv"
uv pip install --python "$dir/.venv/bin/python" -r "$dir/requirements.txt"
echo "installed: $name"
