import copy
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
import team_timeline


class TeamTimelineTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(team_timeline.schedule([], 0, 0), {
            "duration_s": 0,
            "critical_path": [],
            "timeline": [],
            "peak_parallel": 0,
            "peak_local": 0,
        })

    def test_dependencies_can_follow_successors_in_input(self):
        result = team_timeline.schedule([
            {"id": "c", "seconds": 1, "after": ["b"], "owner": "c"},
            {"id": "a", "seconds": 2, "owner": "a"},
            {"id": "b", "seconds": 3, "after": ["a"], "owner": "b"},
        ], 3, 0)
        self.assertEqual(result["duration_s"], 6)
        self.assertEqual(result["critical_path"], ["a", "b", "c"])
        self.assertEqual([(item["id"], item["start_s"], item["end_s"], item["wait_s"])
                          for item in result["timeline"]], [
            ("a", 0, 2, 0), ("b", 2, 5, 0), ("c", 5, 6, 0),
        ])

    def test_longest_remaining_chain_has_priority(self):
        result = team_timeline.schedule([
            {"id": "other", "seconds": 5, "owner": "other"},
            {"id": "first", "seconds": 1, "owner": "first"},
            {"id": "last", "seconds": 10, "after": ["first"], "owner": "last"},
        ], 1, 0)
        self.assertEqual([item["id"] for item in result["timeline"]], ["first", "last", "other"])
        self.assertEqual(result["duration_s"], 16)
        self.assertEqual(result["critical_path"], ["first", "last", "other"])

    def test_equal_priority_uses_input_order(self):
        result = team_timeline.schedule([
            {"id": "second-in-alphabet", "seconds": 1, "owner": "a"},
            {"id": "first-in-alphabet", "seconds": 1, "owner": "b"},
        ], 1, 0)
        self.assertEqual([item["id"] for item in result["timeline"]], [
            "second-in-alphabet", "first-in-alphabet",
        ])

    def test_owner_serializes_and_extends_critical_path(self):
        result = team_timeline.schedule([
            {"id": "short", "seconds": 2, "owner": "shared"},
            {"id": "long", "seconds": 3, "owner": "shared"},
        ], 4, 0)
        self.assertEqual(result["duration_s"], 5)
        self.assertEqual(result["critical_path"], ["long", "short"])
        self.assertEqual(result["timeline"][1]["wait_s"], 3)
        self.assertEqual(result["peak_parallel"], 1)

    def test_worker_slot_wait_is_measured_from_prerequisite_end(self):
        result = team_timeline.schedule([
            {"id": "blocker", "seconds": 5, "owner": "one"},
            {"id": "setup", "seconds": 1, "owner": "coordinator"},
            {"id": "dependent", "seconds": 2, "after": ["setup"], "owner": "two"},
        ], 1, 0)
        dependent = next(item for item in result["timeline"] if item["id"] == "dependent")
        self.assertEqual(dependent, {"id": "dependent", "start_s": 5, "end_s": 7, "wait_s": 4})
        self.assertEqual(result["critical_path"], ["blocker", "dependent"])

    def test_local_limit_is_inside_parallel_limit(self):
        result = team_timeline.schedule([
            {"id": "local-a", "seconds": 4, "local": True, "owner": "a"},
            {"id": "local-b", "seconds": 3, "local": True, "owner": "b"},
            {"id": "remote", "seconds": 2, "owner": "c"},
        ], 2, 1)
        self.assertEqual(result["duration_s"], 7)
        self.assertEqual(result["critical_path"], ["local-a", "local-b"])
        self.assertEqual(result["peak_parallel"], 2)
        self.assertEqual(result["peak_local"], 1)

    def test_coordinator_overlaps_without_external_slots(self):
        result = team_timeline.schedule([
            {"id": "coordinate", "seconds": 2, "local": True, "owner": "coordinator"},
            {"id": "work", "seconds": 2, "owner": "worker"},
        ], 1, 0)
        self.assertEqual(result["duration_s"], 2)
        self.assertEqual(result["peak_parallel"], 1)
        self.assertEqual(result["peak_local"], 0)

    def test_coordinator_tasks_serialize(self):
        result = team_timeline.schedule([
            {"id": "one", "seconds": 1, "owner": "coordinator"},
            {"id": "two", "seconds": 2, "owner": "coordinator"},
        ], 0, 0)
        self.assertEqual(result["duration_s"], 3)
        self.assertEqual(result["peak_parallel"], 0)
        self.assertEqual(result["critical_path"], ["two", "one"])

    def test_zero_duration_tasks_release_and_unlock_at_same_event(self):
        result = team_timeline.schedule([
            {"id": "other", "seconds": 2, "owner": "other"},
            {"id": "zero", "seconds": 0, "owner": "zero"},
            {"id": "child", "seconds": 3, "after": ["zero"], "owner": "child"},
        ], 1, 0)
        self.assertEqual([item["id"] for item in result["timeline"]], ["zero", "child", "other"])
        self.assertEqual(result["duration_s"], 5)
        self.assertEqual(result["peak_parallel"], 1)

    def test_input_is_not_mutated(self):
        tasks = [{"id": "b", "seconds": 0, "after": ["a"], "owner": "w"},
                 {"id": "a", "seconds": 1, "owner": "coordinator"}]
        original = copy.deepcopy(tasks)
        first = team_timeline.schedule(tasks, 1, 0)
        second = team_timeline.schedule(tasks, 1, 0)
        self.assertEqual(tasks, original)
        self.assertEqual(first, second)

    def test_impossible_worker_limits(self):
        worker = [{"id": "w", "seconds": 0, "owner": "worker"}]
        local = [{"id": "l", "seconds": 1, "local": True, "owner": "worker"}]
        with self.assertRaises(ValueError):
            team_timeline.schedule(worker, 0, 0)
        with self.assertRaises(ValueError):
            team_timeline.schedule(local, 1, 0)

    def test_invalid_graphs(self):
        graphs = [
            [{"id": "a", "seconds": 1, "after": ["missing"], "owner": "w"}],
            [{"id": "a", "seconds": 1, "after": ["a"], "owner": "w"}],
            [{"id": "a", "seconds": 1, "after": ["b"], "owner": "w"},
             {"id": "b", "seconds": 1, "after": ["a"], "owner": "w"}],
            [{"id": "a", "seconds": 1, "after": ["a", "a"], "owner": "w"}],
            [{"id": "a", "seconds": 1, "owner": "w"},
             {"id": "a", "seconds": 1, "owner": "w"}],
        ]
        for tasks in graphs:
            with self.subTest(tasks=tasks), self.assertRaises(ValueError):
                team_timeline.schedule(tasks, 1, 0)

    def test_invalid_task_fields(self):
        valid = {"id": "a", "seconds": 1, "owner": "w"}
        invalid = [
            None,
            [],
            {"id": "a", "seconds": 1},
            dict(valid, extra=True),
            dict(valid, id=""),
            dict(valid, id=1),
            dict(valid, owner=None),
            dict(valid, seconds=True),
            dict(valid, seconds=-1),
            dict(valid, seconds=math.inf),
            dict(valid, seconds=-math.inf),
            dict(valid, seconds=math.nan),
            dict(valid, seconds="1"),
            dict(valid, after="a"),
            dict(valid, after=[1]),
            dict(valid, local=1),
        ]
        for task in invalid:
            with self.subTest(task=task), self.assertRaises(ValueError):
                team_timeline.schedule([task], 1, 1)
        with self.assertRaises(ValueError):
            team_timeline.schedule(None, 1, 1)

    def test_invalid_limits(self):
        for limit in (-1, 1.0, True, False, "1"):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                team_timeline.schedule([], limit, 0)
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                team_timeline.schedule([], 0, limit)
        with self.assertRaises(ValueError):
            team_timeline.schedule([], None, None)

    def test_unbounded_external_schedule_still_serializes_local_overflow(self):
        tasks = [dict(id=f"remote{i}", seconds=3, owner=f"r{i}") for i in range(145)]
        tasks.extend(dict(id=f"local{i}", seconds=2, owner=f"l{i}", local=True) for i in range(5))
        result = team_timeline.schedule(tasks, None, 2)
        self.assertEqual(result["peak_parallel"], 147)
        self.assertEqual(result["peak_local"], 2)
        self.assertEqual(result["duration_s"], 6)
        self.assertEqual(
            [r["start_s"] for r in result["timeline"] if r["id"].startswith("local")],
            [0, 0, 2, 2, 4],
        )


if __name__ == "__main__":
    unittest.main()
