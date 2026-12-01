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
