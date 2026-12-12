"""Secret redaction for event payloads, audit details and logs."""

from __future__ import annotations

import re
from typing import Any

_SECRET_KEY = re.compile(r"(pass(word)?|secret|token|api[_-]?key|authorization|cookie|credential)", re.I)
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_SK = re.compile(r"\b(sk|key|tok)-[A-Za-z0-9_-]{12,}\b")
# GitHub, AWS access key ids, Slack, and PEM private keys
_KNOWN = re.compile(
    r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,})\b"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)
REDACTED = "[redacted]"
# Counts of tokens (how much a model read and wrote) are not secrets. Only these exact names, and only as numbers:
# any other key that merely contains "token" is still hidden, and so is a number under it.
_COUNTERS = frozenset(
    {"input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens", "max_tokens"}
)


def _hide(key: str, value: Any) -> bool:
    if key in _COUNTERS and isinstance(value, int) and not isinstance(value, bool):
        return False
    return bool(_SECRET_KEY.search(key)) and value not in (None, "")


def redact_text(text: str) -> str:
    return _KNOWN.sub(REDACTED, _SK.sub(REDACTED, _BEARER.sub(REDACTED, text)))


def _secrets(text: str) -> list[str]:
    """What is surely a credential. Narrower than ``redact_text`` (which may hide ordinary words such as "basic
    implementation"), so it can be applied to source code: a bare prefix match also needs a digit."""
    found = [m.group(0) for m in _KNOWN.finditer(text)]
    for pattern in (_SK, _BEARER):
        found += [m.group(0) for m in pattern.finditer(text) if any(c.isdigit() for c in m.group(0))]
    return found


def hide_secrets(text: str) -> str:
    for secret in sorted(_secrets(text), key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    return text


def adds_secret(before: str, after: str) -> bool:
    """``after`` holds a credential ``before`` did not, or a placeholder where ``before`` had the real value."""
    return any(s not in before for s in _secrets(after)) or (
        after.count(REDACTED) > before.count(REDACTED) and bool(_secrets(before))
    )


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: (REDACTED if _hide(str(k), v) else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
