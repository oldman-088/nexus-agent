"""Each agent's own retry policy, always inside the limits of the mission (team and system).

An agent can ask for FEWER retries than the mission allows, a different wait between them, a narrower set of failure
kinds to retry, and no fallback connection. It can never ask for more than the mission allows, and failures that
retrying cannot fix (permissions, a disabled merge, a missing worker) are never retried whatever it says.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

RETRY_CLASSES = ("provider", "quality", "unknown")  # "permanent" is deliberately not retryable
MAX_RETRIES = 10
MAX_BACKOFF_S = 600.0


def clean(raw: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    if isinstance(raw.get("max_retries"), int) and not isinstance(raw["max_retries"], bool):
        out["max_retries"] = max(0, min(MAX_RETRIES, raw["max_retries"]))
    if isinstance(raw.get("retry_on"), list):
        out["retry_on"] = [c for c in RETRY_CLASSES if c in raw["retry_on"]]
    for key in ("backoff_s", "backoff_max_s"):
        v = raw.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = float(max(0.0, min(MAX_BACKOFF_S, v)))
    if isinstance(raw.get("use_fallback"), bool):
        out["use_fallback"] = raw["use_fallback"]
    return out


def validate(raw: dict[str, Any]) -> dict[str, Any]:
    bad = [str(c) for c in (raw.get("retry_on") or []) if c not in RETRY_CLASSES]
    if bad:
        raise ValueError(f"retry_on may only contain: {', '.join(RETRY_CLASSES)} (not {', '.join(bad)})")
    for key, hi in (("max_retries", MAX_RETRIES), ("backoff_s", MAX_BACKOFF_S), ("backoff_max_s", MAX_BACKOFF_S)):
        v = raw.get(key)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= hi):
            raise ValueError(f"{key} must be a number between 0 and {hi}")
    return clean(raw)


@dataclass(frozen=True)
class Policy:
    max_retries: int
    retry_on: tuple[str, ...]
    backoff_s: float
    backoff_max_s: float
    use_fallback: bool

    def allows(self, failure_class: str) -> bool:
        return failure_class in self.retry_on


def effective(setting: Any, limits: dict[str, Any]) -> Policy:
    """The agent's policy clipped to the mission's limits (``limits`` already holds team and system caps)."""
    cfg = clean(setting)
    cap = int(limits.get("max_retries", 2))
    base = float(limits.get("retry_backoff_s", 1.0))
    top = float(limits.get("retry_backoff_max_s", 30))
    return Policy(
        max_retries=min(cap, int(cfg.get("max_retries", cap))),
        retry_on=tuple(cfg["retry_on"]) if "retry_on" in cfg else RETRY_CLASSES,
        backoff_s=min(top, float(cfg.get("backoff_s", base))),
        backoff_max_s=top,
        use_fallback=bool(cfg.get("use_fallback", True)),
    )
