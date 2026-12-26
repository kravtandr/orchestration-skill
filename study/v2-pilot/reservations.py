"""Reproduce stuck isolated slots and owner recovery using a temporary ledger."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.test_team_flow import TeamFixture, experience, planner


def check():
    f = TeamFixture()
    f.setUp()
    try:
        refs = [
            experience.reserve(
                f.db,
                f.conf,
                "opencode2",
                "local",
                None,
                "search",
                "mixed",
                "bounded",
                "isolated",
            )
            for _ in range(2)
        ]
        f.db.execute("UPDATE jobs SET started=started-7*86400")
        f.db.commit()

        def slots():
            f.snap["workload"]["reserved"] = experience.running(f.db)
            return planner.capacity(f.conf, f.snap, 0)["local"]

        assert f.snap["local"]["active"] == 0 and slots() == 0
        with f.assertRaisesRegex(ValueError, "Local capacity"):
            f.reserve(agent="opencode2")
        with (
            patch.dict(os.environ, {"ORCA_AGENT_SESSION_ID": "different"}),
            f.assertRaisesRegex(ValueError, "owning"),
        ):
            f.call("record", refs[0], "--outcome", "infra", "--confirmed-inactive")
        assert slots() == 0
        for n, ref in enumerate(refs, 1):
            f.call("record", ref, "--outcome", "infra", "--confirmed-inactive")
            assert slots() == n
        print(
            "Temporary DB: 0 free after 7d, foreign closure refused, owner recovery 0 -> 1 -> 2"
        )
    finally:
        f.doCleanups()


if __name__ == "__main__":
    check()
