#!/usr/bin/env python3
"""Offline release audit over sharded A/B/C log tables."""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
INT_RE = re.compile(r"^[0-9]{1,9}$")


def _is_blank(line: str) -> bool:
    return not line or line.isspace()


def _valid_id(token: str) -> bool:
    return bool(token) and ID_RE.fullmatch(token) is not None


def _parse_int(token: str) -> Optional[int]:
    if INT_RE.fullmatch(token) is None:
        return None
    return int(token)


def _parse_bounded(token: str) -> Optional[int]:
    value = _parse_int(token)
    if value is None or value < 0 or value > 100:
        return None
    return value


def _iter_log_files(directory: str, prefix: str) -> List[str]:
    paths: List[str] = []
    try:
        names = os.listdir(directory)
    except OSError:
        return paths
    for name in names:
        if not name.startswith(prefix) or not name.endswith(".log"):
            continue
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            paths.append(path)
    paths.sort()
    return paths


def _scan_a(directory: str, services: List[str]) -> Dict[str, Optional[Tuple[int, str]]]:
    """Return per-service state: None=missing/conflict, else (revision, build)."""
    wanted = set(services)
    best: Dict[str, Tuple[int, str]] = {}
    conflicted: set = set()

    for path in _iter_log_files(directory, "A-"):
        try:
            with open(path, "r", encoding="utf-8", newline="") as handle:
                for raw in handle:
                    line = raw.rstrip("\r\n")
                    if _is_blank(line) or line.startswith("#"):
                        continue
                    parts = line.split("|")
                    if len(parts) != 3:
                        continue
                    service, revision_t, build = parts
                    if service not in wanted:
                        continue
                    if not _valid_id(build):
                        continue
                    revision = _parse_int(revision_t)
                    if revision is None:
                        continue
                    if service in conflicted:
                        continue
                    prev = best.get(service)
                    if prev is None:
                        best[service] = (revision, build)
                        continue
                    prev_rev, prev_build = prev
                    if revision > prev_rev:
                        best[service] = (revision, build)
                    elif revision == prev_rev and build != prev_build:
                        conflicted.add(service)
                        del best[service]
        except OSError:
            continue

    result: Dict[str, Optional[Tuple[int, str]]] = {}
    for service in services:
        if service in conflicted:
            result[service] = None
        else:
            result[service] = best.get(service)
    return result


def _scan_b(
    directory: str, builds: set
) -> Dict[str, Optional[Tuple[str, int]]]:
    """Return per-build state: None=missing/conflict, else (pool, reserve)."""
    needed = set(builds)
    bindings: Dict[str, Tuple[str, int]] = {}
    conflicted: set = set()

    for path in _iter_log_files(directory, "B-"):
        try:
            with open(path, "r", encoding="utf-8", newline="") as handle:
                for raw in handle:
                    line = raw.rstrip("\r\n")
                    if _is_blank(line) or line.startswith("#"):
                        continue
                    parts = line.split("|")
                    if len(parts) != 3:
                        continue
                    build, pool, reserve_t = parts
                    if build not in needed:
                        continue
                    if not _valid_id(build) or not _valid_id(pool):
                        continue
                    reserve = _parse_bounded(reserve_t)
                    if reserve is None:
                        continue
                    if build in conflicted:
                        continue
                    prev = bindings.get(build)
                    if prev is None:
                        bindings[build] = (pool, reserve)
                    elif prev != (pool, reserve):
                        conflicted.add(build)
                        del bindings[build]
        except OSError:
            continue

    result: Dict[str, Optional[Tuple[str, int]]] = {}
    for build in needed:
        if build in conflicted:
            result[build] = None
        else:
            result[build] = bindings.get(build)
    return result


def _scan_c(
    directory: str, pools: set
) -> Dict[str, Optional[Tuple[int, str, int]]]:
    """Return per-pool state: None=missing/conflict, else (epoch, worker, used)."""
    needed = set(pools)
    best: Dict[str, Tuple[int, str, int]] = {}
    conflicted: set = set()

    for path in _iter_log_files(directory, "C-"):
        try:
            with open(path, "r", encoding="utf-8", newline="") as handle:
                for raw in handle:
                    line = raw.rstrip("\r\n")
                    if _is_blank(line) or line.startswith("#"):
                        continue
                    parts = line.split("|")
                    if len(parts) != 4:
                        continue
                    pool, epoch_t, used_t, worker = parts
                    if pool not in needed:
                        continue
                    if not _valid_id(pool) or not _valid_id(worker):
                        continue
                    epoch = _parse_int(epoch_t)
                    used = _parse_bounded(used_t)
                    if epoch is None or used is None:
                        continue
                    if pool in conflicted:
                        continue
                    prev = best.get(pool)
                    if prev is None:
                        best[pool] = (epoch, worker, used)
                        continue
                    prev_epoch, prev_worker, prev_used = prev
                    if epoch > prev_epoch:
                        best[pool] = (epoch, worker, used)
                    elif epoch == prev_epoch and (worker, used) != (prev_worker, prev_used):
                        conflicted.add(pool)
                        del best[pool]
        except OSError:
            continue

    result: Dict[str, Optional[Tuple[int, str, int]]] = {}
    for pool in needed:
        if pool in conflicted:
            result[pool] = None
        else:
            result[pool] = best.get(pool)
    return result


def audit(directory: str, services: List[str]) -> Dict[str, Optional[List]]:
    """Compute release audit for requested services."""
    seen = set()
    ordered: List[str] = []
    for name in services:
        if name not in seen:
            seen.add(name)
            ordered.append(name)

    a_state = _scan_a(directory, ordered)

    builds: Dict[str, str] = {}
    for service in ordered:
        entry = a_state.get(service)
        if entry is not None:
            _, build = entry
            builds[service] = build

    b_state = _scan_b(directory, set(builds.values())) if builds else {}

    pools: Dict[str, Tuple[str, int]] = {}
    for service, build in builds.items():
        binding = b_state.get(build)
        if binding is not None:
            pool, reserve = binding
            pools[service] = (pool, reserve)

    c_state = _scan_c(directory, {pool for pool, _ in pools.values()}) if pools else {}

    report: Dict[str, Optional[List]] = {}
    for service in ordered:
        if service not in builds:
            report[service] = None
            continue
        build = builds[service]
        binding = b_state.get(build)
        if binding is None:
            report[service] = None
            continue
        pool, reserve = binding
        c_entry = c_state.get(pool)
        if c_entry is None:
            report[service] = None
            continue
        _, worker, used = c_entry
        spare = max(0, 100 - used - reserve)
        report[service] = [build, pool, worker, spare]

    return report


def main(argv: List[str]) -> int:
    if len(argv) < 3:
        return 1
    directory = argv[1]
    services = argv[2:]
    result = audit(directory, services)
    sys.stdout.write(json.dumps(result, separators=(",", ":"), sort_keys=False))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))