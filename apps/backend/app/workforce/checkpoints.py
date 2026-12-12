"""The saved state of a worker's working session, so that an interrupted attempt continues from its last step.

One small JSON file per task under the backend's private state folder, replaced atomically after every step. It holds
what the session itself holds (steps, files written, the model's last reply); the database stays the authority on
whether the attempt is still the same one (``ident``)."""

from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# restarts in a row, without finishing a step, after which an attempt is counted like any other
MAX_RESUMES = 3


class Checkpoints:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, mission_id: str, task_id: str) -> Path:
        return self.root / mission_id / f"{task_id}.json"

    def load(self, mission_id: str, task_id: str, ident: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """The saved state, or None: nothing saved, unreadable, or (with ``ident``) saved by a different attempt."""
        try:
            data = json.loads(self._path(mission_id, task_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            log.warning("unreadable session checkpoint ignored", extra={"run_id": mission_id})
            return None
        if not isinstance(data, dict) or not isinstance(data.get("ident"), dict):
            return None
        if ident is not None and data["ident"] != ident:
            return None
        return data

    def save(self, mission_id: str, task_id: str, ident: dict[str, Any], state: dict[str, Any]) -> None:
        path = self._path(mission_id, task_id)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"ident": ident, "state": state}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    def take_resume(self, mission_id: str, task_id: str, attempt: int) -> bool:
        """After a restart: may this attempt continue from its saved session? Counts the try; the next saved step
        resets the count."""
        data = self.load(mission_id, task_id)
        if data is None or data["ident"].get("attempt") != attempt:
            return False
        tries = int(data["state"].get("resumes", 0)) + 1
        if tries > MAX_RESUMES:
            self.drop(mission_id, task_id)
            return False
        data["state"]["resumes"] = tries
        self.save(mission_id, task_id, data["ident"], data["state"])
        return True

    def drop(self, mission_id: str, task_id: str) -> None:
        self._path(mission_id, task_id).unlink(missing_ok=True)

    def drop_mission(self, mission_id: str) -> None:
        shutil.rmtree(self.root / mission_id, ignore_errors=True)
