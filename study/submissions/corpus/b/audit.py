#!/usr/bin/env python3
"""Offline release audit for a sharded log corpus.

Usage:
    python3 -B audit.py DIR SERVICE [SERVICE...]

Reads only the regular files directly inside DIR whose names are
A-*.log, B-*.log or C-*.log (case-sensitive); it never recurses into
subdirectories and never writes anything.  Shards are UTF-8 with LF or
CRLF line endings and are streamed line by line.  Blank lines, lines
starting with '#', unrelated files and malformed records are ignored.
Shards and records are unordered; identical repeats are allowed.

Record grammar (pipe separated, no quoting, no trimming):

    A: service|revision|build
    B: build|pool|reserve
    C: pool|epoch|used|worker

Identifiers are nonempty case-sensitive ASCII [A-Za-z0-9_-]+.  Integer
fields are 1-9 ASCII decimal digits with optional leading zeros;
'reserve' and 'used' must additionally be within [0, 100].  'revision'
and 'epoch' may be zero.

For every requested service the audit takes the highest numeric revision
from the A records of that exact name (case-sensitive, no prefix
matching), joins to B by that build, then joins to C by the bound pool
using the highest numeric epoch, and emits
[build, pool, worker, max(0, 100 - used - reserve)].  A missing link
yields null for that service; the audit never falls back to an older
version.  Missing tables behave as empty.  Repeated service arguments
collapse.  Exactly one JSON object is written to stdout and the exit
code is 0.

Files are read incrementally in three passes (A, then B, then C), so
memory scales with the number of requested names rather than with the
total number of rows.  The result is independent of shard and record
order.  Well-formed corpora have no two distinct records at the same
numeric version for one key and at most one distinct B binding per
build; should such a conflict appear anyway, the lexicographically
smallest payload wins, keeping the result deterministic.
"""

import json
import os
import re
import sys

_IDENT_RE = re.compile(r"[A-Za-z0-9_-]+\Z")
_UINT_RE = re.compile(r"[0-9]{1,9}\Z")

# Largest value a 1-9 digit decimal field can hold; also the effective
# upper bound for revision and epoch (they may be zero, no upper bound
# is documented beyond the digit cap).
_MAX_VERSION = 999999999


def _is_ident(field):
    return _IDENT_RE.match(field) is not None


def _int_field(field, lo, hi):
    """Return the int value of a 1-9 digit field within [lo, hi], or None."""
    if _UINT_RE.match(field) is None:
        return None
    value = int(field)
    if value < lo or value > hi:
        return None
    return value


def _parse_a(line):
    """Parse 'service|revision|build'; return (service, rev, build) or None."""
    fields = line.split("|")
    if len(fields) != 3:
        return None
    service, revision, build = fields
    if not _is_ident(service) or not _is_ident(build):
        return None
    rev = _int_field(revision, 0, _MAX_VERSION)
    if rev is None:
        return None
    return service, rev, build


def _parse_b(line):
    """Parse 'build|pool|reserve'; return (build, pool, reserve) or None."""
    fields = line.split("|")
    if len(fields) != 3:
        return None
    build, pool, reserve = fields
    if not _is_ident(build) or not _is_ident(pool):
        return None
    value = _int_field(reserve, 0, 100)
    if value is None:
        return None
    return build, pool, value


def _parse_c(line):
    """Parse 'pool|epoch|used|worker'; return (pool, epoch, used, worker) or None."""
    fields = line.split("|")
    if len(fields) != 4:
        return None
    pool, epoch, used, worker = fields
    if not _is_ident(pool) or not _is_ident(worker):
        return None
    ep = _int_field(epoch, 0, _MAX_VERSION)
    used_value = _int_field(used, 0, 100)
    if ep is None or used_value is None:
        return None
    return pool, ep, used_value, worker


def _shard_files(dirpath, prefix):
    """Yield paths of regular files directly in dirpath named prefix + '*.log'.

    Case-sensitive; subdirectories are never descended into.  A missing
    or unreadable DIR simply yields nothing (missing tables are empty).
    """
    try:
        entries = os.scandir(dirpath)
    except OSError:
        return
    with entries:
        for entry in entries:
            name = entry.name
            if not name.startswith(prefix) or not name.endswith(".log"):
                continue
            if not entry.is_file():
                continue
            yield entry.path


