"""Regression tests for the quota routing fix in discovery.limits / discovery.route.

Synthetic in-memory fixtures only: no Orca account, network or service is ever
contacted (discovery.limits/route are pure with respect to the fake sqlite db
and synthetic config). Run from this directory with PYTHONPATH pointed at the
frozen inputs snapshot:

    PYTHONPATH=<absolute path to inputs> python3 -B -m unittest test_fix
"""

import json
import sqlite3
import unittest

import discovery

NOW = 1_700_000_000.0
NOW_MS = int(NOW * 1000)
FUTURE_MS = int((NOW + 7 * 86400) * 1000)
PAST_MS = int((NOW - 3600) * 1000)


def make_conf(**overrides):
    conf = {
        "max_age_s": 900,
        "history_days": 45,
        "reserve_pct": {"codex": 12, "cursor": 5, "kimi": 5},
        "allow_metered": False,
        "allow_unverified": False,
        "local_only": False,
        "excluded_agents": [],
        "worker_blocks": {},
        "max_parallel": 4,
        "max_local": 2,
        "telemetry_file": None,
        "routes": {
            "codex": {"provider": "codex", "billing": "subscription"},
            "cursor": {
                "provider": "cursor",
                "billing": "subscription",
                "pool": "Cursor Models",
                "included": ["composer-2.5"],
            },
            "opencode2": {"provider": "litellm", "billing": "local", "configured": "litellm/test"},
            "kimi": {
                "provider": "kimi",
                "billing": "subscription",
                "configured": "kimi-code/k3.1-pro-highspeed",
            },
            "dsh": {"provider": "deepseek", "billing": "metered"},
            "qwen-code": {"provider": "qwen-code", "billing": "unknown"},
        },
    }
    conf.update(overrides)
    return conf


def make_db():
    """In-memory stand-in for the coordinator history db (same windows schema)."""
    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE windows (pool TEXT, reset REAL, ts REAL, used REAL,"
        " PRIMARY KEY(pool, reset, ts))"
    )
    return db


def persisted_names(db):
    rows = db.execute("SELECT pool FROM windows").fetchall()
    return [pool.rsplit("/", 1)[-1] for (pool,) in rows]


def reading(used=42.0, reset_ms=None):
    item = {"usedPercent": used}
    if reset_ms is not None:
        item["resetsAt"] = reset_ms
    return item


def provider(**overrides):
    data = {"status": "ok", "updatedAt": NOW_MS}
    data.update(overrides)
    return data


def limits_of(s, conf=None, db=None, now=NOW, provider_name="codex"):
    conf = make_conf() if conf is None else conf
    db = make_db() if db is None else db
    raw = {"rateLimits": {provider_name: s}}
    entry = discovery.limits(db, conf, raw, now).get(provider_name)
    return entry, db


def route_of(agent, entry, conf=None, models=None, local=None, kimi_default_ok=None, **kwargs):
    conf = make_conf() if conf is None else conf
    snap_provider = conf["routes"].get(agent, {}).get("provider", agent)
    snap = {
        "at": int(NOW),
        "missing": [],
        "installed": [agent],
        "models": {} if models is None else models,
        "limits": {snap_provider: entry} if entry is not None else {},
        "local":
            local
            if local is not None
            else {"adapter": True, "cli": True, "configured": True, "gpu_pct": None,
                  "queue": None, "active": None},
    }
    if kimi_default_ok is not None:
        snap["kimi_default_ok"] = kimi_default_ok
    return discovery.route(conf, snap, agent, **kwargs)


CURSOR_MODELS = {"cursor": [{"id": "composer-2.5", "efforts": []}]}


