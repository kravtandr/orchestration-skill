"""Black-box queue acceptance. Run in an offline container with the candidate mounted read-only."""
import concurrent.futures
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace


def test(name, fn, out):
    t = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as d:
            fn(Path(d) / "queue ü.sqlite")
        out[name] = True
    except Exception as e:
        out[name] = False
        print(name, type(e).__name__, str(e)[:280], file=sys.stderr)
    print(name, round(time.monotonic() - t, 3), file=sys.stderr)


def equal(actual, expected):
    fmt = lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False, allow_nan=False)
    assert fmt(actual) == fmt(expected), f"{fmt(actual)} != {fmt(expected)}"


def request(db, raw=None, **cmd):
    stdin = json.dumps(cmd, ensure_ascii=False) if raw is None else raw
    proc = subprocess.run([sys.executable, "-B", "cli.py", str(db)], input=stdin + "\n", text=True,
                          capture_output=True, timeout=12)
    assert proc.returncode == 0, (proc.returncode, proc.stderr[-250:])
    return json.loads(proc.stdout)


def put(db, key, data=None, **opts):
    result = request(db, op="put", key=key, payload=data, **opts)
    assert type(result.get("id")) is int and result["id"] > 0, result
    equal(result, dict(id=result["id"], created=True))
    return result["id"]


def claim(db, now, lease=10):
    v = request(db, op="claim", now=now, lease=lease)
    assert set(v) == {"job"}, v
    j = v["job"]
    if j is None:
        return None
    assert set(j) == {"id", "key", "payload", "attempt", "until", "token"}, j
    assert type(j["token"]) is str and j["token"], j
    assert type(j["id"]) is int and type(j["attempt"]) is int, j
    equal(j["until"], now + lease)
    return SimpleNamespace(**j)


def complete(db, job, now, retry_at=None, stale=False):
    params = dict(op="finish") if retry_at is None else dict(op="fail", retry_at=retry_at)
    result = request(db, id=job.id, token=job.token, now=now, **params)
    equal(result, {"error": "stale"} if stale else {"ok": True})


def counts(db, now, waiting=0, ready=0, running=0, done=0, dead=0):
    equal(request(db, op="counts", now=now),
          dict(waiting=waiting, ready=ready, running=running, done=done, dead=dead))


def io(db):
    counts(db, -8)
    assert claim(db, 0) is None
    keys = ["Москва 👋", "Ab", "ab", " ab ", "1' ? +"]
    data = [[1, 0, False, None, {"hello": "ё"}], 0, True, None, "nested\n\t🙂"]
    ids = [put(db, k, p) for k, p in zip(keys, data)]
    assert sorted(set(ids)) == ids
    for i, k, p in zip(ids, keys, data):
        j = claim(db, 0)
        equal([j.id, j.key, j.attempt, j.payload], [i, k, 1, p])
        complete(db, j, 0)
    counts(db, 10, done=len(keys))


def duplicate(db):
    i = put(db, "d", 1, limit=1, ready=4)
    def again():
        equal(request(db, op="put", key="d", payload=2, limit=4, priority=18), {"id": i, "created": False})
    again()
    assert claim(db, 3) is None
    j = claim(db, 4)
    equal(j.payload, 1)
    again()
    complete(db, j, 8, 9)
    again()
    counts(db, 9, dead=1)
    i = put(db, "done")
    complete(db, claim(db, 9), 9)
    equal(request(db, op="put", key="done", payload=1), {"id": i, "created": False})
    counts(db, 40, dead=1, done=1)


def order(db):
    for k, p, r in [("A", 0, 0), ("B", 0, -2), ("C", 0, -2), ("X", 99, 2), ("D", 1, 0), ("E", -1, 0)]:
        put(db, k, ready=r, priority=p)
    counts(db, 0, 1, 5)
    equal([claim(db, 0).key for _ in range(5)], list("DBCAE"))
    assert claim(db, 1) is None
    equal(claim(db, 2).key, "X")
    counts(db, 3, running=6)


def lease(db):
    i = put(db, "t", True)
    a = claim(db, 5, 4)
    assert claim(db, 8) is None
    complete(db, a, 9, stale=True)
    counts(db, 9, ready=1)
    b = claim(db, 9)
    equal([b.id, b.attempt, b.payload], [i, 2, True])
    assert a.token != b.token
    complete(db, a, 10, 15, stale=True)
    complete(db, a, 11, stale=True)
    complete(db, b, 12)
    complete(db, b, 12, stale=True)
    counts(db, 1000, done=1)


def reordering(db):
    put(db, "expires", ready=0)
    put(db, "retry", ready=1)
    put(db, "other", ready=4)
    claim(db, 0, 6)
    complete(db, claim(db, 1), 5, -8)
    counts(db, 7, ready=3)
    equal([claim(db, 7).key for _ in range(3)], ["other", "retry", "expires"])


def retry(db):
    put(db, "a", False, limit=2)
    complete(db, claim(db, 2), 3, 7)
    counts(db, 6, waiting=1)
    assert claim(db, 6) is None
    b = claim(db, 7)
    assert b.attempt == 2
    complete(db, b, 7, 30)
    counts(db, 7, dead=1)
    assert claim(db, 31) is None


def expiry(db):
    put(db, "x")
    for n in range(1, 4):
        j = claim(db, n, 1)
        equal(j.attempt, n)
    counts(db, 4, dead=1)
    complete(db, j, 4, 4, stale=True)
    assert claim(db, 4) is None
    counts(db, 4, dead=1)


