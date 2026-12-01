"""When a schedule fires. Pure functions; cron expressions are evaluated in the schedule's own time zone."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

MIN_INTERVAL_S = 60


class TimingError(ValueError):
    pass


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise TimingError(f"Unknown time zone: {name}") from exc


def check(kind: str, cron: str, interval_s: int, start_at: float | None, timezone: str) -> None:
    zone(timezone)
    if kind == "once" and start_at is None:
        raise TimingError("A one-time schedule needs a start time.")
    if kind == "interval" and interval_s < MIN_INTERVAL_S:
        raise TimingError(f"The interval must be at least {MIN_INTERVAL_S} seconds.")
    if kind == "cron" and (len(cron.split()) != 5 or not croniter.is_valid(cron)):
        raise TimingError("Use a five-field cron expression, for example 0 9 * * 1-5.")


def next_after(
    kind: str, cron: str, interval_s: int, timezone: str, start_at: float | None, end_at: float | None, after: float
) -> float | None:
    """The first fire time strictly after ``after``, or None if there is none."""
    if kind == "once":
        found = start_at if start_at is not None and start_at > after else None
    elif kind == "interval":
        anchor = start_at if start_at is not None else after + interval_s
        found = anchor if anchor > after else anchor + (int((after - anchor) // interval_s) + 1) * interval_s
    else:
        base = max(after, (start_at - 1) if start_at is not None else after)
        found = croniter(cron, datetime.fromtimestamp(base, zone(timezone))).get_next(datetime).timestamp()
    if found is None or (end_at is not None and found > end_at):
        return None
    return float(found)
