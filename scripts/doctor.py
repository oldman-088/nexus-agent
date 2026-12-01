#!/usr/bin/env python3
"""Read-only health report for a NEXUS installation (from AATM's doctor). Standard library only.

    python3 scripts/doctor.py          # prints a report, exit code 1 if something is wrong

It never changes anything: it only asks the running services for their health and looks at files and tools.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()
BACKEND = Path(os.environ.get("NEXUS_BACKEND_STATE_DIR", HOME / ".nexus" / "backend")).expanduser()
BRIDGE = Path(os.environ.get("NEXUS_BRIDGE_STATE_DIR", HOME / ".nexus" / "bridge")).expanduser()
BACKEND_URL = os.environ.get("NEXUS_BACKEND_URL", "http://127.0.0.1:4318")
BRIDGE_URL = os.environ.get("NEXUS_BRIDGE_URL", "http://127.0.0.1:4317")

Result = tuple[str, str, str]  # (level ok|warn|fail, what, detail)


def _get(url: str, token: str | None = None) -> dict[str, object] | None:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=4) as resp:  # noqa: S310 - loopback URLs only
            data = json.loads(resp.read().decode())
            return data if isinstance(data, dict) else None
    except (urllib.error.URLError, OSError, ValueError):
        return None


def check_services() -> list[Result]:
    out: list[Result] = []
    health = _get(f"{BACKEND_URL}/api/v1/health")
    if health is None:
        out.append(("warn", "backend", f"not answering at {BACKEND_URL} (is it running?)"))
    else:
        ok = health.get("status") == "ok" and bool(health.get("database"))
        out.append(
            ("ok" if ok else "fail", "backend", f"status={health.get('status')} database={health.get('database')}")
        )
        out.append(("ok" if health.get("bridge") else "warn", "backend -> bridge", f"bridge={health.get('bridge')}"))
    if _get(f"{BRIDGE_URL}/health") is None:
        out.append(("warn", "bridge", f"not answering at {BRIDGE_URL}"))
    else:
        out.append(("ok", "bridge", "answers"))
        token_file = BRIDGE / "api-token"
        token = token_file.read_text().strip() if token_file.exists() else None
        profiles = _get(f"{BRIDGE_URL}/v1/browser/profiles", token) if token else None
        if profiles is None:
            out.append(("warn", "browser profiles", "could not be read"))
        else:
            plist = profiles.get("profiles")
            rows = plist if isinstance(plist, list) else []
            for p in rows:
                guard = p.get("guard") or {}
                if guard.get("enabled") and not p.get("running"):
                    out.append(("warn", f"profile {p.get('name')}", "guard is on but the browser is closed"))
                if guard.get("last_alert"):
                    out.append(("warn", f"profile {p.get('name')}", f"guard alert: {guard.get('last_alert')}"))
            out.append(("ok", "browser profiles", f"{len(rows)} profile(s)"))
            if not profiles.get("chrome_found"):
                out.append(("warn", "chrome", "Chrome or Chromium was not found"))
    return out


def check_files() -> list[Result]:
    out: list[Result] = []
    for path, what in ((BACKEND / "secret.key", "encryption key"), (BRIDGE / "api-token", "bridge token")):
        if not path.exists():
            out.append(("warn", what, f"{path} does not exist yet"))
            continue
        mode = stat.S_IMODE(path.stat().st_mode)
        out.append(("ok" if mode & 0o077 == 0 else "fail", what, f"mode {oct(mode)} (must be private)"))
    free = shutil.disk_usage(HOME).free // (1024**3)
    out.append(("ok" if free >= 2 else "warn", "disk", f"{free} GB free"))
    return out


def check_environment() -> list[Result]:
    out: list[Result] = []
    for tool in ("git", "uv", "node", "docker", "google-chrome", "chromium"):
        path = shutil.which(tool)
        level = "ok" if path else ("warn" if tool in ("docker", "google-chrome", "chromium") else "fail")
        out.append((level, tool, path or "not found"))
    # The virtualenv trap: its scripts must point at THIS folder, or tests run another copy of the code.
    venv_bin = ROOT / ".venv" / "bin"
    for script in ("pytest", "mypy", "alembic"):
        f = venv_bin / script
        if not f.exists():
            continue
        try:
            first = f.read_text(errors="ignore").splitlines()[0]
        except (OSError, IndexError):
            continue
        if first.startswith("#!") and str(ROOT) not in first:
            out.append(("fail", f".venv/{script}", f"points elsewhere ({first[2:]}); use 'uv run python -m {script}'"))
    return out


def main() -> int:
    results = [*check_services(), *check_files(), *check_environment()]
    marks = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}
    for level, what, detail in results:
        print(f"{marks[level]}  {what}: {detail}")
    failed = sum(1 for r in results if r[0] == "fail")
    warned = sum(1 for r in results if r[0] == "warn")
    print(f"\n{failed} problem(s), {warned} warning(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
