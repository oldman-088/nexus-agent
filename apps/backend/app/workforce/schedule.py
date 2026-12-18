"""What the plan will do at once: the rounds in which tasks start, for the owner to see before approving.

This only previews. The scheduler in the engine decides when each task really starts."""

from __future__ import annotations

from typing import Any


def rounds(keys: list[str], deps: dict[str, list[str]], concurrency: int) -> list[list[str]]:
    """Tasks grouped by the round they could start in, at most ``concurrency`` per round, dependencies first."""
    width = max(1, concurrency)
    done: set[str] = set()
    left = list(keys)
    out: list[list[str]] = []
    while left:
        ready = [k for k in left if all(d in done or d not in keys for d in deps.get(k, []))]
        if not ready:  # a cycle cannot be previewed; plan validation rejects it first
            ready = left[:1]
        batch = ready[:width]
        out.append(batch)
        done.update(batch)
        left = [k for k in left if k not in batch]
    return out


def preview(
    tasks: list[tuple[str, str]],
    deps: dict[str, list[str]],
    *,
    sequential: bool,
    max_concurrency: int,
    workers: int,
    safe: dict[str, int],
) -> dict[str, Any]:
    """``tasks``: (key, title). The warnings use plain codes the web app translates."""
    width = 1 if sequential else max(1, min(max_concurrency, workers))
    titles = dict(tasks)
    plan_rounds = rounds([k for k, _ in tasks], deps, width)
    warnings: list[str] = []
    if not sequential and width > safe["safe"]:
        warnings.append("concurrency_above_safe")
    if not sequential and max_concurrency > workers:
        warnings.append("fewer_workers_than_concurrency")
    return {
        "mode": "sequential" if sequential else "parallel",
        "concurrency": width,
        "workers": workers,
        "profile_mb": safe["profile_mb"],
        "safe_concurrency": safe["safe"],
        "rounds": [
            {"together": [{"key": k, "title": titles[k]} for k in r], "waiting": i > 0}
            for i, r in enumerate(plan_rounds)
        ],
        "warnings": warnings,
    }
