"""Contract tests for the public team_plan.normalize(raw) validation surface.

The module lives only in the parent repository, so it is imported by path.
Invalid input must raise ValueError without coupling tests to message text.
Every file name used below is a safe, unique, intentionally nonexistent
relative path: normalize never needs the files on disk.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
from team_plan import normalize  # noqa: E402


def make_block(bid, **over):
    """One ordinary valid block; override fields to build cases."""
    block = {"id": bid, "brief": f"Private prompt for {bid}", "seconds": 60}
    block.update(over)
    return block


def make_raw(blocks, **over):
    raw = {"startup_s": 30, "integration_s": 45, "verify_s": 20, "blocks": blocks}
    raw.update(over)
    return raw


class ValidPlanTest(unittest.TestCase):
    def test_returns_doc_and_private_keyed_by_id(self):
        targets = ["notes/alpha.md"]
        inputs = ["refs/spec.md"]
        raw = make_raw([make_block("alpha", via="child", targets=targets, inputs=inputs)])
        doc, private = normalize(raw)
        self.assertEqual(set(doc["blocks"]), {"alpha"})
        self.assertEqual(set(private), {"alpha"})
        self.assertEqual(private["alpha"]["brief"], "Private prompt for alpha")
        self.assertEqual(private["alpha"]["targets"], targets)
        self.assertEqual(private["alpha"]["inputs"], inputs)
        self.assertEqual(doc["blocks"]["alpha"]["id"], "alpha")
        self.assertEqual(doc["blocks"]["alpha"]["seconds"], 60)

    def test_serialized_doc_hides_paths_and_briefs(self):
        raw = make_raw([
            make_block("writer", via="child", targets=["docs/plan.md"], inputs=["refs/spec.md"]),
            make_block("reader", role="research", inputs=["refs/spec.md"]),
        ])
        doc, _ = normalize(raw)
        blob = json.dumps(doc)
        for hidden in ("Private prompt for writer", "Private prompt for reader",
                       "docs/plan.md", "refs/spec.md"):
            self.assertNotIn(hidden, blob)

    def test_defaults_and_optional_fields(self):
        doc, _ = normalize(make_raw([make_block("plain", seconds=45.5)],
                                     startup_s=12.5, verify_s=0))
        self.assertEqual(doc["startup_s"], 12.5)
        self.assertEqual(doc["verify_s"], 0)
        block = doc["blocks"]["plain"]
        self.assertEqual(block["seconds"], 45.5)
        self.assertEqual(block["role"], "work")
        self.assertEqual(block["via"], "auto")
        self.assertEqual(block["after"], [])
        self.assertFalse(block["local_only"])
        self.assertFalse(block["urgent"])
        self.assertFalse(block["external_check"])


class InvalidFieldTest(unittest.TestCase):
    def test_rejects_bad_raw_shape(self):
        for raw in (None, [], "plan", {}, {"blocks": "nope"}, {"blocks": []}):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    normalize(raw)

    def test_rejects_unknown_fields(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([make_block("alpha")], owner="alice"))
        with self.assertRaises(ValueError):
            normalize(make_raw([{**make_block("alpha"), "priority": "high"}]))

    def test_rejects_bad_block_core_fields(self):
        bad = [
            {"brief": None}, {"brief": ""}, {"brief": "  \n "}, {"brief": 42},
            {"id": None}, {"id": 123}, {"role": "architect"}, {"via": "telepathy"},
            {"targets": "docs/plan.md"}, {"inputs": [7]}, {"after": "beta"},
            {"agent": "gpt-9"}, {"require_review": "yes"},
        ]
        for over in bad:
            with self.subTest(over=over):
                with self.assertRaises(ValueError):
                    normalize(make_raw([make_block("alpha", **over)]))

    def test_rejects_agent_on_coordinator_route(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([make_block("alpha", via="coordinator", agent="codex")]))


class InvalidTimeTest(unittest.TestCase):
    def test_rejects_bad_top_durations(self):
        for key in ("startup_s", "integration_s", "verify_s"):
            for value in (-5, "30", None, True, float("inf"), float("nan")):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ValueError):
                        normalize(make_raw([make_block("alpha")], **{key: value}))
            raw = make_raw([make_block("alpha")])
            del raw[key]
            with self.subTest(missing=key):
                with self.assertRaises(ValueError):
                    normalize(raw)

    def test_rejects_bad_block_seconds(self):
        for value in (0, -3, "60", None, True, float("inf"), float("nan")):
            with self.subTest(seconds=value):
                with self.assertRaises(ValueError):
                    normalize(make_raw([make_block("alpha", seconds=value)]))


class InvalidIdTest(unittest.TestCase):
    def test_rejects_bad_ids(self):
        for bad in ("", "Alpha", "1alpha", "al pha", "alpha!", "альфа", "a" * 49):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalize(make_raw([make_block("alpha", id=bad)]))

    def test_accepts_boundary_and_mixed_ids(self):
        doc, _ = normalize(make_raw([make_block("a" * 48), make_block("id_1-2x")]))
        self.assertEqual(set(doc["blocks"]), {"a" * 48, "id_1-2x"})


class DuplicateIdTest(unittest.TestCase):
    def test_rejects_duplicate_ids(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([make_block("alpha"), make_block("alpha", brief="Other brief")]))


class DependencyTest(unittest.TestCase):
    def test_rejects_unknown_predecessor(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([make_block("alpha", after=["ghost"])]))

    def test_rejects_cycles(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([
                make_block("alpha", after=["beta"]),
                make_block("beta", after=["alpha"]),
            ]))
        with self.assertRaises(ValueError):
            normalize(make_raw([make_block("alpha", after=["alpha"])]))

    def test_rejects_repeated_dependency(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([
                make_block("alpha"),
                make_block("beta", after=["alpha", "alpha"]),
            ]))

    def test_accepts_ordered_chain(self):
        doc, _ = normalize(make_raw([
            make_block("beta", after=["alpha"]),
            make_block("alpha"),
        ]))
        self.assertEqual(doc["blocks"]["beta"]["after"], ["alpha"])


class FileClashTest(unittest.TestCase):
    def test_rejects_overlapping_writes(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([
                make_block("alpha", via="child", targets=["docs/shared.md"]),
                make_block("beta", via="child", targets=["docs/shared.md"]),
            ]))

    def test_rejects_write_read_overlap(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([
                make_block("alpha", via="child", targets=["docs/plan.md"]),
                make_block("beta", inputs=["docs/plan.md"]),
            ]))

    def test_rejects_block_reading_its_own_target(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([
                make_block("alpha", via="child", targets=["docs/plan.md"], inputs=["docs/plan.md"]),
            ]))

    def test_allows_shared_reads(self):
        doc, _ = normalize(make_raw([
            make_block("alpha", inputs=["refs/spec.md"]),
            make_block("beta", inputs=["refs/spec.md"]),
        ]))
        self.assertEqual(set(doc["blocks"]), {"alpha", "beta"})

    def test_allows_direct_order(self):
        doc, _ = normalize(make_raw([
            make_block("alpha", via="child", targets=["docs/plan.md"]),
            make_block("beta", via="child", targets=["docs/plan.md"], after=["alpha"]),
        ]))
        self.assertEqual(set(doc["blocks"]), {"alpha", "beta"})

    def test_allows_transitive_order(self):
        doc, _ = normalize(make_raw([
            make_block("alpha", via="child", targets=["docs/plan.md"]),
            make_block("mid", via="child", targets=["docs/plan.md"], after=["alpha"]),
            make_block("beta", via="child", targets=["docs/plan.md"], after=["mid"]),
        ]))
        self.assertEqual(set(doc["blocks"]), {"alpha", "mid", "beta"})


class RouteRuleTest(unittest.TestCase):
    def test_rejects_writes_via_native_worker_ask(self):
        for via in ("native", "worker", "ask"):
            with self.subTest(via=via):
                with self.assertRaises(ValueError):
                    normalize(make_raw([make_block("alpha", via=via, targets=["docs/plan.md"])]))

    def test_rejects_writes_by_research_review(self):
        for role in ("research", "review"):
            with self.subTest(role=role):
                with self.assertRaises(ValueError):
                    normalize(make_raw([
                        make_block("alpha", role=role, via="child", targets=["docs/plan.md"]),
                    ]))

    def test_child_requires_targets(self):
        with self.assertRaises(ValueError):
            normalize(make_raw([make_block("alpha", via="child")]))

    def test_native_ask_need_research_review_role(self):
        for via in ("native", "ask"):
            with self.subTest(via=via):
                with self.assertRaises(ValueError):
                    normalize(make_raw([make_block("alpha", via=via, role="work")]))
        doc, _ = normalize(make_raw([
            make_block("alpha", via="native", role="review", inputs=["refs/spec.md"]),
        ]))
        self.assertIn("alpha", doc["blocks"])

    def test_agent_route_rules(self):
        # native pins codex and ask pins the local model; other pins are rejected
        with self.assertRaises(ValueError):
            normalize(make_raw([make_block("alpha", via="native", role="review", agent="kimi")]))
        with self.assertRaises(ValueError):
            normalize(make_raw([make_block("alpha", via="ask", role="review", agent="codex")]))
        doc, _ = normalize(make_raw([
            make_block("alpha", via="child", targets=["docs/plan.md"], agent="codex"),
        ]))
        self.assertEqual(doc["blocks"]["alpha"]["agent"], "codex")


class LocalOnlyTest(unittest.TestCase):
    def test_root_local_only_cannot_be_relaxed_by_block(self):
        doc, _ = normalize(make_raw([make_block("alpha", local_only=False)], local_only=True))
        self.assertTrue(doc["blocks"]["alpha"]["local_only"])

    def test_block_local_only_sticks(self):
        doc, _ = normalize(make_raw([make_block("alpha", local_only=True)]))
        self.assertTrue(doc["blocks"]["alpha"]["local_only"])
        doc, _ = normalize(make_raw([make_block("alpha")]))
        self.assertFalse(doc["blocks"]["alpha"]["local_only"])


class RequireReviewTest(unittest.TestCase):
    def test_review_after_all_writes_ok(self):
        writers = [
            make_block("alpha", via="child", targets=["docs/a.md"]),
            make_block("beta", via="child", targets=["docs/b.md"]),
        ]
        gate = make_block("gate", role="review", inputs=["docs/a.md", "docs/b.md"],
                          after=["alpha", "beta"])
        doc, _ = normalize(make_raw(writers + [gate], require_review=True))
        self.assertEqual(set(doc["blocks"]), {"alpha", "beta", "gate"})

    def test_missing_or_partial_review_rejected(self):
        writers = [
            make_block("alpha", via="child", targets=["docs/a.md"]),
            make_block("beta", via="child", targets=["docs/b.md"]),
        ]
        with self.subTest(case="no review block"):
            with self.assertRaises(ValueError):
                normalize(make_raw(writers, require_review=True))
        with self.subTest(case="review follows only one write"):
            with self.assertRaises(ValueError):
                normalize(make_raw(
                    writers + [make_block("gate", role="review", after=["alpha"])],
                    require_review=True))

    def test_non_review_follower_rejected(self):
        writers = [
            make_block("alpha", via="child", targets=["docs/a.md"]),
            make_block("beta", via="child", targets=["docs/b.md"]),
        ]
        with self.assertRaises(ValueError):
            normalize(make_raw(
                writers + [make_block("gate", after=["alpha", "beta"])],
                require_review=True))


if __name__ == "__main__":
    unittest.main()