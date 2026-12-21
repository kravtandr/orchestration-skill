"""Timing metrics for a single orchestrator run."""

from math import fsum


def _seconds(value):
    if type(value) not in (int, float) or not 0 <= value <= 10**12:
        raise ValueError("Invalid time")
    return value


def summarize(run):
    """Summarize half-open attempt intervals in O(n log n) time."""
    if not isinstance(run, dict):
        raise ValueError("Invalid run")
    wall = _seconds(run.get("wall_s"))
    status = run.get("status")
    first_pass = run.get("first_pass")
    timeline = run.get("timeline")
    if (
        wall == 0
        or status not in ("accepted", "defect", "aborted")
        or not isinstance(first_pass, bool)
        or not isinstance(timeline, list)
    ):
        raise ValueError("Invalid run")

    changes = {}
    durations = []
    latest = 0
    for attempt in timeline:
        if not isinstance(attempt, dict):
            raise ValueError("Invalid attempt")
        start = _seconds(attempt.get("start_s"))
        end = _seconds(attempt.get("end_s"))
        if not start <= end <= wall:
            raise ValueError("Invalid interval")
        latest = max(latest, end)
        durations.append(end - start)
        changes[start] = changes.get(start, 0) + 1
        changes[end] = changes.get(end, 0) - 1

    active = peak = previous = 0
    busy = []
    parallel = []
    for instant in sorted(changes):
        # The old count covers [previous, instant). Apply tied events together.
        if active:
            busy.append(instant - previous)
        if active >= 2:
            parallel.append(instant - previous)
        active += changes[instant]
        peak = max(peak, active)
        previous = instant

    return {
        "wall_s": wall,
        "status": status,
        "first_pass": first_pass,
        "attempts": len(timeline),
        "work_s": round(fsum(durations), 3),
        "busy_s": round(fsum(busy), 3),
        "parallel_s": round(fsum(parallel), 3),
        "peak": peak,
        "tail_s": round(wall - latest, 3),
    }
