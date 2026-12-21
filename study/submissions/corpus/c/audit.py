import json
import os
import re
import sys


IDENTIFIER = re.compile(r"[A-Za-z0-9_-]+")
INTEGER = re.compile(r"[0-9]{1,9}")


def records(directory, kind, field_count):
    prefix = kind + "-"
    with os.scandir(directory) as entries:
        for entry in entries:
            if not entry.name.startswith(prefix) or not entry.name.endswith(".log"):
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            with open(
                entry.path, "r", encoding="utf-8", errors="replace", newline=None
            ) as handle:
                for raw_line in handle:
                    line = raw_line[:-1] if raw_line.endswith("\n") else raw_line
                    if not line or line.startswith("#"):
                        continue
                    fields = line.split("|")
                    if len(fields) == field_count:
                        yield fields


def audit(directory, services):
    requested = dict.fromkeys(services)
    revisions = {}

    for service, revision, build in records(directory, "A", 3):
        if service not in requested:
            continue
        if not IDENTIFIER.fullmatch(service) or not IDENTIFIER.fullmatch(build):
            continue
        if not INTEGER.fullmatch(revision):
            continue
        numeric_revision = int(revision)
        current = revisions.get(service)
        if current is None or numeric_revision > current[0]:
            revisions[service] = (numeric_revision, build)

    needed_builds = {build for _, build in revisions.values()}
    bindings = {}
    for build, pool, reserve in records(directory, "B", 3):
        if build not in needed_builds:
            continue
        if not IDENTIFIER.fullmatch(build) or not IDENTIFIER.fullmatch(pool):
            continue
        if not INTEGER.fullmatch(reserve):
            continue
        numeric_reserve = int(reserve)
        if numeric_reserve > 100:
            continue
        bindings[build] = (pool, numeric_reserve)

    needed_pools = {pool for pool, _ in bindings.values()}
    latest = {}
    for pool, epoch, used, worker in records(directory, "C", 4):
        if pool not in needed_pools:
            continue
        if not IDENTIFIER.fullmatch(pool) or not IDENTIFIER.fullmatch(worker):
            continue
        if not INTEGER.fullmatch(epoch) or not INTEGER.fullmatch(used):
            continue
        numeric_epoch = int(epoch)
        numeric_used = int(used)
        if numeric_used > 100:
            continue
        current = latest.get(pool)
        if current is None or numeric_epoch > current[0]:
            latest[pool] = (numeric_epoch, numeric_used, worker)

    result = {}
    for service in requested:
        selected = revisions.get(service)
        if selected is None:
            result[service] = None
            continue
        build = selected[1]
        binding = bindings.get(build)
        if binding is None:
            result[service] = None
            continue
        pool, reserve = binding
        current = latest.get(pool)
        if current is None:
            result[service] = None
            continue
        _, used, worker = current
        result[service] = [build, pool, worker, max(0, 100 - used - reserve)]
    return result


def main(argv=None):
    arguments = sys.argv if argv is None else argv
    if len(arguments) < 3:
        print("usage: audit.py DIR SERVICE [SERVICE ...]", file=sys.stderr)
        return 2
    json.dump(audit(arguments[1], arguments[2:]), sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
