"""Pure measurements for completed team runs.

``summarize(attempts, started, finished)`` reduces the attempt log of a
completed team run to one flat dict of timing and overlap metrics.  The
module is pure: no file, network or process access, no global state, and
its inputs are never mutated.  It never charges quotas, sums tokens or
estimates time saved.

Conventions
-----------
* Timestamps are finite UNIX seconds given as ``int`` or ``float``;
  ``bool`` is rejected everywhere a number is expected.
* Attempt intervals are half-open ``[started, ended)``.  An attempt that
  ends at ``t`` and another that starts at ``t`` are never counted as
  running simultaneously, and zero-duration attempts never contribute to
  overlap metrics (``parallel_s``, ``peak``, ``idle_s`` or the kind
  unions).
* Attempts with ``agent == "coordinator"`` are excluded from worker time
  (``worker_s``, ``tail_s``) but still count toward ``parallel_s``,
  ``peak``, ``idle_s`` and ``by_agent``.
* Overlaps come from a sweep line over start/end events; unions for
  ``idle_s``, ``integration_s`` and ``verify_s`` come from merging sorted
  intervals.
* Timing outputs are rounded to 3 decimal places; counts are exact ints.
* Invalid input raises ``ValueError``: malformed attempt records, times
  outside the run window, ``ready`` outside ``[started, ended]``, bool or
  non-finite numbers, duplicate ids, unknown kinds.  An empty attempt
  list is valid.
"""

import math

__all__ = ["summarize"]

COORDINATOR = "coordinator"
_VALID_KINDS = frozenset(("work", "integration", "verification", "review", "research"))
_REQUIRED_ATTEMPT_KEYS = ("id", "agent", "started", "ended", "outcome")


def _finite_number(value, label):
    """Return ``value`` as float; reject bools, non-numbers and non-finite values."""
    if isinstance(value, bool):
        raise ValueError(label + " must be a number, not a bool")
    if not isinstance(value, (int, float)):
        raise ValueError(label + " must be a number, got " + type(value).__name__)
    if not math.isfinite(value):
        raise ValueError(label + " must be finite, got " + repr(value))
    return float(value)


def _round3(value):
    return round(float(value), 3)


def _sweep(intervals):
    """Sweep line over half-open intervals.

    Returns ``(parallel_s, peak)`` where ``parallel_s`` is the total wall
    time at least two intervals are active and ``peak`` is the maximum
    number of simultaneously active intervals.  Zero-duration intervals
    are never active.  At equal timestamps ends are processed before
    starts so touching intervals never count as simultaneous.
    """
    events = []
    for start, end in intervals:
        if end <= start:
            continue
        events.append((start, 1))
        events.append((end, -1))
    events.sort(key=lambda event: (event[0], event[1]))
    active = 0
    peak = 0
    parallel = 0.0
    previous = None
    for timestamp, delta in events:
        if previous is not None and active >= 2:
            parallel += timestamp - previous
        active += delta
        if active > peak:
            peak = active
        previous = timestamp
    return parallel, peak


def _union_length(intervals):
    """Total length of the union of half-open intervals (zero-duration dropped)."""
    merged = 0.0
    open_start = None
    open_end = None
    for start, end in sorted((s, e) for s, e in intervals if e > s):
        if open_end is None:
            open_start, open_end = start, end
        elif start <= open_end:
            if end > open_end:
                open_end = end
        else:
            merged += open_end - open_start
            open_start, open_end = start, end
    if open_end is not None:
        merged += open_end - open_start
    return merged


def _validate_attempt(raw, index, run_started, run_finished, seen_ids):
    if not isinstance(raw, dict):
        raise ValueError("attempts[%d] must be a dict, got %s" % (index, type(raw).__name__))
    for key in _REQUIRED_ATTEMPT_KEYS:
        if key not in raw:
            raise ValueError("attempts[%d] is missing required key %r" % (index, key))

    attempt_id = raw["id"]
    if not isinstance(attempt_id, str) or not attempt_id:
        raise ValueError("attempts[%d]['id'] must be a non-empty string" % index)
    if attempt_id in seen_ids:
        raise ValueError("attempts[%d] has duplicate id %r" % (index, attempt_id))
    seen_ids.add(attempt_id)

    agent = raw["agent"]
    if not isinstance(agent, str) or not agent:
        raise ValueError("attempts[%d]['agent'] must be a non-empty string" % index)

    outcome = raw["outcome"]
    if not isinstance(outcome, str):
        raise ValueError("attempts[%d]['outcome'] must be a string" % index)

    started = _finite_number(raw["started"], "attempts[%d]['started']" % index)
    ended = _finite_number(raw["ended"], "attempts[%d]['ended']" % index)
    if started > ended:
        raise ValueError("attempts[%d] (%r) started after it ended" % (index, attempt_id))
    if started < run_started or ended > run_finished:
        raise ValueError("attempts[%d] (%r) falls outside the run window" % (index, attempt_id))

    kind = raw.get("kind", "work")
    if not isinstance(kind, str) or kind not in _VALID_KINDS:
        raise ValueError("attempts[%d] (%r) has invalid kind %r" % (index, attempt_id, kind))

    ready_raw = raw.get("ready", None)
    ready = None
    if ready_raw is not None:
        ready = _finite_number(ready_raw, "attempts[%d]['ready']" % index)
        if ready < started or ready > ended:
            raise ValueError("attempts[%d] (%r) ready is outside [started, ended]" % (index, attempt_id))

    return {
        "id": attempt_id,
        "agent": agent,
        "started": started,
        "ended": ended,
        "outcome": outcome,
        "kind": kind,
        "ready": ready,
    }