class HealthyBaselineTest(unittest.TestCase):
    """Legitimate launches keep working: healthy data routes and persists."""

    def test_healthy_provider_limits_and_route(self):
        s = provider(
            session=reading(30.0, FUTURE_MS),
            weekly=reading(10.0, FUTURE_MS),
            monthly=reading(5.0, FUTURE_MS),
        )
        entry, db = limits_of(s)
        self.assertEqual(entry["status"], "ok")
        self.assertEqual(entry["age_s"], 0)
        self.assertEqual(set(entry["windows"]), {"session", "weekly", "monthly"})
        for w in entry["windows"].values():
            self.assertTrue(w["fresh"])
            self.assertFalse(w["exhausted"])
            self.assertIn("risk", w)
            self.assertEqual(w["reserve_pct"], 12)
        self.assertEqual(entry["windows"]["session"]["left_pct"], 70.0)
        self.assertEqual(sorted(persisted_names(db)), ["monthly", "session", "weekly"])
        r = route_of("codex", entry)
        self.assertTrue(r["allowed"])
        self.assertEqual(r["blockers"], [])
        self.assertNotIn("unverified_billing_or_quota", r["warnings"])

    def test_missing_and_null_standard_windows_are_absent(self):
        s = provider(session=None, weekly=reading(10.0, FUTURE_MS))
        entry, db = limits_of(s)
        self.assertEqual(set(entry["windows"]), {"weekly"})
        r = route_of("codex", entry)
        self.assertTrue(r["allowed"])

    def test_route_and_limits_json_contract(self):
        s = provider(
            session=reading(30.0, FUTURE_MS),
            planType="pro",
            prepaidBalance={"available": True},
            buckets=[{"name": "Extra", "usedPercent": 20.0, "resetsAt": FUTURE_MS}],
        )
        entry, db = limits_of(s)
        self.assertEqual(
            set(entry), {"status", "age_s", "windows", "plan", "prepaid_available", "account"}
        )
        self.assertEqual(entry["plan"], "pro")
        self.assertIs(entry["prepaid_available"], True)
        blob = json.dumps({"codex": entry})
        self.assertIn("Extra", blob)
        r = route_of("codex", entry)
        self.assertEqual(
            set(r),
            {"agent", "provider", "model", "billing", "account", "pool",
             "blockers", "warnings", "allowed"},
        )
        self.assertEqual(r["model"], "configured")
        json.dumps(r)

    def test_provider_entry_guards_unchanged(self):
        conf, db = make_conf(), make_db()
        raw = {
            "rateLimits": {
                "codex": "junk",
                "cursor": {"updatedAt": NOW_MS},  # no status
                "kimi": {"status": "ok", "provider": "other"},  # identity mismatch
            }
        }
        self.assertEqual(discovery.limits(db, conf, raw, NOW), {})

    def test_unavailable_status_rules_unchanged(self):
        s = provider(status="unavailable")
        entry, _ = limits_of(s)
        self.assertIsNone(entry)  # unavailable without windows stays dropped
        s = provider(status="unavailable", session=reading(30.0, FUTURE_MS))
        entry, db = limits_of(s)
        self.assertEqual(entry["status"], "unavailable")
        self.assertFalse(entry["windows"]["session"]["fresh"])
        self.assertEqual(persisted_names(db), [])
        r = route_of("codex", entry)
        self.assertFalse(r["allowed"])
        self.assertIn("unverified_disabled", r["blockers"])


