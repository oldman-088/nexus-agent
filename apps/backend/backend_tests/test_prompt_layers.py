"""The three prompt layers: shared, team type, team facts filled in."""

from __future__ import annotations

import pytest
from app.connections.base import ChatMessage, flatten_messages
from app.workforce import layers, prompts


def test_manager_text_fills_every_placeholder() -> None:
    text = layers.manager_text(
        [("coder", ["python"]), ("coder", [])], mode="parallel", max_concurrent=2, tools="- read_file"
    )
    assert "{{" not in text and "- coder: python" in text and "up to 2 workers" in text and "- read_file" in text
    assert "<untrusted_data>" in text and "<language>" in text  # the shared layer comes last
    assert "ACTION:" in text and "FINAL:" in text  # parser words untouched


def test_sequential_mode_text() -> None:
    assert "one task runs at a time" in layers.manager_text([("coder", [])], mode="sequential")


def test_missing_value_is_an_error() -> None:
    with pytest.raises(KeyError):
        layers.render("hello {{who}}")


def test_osint_template_is_not_enabled() -> None:
    assert (layers.ROOT / "teams" / "osint" / "manager.md").exists()
    with pytest.raises(ValueError):
        layers.team_template("osint", "manager")


def test_planner_and_worker_prompts_use_the_files() -> None:
    p = prompts.planner_prompt("Build x", [], [("coder", ["python"])], 5)
    assert "Do exactly what the owner asked" in p and "{{" not in p
    w = prompts.worker_prompt("Build x", "t1", "T", "d", 1, [], None)
    assert "Write only the files you own" in w and "<<<FILE" in w


def test_browser_prompt_has_no_system_label_and_no_empty_user() -> None:
    msgs = [ChatMessage(role="system", content="Rules."), ChatMessage(role="user", content="")]
    out = flatten_messages(msgs, plain=True)
    assert out == "Rules." and "User:" not in out and "My instructions" not in out
    both = flatten_messages([msgs[0], ChatMessage(role="user", content="Hi")], plain=True)
    assert both == "Rules.\n\nUser:\nHi"  # the turn labels of a conversation stay
