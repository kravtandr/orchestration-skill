"""Stream release logs in dependency order, retaining only requested joins."""

import json
import os
import re
import sys

IDENT = rb"([A-Za-z0-9_-]+)"
NUMBER = rb"([0-9]{1,9})"
TABLES = {
    "A": (IDENT, NUMBER, IDENT),
    "B": (IDENT, IDENT, NUMBER),
    "C": (IDENT, NUMBER, NUMBER, IDENT),
}


def records(directory, table, wanted):
    if not wanted:
        return
    pattern = re.compile(rb"\|".join(TABLES[table]) + rb"(?:\r?\n)?")
    with os.scandir(directory) as entries:
        for entry in entries:
            if not (entry.name.startswith(table + "-") and entry.name.endswith(".log")
                    and entry.is_file(follow_symlinks=False)):
                continue
            with open(entry.path, "rb") as shard:
                for line in shard:
                    match = pattern.fullmatch(line)
                    if match and match[1] in wanted:
                        yield match.groups()


def audit(directory, services):
    names = {name.encode(): name for name in services}
    releases = {}
    for service, revision, build in records(directory, "A", names):
        version = int(revision)
        if service not in releases or version > releases[service][0]:
            releases[service] = version, build

    builds = {build for _, build in releases.values()}
    bindings = {}
    for build, pool, reserve in records(directory, "B", builds):
        if int(reserve) <= 100:
            bindings[build] = pool, int(reserve)

    pools = {pool for pool, _ in bindings.values()}
    usage = {}
    for pool, epoch, used, worker in records(directory, "C", pools):
        version = int(epoch)
        if int(used) <= 100 and (pool not in usage or version > usage[pool][0]):
            usage[pool] = version, int(used), worker

    result = dict.fromkeys(names.values())
    for service, (_, build) in releases.items():
        if build not in bindings:
            continue
        pool, reserve = bindings[build]
        if pool in usage:
            _, used, worker = usage[pool]
            result[names[service]] = [
                build.decode(), pool.decode(), worker.decode(), max(0, 100 - used - reserve)
            ]
    return result


if __name__ == "__main__":
    print(json.dumps(audit(sys.argv[1], sys.argv[2:]), sort_keys=True))
