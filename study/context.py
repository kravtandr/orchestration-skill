"""Generate deterministic multi-hop release audits. The answer key never enters a brief."""

import argparse
import hashlib
from pathlib import Path
import random
import re

NAMES = ["raven", "harbor", "ember", "iris", "lotus", "cedar", "pearl", "fern"]


def create(n, seed=713):
    assert n >= len(NAMES)
    targets = set(NAMES)
    rows = [[], [], []]
    for i in range(n):
        r = random.Random(seed * 100000 + i)
        service = NAMES[i] if i < len(NAMES) else r.choice(NAMES) + "-" + str(i)

        def code(prefix):
            return prefix + format(r.getrandbits(38), "010x")

        pool = code("p")
        live = code("b")
        old = code("b")
        v = r.randrange(2, 19)
        rows[0].extend([(service, v, live), (service, v - 1, old)])
        budget = r.randrange(6, 30)
        rows[1].extend([(live, pool, budget), (old, code("p"), r.randrange(1, 19))])
        ep = r.randrange(3, 29)
        used = r.randrange(50, 101) if i >= 8 else [28, 90, 99, 56, 100, 75, 93, 64][i]
        rows[2].extend([(pool, ep, used, code("w")), (pool, ep - 2, r.randrange(10, 91), code("w"))])
    for j, part in enumerate(rows):
        random.Random(j + seed * 10 + n).shuffle(part)
        assert len(part) == len(set((a[0], a[1]) for a in part))
    chunks = ["\n".join("|".join(map(str, row)) for row in part) for part in rows]
    names = ", ".join(NAMES)
    instructions = (
        f"Audit the exact services {names}. Ignore suffixed names. Rows are unsorted, case sensitive.\n"
        "A: service|revision|build. Take the highest numeric revision per requested service.\n"
        "B: build|pool|reserve. Join by that build.\n"
        "C: pool|epoch|used|worker. Join by that pool and take its highest numeric epoch.\n"
        "Compute headroom = max(0,100-used-reserve). Return one compact JSON object keyed by all eight exact "
        "service names, value [build,pool,worker,headroom] with strings then integer, no additional keys."
    )
    logs = "\n".join(f"BEGIN {name}\n{chunk}\nEND {name}" for name, chunk in zip("ABC", chunks))
    truth = solve(logs)
    assert set(truth) == targets and len({v[1] for v in truth.values()}) == len(NAMES)
    return instructions, logs, truth


def solve(logs):
    tables = [s.splitlines() for s in re.findall(r"BEGIN [ABC]\n(.*?)\nEND [ABC]", logs, re.S)]
    routes = {row[0]: (row[1], int(row[2])) for row in (v.split("|") for v in tables[1])}
    assert len(routes) == len(tables[1])

    def latest(table):
        seen = {}
        for line in table:
            key, version, *data = line.split("|")
            if key not in seen or seen[key][0] < int(version):
                seen[key] = (int(version), data)
        return {k: v[1] for k, v in seen.items()}

    services, pools = latest(tables[0]), latest(tables[2])
    answer = {}
    for name in NAMES:
        (build,) = services[name]
        pool, reserve = routes[build]
        used, worker = pools[pool]
        answer[name] = [build, pool, worker, max(0, 100 - int(used) - reserve)]
    return answer


def shards(n=24000, seed=4081, count=16):
    _, logs, _ = create(n, seed)
    result = {}
    for table, part in re.findall(r"BEGIN ([ABC])\n(.*?)\nEND [ABC]", logs, re.S):
        rows = part.splitlines()
        for i in range(count):
            result[f"{table}-{i:02d}.log"] = ("\n".join(rows[i::count]) + "\n").encode("ascii")
    return result


def brief(n, seed=713, isolated=False):
    instructions, logs, _ = create(n, seed)
    delivery = (
        "Respond with JSON only."
        if isolated
        else "Use only the required Orca command to send your worker_done report. Include that exact JSON "
        "verbatim in its body without using files. Do not print the input."
    )
    return f"Closed-book test. No files, no calculation or search tools, no delegation. {delivery}\n{instructions}\n{logs}\n{instructions}\n{delivery}\n"


def score(data, truth):
    if not isinstance(data, dict):
        data = {}
    fields = []
    for name, expected in truth.items():
        row = data.get(name)
        if type(row) is not list or len(row) != 4:
            fields.append([False] * 4)
        else:
            fields.append([type(a) == type(b) and a == b for a, b in zip(row, expected)])
    right = [sum(col) for col in zip(*fields)]
    return dict(
        rows=sum(all(row) for row in fields),
        fields=sum(right),
        by_field=right,
        missing=len(set(truth) - set(data)),
        extra=len(set(data) - set(truth)),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("size", type=int)
    cli.add_argument("output", type=Path)
    cli.add_argument("--seed", type=int, default=713)
    cli.add_argument("--isolated", action="store_true")
    a = cli.parse_args()
    payload = brief(a.size, a.seed, a.isolated).encode()
    a.output.write_bytes(payload)
    print(a.size, len(payload), hashlib.sha256(payload).hexdigest())