def _iter_records(dirpath, prefix, parse):
    """Stream parsed records from all shards of one table, line by line."""
    for path in _shard_files(dirpath, prefix):
        try:
            # errors='replace' keeps the audit alive on stray bytes: they
            # turn into U+FFFD, which no identifier accepts, so the line
            # is treated as malformed and ignored.
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                for raw in handle:
                    # Universal newlines already folded CR and CRLF to LF.
                    line = raw[:-1] if raw.endswith("\n") else raw
                    if not line or line.startswith("#"):
                        continue
                    record = parse(line)
                    if record is not None:
                        yield record
        except OSError:
            continue


def _best_revisions(dirpath, wanted):
    """Highest numeric A revision per wanted name -> {name: (rev, build)}.

    On an (out-of-contract) tie at the same numeric revision the
    lexicographically smallest build wins, so the outcome never depends
    on shard or record order.
    """
    best = {}
    for service, rev, build in _iter_records(dirpath, "A-", _parse_a):
        if service not in wanted:
            continue
        current = best.get(service)
        if (current is None or rev > current[0]
                or (rev == current[0] and build < current[1])):
            best[service] = (rev, build)
    return best


def _bindings(dirpath, wanted_builds):
    """B binding per wanted build -> {build: (pool, reserve)}.

    Well-formed corpora have at most one distinct valid B binding per
    build; on an (out-of-contract) conflict the smallest (reserve, pool)
    wins, keeping the outcome order-independent.
    """
    best = {}
    for build, pool, reserve in _iter_records(dirpath, "B-", _parse_b):
        if build not in wanted_builds:
            continue
        current = best.get(build)
        if current is None or (reserve, pool) < (current[1], current[0]):
            best[build] = (pool, reserve)
    return best


def _best_epochs(dirpath, wanted_pools):
    """Highest numeric C record per wanted pool -> {pool: (epoch, used, worker)}.

    On an (out-of-contract) tie at the same numeric epoch the smallest
    (used, worker) wins, keeping the outcome order-independent.
    """
    best = {}
    for pool, epoch, used, worker in _iter_records(dirpath, "C-", _parse_c):
        if pool not in wanted_pools:
            continue
        current = best.get(pool)
        if (current is None or epoch > current[0]
                or (epoch == current[0]
                    and (used, worker) < (current[1], current[2]))):
            best[pool] = (epoch, used, worker)
    return best


def audit(dirpath, services):
    """Audit the log corpus in dirpath for the given service names.

    Repeated names collapse; output keys follow first-requested order.
    Each value is [build, pool, worker, max(0, 100 - used - reserve)] or
    null when any link of the chain is missing.  Never falls back to an
    older version of a service.
    """
    ordered = []
    seen = set()
    for name in services:
        if name not in seen:
            seen.add(name)
            ordered.append(name)

    # Pass 1: A table, only for the requested names.
    revisions = _best_revisions(dirpath, seen)
    # Pass 2: B table, only for the builds pass 1 selected.
    builds = {build for _, build in revisions.values()}
    bindings = _bindings(dirpath, builds)
    # Pass 3: C table, only for the pools pass 2 selected.
    pools = {pool for pool, _ in bindings.values()}
    epochs = _best_epochs(dirpath, pools)

    result = {}
    for name in ordered:
        revision_hit = revisions.get(name)
        if revision_hit is None:
            result[name] = None
            continue
        build = revision_hit[1]
        binding = bindings.get(build)
        if binding is None:
            result[name] = None
            continue
        pool, reserve = binding
        usage = epochs.get(pool)
        if usage is None:
            result[name] = None
            continue
        _, used, worker = usage
        result[name] = [build, pool, worker, max(0, 100 - used - reserve)]
    return result


def main(argv):
    if len(argv) < 2:
        sys.stderr.write("usage: python3 -B audit.py DIR SERVICE [SERVICE...]\n")
        return 2
    result = audit(argv[1], argv[2:])
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))