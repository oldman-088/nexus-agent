"""Secret redaction for event payloads, audit details and logs."""

from __future__ import annotations

import re
from typing import Any

_SECRET_KEY = re.compile(r"(pass(word)?|secret|token|api[_-]?key|authorization|cookie|credential)", re.I)
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_SK = re.compile(r"\b(sk|key|tok)-[A-Za-z0-9_-]{12,}\b")
REDACTED = "[redacted]"


def redact_text(text: str) -> str:
    return _SK.sub(REDACTED, _BEARER.sub(REDACTED, text))


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: (REDACTED if _SECRET_KEY.search(str(k)) and v not in (None, "") else redact(v)) for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
