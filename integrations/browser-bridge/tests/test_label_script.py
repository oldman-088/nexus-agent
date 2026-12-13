"""The window label must never fight a page over its title (it froze the owner's browser on a real site)."""

from __future__ import annotations

import shutil
import subprocess

import pytest
from nexus_bridge.liveview import label_script

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs node to run the page script")

# A page that puts its own title back whenever something else changes it, as site frameworks do. The writes are
# capped here only so that a fighting script fails the test instead of hanging it.
PAGE = """
let title = "Site"; let writes = 0; const observers = [];
globalThis.window = globalThis;
globalThis.MutationObserver = class {
  constructor(cb) { this.cb = cb; }
  observe() { observers.push(this); }
  disconnect() { observers.splice(observers.indexOf(this), 1); }
};
globalThis.document = {
  documentElement: {},
  get title() { return title; },
  set title(v) { writes += 1; title = v; if (writes < 500) queueMicrotask(() => observers.forEach((o) => o.cb())); },
};
if (RESTORES) new MutationObserver(() => { if (document.title !== "Site") document.title = "Site"; }).observe();
for (let pass = 0; pass < PASSES; pass++) (0, eval)(SCRIPT);
setTimeout(() => console.log(writes + " " + title), 20);
"""


def run(passes: int, restores: bool, name: str = "trial") -> tuple[int, str]:
    setup = f"const SCRIPT={label_script(name)!r}; const PASSES={passes}; const RESTORES={str(restores).lower()};"
    args = [str(NODE), "-e", setup + PAGE]
    done = subprocess.run(args, capture_output=True, text=True, timeout=30, check=True)  # noqa: S603 - fixed program
    writes, title = done.stdout.strip().split(" ", 1)
    return int(writes), title


def test_a_page_that_restores_its_title_gets_one_write_per_pass_and_no_loop() -> None:
    writes, _title = run(passes=3, restores=True)
    assert writes <= 6  # ours and the page's answer, once per pass


def test_the_window_is_titled_with_the_profile_name() -> None:
    assert run(passes=2, restores=False) == (1, "trial")
