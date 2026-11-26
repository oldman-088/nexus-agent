from __future__ import annotations

import secrets
import time

_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def new_id(prefix: str) -> str:
    """Sortable-ish unique id such as ``agent_01h8x...`` (time prefix + random)."""
    stamp = int(time.time() * 1000)
    chars = []
    for _ in range(8):
        chars.append(_ALPHABET[stamp % 32])
        stamp //= 32
    time_part = "".join(reversed(chars))
    rand = "".join(secrets.choice(_ALPHABET) for _ in range(10))
    return f"{prefix}_{time_part}{rand}"


def now_ts() -> float:
    return time.time()
