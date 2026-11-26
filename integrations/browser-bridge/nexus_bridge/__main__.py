"""Run the bridge: ``python -m nexus_bridge``. Always binds 127.0.0.1."""

from __future__ import annotations

import json
import logging
import sys
import time

import uvicorn

from .app import create_app
from .config import BIND_HOST, Settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
                "level": record.levelname,
                "logger": record.name,
                "msg": record.getMessage(),
            }
        )


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    settings = Settings.from_env()
    app = create_app(settings)
    print(json.dumps({"event": "bridge_listening", "url": f"http://{BIND_HOST}:{settings.port}"}), flush=True)
    # Open sockets (tabs, the app, live view, SSE) must not delay shutdown: give them 2 seconds to close.
    uvicorn.run(
        app,
        host=BIND_HOST,
        port=settings.port,
        log_level="warning",
        ws="websockets",
        timeout_graceful_shutdown=2,
    )


if __name__ == "__main__":
    main()
