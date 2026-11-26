"""Validate every adapter YAML shipped in integrations/userscript/adapters against the JSON schema."""

from __future__ import annotations

import json
import sys

import yaml
from jsonschema import Draft7Validator
from nexus_bridge.config import Settings


def main() -> int:
    settings = Settings.from_env()
    schema = json.loads(settings.adapter_schema.read_text(encoding="utf-8"))
    validator = Draft7Validator(schema)
    failed = 0
    paths = sorted(settings.adapters_dir.glob("*.yaml"))
    for path in paths:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        errors = sorted(validator.iter_errors(document), key=lambda e: list(e.path))
        for err in errors:
            failed += 1
            where = "/".join(str(p) for p in err.path) or "/"
            print(f"FAIL {path.name} {where}: {err.message}")
    print(f"{len(paths)} adapter files checked, {failed} problem(s)")
    return 1 if failed or not paths else 0


if __name__ == "__main__":
    sys.exit(main())