class WindowValidationTest(unittest.TestCase):
    """Malformed windows must mark the window untrusted, never silently drop."""

    BAD_USED = ("junk", True, False, -1, 101, float("nan"), float("inf"), None, [], 42.5)

    def test_invalid_used_percent_marks_window_untrusted(self):
        for bad in self.BAD_USED[:-1]:  # 42.5 is valid, checked separately
            with self.subTest(used=bad):
                entry, db = limits_of(provider(session={"usedPercent": bad}))
                w = entry["windows"]["session"]
                self.assertFalse(w["fresh"])
                self.assertFalse(w["exhausted"])
                self.assertEqual(persisted_names(db), [])
                r = route_of("codex", entry)
                self.assertFalse(r["allowed"])
                self.assertIn("unverified_disabled", r["blockers"])
                self.assertIn("unverified_billing_or_quota", r["warnings"])

    def test_valid_integer_and_boundary_used_percents(self):
        entry, _ = limits_of(provider(session=reading(42.5, FUTURE_MS)))
        self.assertTrue(entry["windows"]["session"]["fresh"])
        self.assertEqual(entry["windows"]["session"]["left_pct"], 57.5)
        entry, _ = limits_of(provider(session=reading(0, FUTURE_MS)))
        self.assertTrue(entry["windows"]["session"]["fresh"])
        self.assertFalse(entry["windows"]["session"]["exhausted"])
        entry, _ = limits_of(provider(session=reading(100, FUTURE_MS)))
        self.assertTrue(entry["windows"]["session"]["exhausted"])

    def test_non_dict_window_object_is_untrusted(self):
        for bad in ("junk", 7, [1], True):
            with self.subTest(session=bad):
                entry, db = limits_of(provider(session=bad))
                self.assertFalse(entry["windows"]["session"]["fresh"])
                self.assertEqual(persisted_names(db), [])
                self.assertFalse(route_of("codex", entry)["allowed"])

    def test_invalid_resets_at_is_untrusted(self):
        for bad in (0, -1000, True, False, "tomorrow", float("nan"), float("inf"), []):
            with self.subTest(resetsAt=bad):
                entry, db = limits_of(provider(session=reading(30.0, bad)))
                w = entry["windows"]["session"]
                self.assertFalse(w["fresh"])
                self.assertEqual(persisted_names(db), [])
                self.assertFalse(route_of("codex", entry)["allowed"])

    def test_rolling_window_is_valid_and_not_persisted(self):
        for item in (reading(30.0), {"usedPercent": 30.0, "resetsAt": None}):
            with self.subTest(item=item):
                entry, db = limits_of(provider(session=item))
                w = entry["windows"]["session"]
                self.assertTrue(w["fresh"])
                self.assertIsNone(w["reset_at"])
                self.assertEqual(w["left_pct"], 70.0)
                self.assertIn("risk", w)  # forecast still runs
                self.assertEqual(persisted_names(db), [])  # rolling windows keep no samples
                self.assertTrue(route_of("codex", entry)["allowed"])

    def test_expired_reset_is_untrusted_and_not_persisted(self):
        entry, db = limits_of(provider(session=reading(30.0, PAST_MS)))
        w = entry["windows"]["session"]
        self.assertFalse(w["fresh"])
        self.assertEqual(persisted_names(db), [])
        r = route_of("codex", entry)
        self.assertFalse(r["allowed"])
        self.assertIn("unverified_disabled", r["blockers"])
        self.assertNotIn("exhausted:session", r["blockers"])

    def test_freshness_bounds_are_inclusive_and_millisecond_precise(self):
        # exactly max_age_s old -> still fresh (inclusive)
        entry, _ = limits_of(provider(updatedAt=NOW_MS - 900 * 1000, session=reading(30.0, FUTURE_MS)))
        self.assertEqual(entry["status"], "ok")
        self.assertTrue(entry["windows"]["session"]["fresh"])
        # one millisecond older -> stale
        entry, _ = limits_of(provider(updatedAt=NOW_MS - 900 * 1000 - 1, session=reading(30.0, FUTURE_MS)))
        self.assertEqual(entry["status"], "stale")
        self.assertFalse(entry["windows"]["session"]["fresh"])
        # sub-second regression: int() truncation used to call 900.5s old "fresh"
        entry, _ = limits_of(provider(updatedAt=NOW_MS - 900_500, session=reading(30.0, FUTURE_MS)))
        self.assertEqual(entry["status"], "stale")
        self.assertEqual(persisted_names(limits_of(provider(updatedAt=NOW_MS - 900_500))[1]), [])
        # future skew: +60s inclusive fresh, beyond stale
        entry, _ = limits_of(provider(updatedAt=NOW_MS + 60_000, session=reading(30.0, FUTURE_MS)))
        self.assertEqual(entry["status"], "ok")
        entry, _ = limits_of(provider(updatedAt=NOW_MS + 60_001, session=reading(30.0, FUTURE_MS)))
        self.assertEqual(entry["status"], "stale")
        # missing or malformed updatedAt cannot be proven fresh
        s = provider(session=reading(30.0, FUTURE_MS))
        del s["updatedAt"]
        entry, _ = limits_of(s)
        self.assertEqual(entry["status"], "stale")
        self.assertIsNone(entry["age_s"])
        entry, _ = limits_of(provider(updatedAt="soon", session=reading(30.0, FUTURE_MS)))
        self.assertEqual(entry["status"], "stale")

    def test_stale_windows_are_not_persisted(self):
        entry, db = limits_of(
            provider(updatedAt=NOW_MS - 5000 * 1000, session=reading(30.0, FUTURE_MS))
        )
        self.assertEqual(entry["status"], "stale")
        self.assertEqual(persisted_names(db), [])


