import math
import sqlite3
import unittest

import discovery
from settings import digest


NOW = 1_800_000_000.0
MISSING = object()


def reading(used=25, reset=MISSING):
    item = {"usedPercent": used}
    if reset is not MISSING:
        item["resetsAt"] = reset
    return item


def bucket(name, used=25, reset=MISSING):
    item = reading(used, reset)
    item["name"] = name
    return item


class QuotaFixTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute(
            "CREATE TABLE windows (pool TEXT, reset REAL, ts REAL, used REAL, "
            "PRIMARY KEY(pool, reset, ts))"
        )
        self.conf = {
            "max_age_s": 300,
            "reserve_pct": {},
            "routes": {},
            "excluded_agents": [],
            "worker_blocks": {},
            "local_only": False,
            "allow_unverified": False,
            "allow_metered": False,
        }

    def tearDown(self):
        self.db.close()

    def raw(self, status="ok", updated_at=MISSING, buckets=MISSING, **windows):
        if updated_at is MISSING:
            updated_at = NOW * 1000
        sample = {
            "status": status,
            "provider": "codex",
            "updatedAt": updated_at,
        }
        sample.update(windows)
        if buckets is not MISSING:
            sample["buckets"] = buckets
        return {"rateLimits": {"codex": sample}}

    def limits(self, raw):
        return discovery.limits(self.db, self.conf, raw, NOW)["codex"]

    def stored_samples(self):
        return self.db.execute("SELECT pool, reset, ts, used FROM windows").fetchall()

    def route(self, quota, pool=None, uncertain=False, allow_unverified=False, billing="subscription"):
        policy = {"provider": "codex", "billing": billing}
        if pool:
            policy["pool"] = pool
        conf = dict(
            self.conf,
            routes={"codex": policy},
            allow_unverified=allow_unverified,
            allow_metered=True,
        )
        snapshot = {
            "limits": {"codex": quota},
            "installed": ["codex"],
            "models": {},
            "local": {},
        }
        return discovery.route(conf, snapshot, "codex", uncertain=uncertain, paid=True)

    def test_valid_rolling_and_reset_windows_keep_forecast_contract(self):
        quota = self.limits(
            self.raw(
                session=reading(25),
                weekly=reading(40, (NOW + 86400) * 1000),
                monthly=None,
            )
        )
        self.assertTrue(quota["windows"]["session"]["fresh"])
        self.assertEqual(quota["windows"]["session"]["left_pct"], 75)
        self.assertIsNone(quota["windows"]["session"]["reset_at"])
        self.assertEqual(quota["windows"]["session"]["n"], 0)
        self.assertNotIn("monthly", quota["windows"])
        self.assertEqual(quota["windows"]["weekly"]["n"], 1)
        self.assertTrue(self.route(quota)["allowed"])

    def test_invalid_used_percent_is_uncertain_and_never_persisted(self):
        invalid = [None, "25", True, False, -1, 101, math.nan, math.inf, -math.inf]
        for used in invalid:
            with self.subTest(used=used):
                quota = self.limits(
                    self.raw(session=reading(used, (NOW + 3600) * 1000))
                )
                window = quota["windows"]["session"]
                self.assertFalse(window["fresh"])
                self.assertIsNone(window["left_pct"])
                self.assertFalse(window["exhausted"])
                self.assertEqual(self.stored_samples(), [])
                decision = self.route(quota)
                self.assertIn("unverified_disabled", decision["blockers"])
                self.assertIn("unverified_billing_or_quota", decision["warnings"])

    def test_invalid_or_expired_reset_is_not_a_fresh_exhaustion(self):
        invalid = [0, -1, True, "tomorrow", math.nan, math.inf, NOW * 1000]
        for reset in invalid:
            with self.subTest(reset=reset):
                quota = self.limits(self.raw(session=reading(100, reset)))
                window = quota["windows"]["session"]
                self.assertFalse(window["fresh"])
                self.assertFalse(window["exhausted"])
                self.assertEqual(self.stored_samples(), [])
                decision = self.route(quota, uncertain=True, allow_unverified=True)
                self.assertNotIn("exhausted:session", decision["blockers"])
                self.assertTrue(decision["allowed"])

    def test_updated_at_accepts_exact_inclusive_boundaries(self):
        for updated_at in ((NOW - 300) * 1000, (NOW + 60) * 1000):
            with self.subTest(updated_at=updated_at):
                quota = self.limits(self.raw(updated_at=updated_at, session=reading(100)))
                self.assertEqual(quota["status"], "ok")
                self.assertTrue(quota["windows"]["session"]["fresh"])
                self.assertTrue(quota["windows"]["session"]["exhausted"])

    def test_updated_at_rejects_subsecond_overflow_and_stale_100(self):
        for updated_at in ((NOW - 300.001) * 1000, (NOW + 60.001) * 1000):
            with self.subTest(updated_at=updated_at):
                quota = self.limits(self.raw(updated_at=updated_at, session=reading(100)))
                self.assertEqual(quota["status"], "stale")
                self.assertFalse(quota["windows"]["session"]["fresh"])
                self.assertFalse(quota["windows"]["session"]["exhausted"])
                decision = self.route(quota, uncertain=True, allow_unverified=True)
                self.assertTrue(decision["allowed"])

    def test_duplicates_are_uncertain_regardless_of_order_and_not_persisted(self):
        for entries in ([bucket("pool", 20), bucket("pool", 100)],
                        [bucket("pool", 100), bucket("pool", 20)]):
            with self.subTest(entries=entries):
                for item in entries:
                    item["resetsAt"] = (NOW + 3600) * 1000
                quota = self.limits(self.raw(buckets=entries))
                window = quota["windows"]["pool"]
                self.assertFalse(window["fresh"])
                self.assertIsNone(window["left_pct"])
                self.assertTrue(window["exhausted"])
                self.assertEqual(self.stored_samples(), [])
                decision = self.route(quota, uncertain=True, allow_unverified=True)
                self.assertEqual(decision["blockers"], ["exhausted:pool"])

    def test_identical_duplicates_do_not_persist_the_first_reading(self):
        entries = [bucket("pool", 20, (NOW + 3600) * 1000)] * 2
        quota = self.limits(self.raw(buckets=entries))
        self.assertFalse(quota["windows"]["pool"]["fresh"])
        self.assertFalse(quota["windows"]["pool"]["exhausted"])
        self.assertEqual(self.stored_samples(), [])

    def test_standard_and_named_collision_is_uncertain(self):
        quota = self.limits(
            self.raw(
                session=reading(10, (NOW + 3600) * 1000),
                buckets=[bucket("session", 20, (NOW + 3600) * 1000)],
            )
        )
        self.assertFalse(quota["windows"]["session"]["fresh"])
        self.assertEqual(self.stored_samples(), [])
        self.assertIn("unverified_disabled", self.route(quota)["blockers"])

    def test_null_standard_window_does_not_collide_with_named_window(self):
        quota = self.limits(self.raw(session=None, buckets=[bucket("session", 10)]))
        self.assertTrue(quota["windows"]["session"]["fresh"])
        self.assertTrue(self.route(quota)["allowed"])

    def test_malformed_bucket_container_uncerts_provider_but_keeps_standards(self):
        for buckets in ({}, "pool", 42):
            with self.subTest(buckets=buckets):
                quota = self.limits(
                    self.raw(
                        buckets=buckets,
                        session=reading(20, (NOW + 3600) * 1000),
                    )
                )
                self.assertTrue(quota["uncertain"])
                self.assertTrue(quota["windows"]["session"]["fresh"])
                self.assertEqual(quota["windows"]["session"]["n"], 1)
                self.assertIn("unverified_disabled", self.route(quota)["blockers"])
                self.db.execute("DELETE FROM windows")

    def test_unidentifiable_bucket_uncerts_provider_without_losing_valid_windows(self):
        for item in (None, {}, {"name": ""}, {"name": "   "}, {"name": 7}):
            with self.subTest(item=item):
                quota = self.limits(self.raw(buckets=[item], session=reading(20)))
                self.assertTrue(quota["uncertain"])
                self.assertTrue(quota["windows"]["session"]["fresh"])
                self.assertIn("unverified_disabled", self.route(quota)["blockers"])

    def test_pool_ignores_unrelated_bad_windows_but_nonpool_does_not(self):
        quota = self.limits(
            self.raw(
                session=reading(10),
                weekly=reading(20),
                monthly=reading("bad"),
                buckets=[bucket("pool", 30), bucket("other", "bad")],
            )
        )
        pooled = self.route(quota, pool="pool")
        self.assertTrue(pooled["allowed"])
        self.assertNotIn("unverified_billing_or_quota", pooled["warnings"])
        unpooled = self.route(quota)
        self.assertIn("unverified_disabled", unpooled["blockers"])

    def test_pool_remains_required_with_double_opt_in(self):
        quota = self.limits(self.raw(session=reading(10), weekly=reading(20)))
        decision = self.route(quota, pool="pool", uncertain=True, allow_unverified=True)
        self.assertTrue(decision["allowed"])
        self.assertIn("unverified_billing_or_quota", decision["warnings"])

    def test_fresh_100_blocks_despite_malformed_bucket_and_double_opt_in(self):
        quota = self.limits(self.raw(buckets=[None], session=reading(100)))
        decision = self.route(quota, uncertain=True, allow_unverified=True)
        self.assertEqual(decision["blockers"], ["exhausted:session"])
        self.assertIn("unverified_billing_or_quota", decision["warnings"])

    def test_positive_sliver_rounded_to_zero_is_not_exhausted(self):
        quota = self.limits(self.raw(session=reading(99.999999)))
        self.assertEqual(quota["windows"]["session"]["left_pct"], 0)
        self.assertFalse(quota["windows"]["session"]["exhausted"])
        decision = self.route(quota)
        self.assertNotIn("exhausted:session", decision["blockers"])
        self.assertTrue(decision["allowed"])

    def test_unrelated_valid_window_retains_existing_history(self):
        reset = NOW + 86400
        key = digest(["codex", None, None]) + "/session"
        self.db.execute(
            "INSERT INTO windows VALUES (?, ?, ?, ?)",
            (key, reset, NOW - 7200, 10),
        )
        self.conf["reserve_pct"]["codex"] = 10
        quota = self.limits(
            self.raw(
                session=reading(20, reset * 1000),
                buckets=[bucket("broken", "bad")],
            )
        )
        window = quota["windows"]["session"]
        self.assertTrue(window["fresh"])
        self.assertEqual(window["n"], 2)
        self.assertEqual(window["burn_per_day"], 120)
        self.assertEqual(window["days_to_reserve"], 0.583)
        self.assertEqual(len(self.stored_samples()), 2)
        self.assertFalse(quota["windows"]["broken"]["fresh"])

    def test_metered_policy_does_not_gain_subscription_window_blockers(self):
        quota = self.limits(self.raw(buckets=[None], session=reading(100)))
        decision = self.route(quota, billing="metered")
        self.assertTrue(decision["allowed"])
        self.assertEqual(decision["blockers"], [])
        self.assertNotIn("unverified_billing_or_quota", decision["warnings"])


if __name__ == "__main__":
    unittest.main()
