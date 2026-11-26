"""Run the backend: ``python -m app``. Always binds 127.0.0.1."""

from __future__ import annotations

import json
import logging
import sys
import time

import uvicorn

from app.core.config import BIND_HOST, Settings
from app.main import create_app


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("run_id", "paused"):  # ids and counts only: never prompts, replies or secrets
            if hasattr(record, key):
                data[key] = getattr(record, key)
        return json.dumps(data)


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    settings = Settings.from_env()
    print(json.dumps({"event": "backend_listening", "url": f"http://{BIND_HOST}:{settings.port}"}), flush=True)
    uvicorn.run(
        create_app(settings), host=BIND_HOST, port=settings.port, log_level="warning", timeout_graceful_shutdown=2
    )


if __name__ == "__main__":
    main()
