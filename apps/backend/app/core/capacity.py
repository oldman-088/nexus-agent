"""How much may run at once. These are machine safety ceilings, not working limits: inside a mission the manager
chooses how many workers run in parallel. Each can be changed with an environment variable (restart the backend).
"""

from __future__ import annotations

import os


def _ceiling(name: str, default: int) -> int:
    value = int(os.environ.get(name, str(default)))
    if value < 1:
        raise ValueError(f"{name} must be at least 1")
    return value


MAX_PARALLEL = _ceiling("NEXUS_MAX_PARALLEL", 64)  # workers / parallel tasks of one mission
CHAT_WORKERS = _ceiling("NEXUS_CHAT_WORKERS", 64)  # agent runs (chats) executing at the same time
MAX_SANDBOXES = _ceiling("NEXUS_MAX_SANDBOXES", 16)  # containers at once; each may use up to 512 MB of memory


def _meminfo_mb(key: str) -> int | None:
    try:
        for line in open("/proc/meminfo", encoding="utf-8"):  # noqa: SIM115 - tiny read of a kernel file
            if line.startswith(f"{key}:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def measure_profile_mb(default: int = 900) -> int:
    """Memory one open browser profile uses now, in MB: the mean over the browsers started with a debugging port,
    each summed over its processes. ``default`` when none is open or /proc cannot be read."""
    page_mb = os.sysconf("SC_PAGE_SIZE") / (1024 * 1024) if hasattr(os, "sysconf") else 0.004
    totals: dict[str, float] = {}
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return default
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
            if not any(a.startswith(b"--remote-debugging-port") for a in args) and not any(
                a.startswith(b"--user-data-dir") for a in args
            ):
                continue
            udd = next((a for a in args if a.startswith(b"--user-data-dir=")), b"").decode(errors="replace")
            if not udd:
                continue
            with open(f"/proc/{pid}/statm", encoding="utf-8") as f:
                rss_pages = int(f.read().split()[1])
        except (OSError, ValueError, IndexError):
            continue
        totals[udd] = totals.get(udd, 0.0) + rss_pages * page_mb
    return int(sum(totals.values()) / len(totals)) if totals else default


def safe_concurrency(profile_mb: int | None = None) -> dict[str, int]:
    """How many profiles can work at once without exhausting memory: 70% of what is free, over one profile's size."""
    per = profile_mb or measure_profile_mb()
    free = _meminfo_mb("MemAvailable")
    safe = max(1, int(free * 0.7 // per)) if free else 1
    return {"profile_mb": per, "available_mb": free or 0, "safe": min(safe, MAX_PARALLEL)}