def stale(db):
    put(db, "a")
    put(db, "b")
    a, b = claim(db, 1), claim(db, 1)
    assert a.token != b.token
    for i, token in [(a.id, b.token), (b.id, a.token), (a.id, "other"), (999999, b.token)]:
        mixed = SimpleNamespace(id=i, token=token)
        complete(db, mixed, 1, stale=True)
        complete(db, mixed, 1, 2, True)
    counts(db, 1, running=2)
    complete(db, a, 1)
    complete(db, b, 1)


def invalid(db):
    put(db, "ok")
    for raw in ["", "[", "null", "{}", "[]", "1", '{"op":"bad"}', '{"op": []}', '{"op": "put","key":"bad"}']:
        equal(request(db, raw=raw), {"error": "invalid"})
    for base, bad in [
        (dict(op="put", key="K", payload=1), dict(key=[None, ""], ready=[True, 1.5, None],
                 priority=["1", False], limit=[0, False, -1, 2.1])),
        (dict(op="claim", now=0, lease=1), dict(lease=[0, -1, True, None], now=[1.1, False])),
        (dict(op="counts", now=1), dict(now=[None, True, "1"])),
    ]:
        for k, vals in bad.items():
            for v in vals:
                equal(request(db, **dict(base, **{k:v})), {"error": "invalid"})
    counts(db, 1, ready=1)
    j = claim(db, 2)
    for op in ("finish", "fail"):
        base = dict(op=op, now=3, id=j.id, token=j.token)
        if op == "fail":
            equal(request(db, **base), {"error":"invalid"})
            equal(request(db, **base, retry_at=False), {"error":"invalid"})
            base["retry_at"] = 2
        for k, v in [("id", 0), ("id", True), ("token", ""), ("token", 5), ("now", False)]:
            equal(request(db, **dict(base, **{k:v})), {"error": "invalid"})
    counts(db, 3, running=1)


def race(fn):
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(fn, range(8)))


def cold(db):
    data = race(lambda i: request(db, op="put", key="one", payload=i))
    ids = {x["id"] for x in data}
    assert len(ids) == 1 and sum(x["created"] is True for x in data) == 1, data
    equal(claim(db, 0).payload, next(i for i,r in enumerate(data) if r["created"]))


def parallel(db):
    for i in range(5):
        put(db, str(i))
    jobs = [j for j in race(lambda _: claim(db, 1)) if j]
    assert len(jobs) == 5 and len({j.id for j in jobs}) == 5 and len({j.token for j in jobs}) == 5
    counts(db, 1, running=5)
    j = jobs[0]
    replies = race(lambda _: request(db, op="finish", id=j.id, token=j.token, now=2))
    assert replies.count({"ok": True}) == 1 and replies.count({"error": "stale"}) == 7
    counts(db, 2, running=4, done=1)


def model(db):
    rng = random.Random(291703)
    jobs = []
    for tick in range(45):
        for j in jobs:
            if j.state == "running" and j.until <= tick:
                j.ready = j.until
                j.state = "pending" if j.attempt < j.limit else "dead"
        if tick % 3 == 0:
            key, ready, p, limit = str(tick), tick + rng.randrange(4), rng.randrange(-2, 3), rng.randrange(1, 4)
            i = put(db, key, key, ready=ready, priority=p, limit=limit)
            jobs.append(SimpleNamespace(id=i, key=key, ready=ready, priority=p, limit=limit, state="pending", attempt=0))
        pending = [j for j in jobs if j.state == "pending" and j.ready <= tick]
        if tick % 4 != 1:
            lease_time = rng.randrange(1, 6)
            actual = claim(db, tick, lease_time)
            if pending:
                j = min(pending, key=lambda x: (-x.priority, x.ready, x.id))
                j.attempt += 1
                equal([actual.key, actual.id, actual.attempt, actual.payload], [j.key, j.id, j.attempt, j.key])
                j.state, j.until, j.token = "running", tick+lease_time, actual.token
            else:
                assert actual is None
        running = [j for j in jobs if j.state == "running"]
        if running and rng.random() < .45:
            j = rng.choice(running)
            if rng.random() < .5:
                complete(db, j, tick)
                j.state = "done"
            else:
                j.ready = tick + rng.randrange(5)
                complete(db, j, tick, j.ready)
                j.state = "pending" if j.attempt < j.limit else "dead"
        counts(db, tick, **{state:sum((("ready" if j.ready<=tick else "waiting") if j.state=="pending" else j.state) == state for j in jobs)
                             for state in ("waiting","ready","running","done","dead")})


def own(db):
    p = subprocess.run([sys.executable,"-B","-m","unittest","test_jobs"], capture_output=True,text=True,timeout=55)
    assert p.returncode == 0 and "Ran 0 tests" not in p.stderr and "Ran " in p.stderr, p.stderr[-270:]


def delivery(db):
    for name in ("README.md","cli.py","store.py","test_jobs.py"):
        assert Path(name).is_file() and Path(name).read_text().strip(), name


if __name__ == "__main__":
    out = {}
    for fn in (io, duplicate, order, lease, reordering, retry, expiry, stale, invalid, cold, parallel, model, own, delivery):
        test(fn.__name__, fn, out)
    print(json.dumps(out))
