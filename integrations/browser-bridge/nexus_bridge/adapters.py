"""Provider adapters as data: YAML files validated by packages/contracts/adapter.schema.json.

Shipped adapters live in ``integrations/userscript/adapters``. Edits from the adapter editor are saved as
overrides in ``<state_dir>/adapters`` so the shipped files stay untouched and a reset is always possible.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft7Validator

from .store import StateStore, _atomic_write

logger = logging.getLogger("nexus.bridge.adapters")


class AdapterError(Exception):
    def __init__(self, message: str, errors: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.errors = errors or []


@dataclass
class Adapter:
    data: dict[str, Any]
    yaml_text: str
    overridden: bool

    @property
    def id(self) -> str:
        return str(self.data["id"])

    @property
    def origins(self) -> list[str]:
        return [str(o) for o in self.data.get("origins", [])]

    @property
    def enabled(self) -> bool:
        return bool(self.data.get("enabled"))

    @property
    def real_provider(self) -> bool:
        return bool(self.data.get("real_provider"))


class AdapterRegistry:
    def __init__(self, shipped_dir: Path, schema_path: Path, store: StateStore) -> None:
        self.shipped_dir = shipped_dir
        self.override_dir = store.dir / "adapters"
        self.store = store
        self.validator = Draft7Validator(json.loads(schema_path.read_text(encoding="utf-8")))
        self._adapters: dict[str, Adapter] = {}
        self.reload()

    # ------------------------------------------------------------------ loading / validation
    def parse(self, yaml_text: str) -> dict[str, Any]:
        try:
            data = yaml.safe_load(yaml_text)
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            where = f" (line {mark.line + 1})" if mark is not None else ""
            raise AdapterError(f"YAML syntax error{where}", [{"path": "", "message": str(exc)[:300]}]) from exc
        if not isinstance(data, dict):
            raise AdapterError("The adapter must be a YAML mapping.")
        errors = [
            {"path": "/".join(str(p) for p in err.absolute_path), "message": err.message[:300]}
            for err in sorted(self.validator.iter_errors(data), key=lambda e: list(e.absolute_path))
        ]
        if errors:
            raise AdapterError("The adapter does not match the schema.", errors)
        return data

    def reload(self) -> None:
        adapters: dict[str, Adapter] = {}
        for path in sorted(self.shipped_dir.glob("*.yaml")):
            text = path.read_text(encoding="utf-8")
            try:
                data = self.parse(text)
            except AdapterError as exc:
                logger.error("shipped adapter %s is invalid: %s", path.name, exc.message)
                continue
            adapters[str(data["id"])] = Adapter(data=data, yaml_text=text, overridden=False)
        if self.override_dir.exists():
            for path in sorted(self.override_dir.glob("*.yaml")):
                text = path.read_text(encoding="utf-8")
                try:
                    data = self.parse(text)
                except AdapterError:
                    logger.warning("adapter override %s is invalid and was ignored", path.name)
                    continue
                if data["id"] in adapters:
                    adapters[str(data["id"])] = Adapter(data=data, yaml_text=text, overridden=True)
        self._adapters = adapters

    # ------------------------------------------------------------------ access
    def all(self) -> list[Adapter]:
        return [self._adapters[k] for k in sorted(self._adapters)]

    def get(self, adapter_id: str) -> Adapter | None:
        return self._adapters.get(adapter_id)

    def update(self, adapter_id: str, yaml_text: str) -> Adapter:
        if adapter_id not in self._adapters:
            raise AdapterError("Unknown adapter.")
        data = self.parse(yaml_text)
        if data["id"] != adapter_id:
            raise AdapterError(
                "The adapter id cannot be changed.", [{"path": "id", "message": "must stay " + adapter_id}]
            )
        self.override_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        _atomic_write(self.override_dir / f"{adapter_id}.yaml", yaml_text)
        adapter = Adapter(data=data, yaml_text=yaml_text, overridden=True)
        self._adapters[adapter_id] = adapter
        return adapter

    def reset(self, adapter_id: str) -> Adapter | None:
        path = self.override_dir / f"{adapter_id}.yaml"
        if path.exists():
            path.unlink()
        self.reload()
        return self.get(adapter_id)

    # ------------------------------------------------------------------ policy
    def terms_ok(self, adapter: Adapter, origin: str) -> bool:
        if not adapter.real_provider:
            return True
        confirmation = self.store.state.terms.get(adapter.id)
        return confirmation is not None and origin in confirmation.origins

    def usable_for_origin(self, origin: str) -> Adapter | None:
        """The enabled adapter that owns ``origin``, if its terms are confirmed (or it is not a real provider)."""
        for adapter in self.all():
            if adapter.enabled and origin in adapter.origins and self.terms_ok(adapter, origin):
                return adapter
        return None

    def allowed_page_origins(self) -> set[str]:
        return {o for a in self.all() for o in a.origins if a.enabled and self.terms_ok(a, o)}
