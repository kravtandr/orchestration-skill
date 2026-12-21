"""Timing statistics for a single completed run."""

from collections import defaultdict
from math import fsum


def _number(value):
    if type(value) not in (int, float) or not 0 <= value <= 10**12:
        raise ValueError("Invalid time")
    return value


def summarize(run):
    if not isinstance(run, dict):
        raise ValueError("Invalid run")
    wall = _number(run.get("wall_s"))
    status = run.get("status")
    first = run.get("first_pass")
    timeline = run.get("timeline")
    if (wall == 0 or status not in ("accepted", "defect", "aborted")
            or type(first) is not bool or not isinstance(timeline, list)):
        raise ValueError("Invalid run")

    changes = defaultdict(int)
    durations = []
    for item in timeline:
        if not isinstance(item, dict):
            raise ValueError("Invalid attempt")
        start = _number(item.get("start_s"))
        end = _number(item.get("end_s"))
        if not start <= end <= wall:
            raise ValueError("Invalid interval")
        changes[start] += 1
        changes[end] -= 1
        durations.append(end - start)

    busy, parallel = [], []
    active = peak = previous = 0
    for instant in sorted(changes):
        # The active count describes [previous, instant) before all changes.
        if active:
            busy.append(instant - previous)
        if active >= 2:
            parallel.append(instant - previous)
        active += changes[instant]
        peak = max(peak, active)
        previous = instant

    return {
        "wall_s": wall, "status": status, "first_pass": first,
        "attempts": len(timeline), "work_s": round(fsum(durations), 3),
        "busy_s": round(fsum(busy), 3), "parallel_s": round(fsum(parallel), 3),
        "peak": peak, "tail_s": round(wall - previous, 3),
    }
