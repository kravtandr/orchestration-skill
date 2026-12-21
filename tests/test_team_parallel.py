"""Independent cross-check: observed intervals must reproduce projected resource usage."""

import random
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adaptive-orchestrator/scripts"))
from team_metrics import summarize
from team_timeline import schedule


class JointSchedule(TestCase):
    def test_generated_schedules_match_integer_time_oracle(self):
        rng = random.Random(521)
        for _ in range(150):
            tasks = {}
            limit, local_limit = rng.randint(1, 4), rng.randint(1, 2)
            for i in range(rng.randint(2, 17)):
                owner = rng.choice(["coordinator", "kimi", "qwen1", "qwen2", "cursor"])
                tasks[str(i)] = dict(
                    id=str(i),
                    owner=owner,
                    seconds=rng.randint(1, 6),
                    after=[k for k in tasks if rng.random() < 0.17],
                    local=owner.startswith("qwen"),
                )
            inputs = list(tasks.values())
            rng.shuffle(inputs)
            forecast = schedule(inputs, limit, local_limit)
            slots = {r["id"]: r for r in forecast["timeline"]}
            self.assertEqual(set(slots), set(tasks))
            attempts = []
            for key, t in tasks.items():
                a, b = slots[key]["start_s"], slots[key]["end_s"]
                self.assertEqual(b - a, t["seconds"])
                self.assertTrue(all(slots[p]["end_s"] <= a for p in t["after"]))
                attempts.append(
                    dict(id=key, started=a, ended=b, agent=t["owner"], outcome="accepted")
                )
            end = forecast["duration_s"]
            self.assertEqual(sum(tasks[k]["seconds"] for k in forecast["critical_path"]), end)
            observed = summarize(attempts, 0, end)
            overlap, peak = 0, 0
            for second in range(end):
                owners = [t["agent"] for t in attempts if t["started"] <= second < t["ended"]]
                self.assertEqual(len(set(owners)), len(owners))
                peak = max(peak, len(owners) - ("coordinator" in owners))
                self.assertLessEqual(sum(k.startswith("qwen") for k in owners), local_limit)
                overlap += len(owners) > 1
            self.assertLessEqual(peak, limit)
            self.assertEqual(peak, forecast["peak_parallel"])
            self.assertEqual(overlap, observed["parallel_s"])
            self.assertEqual(0, observed["idle_s"])
