"""The bridge's outbound messages must validate against the schema the userscript uses."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft7Validator
from nexus_bridge import protocol as p
from nexus_bridge.config import REPO_ROOT
from referencing import Registry, Resource

CONTRACTS = REPO_ROOT / "packages" / "contracts"


def _validator() -> Draft7Validator:
    adapter = json.loads((CONTRACTS / "adapter.schema.json").read_text())
    schema = json.loads((CONTRACTS / "bridge-to-userscript.schema.json").read_text())
    registry: Registry[Any] = Registry().with_resources(
        [
            ("https://nexus.local/schemas/adapter.schema.json", Resource.from_contents(adapter)),
            ("https://nexus.local/schemas/bridge-to-userscript.schema.json", Resource.from_contents(schema)),
        ]
    )
    return Draft7Validator(schema, registry=registry)


def _mock_adapter() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((REPO_ROOT / "integrations/userscript/adapters/mock.yaml").read_text())
    return data


SAMPLES: list[dict[str, Any]] = [
    p.PairingRequiredOut().model_dump(),
    {"type": "pair_failed", "reason": "bad_code"},
    p.PairedOut(device_id="dev_1", credential="c" * 40).model_dump(),
    p.WelcomeOut(
        tab_id="tab_1",
        session_token="t" * 30,
        session_expires_in_ms=120000,
        heartbeat_interval_ms=15000,
        adapter=_mock_adapter(),
        paused=False,
    ).model_dump(),
    p.HeartbeatAckOut(session_token="t" * 30, session_expires_in_ms=120000).model_dump(),
    p.AdapterOut(adapter=_mock_adapter()).model_dump(),
    p.PromptOut(request_id="req_1", idempotency_key="k" * 10, text="hello", timeout_ms=1000).model_dump(),
    p.CommandOut(request_id="req_2", name="select_repo", args={"repo": "acme/web"}, timeout_ms=1000).model_dump(),
    p.ResumedOut().model_dump(),
    p.AttentionOut().model_dump(),
    p.RotateOut(device_id="dev_1", credential="c" * 40).model_dump(),
]


@pytest.mark.parametrize("message", SAMPLES, ids=[m["type"] for m in SAMPLES])
def test_outbound_messages_match_schema(message: dict[str, Any]) -> None:
    errors = list(_validator().iter_errors(message))
    assert not errors, [e.message for e in errors]


def test_every_outbound_model_has_a_sample() -> None:
    sampled = {m["type"] for m in SAMPLES}
    for model in p.OUTBOUND_MODELS:
        assert model.model_fields["type"].default in sampled


def test_shipped_adapters_are_valid() -> None:
    schema = json.loads((CONTRACTS / "adapter.schema.json").read_text())
    for path in sorted(Path(REPO_ROOT / "integrations/userscript/adapters").glob("*.yaml")):
        errors = list(Draft7Validator(schema).iter_errors(yaml.safe_load(path.read_text())))
        assert not errors, (path.name, [e.message for e in errors])