class BucketHandlingTest(unittest.TestCase):
    """Duplicates, collisions and structural damage make data uncertain."""

    def test_duplicate_bucket_is_uncertain_and_never_persists(self):
        a = {"name": "Cursor Models", "usedPercent": 20.0, "resetsAt": FUTURE_MS}
        b = {"name": "Cursor Models", "usedPercent": 80.0, "resetsAt": FUTURE_MS}
        for buckets in ([a, b], [b, a]):  # order must not matter
            with self.subTest(buckets=buckets[0]["usedPercent"]):
                entry, db = limits_of(
                    provider(session=reading(30.0, FUTURE_MS), buckets=buckets)
                )
                w = entry["windows"]["Cursor Models"]
                self.assertFalse(w["fresh"])
                self.assertNotIn("left_pct", w)  # no ambiguous reading is reported
                names = persisted_names(db)
                self.assertNotIn("Cursor Models", names)
                self.assertIn("session", names)  # unrelated window keeps its history
                self.assertFalse(route_of("codex", entry)["allowed"])

    def test_identical_duplicate_entries_are_uncertain(self):
        ident = {"name": "X", "usedPercent": 42.0, "resetsAt": FUTURE_MS}
        entry, db = limits_of(
            provider(session=reading(30.0, FUTURE_MS), buckets=[dict(ident), dict(ident)])
        )
        self.assertFalse(entry["windows"]["X"]["fresh"])
        self.assertNotIn("X", persisted_names(db))

    def test_bucket_colliding_with_standard_window_is_uncertain(self):
        # collision overwrites no longer happen: the window becomes uncertain
        entry, db = limits_of(
            provider(
                session=reading(30.0, FUTURE_MS),
                buckets=[{"name": "session", "usedPercent": 10.0, "resetsAt": FUTURE_MS}],
            )
        )
        w = entry["windows"]["session"]
        self.assertFalse(w["fresh"])
        self.assertNotIn("left_pct", w)
        self.assertNotIn("session", persisted_names(db))
        self.assertFalse(route_of("codex", entry)["allowed"])

    def test_bucket_named_like_standard_window_is_a_collision(self):
        entry, db = limits_of(
            provider(
                weekly=reading(10.0, FUTURE_MS),
                buckets=[{"name": "session", "usedPercent": 10.0, "resetsAt": FUTURE_MS}],
            )
        )
        self.assertFalse(entry["windows"]["session"]["fresh"])
        self.assertNotIn("session", persisted_names(db))

    def test_malformed_buckets_container_marks_provider_unverified(self):
        for bad in ({"name": "X"}, "buckets", 7, True):
            with self.subTest(buckets=bad):
                entry, db = limits_of(provider(session=reading(30.0, FUTURE_MS), buckets=bad))
                self.assertIs(entry.get("unverified"), True)
                # valid standard windows stay parsed and usable
                self.assertTrue(entry["windows"]["session"]["fresh"])
                self.assertIn("session", persisted_names(db))
                r = route_of("codex", entry)
                self.assertFalse(r["allowed"])
                self.assertIn("unverified_disabled", r["blockers"])
                self.assertIn("unverified_billing_or_quota", r["warnings"])

    def test_missing_or_null_buckets_container_is_empty(self):
        for bad in (None,):
            entry, _ = limits_of(provider(session=reading(30.0, FUTURE_MS), buckets=bad))
            self.assertNotIn("unverified", entry)
            self.assertTrue(route_of("codex", entry)["allowed"])
        entry, _ = limits_of(provider(session=reading(30.0, FUTURE_MS), buckets=[]))
        self.assertNotIn("unverified", entry)
        self.assertTrue(route_of("codex", entry)["allowed"])

    def test_unidentifiable_bucket_items_mark_provider_unverified(self):
        bad_items = ("junk", 7, None, [1], {"usedPercent": 10.0}, {"name": "", "usedPercent": 10.0},
                     {"name": "   ", "usedPercent": 10.0}, {"name": 7, "usedPercent": 10.0},
                     {"name": None, "usedPercent": 10.0})
        for bad_item in bad_items:
            with self.subTest(item=bad_item):
                entry, db = limits_of(
                    provider(
                        session=reading(30.0, FUTURE_MS),
                        weekly=reading(10.0, FUTURE_MS),
                        buckets=[{"name": "OK", "usedPercent": 5.0, "resetsAt": FUTURE_MS}, bad_item],
                    )
                )
                self.assertIs(entry.get("unverified"), True)
                # the identifiable sibling window stays fully usable
                self.assertTrue(entry["windows"]["OK"]["fresh"])
                self.assertIn("OK", persisted_names(db))
                # ... but the provider as a whole is uncertain
                r = route_of("codex", entry)
                self.assertFalse(r["allowed"])
                self.assertIn("unverified_disabled", r["blockers"])

    def test_unrelated_invalid_bucket_keeps_other_windows_usable(self):
        entry, db = limits_of(
            provider(
                session=reading(30.0, FUTURE_MS),
                buckets=[
                    {"name": "bad", "usedPercent": "junk"},
                    {"name": "good", "usedPercent": 20.0, "resetsAt": FUTURE_MS},
                ],
            )
        )
        self.assertFalse(entry["windows"]["bad"]["fresh"])
        good = entry["windows"]["good"]
        self.assertTrue(good["fresh"])
        self.assertEqual(good["left_pct"], 80.0)
        self.assertIn("risk", good)
        names = persisted_names(db)
        self.assertIn("good", names)
        self.assertNotIn("bad", names)

    def test_history_and_forecast_survive_across_calls(self):
        conf, db = make_conf(), make_db()
        first = provider(
            updatedAt=int((NOW - 60) * 1000),
            session=reading(30.0, FUTURE_MS),
            weekly=reading(10.0, FUTURE_MS),
            buckets=[
                {"name": "X", "usedPercent": 1.0, "resetsAt": FUTURE_MS},
                {"name": "X", "usedPercent": 2.0, "resetsAt": FUTURE_MS},
            ],
        )
        discovery.limits(db, conf, {"rateLimits": {"codex": first}}, NOW - 60)
        later = NOW + 3600
        second = provider(
            updatedAt=int((later - 60) * 1000),
            session=reading(40.0, FUTURE_MS),
            weekly=reading(10.0, FUTURE_MS),
        )
        entry = discovery.limits(db, conf, {"rateLimits": {"codex": second}}, later)["codex"]
        names = persisted_names(db)
        self.assertEqual(names.count("session"), 2)  # history preserved for valid windows
        self.assertEqual(names.count("weekly"), 2)
        self.assertNotIn("X", names)  # ambiguous window never persisted
        w = entry["windows"]["session"]
        self.assertEqual(w["n"], 2)
        self.assertEqual(w["risk"], "fast")  # two samples now drive the forecast
        r = route_of("codex", entry)
        self.assertIn("fast:session", r["warnings"])


