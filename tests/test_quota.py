import json
import sqlite3
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import discovery

NOW = 1700000000123
RESET = NOW + 86400000


def reading(used=20, reset=RESET):
    return dict(usedPercent=used, resetsAt=reset)


def bucket(name="pool", used=20, reset=RESET):
    return dict(name=name, **reading(used, reset))


class Quota(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute(
            "CREATE TABLE windows(pool TEXT, reset REAL, ts REAL, used REAL, PRIMARY KEY(pool,reset,ts))"
        )
        self.policy = dict(provider="p", billing="subscription")
        self.conf = dict(
            routes={"a": self.policy},
            excluded_agents=[],
            worker_blocks={},
            local_only=False,
            allow_metered=False,
            allow_unverified=False,
            reserve_pct={},
            max_age_s=300,
        )

    def snapshot(self, **changes):
        data = dict(status="ok", updatedAt=NOW, session=reading(), error="PRIVATE")
        data.update(changes)
        raw = dict(rateLimits={"p": data}, p=dict(activeAccountId="PRIVATE"))
        limits = discovery.limits(self.db, self.conf, raw, NOW / 1000)
        encoded = json.dumps(limits, allow_nan=False)
        self.assertNotIn("PRIVATE", encoded)
        self.snap = dict(
            installed=["a"],
            models={},
            limits=json.loads(encoded),
            local=dict(adapter=True, cli=True, configured=True),
        )
        return limits["p"]["windows"]

    def route(self, **kwargs):
        return discovery.route(self.conf, self.snap, "a", **kwargs)

    def check_unknown(self):
        for enabled in (True, False):
            self.conf["allow_unverified"] = enabled
            for requested in (False, True):
                result = self.route(uncertain=requested)
                self.assertIn("unverified_billing_or_quota", result["warnings"])
                self.assertEqual(result["allowed"], enabled and requested)
                self.assertEqual("unverified_disabled" in result["blockers"], not result["allowed"])

    def history(self):
        rows = list(self.db.execute("SELECT pool, used FROM windows"))
        self.assertNotIn("PRIVATE", repr(rows))
        return sorted((key.split("/")[-1], used) for key, used in rows)

    def test_invalid_standard(self):
        bad = [False, [], {}, "PRIVATE", dict(error="PRIVATE")]
        bad.extend(reading(x) for x in (None, True, -1, 101, "1", float("nan"), float("inf"), 10**400))
        bad.extend(
            reading(100, x)
            for x in (False, 0, -1, "1", [], {}, float("inf"), float("nan"), NOW, NOW - 1)
        )
        for item in bad:
            with self.subTest(item=item):
                self.snapshot(weekly=item)
                self.check_unknown()
                self.assertEqual(self.history(), [("session", 20)])

    def test_freshness(self):
        for delta in (-300001, 60001, -300000, 60000):
            with self.subTest(delta=delta):
                self.db.execute("DELETE FROM windows")
                self.snapshot(updatedAt=NOW + delta, session=reading(100))
                if -300000 <= delta <= 60000:
                    self.assertEqual(self.route()["blockers"], ["exhausted:session"])
                    self.assertEqual(self.history(), [("session", 100)])
                else:
                    self.check_unknown()
                    self.assertFalse(self.history())

    def test_expired_kimi_session_is_redacted_and_requires_a_fresh_reading(self):
        self.policy.update(provider="kimi", configured="kimi-code/k3.1-pro-highspeed")
        self.conf["routes"] = {"kimi": self.policy}
        message = "Kimi session expired — run kimi on this host. PRIVATE"
        for provider, status, error, expected in [
            ("kimi", "error", message, "kimi_session_expired"),
            ("kimi", "error", "PRIVATE", None),
            ("kimi", "error", {"message": message}, None),
            ("other", "error", message, None),
            ("kimi", "ok", message, None),
        ]:
            with self.subTest(provider=provider, status=status, expected=expected):
                row = dict(status=status, updatedAt=NOW, session=reading(2), error=error)
                raw = {"rateLimits": {provider: row}}
                limits = discovery.limits(self.db, self.conf, raw, NOW / 1000)
                self.assertNotIn("PRIVATE", json.dumps(limits))
                self.assertEqual(limits[provider].get("issue"), expected)
                if provider == "kimi":
                    snap = dict(installed=["kimi"], models={}, limits=limits, kimi_default_ok=True)
                    route = discovery.route(self.conf, snap, "kimi")
                    self.assertEqual(route["allowed"], status == "ok")
                    self.assertEqual(bool(self.history()), status == "ok")

    def test_optional_and_sliver(self):
        windows = self.snapshot(
            session=reading(99.999999, None), weekly={"usedPercent": 0}, monthly=None, buckets=None
        )
        self.assertGreater(windows["session"]["left_pct"], 0)
        self.assertTrue(self.route()["allowed"])
        self.assertFalse(self.history())

    def test_provider_uncertainty(self):
        self.policy["pool"] = "pool"
        for item in (None, False, "PRIVATE", {}, {"name": []}, {"name": "  "}):
            self.snapshot(buckets=[item, bucket()])
            self.check_unknown()
        self.policy.pop("pool")
        for container in ({}, "", False, {"name": "PRIVATE"}):
            self.snapshot(buckets=container)
            self.check_unknown()

    def test_pool_scope(self):
        self.policy["pool"] = "pool"
        self.snapshot()
        self.check_unknown()
        self.snapshot(monthly=False, buckets=[bucket(), bucket("x", 100), bucket("x"), bucket("y", -1)])
        self.assertTrue(self.route()["allowed"])
        self.policy.pop("pool")
        self.assertIn("exhausted:x", self.route()["blockers"])
        self.policy["pool"] = "pool"
        self.snapshot(weekly=False, buckets=[bucket()])
        self.check_unknown()

    def test_collision_history_and_forecast(self):
        self.snapshot(updatedAt=NOW - 1000, session=reading(10))
        for other in (bucket(), bucket(used=80), bucket(used=None), bucket(reset=NOW)):
            for pair in ([bucket(), other], [other, bucket()]):
                windows = self.snapshot(weekly=reading(), buckets=pair + [bucket("weekly")])
                self.check_unknown()
                self.assertEqual(windows["session"]["n"], 2)
                self.assertEqual(self.history(), [("session", 10), ("session", 20)])

    def test_fresh_veto(self):
        self.conf["allow_unverified"] = True
        self.policy["pool"] = "pool"
        for pair in ([bucket(), bucket(used=100)], [bucket(used=100), bucket(used=False)]):
            self.snapshot(session=reading(100), buckets=pair + [None, bucket("session")])
            result = self.route(uncertain=True)
            self.assertCountEqual(result["blockers"], ["exhausted:pool", "exhausted:session"])
            self.assertIn("unverified_billing_or_quota", result["warnings"])
            self.assertFalse(self.history())

    def test_other_billing(self):
        self.snapshot(session=reading(100), buckets=False)
        self.policy["billing"] = "local"
        self.assertTrue(self.route()["allowed"])
        self.policy["billing"] = "metered"
        self.assertEqual(self.route(paid=True)["blockers"], ["metered_disabled"])
        self.conf["allow_metered"] = True
        self.assertTrue(self.route(paid=True)["allowed"])
