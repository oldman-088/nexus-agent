"""A demo model whose behaviour a test overrides per prompt (return None to use the demo script)."""

from __future__ import annotations

from collections.abc import Callable

from app.connections.demo import DemoConnection


class FuncConnection(DemoConnection):
    def __init__(self, handler: Callable[[str, str], str | None], delay_ms: int = 0) -> None:
        super().__init__("conn_func", delay_ms)
        self.handler = handler
        self.prompts: list[str] = []

    def _reply(self, user: str, system: str) -> str:
        self.prompts.append(user)
        out = self.handler(user, system)
        return out if out is not None else super()._reply(user, system)
