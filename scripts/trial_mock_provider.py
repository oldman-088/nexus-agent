"""A stand-in for the Claude API on this machine, to rehearse the first run without a provider (MOCK).

    .venv/bin/python3 scripts/trial_mock_provider.py --log /tmp/mock.jsonl
    NEXUS_TRIAL_MOCK_PORT=4600 sh scripts/start_trial_backend.sh

The real connector talks to it, so everything but the model is the real path. It plays the manager, the workers and
the reviewer for the first two goals of docs/FIRST_REAL_RUN_AR.md with prepared answers: it proves the plumbing, not
that a model will do the work. It listens on 127.0.0.1 only.

``--delays FILE`` (JSON such as {"worker": 30, "planner": 20, "slow_check": 45}) is read on every request, to hold a
call or a check open while the emergency stop is pressed. Every request is logged: when it arrived, when it ended,
and whether NEXUS hung up first.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app.workforce import prompts as P

ROLES = {
    P.FORMATION: "formation",
    P.PLANNER: "planner",
    P.WORKER: "worker",
    P.REVIEWER: "reviewer",
}

PRICING = '''"""Prices in cents, as integers."""

PRICES: dict[str, int] = {"apple": 40, "bread": 250, "milk": 120}


def price_of(sku: str) -> int:
    if sku not in PRICES:
        raise KeyError(sku)
    return PRICES[sku]


def apply_discount(cents: int, percent: int) -> int:
    """The price after taking ``percent`` off (0 to 100)."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    return cents - cents * percent // 100
