"""How much a connection can take in: its context window, and the share of it a prompt may use.

Tokens are never counted exactly (every model has its own tokenizer), so sizes are estimated from characters with a
cautious ratio: an estimate that is too high only leaves some room unused, one that is too low silently cuts the start
of a prompt, which is where the instructions are."""

from __future__ import annotations

import math
from typing import Any

from .base import ConnectionFailure

CHARS_PER_TOKEN = 3  # cautious for code and for Arabic/Persian text (about 4 for plain English)
DEFAULT_NUM_CTX = 8192  # the window NEXUS asks Ollama for when the connection does not say
MIN_NUM_CTX, MAX_NUM_CTX = 1024, 131_072
PROMPT_SHARE = 0.6  # the rest of the window is for the system message and the model's own answer
API_WINDOW_TOKENS = 100_000  # remote API models: a floor every supported model has, not the model's real window
BROWSER_WINDOW_TOKENS = 30_000  # a chat page: the prompt is pasted into a text box
MAX_CONCURRENCY_CAP = 64


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def chars_for(tokens: int) -> int:
    return tokens * CHARS_PER_TOKEN


def clean_local_options(raw: dict[str, Any]) -> dict[str, Any]:
    """The checked ``num_ctx`` / ``think`` / ``max_concurrency`` of a connection's settings (only what was given)."""
    out: dict[str, Any] = {}
    if raw.get("num_ctx") is not None:
        n = _int(raw["num_ctx"], "num_ctx")
        if not MIN_NUM_CTX <= n <= MAX_NUM_CTX:
            raise ConnectionFailure("invalid_num_ctx", f"num_ctx must be between {MIN_NUM_CTX} and {MAX_NUM_CTX}.")
        out["num_ctx"] = n
    if "think" in raw:
        if raw["think"] is not None and not isinstance(raw["think"], bool):
            raise ConnectionFailure("invalid_think", "think must be true, false or unset.")
        out["think"] = raw["think"]
    if raw.get("max_concurrency") is not None:
        n = _int(raw["max_concurrency"], "max_concurrency")
        if not 1 <= n <= MAX_CONCURRENCY_CAP:
            raise ConnectionFailure("invalid_max_concurrency", f"max_concurrency must be 1 to {MAX_CONCURRENCY_CAP}.")
        out["max_concurrency"] = n
    return out


def _int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConnectionFailure(f"invalid_{name}", f"{name} must be a whole number.")
    return value


def window_tokens(kind: str, config: dict[str, Any] | None) -> int | None:
    """The context window, in tokens, a prompt must fit into (None when nothing limits it: the scripted demo)."""
    cfg = config or {}
    if kind == "local":
        return int(cfg.get("num_ctx") or DEFAULT_NUM_CTX)
    if kind == "browser_session":
        return BROWSER_WINDOW_TOKENS
    if kind == "api":
        return API_WINDOW_TOKENS
    return None


def prompt_chars(kind: str, config: dict[str, Any] | None) -> int | None:
    """How many characters of prompt (system message included) a call may carry; None means no limit applies."""
    window = window_tokens(kind, config)
    return None if window is None else chars_for(int(window * PROMPT_SHARE))
