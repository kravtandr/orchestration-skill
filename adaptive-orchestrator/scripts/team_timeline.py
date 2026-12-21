from collections import deque
import math


def schedule(tasks, max_parallel, max_local):
    """Production passes None for uncapped workers. Finite budgets support historical comparisons."""
    if max_parallel is not None and (type(max_parallel) is not int or max_parallel < 0):
        raise ValueError("max_parallel must be None or a nonnegative integer")
    if not isinstance(max_local, int) or isinstance(max_local, bool) or max_local < 0:
        raise ValueError("max_local must be a nonnegative integer")
    if not isinstance(tasks, list):
        raise ValueError("tasks must be a list")

    normalized = []
    ids = set()
    required = {"id", "seconds", "owner"}
    allowed = required | {"after", "local"}
    for task in tasks:
        if not isinstance(task, dict) or not required <= set(task) or not set(task) <= allowed:
            raise ValueError("invalid task fields")
        task_id = task["id"]
        seconds = task["seconds"]
        owner = task["owner"]
        after = task.get("after", [])
        local = task.get("local", False)
        if not isinstance(task_id, str) or not task_id or task_id in ids:
            raise ValueError("task ids must be unique nonempty strings")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise ValueError("seconds must be a finite nonnegative number")
        if seconds < 0 or (isinstance(seconds, float) and not math.isfinite(seconds)):
            raise ValueError("seconds must be a finite nonnegative number")
        if not isinstance(owner, str):
            raise ValueError("owner must be a string")
        if not isinstance(after, list) or any(not isinstance(item, str) for item in after):
            raise ValueError("after must be a list of task ids")
        if len(set(after)) != len(after):
            raise ValueError("after must not contain duplicates")
        if not isinstance(local, bool):
            raise ValueError("local must be a boolean")
        if owner != "coordinator" and max_parallel == 0:
            raise ValueError("worker tasks require a worker slot")
        if owner != "coordinator" and local and max_local == 0:
            raise ValueError("local tasks require a local slot")
        ids.add(task_id)
        normalized.append({
            "id": task_id,
            "seconds": seconds,
            "owner": owner,
            "after": list(after),
            "local": local,
        })

    position = {task["id"]: index for index, task in enumerate(normalized)}
    seconds = {task["id"]: task["seconds"] for task in normalized}
    owners = {task["id"]: task["owner"] for task in normalized}
    local = {task["id"]: task["local"] and task["owner"] != "coordinator" for task in normalized}
    dependencies = {}
    successors = {task_id: [] for task_id in ids}
    for task in normalized:
        task_id = task["id"]
        after = task["after"]
        if any(predecessor not in ids for predecessor in after):
            raise ValueError("unknown predecessor")
        dependencies[task_id] = after
        for predecessor in after:
            successors[predecessor].append(task_id)

    indegree = {task_id: len(dependencies[task_id]) for task_id in ids}
    queue = deque(task["id"] for task in normalized if indegree[task["id"]] == 0)
    topological = []
    while queue:
        task_id = queue.popleft()
        topological.append(task_id)
        for successor in successors[task_id]:
            indegree[successor] -= 1
            if indegree[successor] == 0:
                queue.append(successor)
    if len(topological) != len(normalized):
        raise ValueError("dependency graph contains a cycle")

    rank = {}
    for task_id in reversed(topological):
        continuation = max((rank[item] for item in successors[task_id]), default=0)
        rank[task_id] = seconds[task_id] + continuation

    remaining = {task_id: len(dependencies[task_id]) for task_id in ids}
    ready = {task_id for task_id in ids if remaining[task_id] == 0}
    ready_at = {task_id: 0 for task_id in ids}
    ends = {}
    causes = {}
    records = []
    running = []
    owner_running = set()
    last_by_owner = {}
    current = 0
    parallel = 0
    local_running = 0
    peak_parallel = 0
    peak_local = 0
    finished_now = []

    while len(records) < len(normalized):
        still_running = []
        for task_id in running:
            if ends[task_id] != current:
                still_running.append(task_id)
                continue
            finished_now.append(task_id)
            owner_running.remove(owners[task_id])
            if owners[task_id] != "coordinator":
                parallel -= 1
                if local[task_id]:
                    local_running -= 1
            for successor in successors[task_id]:
                remaining[successor] -= 1
                ready_at[successor] = max(ready_at[successor], current)
                if remaining[successor] == 0:
                    ready.add(successor)
        running = still_running

        started_zero = False
        ordered = sorted(ready, key=lambda item: (-rank[item], position[item]))
        for task_id in ordered:
            owner = owners[task_id]
            worker = owner != "coordinator"
            if owner in owner_running:
                continue
            if worker and max_parallel is not None and parallel >= max_parallel:
                continue
            if local[task_id] and local_running >= max_local:
                continue

            ready.remove(task_id)
            prerequisite_cause = None
            if dependencies[task_id]:
                prerequisite_cause = max(
                    dependencies[task_id],
                    key=lambda item: (ends[item], -position[item]),
                )
            cause = prerequisite_cause
            if current > ready_at[task_id]:
                previous = last_by_owner.get(owner)
                if previous is not None and ends[previous] == current:
                    cause = previous
                else:
                    candidates = [item for item in finished_now if owners[item] != "coordinator"]
                    if local[task_id]:
                        local_candidates = [item for item in candidates if local[item]]
                        if local_candidates:
                            candidates = local_candidates
                    if candidates:
                        cause = min(candidates, key=position.__getitem__)
            causes[task_id] = cause
            records.append({
                "id": task_id,
                "start_s": current,
                "end_s": current + seconds[task_id],
                "wait_s": current - ready_at[task_id],
            })
            ends[task_id] = current + seconds[task_id]
            running.append(task_id)
            owner_running.add(owner)
            last_by_owner[owner] = task_id
            if worker:
                parallel += 1
                peak_parallel = max(peak_parallel, parallel)
                if local[task_id]:
                    local_running += 1
                    peak_local = max(peak_local, local_running)
            if seconds[task_id] == 0:
                started_zero = True
                break

        if started_zero:
            continue
        if len(records) == len(normalized):
            break
        if not running:
            raise ValueError("schedule cannot make progress")
        current = min(ends[task_id] for task_id in running)
        finished_now = []

    duration = max(ends.values(), default=0)
    if ends:
        final = max(ids, key=lambda item: (ends[item], -position[item]))
        reverse_path = []
        while final is not None:
            reverse_path.append(final)
            final = causes[final]
        critical_path = list(reversed(reverse_path))
    else:
        critical_path = []

    timeline = [
        {key: value for key, value in record.items()}
        for record in sorted(records, key=lambda item: (item["start_s"], position[item["id"]]))
    ]
    return {
        "duration_s": duration,
        "critical_path": critical_path,
        "timeline": timeline,
        "peak_parallel": peak_parallel,
        "peak_local": peak_local,
    }
