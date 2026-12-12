"""Bridge settings. The bind host is always 127.0.0.1; it is not configurable on purpose."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BIND_HOST = "127.0.0.1"
REPO_ROOT = Path(__file__).resolve().parents[3]

DEFAULT_APP_ORIGINS = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
    "app://nexus",
)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw.isdigit() else default


def _env_list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return tuple(item.strip().rstrip("/") for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    port: int = 4317
    state_dir: Path = field(default_factory=lambda: Path.home() / ".nexus" / "bridge")
    adapters_dir: Path = REPO_ROOT / "integrations" / "userscript" / "adapters"
    adapter_schema: Path = REPO_ROOT / "packages" / "contracts" / "adapter.schema.json"
    userscript_bundle: Path = REPO_ROOT / "integrations" / "userscript" / "dist" / "nexus.body.js"
    min_script_version: str = "0.1.0"
    app_origins: tuple[str, ...] = DEFAULT_APP_ORIGINS
    pairing_ttl_s: int = 300
    pairing_max_attempts: int = 5
    session_ttl_s: int = 120
    heartbeat_interval_ms: int = 15_000
    hello_timeout_s: float = 10.0
    default_request_timeout_ms: int = 600_000
    default_command_timeout_ms: int = 60_000
    # How long a page that reloaded mid-answer may take to reconnect and finish its request before it ends as uncertain.
    resume_grace_s: float = 120.0
    # Finished idempotency records are removed after this long; uncertain and unfinished ones never are.
    idempotency_retention_s: float = 14 * 24 * 3600
    cdp_url: str | None = None
    chrome_path: str | None = None
    cdp_port: int = 9333

    @classmethod
    def from_env(cls) -> Settings:
        base = cls()
        state_dir = os.environ.get("NEXUS_BRIDGE_STATE_DIR")
        adapters_dir = os.environ.get("NEXUS_BRIDGE_ADAPTERS_DIR")
        bundle = os.environ.get("NEXUS_USERSCRIPT_BUNDLE")
        return cls(
            port=_env_int("NEXUS_BRIDGE_PORT", base.port),
            state_dir=Path(state_dir).expanduser() if state_dir else base.state_dir,
            adapters_dir=Path(adapters_dir).expanduser() if adapters_dir else base.adapters_dir,
            userscript_bundle=Path(bundle).expanduser() if bundle else base.userscript_bundle,
            idempotency_retention_s=float(
                os.environ.get("NEXUS_IDEMPOTENCY_RETENTION_S", base.idempotency_retention_s)
            ),
            min_script_version=os.environ.get("NEXUS_MIN_SCRIPT_VERSION", base.min_script_version),
            app_origins=_env_list("NEXUS_APP_ORIGINS", base.app_origins),
            session_ttl_s=_env_int("NEXUS_SESSION_TTL_S", base.session_ttl_s),
            heartbeat_interval_ms=_env_int("NEXUS_HEARTBEAT_MS", base.heartbeat_interval_ms),
            cdp_url=os.environ.get("NEXUS_CDP_URL") or None,
            chrome_path=os.environ.get("NEXUS_CHROME_PATH") or None,
            cdp_port=_env_int("NEXUS_CDP_PORT", base.cdp_port),
        )