'''

PRICING_TESTS = """import pytest
from pricing import apply_discount, price_of


def test_price_of_a_known_item():
    assert price_of("bread") == 250


def test_unknown_item():
    with pytest.raises(KeyError):
        price_of("gold")


def test_discount():
    assert apply_discount(200, 25) == 150


@pytest.mark.parametrize("percent", [-1, 101])
def test_a_percent_outside_the_range_is_refused(percent):
    with pytest.raises(ValueError):
        apply_discount(100, percent)
"""

PLANS = {
    "one": [("t1", "Guard apply_discount", "Change pricing.py and test_pricing.py", [])],
    "three": [
        ("t1", "Add low_stock", "Change inventory.py and add test_low_stock.py", []),
        ("t2", "Add total_with_tax", "Change pricing.py and add test_tax.py", []),
        ("t3", "Document both", "Change README.md", ["t1", "t2"]),
    ],
}

LOW_STOCK = """

    def low_stock(self, threshold: int) -> list[str]:
        return sorted(sku for sku, quantity in self._stock.items() if quantity < threshold)
"""
TAX = """

def total_with_tax(cents: int, tax_percent: int) -> int:
    return (cents * (100 + tax_percent) + 50) // 100
"""


def files_for(title: str, source: Path, slow_check: int) -> dict[str, str]:
    def original(name: str) -> str:
        return (source / name).read_text(encoding="utf-8")

    if title == "Guard apply_discount":
        files = {"pricing.py": PRICING, "test_pricing.py": PRICING_TESTS}
    elif title == "Add low_stock":
        files = {
            "inventory.py": original("inventory.py") + LOW_STOCK,
            "test_low_stock.py": (
                "from inventory import Inventory\n\n\ndef test_low_stock():\n    inv = Inventory()\n"
                '    inv.add("b", 1)\n    inv.add("a", 1)\n    assert inv.low_stock(2) == ["a", "b"]\n'
            ),
        }
    elif title == "Add total_with_tax":
        files = {
            "pricing.py": original("pricing.py") + TAX,
            "test_tax.py": (
                "from pricing import total_with_tax\n\n\ndef test_tax():\n    assert total_with_tax(250, 7) == 268\n"
            ),
        }
    else:
        files = {"README.md": original("README.md") + "\n`low_stock(threshold)` and `total_with_tax(cents, tax)`.\n"}
    if slow_check:
        name = "test_slow_" + re.sub(r"\W+", "_", title.lower()) + ".py"
        files[name] = f"import time\n\n\ndef test_slow():\n    time.sleep({slow_check})\n"
    return files


class Mock:
    def __init__(self, source: Path, log: Path, delays: Path | None) -> None:
        self.source, self.log, self.delays = source, log, delays
        self.lock = threading.Lock()
        self.count = 0

    def settings(self) -> dict[str, Any]:
        if self.delays is None or not self.delays.is_file():
            return {}
        data: dict[str, Any] = json.loads(self.delays.read_text() or "{}")
        return data

    def note(self, **entry: Any) -> None:
        with self.lock, self.log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": round(time.time(), 2), **entry}, ensure_ascii=False) + "\n")

    def reply(self, user: str) -> tuple[str, dict[str, Any]]:
        head = user.splitlines()[0]
        if head == P.FORMATION:
            workers = 2 if "low_stock" in user else 1
            need = {"role": "coder", "skills": [], "workers": workers, "reason": "python"}
            return json.dumps({"complexity": "complex" if workers > 1 else "simple", "needs": [need]}), {}
        if head == P.PLANNER:
            plan = PLANS["three" if "low_stock" in user else "one"]
            tasks = [{"id": i, "title": t, "description": d, "role": "coder", "depends_on": a} for i, t, d, a in plan]
            return json.dumps({"parallel": 2, "tasks": tasks}), {}
        if head == P.WORKER:
            return self.work(user)
        if head == P.REVIEWER:
            return json.dumps({"verdict": "approve", "summary": "MOCK review: looks right", "comments": []}), {}
        return "MOCK: noted.", {}

    def work(self, user: str) -> tuple[str, dict[str, Any]]:
        title = next((t for plan in PLANS.values() for _i, t, _d, _a in plan if t in user), "")
        if not title:
            return "FINAL: MOCK has no prepared answer for this task", {}
        files = files_for(title, self.source, int(self.settings().get("slow_check", 0)))
        first = next(iter(files))
        done = set(re.findall(r'^Step \d+: write .*?"path": "([^"]+)"', user, re.M))
        info: dict[str, Any] = {"task": title}
        if not re.search(r"^Step \d+: read ", user, re.M):
            return "ACTION: " + json.dumps({"tool": "read", "input": {"path": first}}), info
        # what the read step showed proves the worker works on the seeded files, not on an empty repository
        info["saw_seed"] = any(line in user for line in ("class Inventory", "def apply_discount", "A very small shop"))
        for path, content in files.items():
            if path not in done:
                return "ACTION: " + json.dumps({"tool": "write", "input": {"path": path, "content": content}}), info
        if not re.search(r"^Step \d+: run ", user, re.M):
            run = {"tool": "run", "input": {"commands": ["python3 -m pytest -q"]}}
            return "ACTION: " + json.dumps(run), info
        return f"FINAL: MOCK worker finished {title}", info


def handler(mock: Mock) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            model = self.path.split("?")[0].rsplit("/", 1)[-1]
            body = json.dumps(
                {"type": "model", "id": model, "display_name": "MOCK", "created_at": "2026-01-01T00:00:00Z"}
            ).encode()
            mock.note(event="health", model=model)
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def event(self, name: str, data: dict[str, Any]) -> None:
            self.wfile.write(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n".encode())
            self.wfile.flush()

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            user = str(body["messages"][-1]["content"])
            model = body["model"]
            role = ROLES.get(user.splitlines()[0], "other")
            text, info = mock.reply(user)
            with mock.lock:
                mock.count += 1
                n = mock.count
            sent = {"event": "start", "n": n, "role": role, "model": model, "max_tokens": body.get("max_tokens")}
            mock.note(**sent, key_sent=bool(self.headers.get("x-api-key")), **info)
            usage = {"input_tokens": len(json.dumps(body)) // 4, "output_tokens": 1}
            try:
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("connection", "close")
                self.end_headers()
                message = {"id": f"msg_{n}", "type": "message", "role": "assistant", "model": model, "content": []}
                self.event(
                    "message_start",
                    {"message": {**message, "stop_reason": None, "stop_sequence": None, "usage": usage}},
                )
                until = time.monotonic() + float(mock.settings().get(role, 0))
                while time.monotonic() < until:
                    time.sleep(0.25)
                    self.event("ping", {})
                self.event("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}})
                self.event("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text}})
                self.event("content_block_stop", {"index": 0})
                end = {"stop_reason": "end_turn", "stop_sequence": None}
                self.event("message_delta", {"delta": end, "usage": {"output_tokens": len(text) // 4}})
                self.event("message_stop", {})
                mock.note(event="end", n=n, role=role, outcome="completed")
            except (BrokenPipeError, ConnectionResetError):
                mock.note(event="end", n=n, role=role, outcome="hung_up")
            self.close_connection = True

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--port", type=int, default=4600)
    ap.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[2] / "nexus-trial-repo")
    ap.add_argument("--log", type=Path, required=True)
    ap.add_argument("--delays", type=Path)
    args = ap.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(Mock(args.source, args.log, args.delays)))
    print(f"MOCK Claude API on http://127.0.0.1:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
