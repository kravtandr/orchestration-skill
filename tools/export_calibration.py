"""Export an explicitly selected, complete comparison. Never called by the offline site build."""

import argparse
from datetime import date
import json
import sqlite3
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "adaptive-orchestrator"
sys.path.insert(0, str(SKILL / "scripts"))
import calibration
from runtime import require
from settings import home, digest


def snapshot(db, cohorts, measured):
    cards = json.loads((SKILL / "config/cards.json").read_text())
    cases = calibration.suite()
    results = {}
    for cohort in cohorts:
        groups = calibration.report(db, cohort)
        require(groups, "No comparison data")
        for g in groups:
            key = g["agent"] + "/" + g["model"]
            require(key in cards, "Only models with a public card can be exported")
            require(g["attempts"] == g["n"] == len(g["runs_s"]) > 0, "Incomplete or mixed suites")
            require(g["proof"] in ("verified", "launch"), "Unconfirmed run")
            require(g["effort"] in ("default", "low", "medium", "high", "xhigh"), "Unexpected effort")
            require(g["strategy"] in ("adaptive", "frontier", "legacy"), "Unexpected strategy")
            rows = results.setdefault(key, [])
            require(
                all((r["strategy"] == "legacy") != (g["strategy"] == "legacy") for r in rows),
                "Ambiguous comparison for the same model",
            )
            rows.append(
                dict(
                    strategy=g["strategy"],
                    effort=g["effort"],
                    proof=g["proof"],
                    runs_s=g["runs_s"],
                    median_s=g["median"]["elapsed_s"],
                    correct=g["correct"],
                    total=g["total"],
                )
            )
    return dict(date=measured.isoformat(), suite=digest(cases), cases=len(cases), results=results)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cohort", action="append", required=True)
    cli.add_argument("--date", type=date.fromisoformat, required=True)
    args = cli.parse_args()
    path = home() / "history.sqlite3"
    require(not path.is_symlink(), "Unexpected history file")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        data = snapshot(db, args.cohort, args.date)
    finally:
        db.close()
    target = SKILL / "config/calibration.json"
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(target.name)