def summarize(attempts, started, finished):
    """Summarize a completed team run into one flat dict.

    Parameters
    ----------
    attempts : list of dict
        One row per attempt (retries are separate rows).  Required keys:
        ``id`` (unique non-empty str), ``agent`` (non-empty str),
        ``started``, ``ended`` (finite UNIX seconds, ``started <= ended``,
        inside the run window), ``outcome`` (any string; ``accepted`` and
        ``reworked`` are counted).  Optional keys: ``ready`` (finite
        timestamp within ``[started, ended]`` or ``None`` when launch time
        is unknown) and ``kind`` (one of ``work``, ``integration``,
        ``verification``, ``review``, ``research``; default ``work``).
    started, finished : int or float
        Finite UNIX seconds of the run window, ``started <= finished``.

    Returns
    -------
    dict
        Flat metrics: ``wall_s``, ``worker_s``, ``parallel_s``, ``idle_s``,
        ``peak``, ``launch_s``, ``launch_n``, ``integration_s``,
        ``verify_s``, ``tail_s``, ``attempts``, ``accepted``, ``reworked``
        and ``by_agent`` (agent -> ``{"attempts": count, "seconds": sum}``).
        Timing values are rounded to 3 decimals; ``launch_s`` and
        ``tail_s`` are ``None`` when unmeasurable.  Empty input is valid.

    Raises
    ------
    ValueError
        On any invalid input (see module docstring).
    """
    run_started = _finite_number(started, "started")
    run_finished = _finite_number(finished, "finished")
    if run_started > run_finished:
        raise ValueError("started must be <= finished (got %r > %r)" % (started, finished))

    if not isinstance(attempts, (list, tuple)):
        raise ValueError("attempts must be a list of dicts, got " + type(attempts).__name__)

    seen_ids = set()
    records = [
        _validate_attempt(raw, index, run_started, run_finished, seen_ids)
        for index, raw in enumerate(attempts)
    ]

    wall = run_finished - run_started
    all_intervals = [(rec["started"], rec["ended"]) for rec in records]
    worker_records = [rec for rec in records if rec["agent"] != COORDINATOR]
    worker_intervals = [(rec["started"], rec["ended"]) for rec in worker_records]

    worker_s = sum(end - start for start, end in worker_intervals)
    parallel_s, peak = _sweep(all_intervals)
    idle_s = wall - _union_length(all_intervals)

    launch_samples = [rec["ready"] - rec["started"] for rec in records if rec["ready"] is not None]
    launch_s = sum(launch_samples) if launch_samples else None

    integration_s = _union_length([
        (rec["started"], rec["ended"]) for rec in records if rec["kind"] == "integration"
    ])
    verify_s = _union_length([
        (rec["started"], rec["ended"]) for rec in records if rec["kind"] == "verification"
    ])

    if worker_records:
        tail_s = run_finished - max(rec["ended"] for rec in worker_records)
    else:
        tail_s = None

    by_agent = {}
    for rec in records:
        entry = by_agent.setdefault(rec["agent"], {"attempts": 0, "seconds": 0.0})
        entry["attempts"] += 1
        entry["seconds"] += rec["ended"] - rec["started"]

    return {
        "wall_s": _round3(wall),
        "worker_s": _round3(worker_s),
        "parallel_s": _round3(parallel_s),
        "idle_s": _round3(idle_s),
        "peak": peak,
        "launch_s": None if launch_s is None else _round3(launch_s),
        "launch_n": len(launch_samples),
        "integration_s": _round3(integration_s),
        "verify_s": _round3(verify_s),
        "tail_s": None if tail_s is None else _round3(tail_s),
        "attempts": len(records),
        "accepted": sum(1 for rec in records if rec["outcome"] == "accepted"),
        "reworked": sum(1 for rec in records if rec["outcome"] == "reworked"),
        "by_agent": {
            agent: {"attempts": entry["attempts"], "seconds": _round3(entry["seconds"])}
            for agent, entry in sorted(by_agent.items())
        },
    }