class ExhaustionTest(unittest.TestCase):
    """A fresh 100% reading always blocks; stale/expired 100% never hard-blocks."""

    def test_fresh_full_window_blocks(self):
        entry, _ = limits_of(provider(session=reading(100.0, FUTURE_MS), weekly=reading(10.0, FUTURE_MS)))
        self.assertTrue(entry["windows"]["session"]["exhausted"])
        r = route_of("codex", entry)
        self.assertIn("exhausted:session", r["blockers"])
        self.assertFalse(r["allowed"])

    def test_fresh_full_rolling_window_blocks(self):
        entry, _ = limits_of(provider(session=reading(100.0)))
        r = route_of("codex", entry)
        self.assertIn("exhausted:session", r["blockers"])
        self.assertFalse(r["allowed"])

    def test_exhaustion_survives_double_opt_in(self):
        entry, _ = limits_of(provider(session=reading(100.0, FUTURE_MS)))
        conf = make_conf(allow_unverified=True)
        r = route_of("codex", entry, conf=conf, uncertain=True)
        self.assertIn("exhausted:session", r["blockers"])
        self.assertFalse(r["allowed"])
        self.assertNotIn("unverified_disabled", r["blockers"])

    def test_stale_full_window_is_not_a_hard_blocker(self):
        entry, _ = limits_of(
            provider(updatedAt=NOW_MS - 5000 * 1000, session=reading(100.0, FUTURE_MS))
        )
        self.assertFalse(entry["windows"]["session"]["exhausted"])
        r = route_of("codex", entry)
        self.assertNotIn("exhausted:session", r["blockers"])
        self.assertIn("unverified_billing_or_quota", r["warnings"])
        self.assertIn("unverified_disabled", r["blockers"])

    def test_expired_reset_full_window_is_not_a_hard_blocker(self):
        entry, _ = limits_of(provider(session=reading(100.0, PAST_MS)))
        self.assertFalse(entry["windows"]["session"]["fresh"])
        self.assertFalse(entry["windows"]["session"]["exhausted"])
        r = route_of("codex", entry)
        self.assertNotIn("exhausted:session", r["blockers"])
        self.assertFalse(r["allowed"])  # uncertain instead

    def test_duplicate_with_fresh_exhausted_reading_still_blocks(self):
        entry, db = limits_of(
            provider(
                session=reading(30.0, FUTURE_MS),
                buckets=[
                    {"name": "X", "usedPercent": 100.0, "resetsAt": FUTURE_MS},
                    {"name": "X", "usedPercent": 50.0, "resetsAt": FUTURE_MS},
                ],
            )
        )
        w = entry["windows"]["X"]
        self.assertFalse(w["fresh"])
        self.assertTrue(w["exhausted"])  # the fresh full reading is honored
        self.assertNotIn("X", persisted_names(db))
        r = route_of("codex", entry)
        self.assertIn("exhausted:X", r["blockers"])
        self.assertIn("unverified_disabled", r["blockers"])
        conf = make_conf(allow_unverified=True)
        r2 = route_of("codex", entry, conf=conf, uncertain=True)
        self.assertIn("exhausted:X", r2["blockers"])
        self.assertNotIn("unverified_disabled", r2["blockers"])
        self.assertFalse(r2["allowed"])

    def test_malformed_sibling_does_not_mask_fresh_exhausted(self):
        entry, _ = limits_of(
            provider(
                session=reading(100.0, FUTURE_MS),
                buckets=[{"name": "junk", "usedPercent": "nope"}],
            )
        )
        r = route_of("codex", entry)
        self.assertIn("exhausted:session", r["blockers"])
        self.assertIn("unverified_billing_or_quota", r["warnings"])

    def test_positive_sliver_is_not_rounded_to_zero(self):
        entry, _ = limits_of(provider(session=reading(99.99999, FUTURE_MS)))
        w = entry["windows"]["session"]
        self.assertGreater(w["left_pct"], 0)
        self.assertFalse(w["exhausted"])
        r = route_of("codex", entry)
        self.assertNotIn("exhausted:session", r["blockers"])
        self.assertTrue(r["allowed"])  # reserve risk stays a warning, not a blocker
        self.assertIn("reserve:session", r["warnings"])

    def test_exact_zero_left_still_blocks(self):
        entry, _ = limits_of(provider(session=reading(100.0, FUTURE_MS)))
        self.assertEqual(entry["windows"]["session"]["left_pct"], 0.0)
        self.assertIn("exhausted:session", route_of("codex", entry)["blockers"])

    def test_route_falls_back_to_legacy_left_pct_fields(self):
        # hand-built snapshots without the new flags keep the old admission semantics
        legacy = {"status": "ok", "windows": {"session": {"fresh": True, "left_pct": 0.0}}}
        r = route_of("codex", legacy)
        self.assertIn("exhausted:session", r["blockers"])
        legacy_ok = {"status": "ok", "windows": {"session": {"fresh": True, "left_pct": 25.0}}}
        self.assertTrue(route_of("codex", legacy_ok)["allowed"])


