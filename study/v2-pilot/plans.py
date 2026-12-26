"""Run both planners with the same synthetic account snapshots. No calls to providers."""

import json
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def matrix():
    from tests.test_recommend_policy import make_snap
    from tests.test_team_flow import TeamFixture, block, workload

    f = TeamFixture()
    f.setUp()
    out = []

    def record(name, doc, load="free"):
        snap = make_snap()
        if load == "full":
            snap["local"]["active"] = 2
        if load == "unknown":
            snap["local"].update(active=None, queue=None)
        if load == "queued":
            snap["local"]["queue"] = 2
        if load == "empty":
            for w in snap["limits"]["codex"]["windows"].values():
                w.update(usable=0, left_pct=0, risk="empty")
        f.snap.clear()
        f.snap.update(snap)
        for priority in ("balanced", "speed", "quota"):
            data = f.team("plan", doc=dict(doc, priority=priority))
            k = data["recommended"]
            row = data["plans"].get(k, {})
            out.append(
                {
                    "case": name,
                    "load": load,
                    "priority": priority,
                    "strategy": k,
                    "seconds": row.get("duration_s"),
                    "agents": {
                        id: c["agent"] for id, c in row.get("assignment", {}).items()
                    },
                    "reason": data["decision"]["reason"],
                }
            )

    try:
        with patch("team_plan.child_available", return_value=True):
            for host in (80, 160, 320):
                for local in (60, 120, 240, 480):
                    for load in ("free", "full", "unknown", "queued", "empty"):
                        record(
                            f"background-{host}-{local}",
                            workload(
                                block(
                                    "impl",
                                    host,
                                    via="coordinator",
                                    targets=["compute.py"],
                                ),
                                block(
                                    "qa",
                                    40,
                                    role="tests",
                                    targets=["qa.py"],
                                    estimates_s={"opencode2": local},
                                ),
                                coupling="independent",
                                external_check=True,
                            ),
                            load,
                        )
            for solo in (None, 120, 200, 211, 250, 320, 480):
                for link in ["shared", "independent"]:
                    doc = workload(
                        *(
                            block("module" + str(i), s, targets=[str(i) + ".py"])
                            for i, s in enumerate([85, 95, 100])
                        ),
                        coupling=link,
                        external_check=True,
                    )
                    if solo:
                        doc["solo_s"] = solo
                    record("modules-" + link + "-" + str(solo), doc)
            for load in ("free", "full", "unknown", "queued", "empty"):
                record(
                    "private",
                    workload(
                        block("private", 40, role="review", via="worker"),
                        local_only=True,
                    ),
                    load,
                )
                record(
                    "review",
                    workload(
                        block("core", 100, via="coordinator"),
                        block("audit", 70, role="review"),
                        require_review=True,
                    ),
                    load,
                )
            record(
                "chain",
                workload(
                    block("first", 100, targets=["a.py"]),
                    block("second", 80, after=["first"], targets=["b.py"]),
                    block("third", 75, after=["second"], targets=["c.py"]),
                    external_check=True,
                ),
            )
            record(
                "research",
                workload(
                    *(
                        block("scan" + str(i), s, role="research")
                        for i, s in enumerate([110, 140, 120])
                    )
                ),
            )
    finally:
        f.doCleanups()
    return out


def replay(ref):
    with tempfile.TemporaryDirectory() as d:
        archive = sp.check_output(
            ["git", "archive", ref, "adaptive-orchestrator", "tests"], cwd=ROOT
        )
        sp.run(["tar", "-xf", "-", "-C", d], input=archive, check=True)
        return json.loads(
            sp.check_output(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--snapshot", d],
                cwd=ROOT,
            )
        )


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--snapshot":
        sys.path.insert(0, sys.argv[2])
        print(json.dumps(matrix()))
    else:
        a, b = map(replay, ["f88fd97", "7f58ad6"])
        assert len(a) == len(b) == 258
        for x, y in zip(a, b):
            assert (x["case"], x["load"], x["priority"]) == (
                y["case"],
                y["load"],
                y["priority"],
            )
            if y["case"] == "private":
                assert set(y["agents"].values()) <= {"opencode2", "coordinator"}
            if y["load"] == "full":
                assert "opencode2" not in y["agents"].values()
            if y["load"] == "empty":
                assert "codex" not in y["agents"].values()
        print(json.dumps({"f88fd97": a, "7f58ad6": b}, ensure_ascii=False, indent=1))
