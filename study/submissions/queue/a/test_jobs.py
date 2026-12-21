import json
from decimal import Decimal
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "queue with spaces.db"

    def raw(self, data):
        result = subprocess.run([sys.executable, "-B", "cli.py", str(self.path)],
                                input=data, capture_output=True, timeout=35)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        return json.loads(result.stdout, parse_float=Decimal)

    def call(self, op, **fields):
        return self.raw(json.dumps(dict(op=op, **fields), ensure_ascii=False).encode())

    def put(self, key, **fields):
        fields.setdefault("payload", None)
        return self.call("put", key=key, **fields)

    def claim(self, now):
        return self.call("claim", now=now, lease=5)["job"]

    def settle(self, job, now, **fields):
        return self.call("fail" if fields else "finish", id=job["id"],
                         token=job["token"], now=now, **fields)

    def test_keys_and_completion(self):
        payload = {"я": [None, True, 1.25, {"x": "🌍"}]}
        self.assertEqual(self.put(" A", payload=payload), {"id": 1, "created": True})
        for i, key in enumerate(["A", "a", " ", "é", "e\u0301"], 2):
            self.assertEqual(self.put(key)["id"], i)
        self.assertEqual(self.put(" A", ready=99), {"id": 1, "created": False})
        job = self.claim(0)
        self.assertTrue(job["token"])
        self.assertEqual(job, dict(id=1, key=" A", payload=payload, attempt=1,
                                   until=5, token=job["token"]))
        self.assertEqual(self.settle(job, 4), {"ok": True})
        self.assertEqual(self.settle(job, 4), {"error": "stale"})
        self.assertFalse(self.put(" A")["created"])
        self.assertEqual(self.call("counts", now=5, lease=False),
                         dict(waiting=0, ready=5, running=0, done=1, dead=0))

    def test_expiry_order_and_tokens(self):
        self.put("first", ready=-1, priority=1, limit=2)
        self.put("second", ready=3, priority=1, limit=1)
        self.put("low", ready=-5)
        first = self.claim(0)
        self.assertEqual(first["key"], "first")
        self.assertEqual(self.settle(dict(first, token="wrong"), 1), {"error": "stale"})
        self.assertEqual(self.settle(first, 5, retry_at=99), {"error": "stale"})
        self.assertEqual(self.claim(5)["key"], "second")
        new = self.claim(5)
        self.assertEqual((new["key"], new["attempt"]), ("first", 2))
        self.assertNotEqual(new["token"], first["token"])
        self.assertEqual(self.settle(first, 6), {"error": "stale"})
        self.assertEqual(self.call("counts", now=10),
                         dict(waiting=0, ready=1, running=0, done=0, dead=2))

    def test_retry(self):
        self.put("x")
        self.assertEqual(self.settle(self.claim(0), 1, retry_at=4), {"ok": True})
        self.assertIsNone(self.claim(3))
        self.put("y", ready=5)
        self.assertEqual(self.settle(self.claim(4), 6, retry_at=-1), {"ok": True})
        self.assertEqual(self.claim(6)["key"], "y")
        self.assertEqual(self.settle(self.claim(6), 6, retry_at=9), {"ok": True})
        self.assertEqual(self.call("counts", now=6),
                         dict(waiting=0, ready=0, running=1, done=0, dead=1))

    def test_numeric_boundaries(self):
        self.raw(b'{"op":"put","key":"x","payload":[1e400,0.1234567890123456789]}')
        job = self.call("claim", now=2**31-1, lease=2**31-1)["job"]
        self.assertEqual(job["until"], 2**32-2)
        self.assertEqual(job["payload"], [Decimal("1e400"), Decimal("0.1234567890123456789")])

    def test_invalid(self):
        for data in [b'', b'{', b'[]', b'null', b'{}{}', b'\xff',
                     b'{"op":"put","key":"x","payload":NaN}']:
            self.assertEqual(self.raw(data), {"error": "invalid"})
        for op, fields in [
            ([], {}), ("other", {}), ("put", dict(key="x")),
            ("put", dict(key="", payload=None)), ("put", dict(key="x", payload=0, limit=0)),
            ("claim", dict(now=0, lease=True)), ("counts", dict(now=2**31)),
            ("finish", dict(id=1, token="", now=0)), ("fail", dict(id=1, token="t", now=0))
        ]:
            self.assertEqual(self.call(op, **fields), {"error": "invalid"})
        self.assertFalse(self.path.exists())

    def test_concurrent_first_use_and_claim(self):
        with ThreadPoolExecutor(8) as pool:
            puts = list(pool.map(self.put, ["same"] * 8))
            self.assertEqual(sum(p["created"] for p in puts), 1)
            self.assertEqual({p["id"] for p in puts}, {1})
            jobs = list(pool.map(self.claim, [0] * 8))
            self.assertEqual(jobs.count(None), 7)
            self.assertEqual(self.call("counts", now=5)["ready"], 1)


if __name__ == "__main__":
    unittest.main()
