"""Red/green author checks and independent oracles on reviewed archived sources."""

import csv
import io
import random
import subprocess as sp
import sys
import tempfile
from pathlib import Path

from edit import CASES, HERE


def cursor(ns):
    rng = random.Random(501)
    f = ns["page"]
    for size in [0, -1, 1.5, True, None, "4"]:
        try:
            f(iter([]), None, size)
        except ValueError:
            continue
        raise AssertionError(size)
    for _ in range(400):
        rows = [
            {"id": i, "ts": rng.randrange(-2, 3)}
            for i in rng.sample(range(-60, 60), rng.randrange(40))
        ]
        before = [x.copy() for x in rows]
        size = rng.randint(1, 7)
        token = rng.choice([None, (rng.randrange(-2, 3), rng.randrange(-60, 60))])
        eligible = [
            x
            for x in rows
            if token is None
            or x["ts"] < token[0]
            or (x["ts"] == token[0] and x["id"] > token[1])
        ]
        order = sorted(
            sorted(eligible, key=lambda x: x["id"]), key=lambda x: x["ts"], reverse=True
        )
        page = order[:size]
        expected = (page[-1]["ts"], page[-1]["id"]) if len(order) > size else None
        assert f(iter(rows), token, size) == (page, expected) and before == rows


def export(ns):
    seq = [
        ("a,b", -1),
        ("a\rb", 0),
        ("a\nb", 1),
        ('x"y', 10**95 + 7),
        ("", -(10**55) - 39),
        ("ё\r\nβ", 120),
    ]
    stream = io.StringIO(newline="")
    expected = [["name", "amount"]]

    def check():
        raw = stream.getvalue()
        assert raw.endswith("\r\n")
        assert list(csv.reader(io.StringIO(raw, newline=""), strict=True)) == expected

    def gen():
        check()
        for name, n in seq:
            digits = str(abs(n)).zfill(3)
            expected.append(
                [name, ("-" if n < 0 else "") + digits[:-2] + "." + digits[-2:]]
            )
            yield name, n
            check()

    ns["dump"](gen(), stream)
    check()
    empty = io.StringIO(newline="")
    ns["dump"](iter([]), empty)
    assert empty.getvalue() == "name,amount\r\n"


def check(task, arm):
    archive = HERE / "edits" / (task + arm)
    with tempfile.TemporaryDirectory() as d:
        work = Path(d)
        (work / "test_core.py").write_bytes((archive / "test_core.py.txt").read_bytes())
        for bad in [True, False]:
            src = CASES[task][0] if bad else (archive / "core.py.txt").read_text()
            (work / "core.py").write_text(src)
            p = sp.run(
                [sys.executable, "-B", "-m", "unittest"],
                cwd=d,
                capture_output=True,
                check=False,
                text=True,
                timeout=8,
            )
            assert "Ran 0" not in p.stderr and p.returncode == int(bad), p.stderr
            if bad:
                assert "FAIL:" in p.stderr, p.stderr
        ns = {}
        exec(src, ns)  # noqa: S102 - reviewed archive only
        (cursor if task == "cursor" else export)(ns)
        print(task + arm, "red -> green, independent PASS")


if __name__ == "__main__":
    assert __debug__
    for task in CASES:
        for a in "02":
            check(task, a)
