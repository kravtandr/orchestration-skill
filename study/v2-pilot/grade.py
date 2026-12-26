"""Run only against reviewed archives. Python/JS answers are executable code."""

import json
import random
import sqlite3
import subprocess
import sys
from fractions import Fraction

from run import HERE, TASKS


def gaps(src, r):
    ns = {}
    exec(src, ns)  # noqa: S102 - reviewed archive only
    f = ns["gaps"]
    n = 10**30
    assert f(iter([(-n, 3), (6, n + 2)]), -2 * n, 2 * n) == [
        (-2 * n, -n),
        (3, 6),
        (n + 2, 2 * n),
    ]
    for _ in range(500):
        lo, hi = r.randint(-10, 2), r.randint(-2, 11)
        spans = [
            (r.randint(-12, 12), r.randint(-12, 12)) for _ in range(r.randrange(10))
        ]
        expected = []
        for t in range(lo, hi):
            if not any(a <= t < b for a, b in spans):
                if expected and expected[-1][1] == t:
                    expected[-1] = (expected[-1][0], t + 1)
                else:
                    expected.append((t, t + 1))
        assert f(iter(spans), lo, hi) == expected


def money(src, r):
    ns = {}
    exec(src, ns)  # noqa: S102 - reviewed archive only
    f = ns["allocate"]
    for bad in [[], [0, 0], [1, -1], [1, 1.0], [True, 1], [1, False]]:
        try:
            f(1, bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    for i in range(500):
        total = r.choice([-1, 1]) * r.choice([0, 1, 10**50 + 7, r.randrange(500)])
        w = (
            [1] * 4
            if i % 5 == 0
            else [r.choice([0, 1, 2, 10**45 + 1]) for _ in range(r.randrange(12))] + [3]
        )
        exact = [Fraction(abs(total) * x, sum(w)) for x in w]
        pieces = list(map(int, exact))
        left = abs(total) - sum(pieces)
        order = sorted(range(len(w)), key=lambda i: -(exact[i] % 1))
        for j in order[:left]:
            pieces[j] += 1
        expected = [x if total >= 0 else -x for x in pieces]
        before = w.copy()
        got = f(total, w)
        assert got == expected and all(type(x) is int for x in got) and w == before


def stock(src, r):
    db = sqlite3.connect(":memory:")
    db.executescript(
        "CREATE TABLE products(id INTEGER PRIMARY KEY); CREATE TABLE changes(id INTEGER PRIMARY KEY,product INTEGER,at INTEGER,qty INTEGER,void INTEGER);"
    )
    db.executemany("insert into products values (?)", [(i,) for i in range(7)])
    for _ in range(40):
        rows = [
            (
                i,
                r.randrange(1, 8),
                r.randrange(5),
                r.choice([None, 2, 3, 0, -9]),
                r.choice([0, 0, 1]),
            )
            for i in range(64)
        ]
        db.execute("delete from changes")
        db.executemany("insert into changes values (?,?,?,?,?)", rows)
        for t in range(-1, 5):
            exp = []
            for p in range(7):
                pairs = sorted(
                    [
                        (at, i, q)
                        for i, a, at, q, v in rows
                        if a == p and at <= t and v == 0
                    ],
                    reverse=True,
                )
                a, b = ([q for _, _, q in pairs] + [None, None])[:2]
                exp.append((p, a, None if None in (a, b) else a - b))
            assert db.execute(src, {"t": t}).fetchall() == exp


def sessions(src, r):
    db = sqlite3.connect(":memory:")
    db.execute(
        "create table events(id INTEGER PRIMARY KEY,uid TEXT,ts INTEGER,kind TEXT)"
    )
    for _ in range(100):
        rows = [
            (
                i,
                r.choice(["a", "b", "c", None]),
                r.choice([None, 0, 30, 31, 60, 91]),
                r.choice(["x", "logout", None]),
            )
            for i in range(70)
        ]
        db.execute("delete from events")
        db.executemany("insert into events values (?,?,?,?)", rows)
        exp = []
        for uid in "abc":
            groups = []
            for ts, i, k in sorted(
                (ts, i, k) for i, u, ts, k in rows if u == uid and ts is not None
            ):
                if (
                    not groups
                    or ts - groups[-1][-1][0] > 30
                    or groups[-1][-1][2] == "logout"
                ):
                    groups.append([])
                groups[-1].append((ts, i, k))
            exp.extend(
                (uid, n, g[0][0], g[-1][0], len(g), g[-1][1])
                for n, g in enumerate(groups, 1)
            )
        assert db.execute(src).fetchall() == exp


def review(src, r):
    d = json.loads(src)
    assert set(d) == set("BCEF")
    for key, (xs, n) in d.items():
        assert (
            len(xs) == {"B": 2, "C": 3, "E": 1, "F": 2}[key]
            and type(n) is int
            and n >= 0
        )
        assert all(isinstance(x, str) and x for x in xs)

        def simulate(k, xs=xs, n=n):
            seen = set()
            out = []
            for x in xs[:n] if k == "C" else xs:
                if k != "E" and len(out) >= n:
                    break
                norm = x.lower() if k == "B" else x.casefold()
                if norm not in seen:
                    seen.add(x if k == "F" else norm)
                    out.append(x)
                    if k == "E" and len(out) >= n:
                        break
            return out

        assert simulate(key) != simulate("A"), key


def pool(src, r):
    assert (
        subprocess.check_output(
            ["node", str(HERE / "pool.cjs"), str(src)], text=True, timeout=5
        ).strip()
        == "ok"
    )


if __name__ == "__main__":
    assert __debug__
    failures = []
    for task in TASKS:
        for a in "012":
            path = HERE / "data" / (task + a) / "answer.txt"
            try:
                globals()[task](
                    path if task == "pool" else path.read_text(), random.Random(712)
                )
            except (
                AssertionError,
                TypeError,
                ValueError,
                KeyError,
                sqlite3.Error,
                subprocess.SubprocessError,
            ) as e:
                print(path.parent.name, repr(e))
                failures.append(path.parent.name)
            else:
                print(path.parent.name, "PASS")
    sys.exit(bool(failures))