class PoolAndPolicyTest(unittest.TestCase):
    """Uncertainty applies only to relevant windows; local/metered stay as they were."""

    def test_pooled_ignores_unrelated_uncertainty(self):
        entry, _ = limits_of(
            provider(
                session=reading(30.0, FUTURE_MS),
                weekly=reading(10.0, FUTURE_MS),
                buckets=[
                    {"name": "Cursor Models", "usedPercent": 20.0, "resetsAt": FUTURE_MS},
                    {"name": "unrelated", "usedPercent": "junk"},
                    {"name": "dup", "usedPercent": 1.0, "resetsAt": FUTURE_MS},
                    {"name": "dup", "usedPercent": 2.0, "resetsAt": FUTURE_MS},
                ],
            ),
            provider_name="cursor",
        )
        r = route_of("cursor", entry, models=CURSOR_MODELS, model="composer-2.5")
        self.assertTrue(r["allowed"])
        self.assertNotIn("unverified_billing_or_quota", r["warnings"])

    def test_pooled_missing_pool_blocks(self):
        entry, _ = limits_of(
            provider(session=reading(30.0, FUTURE_MS), weekly=reading(10.0, FUTURE_MS)),
            provider_name="cursor",
        )
        r = route_of("cursor", entry, models=CURSOR_MODELS, model="composer-2.5")
        self.assertFalse(r["allowed"])
        self.assertIn("unverified_disabled", r["blockers"])

    def test_pooled_uncertain_pool_blocks(self):
        entry, _ = limits_of(
            provider(
                session=reading(30.0, FUTURE_MS),
                weekly=reading(10.0, FUTURE_MS),
                buckets=[{"name": "Cursor Models", "usedPercent": "junk"}],
            ),
            provider_name="cursor",
        )
        self.assertIn("Cursor Models", entry["windows"])  # present but untrusted
        r = route_of("cursor", entry, models=CURSOR_MODELS, model="composer-2.5")
        self.assertFalse(r["allowed"])
        self.assertIn("unverified_disabled", r["blockers"])

    def test_structural_unverified_blocks_even_when_pool_windows_are_healthy(self):
        entry, _ = limits_of(
            provider(
                session=reading(30.0, FUTURE_MS),
                weekly=reading(10.0, FUTURE_MS),
                buckets=[
                    {"name": "Cursor Models", "usedPercent": 20.0, "resetsAt": FUTURE_MS},
                    7,  # unidentifiable item -> whole provider uncertain
                ],
            ),
            provider_name="cursor",
        )
        self.assertIs(entry.get("unverified"), True)
        r = route_of("cursor", entry, models=CURSOR_MODELS, model="composer-2.5")
        self.assertFalse(r["allowed"])
        self.assertIn("unverified_disabled", r["blockers"])

    def test_double_opt_in_overrides_uncertainty_only_when_both_enabled(self):
        entry, _ = limits_of(provider(session={"usedPercent": "junk"}, weekly=reading(10.0, FUTURE_MS)))
        conf = make_conf(allow_unverified=True)
        r = route_of("codex", entry, conf=conf)  # caller did not mark uncertainty
        self.assertIn("unverified_disabled", r["blockers"])
        self.assertFalse(r["allowed"])
        r2 = route_of("codex", entry, conf=conf, uncertain=True)
        self.assertTrue(r2["allowed"])
        self.assertIn("unverified_billing_or_quota", r2["warnings"])

    def test_metered_policy_preserved(self):
        healthy = provider(prepaidBalance={"available": True})
        entry, _ = limits_of(healthy, provider_name="deepseek")
        self.assertIn("metered_disabled", route_of("dsh", entry)["blockers"])
        self.assertIn("metered_disabled", route_of("dsh", entry, paid=True)["blockers"])
        conf = make_conf(allow_metered=True)
        self.assertTrue(route_of("dsh", entry, conf=conf, paid=True)["allowed"])
        broke = provider(prepaidBalance={"available": False})
        entry2, _ = limits_of(broke, provider_name="deepseek")
        self.assertIn("no_balance", route_of("dsh", entry2, conf=conf, paid=True)["blockers"])
        stale = provider(updatedAt=NOW_MS - 5000 * 1000, prepaidBalance={"available": True})
        entry3, _ = limits_of(stale, provider_name="deepseek")
        r3 = route_of("dsh", entry3, conf=conf, paid=True)
        self.assertIn("unverified_disabled", r3["blockers"])
        # metered routing keeps its own policy: subscription windows stay irrelevant
        malformed = provider(session={"usedPercent": "junk"}, prepaidBalance={"available": True})
        entry4, _ = limits_of(malformed, provider_name="deepseek")
        self.assertTrue(route_of("dsh", entry4, conf=conf, paid=True)["allowed"])

    def test_local_policy_preserved(self):
        self.assertTrue(route_of("opencode2", None)["allowed"])
        queued = dict(
            adapter=True, cli=True, configured=True, gpu_pct=50.0, queue="deep", active=None
        )
        r = route_of("opencode2", None, local=queued)
        self.assertIn("local_queue", r["warnings"])
        self.assertIn("worker_auth_separate_from_cli", r["warnings"])
        unconfirmed = dict(adapter=True, cli=True, configured=False)
        self.assertIn(
            "local_configuration_not_confirmed",
            route_of("opencode2", None, local=unconfirmed)["blockers"],
        )
        # local routing ignores provider quota data entirely
        entry, _ = limits_of(provider(session={"usedPercent": "junk"}), provider_name="litellm")
        self.assertTrue(route_of("opencode2", entry)["allowed"])
        conf = make_conf(local_only=True)
        entry, _ = limits_of(provider())
        self.assertIn("local_only", route_of("codex", entry, conf=conf)["blockers"])

    def test_unknown_billing_blocks_by_default(self):
        entry, _ = limits_of(
            provider(session=reading(30.0, FUTURE_MS), weekly=reading(10.0, FUTURE_MS)),
            provider_name="qwen-code",
        )
        r = route_of("qwen-code", entry)
        self.assertIn("unverified_billing_or_quota", r["warnings"])
        self.assertIn("unverified_disabled", r["blockers"])
        conf = make_conf(allow_unverified=True)
        self.assertTrue(route_of("qwen-code", entry, conf=conf, uncertain=True)["allowed"])

    def test_kimi_branch_preserved(self):
        entry, _ = limits_of(
            provider(session=reading(30.0, FUTURE_MS), weekly=reading(10.0, FUTURE_MS)),
            provider_name="kimi",
        )
        r = route_of("kimi", entry, kimi_default_ok=False)
        self.assertIn("kimi_subscription_default_unconfirmed", r["blockers"])
        r = route_of("kimi", entry, kimi_default_ok=True)
        self.assertIn("uses_kimi_code_default", r["warnings"])
        self.assertTrue(r["allowed"])
        r = route_of("kimi", entry, kimi_default_ok=True, model="kimi-code/other")
        self.assertIn("kimi_default_mismatch", r["blockers"])


