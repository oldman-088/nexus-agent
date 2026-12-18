"""Backend settings. Plain environment variables (NEXUS_*); safe local defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BIND_HOST = "127.0.0.1"  # the local backend never listens on another interface


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    port: int = 4318
    state_dir: Path = field(default_factory=lambda: Path.home() / ".nexus" / "backend")
    database_url: str = ""  # empty -> SQLite file in state_dir
    bridge_url: str = "http://127.0.0.1:4317"
    bridge_state_dir: Path = field(default_factory=lambda: Path.home() / ".nexus" / "bridge")
    bridge_token: str = ""  # empty -> read <bridge_state_dir>/api-token
    app_origins: tuple[str, ...] = (
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
        "app://nexus",
    )
    access_ttl_s: int = 900
    refresh_ttl_s: int = 30 * 24 * 3600
    worker_heartbeat_s: float = 2.0
    step_timeout_s: float = 600.0
    auto_resume: bool = True  # missions interrupted by a restart continue on their own
    api_connections_enabled: bool = False  # the OpenAI-compatible connection stays off until the owner enables it
    rate_limit_per_minute: int = 3000  # per signed-in session (or address); 0 turns it off
    otlp_endpoint: str = ""  # OpenTelemetry traces are exported only when set
    browser_tool: bool = False  # browser_read exists only when the owner turns it on; see docs/BROWSER_TOOL.md
    shared_loop_policy: bool = False  # chat runs ask runtimes/policy when to stop; see docs/ARCHITECTURE_EXECUTION.md
    # How big a project may be when a mission imports it (the importer's own numbers are these defaults).
    import_max_files: int = 2000
    import_max_total_bytes: int = 5_000_000
    import_max_file_bytes: int = 200_000

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite+aiosqlite:///{self.state_dir / 'nexus.db'}"

    @classmethod
    def from_env(cls) -> Settings:
        d = cls()
        origins = os.environ.get("NEXUS_APP_ORIGINS")
        return cls(
            port=int(_env("NEXUS_BACKEND_PORT", str(d.port))),
            state_dir=Path(_env("NEXUS_BACKEND_STATE_DIR", str(d.state_dir))).expanduser(),
            database_url=_env("NEXUS_DATABASE_URL", ""),
            bridge_url=_env("NEXUS_BRIDGE_URL", d.bridge_url).rstrip("/"),
            bridge_state_dir=Path(_env("NEXUS_BRIDGE_STATE_DIR", str(d.bridge_state_dir))).expanduser(),
            bridge_token=_env("NEXUS_BRIDGE_TOKEN", ""),
            app_origins=tuple(o for o in origins.split(",") if o) if origins else d.app_origins,
            access_ttl_s=int(_env("NEXUS_ACCESS_TTL_S", str(d.access_ttl_s))),
            step_timeout_s=float(_env("NEXUS_STEP_TIMEOUT_S", str(d.step_timeout_s))),
            auto_resume=_env("NEXUS_AUTO_RESUME", "1") not in ("0", "false", "no"),
            rate_limit_per_minute=int(_env("NEXUS_RATE_LIMIT", str(d.rate_limit_per_minute))),
            otlp_endpoint=_env("NEXUS_OTLP_ENDPOINT", ""),
            browser_tool=_env("NEXUS_BROWSER_TOOL", "0") in ("1", "true", "yes"),
            shared_loop_policy=_env("NEXUS_SHARED_LOOP_POLICY", "0") in ("1", "true", "yes"),
            import_max_files=int(_env("NEXUS_IMPORT_MAX_FILES", str(d.import_max_files))),
            import_max_total_bytes=int(_env("NEXUS_IMPORT_MAX_TOTAL_BYTES", str(d.import_max_total_bytes))),
            import_max_file_bytes=int(_env("NEXUS_IMPORT_MAX_FILE_BYTES", str(d.import_max_file_bytes))),
        )
