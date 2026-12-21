"""Timing summary for a single adaptive orchestrator run."""

from collections import defaultdict

_MAX = 10**12
_STATUSES = frozenset({"accepted", "defect", "aborted"})


def _is_finite_number(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return value == value and value not in (float("inf"), float("-inf"))
    return False


def _bound_number(value):
    if not _is_finite_number(value):
        raise ValueError("invalid number")
    if value < 0 or value > _MAX:
        raise ValueError("number out of bounds")
    return float(value)


def _positive_number(value):
    n = _bound_number(value)
    if n <= 0:
        raise ValueError("wall_s must be positive")
    return n


def summarize(run):
    if not isinstance(run, dict):
        raise ValueError("run must be a dict")

    if "wall_s" not in run:
        raise ValueError("missing wall_s")
    wall_s = _positive_number(run["wall_s"])

    if "status" not in run:
        raise ValueError("missing status")
    status = run["status"]
    if not isinstance(status, str) or status not in _STATUSES:
        raise ValueError("invalid status")

    if "first_pass" not in run:
        raise ValueError("missing first_pass")
    first_pass = run["first_pass"]
    if not isinstance(first_pass, bool):
        raise ValueError("first_pass must be bool")

    if "timeline" not in run:
        raise ValueError("missing timeline")
    timeline = run["timeline"]
    if not isinstance(timeline, list):
        raise ValueError("timeline must be a list")

    work_s = 0.0
    latest_end = 0.0
    delta_by_time = defaultdict(int)

    for item in timeline:
        if not isinstance(item, dict):
            raise ValueError("timeline item must be a dict")
        if "start_s" not in item or "end_s" not in item:
            raise ValueError("timeline item missing start_s or end_s")

        start_s = _bound_number(item["start_s"])
        end_s = _bound_number(item["end_s"])
        if start_s > end_s:
            raise ValueError("start_s must be <= end_s")
        if end_s > wall_s:
            raise ValueError("end_s must be <= wall_s")

        duration = end_s - start_s
        work_s += duration
        if end_s > latest_end:
            latest_end = end_s

        if end_s > start_s:
            delta_by_time[start_s] += 1
            delta_by_time[end_s] -= 1

    attempts = len(timeline)
    if attempts == 0:
        tail_s = wall_s
        busy_s = 0.0
        parallel_s = 0.0
        peak = 0
    else:
        tail_s = wall_s - latest_end
        busy_s = 0.0
        parallel_s = 0.0
        peak = 0
        active = 0
        prev_t = None

        for t in sorted(delta_by_time.keys()):
            if prev_t is not None and t > prev_t:
                span = t - prev_t
                if active >= 1:
                    busy_s += span
                if active >= 2:
                    parallel_s += span
            active += delta_by_time[t]
            if active > peak:
                peak = active
            prev_t = t

    return {
        "wall_s": wall_s,
        "status": status,
        "first_pass": first_pass,
        "attempts": attempts,
        "work_s": round(work_s, 3),
        "busy_s": round(busy_s, 3),
        "parallel_s": round(parallel_s, 3),
        "peak": peak,
        "tail_s": round(tail_s, 3),
    }