class PrivacyTest(unittest.TestCase):
    """No raw error messages, account identities or untrusted metadata leak out."""

    def test_no_raw_untrusted_metadata_in_output(self):
        conf, db = make_conf(), make_db()
        s = provider(
            session={"usedPercent": "secret-session-token"},
            weekly=reading(10.0, FUTURE_MS),
            buckets=[
                7,
                {"name": "", "usedPercent": "secret-bucket-token", "note": "internal-note"},
            ],
            usageMetadata={"readingAccount": {"accountId": "acct-12345"}},
        )
        raw = {"rateLimits": {"codex": s}, "codex": {"activeAccountId": "acct-12345"}}
        result = discovery.limits(db, conf, raw, NOW)
        blob = json.dumps(result)  # also proves the CLI JSON contract stays serializable
        for needle in ("secret-session-token", "secret-bucket-token", "internal-note", "acct-12345"):
            self.assertNotIn(needle, blob)
        entry = result["codex"]
        self.assertIsNotNone(entry["account"])
        self.assertNotEqual(entry["account"], "acct-12345")
        self.assertEqual(len(entry["account"]), 20)  # digest, never the raw identity
        self.assertEqual(set(entry["windows"]["session"]), {"fresh", "exhausted"})
        r = route_of("codex", entry)
        self.assertNotIn("secret", json.dumps(r))


if __name__ == "__main__":
    unittest.main()