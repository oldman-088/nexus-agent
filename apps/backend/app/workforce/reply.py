"""The worker's file reply: markers, not JSON.

    <<<SUMMARY>>> ... <<<END SUMMARY>>>
    <<<FILE path="a.py">>> ... <<<END FILE>>>      (once per file, the whole file)
    <<<DELETE path="old.py">>>
    <<<RUN>>> ... <<<END RUN>>>
    <<<END REPLY>>>

A chat page is read as it is DRAWN, not as the model typed it. The prompt asks for the whole reply inside a ``~~~~~~~~``
fence; the page turns that into a code block, the fence lines vanish and the block's language label (``text``) is
glued in front of the first line. Without the block the page eats indentation and ``__name__`` while every marker
stays where it was, so a reply from a page is only trusted when it shows that it was inside a code block. Nothing is
half accepted: any doubt about one block refuses the whole reply."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

MAX_RUN_COMMANDS = 3

_START = "<<<SUMMARY>>>"
_END_REPLY = "<<<END REPLY>>>"
_END_FILE = "<<<END FILE>>>"
_FILE = re.compile(r'^<<<FILE path="([^"\n]+)">>>$')
_DELETE = re.compile(r'^<<<DELETE path="([^"\n]+)">>>$')
_FENCE = re.compile(r"^\s*(~{3,}|`{3,})[\w.-]*\s*$")
_PAGE_LABEL = "text"  # what Arena prints for a code block that names no language


class ReplyError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


@dataclass
class FileReply:
    summary: str
    files: list[dict[str, str]] = field(default_factory=list)
    delete: list[str] = field(default_factory=list)
    run: list[str] = field(default_factory=list)


def looks_like_blocks(text: str) -> bool:
    return _START in text or "<<<FILE " in text


def _find_start(lines: list[str], from_page: bool) -> int:
    """The line that opens the reply (``<<<SUMMARY>>>`` at its end; anything may stand before it)."""
    for i, line in enumerate(lines):
        if not line.rstrip().endswith(_START):
            continue
        if not from_page:
            return i
        before = line.rstrip()[: -len(_START)]
        previous = next((x for x in reversed(lines[:i]) if x.strip()), "")
        if before.endswith(_PAGE_LABEL) or (not before and _FENCE.match(previous)):
            return i
        raise ReplyError(
            "NO_WRAPPER",
            "The reply was not inside one block fenced by ~~~~~~~~ lines, so the page changed its text.",
        )
    raise ReplyError("NO_SUMMARY", "No <<<SUMMARY>>> line was found.")


def parse_file_reply(text: str, *, from_page: bool = False) -> FileReply:
    lines = text.replace("\r\n", "\n").split("\n")
    start = _find_start(lines, from_page)
    summary: list[str] | None = []
    reply = FileReply("")
    seen: set[str] = set()
    path: str | None = None  # the file being read
    body: list[str] = []
    running = False
    ended = False

    def once(p: str) -> str:
        if p in seen:
            raise ReplyError("DUPLICATE_PATH", f"{p} appears twice.")
        seen.add(p)
        return p

    for number, raw in enumerate(lines[start + 1 :], start + 2):
        line = raw.rstrip()
        if path is not None:
            if line == _END_FILE:
                reply.files.append({"path": path, "content": "\n".join(body) + "\n" if body else ""})
                path, body = None, []
            elif _FILE.match(line) or line.startswith(_END_REPLY):
                raise ReplyError("TRUNCATED_FILE", f"The block for {path} was not closed with {_END_FILE}.")
            else:
                body.append(raw)
            continue
        if summary is not None:
            if line == "<<<END SUMMARY>>>":
                reply.summary, summary = "\n".join(summary).strip(), None
            elif line.startswith("<<<"):
                raise ReplyError("NO_SUMMARY", "The <<<SUMMARY>>> block was not closed.")
            else:
                summary.append(line)
            continue
        if running:
            if line == "<<<END RUN>>>":
                running = False
            elif line.strip():
                reply.run.append(line.strip())
            continue
        if line.startswith(_END_REPLY):  # anything after it is the model talking
            ended = True
            break
        if m := _FILE.match(line):
            path = once(m.group(1))
        elif m := _DELETE.match(line):
            reply.delete.append(once(m.group(1)))
        elif line == "<<<RUN>>>":
            running = True
        elif line == _END_FILE:
            raise ReplyError("STRAY_END", f"{_END_FILE} on line {number} closes no block.")
        elif line.strip():
            raise ReplyError("STRAY_TEXT", f"Line {number} is outside every block: {line[:60]!r}.")
    if path is not None:
        raise ReplyError("TRUNCATED_FILE", f"The block for {path} was not closed: the reply was cut off.")
    if summary is not None or not ended:
        raise ReplyError("TRUNCATED_REPLY", f"The reply ended before its {_END_REPLY} line: it was cut off.")
    if not reply.files and not reply.delete:
        raise ReplyError("NO_FILES", "No <<<FILE>>> block was found.")
    if len(reply.run) > MAX_RUN_COMMANDS:
        raise ReplyError("TOO_MANY_COMMANDS", f"At most {MAX_RUN_COMMANDS} commands may be listed.")
    return reply


def check_ownership(reply: FileReply, owns: list[str], edits_tests: bool, existing: set[str]) -> None:
    """A task with a list of its own files writes only those, and existing tests stay unless it says otherwise."""
    touched = [f["path"] for f in reply.files] + reply.delete
    for p in touched:
        if owns and p not in owns:
            raise ReplyError("NOT_OWNED", f"{p} is not one of this task's files ({', '.join(owns)}).")
        if owns and not edits_tests and p in existing and is_test_file(p):
            raise ReplyError("TEST_EDIT", f"{p} is an existing test; this task may not change it.")


def is_test_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return bool(re.match(r"(test_.*|.*_test|conftest)\.py$|.*\.(test|spec)\.[jt]sx?$", name))


def restore_blank_lines(old: str, new: str) -> str:
    """A chat page shows two or more blank lines as one. Where the file already had more, between lines that stayed
    or changed around them, keep the file's own: otherwise every edit reformats the whole file."""
    before, after = old.split("\n"), new.split("\n")

    def runs(lines: list[str]) -> list[tuple[str, int]]:
        """Each non-blank line with the number of blank lines above it (the last entry: the blank tail)."""
        out: list[tuple[str, int]] = []
        blanks = 0
        for line in lines:
            if line.strip():
                out.append((line, blanks))
                blanks = 0
            else:
                blanks += 1
        out.append(("", blanks))
        return out

    a, b = runs(before), runs(after)
    keep = {i: blanks for i, (_line, blanks) in enumerate(b)}
    matcher = SequenceMatcher(a=[line for line, _ in a], b=[line for line, _ in b], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("equal", "replace"):
            for i, j in zip(range(i1, i2), range(j1, j2), strict=False):
                if keep[j] == 1 and a[i][1] > 1:
                    keep[j] = a[i][1]
    out: list[str] = []
    for j, (line, _blanks) in enumerate(b[:-1]):
        out += [""] * keep[j] + [line]
    out += [""] * b[-1][1]
    return "\n".join(out)
