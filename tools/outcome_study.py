"""Public projection of one frozen, paired comparison. No live accounts or model calls."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "study/outcomes/snapshot.json"
OUTPUT = ROOT / "adaptive-orchestrator/config/outcomes.json"
BASE = "a3d28c315da33165137d326168744362e7b53e81"
PROFILES = {
    "codex": ("gpt-6.3-astra", "medium", "verified"),
    "kimi": ("kimi-code/k3.1-pro-highspeed", "default", "verified"),
    "opencode2": ("litellm/qwen4-35b-a3b-w4a16-think", "default", "verified"),
    "cursor": ("composer-2.5", "default", "launch"),
}
TOTALS = {"usage": 32, "widgets": 38, "sql": 44, "tests": 36}
PARTS = {
    "usage": {"whole": "cursor"},
    "widgets": {"sweep": "cursor", "search": "kimi", "retention": "opencode2"},
    "sql": {"sessions": "cursor", "cost": "kimi", "outages": "opencode2"},
    "tests": {"forecast": "opencode2", "metrics": "kimi", "timeline": "kimi"},
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def points(result, case):
    checks = result["results"]
    check(all(type(x) is bool for x in checks.values()), "Unscored checks")
    check(sum(checks.values()) == result["passed"] and len(checks) == result["total"], case)
    if case == "tests":
        originals = [v for k, v in checks.items() if k.endswith("/original")]
        check(len(originals) == 3 and all(originals), "Broken baseline tests")
        checks = {k: v for k, v in checks.items() if "/mutant/" in k}
    check(len(checks) == TOTALS[case], case)
    return sum(checks.values())


def extract(path):
    """Read the separately archived results only when explicitly comparing the source."""
    data = json.loads(path.read_text(encoding="utf-8"))
    check(data["commit"] == BASE and data["date"] == "2026-12-21", "Unexpected study")
    runs = {}
    for r in data["runs"]:
        key, case = r["key"], r["case"]
        check(key == f"{case}-{r['method']}{r['round']}" and key not in runs, "Bad run key")
        workers = {}
        for w in r["workers"]:
            profile = tuple(w[k] for k in ("model", "effort", "proof"))
            check(profile == PROFILES[w["agent"]], "Unverified study profile")
            check(w["part"] not in workers, "Duplicate study assignment")
            workers[w["part"]] = dict(agent=w["agent"], execution_s=w["execution_s"])
        check(
            r["first_report_s"] == max(w["first_at_s"] for w in r["workers"]),
            "Use the last initial report, before corrections",
        )
        target = r
        if case in ("usage", "tests"):
            target = r["py39"]
            check(target["runtime"] == "3.9.6", "Use the intended Python version")
        runs[key] = dict(
            wall_s=r["wall_s"],
            reports_s=r["first_report_s"],
            first=points(target["first"], case),
            final=points(target["final"], case),
            original=points(r["first"], case),
            corrected=r["corrected"],
            workers=workers,
        )
    summary(runs)
    return runs


def summary(runs=None):
    if runs is None:
        runs = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    expected = {
        f"{case}-{arm}"
        for case in TOTALS
        for arm in ("a1", "b1", "a2", "b2", "c1")
        if arm != "c1" or case != "usage"
    }
    check(set(runs) == expected, "Expected eight pairs and three separate controls")
    stats = {}
    totals = Counter()
    wins = ahead = 0
    roles = Counter()
    timings = {agent: {} for agent in PROFILES}
    for case, total in TOTALS.items():
        result = dict(total=total, unit="mutants" if case == "tests" else "checks")
        for arm, label in (("a", "codex"), ("b", "balanced"), ("c", "control")):
            if arm == "c" and case == "usage":
                continue
            keys = [case + "-" + arm + i for i in ("1" if arm == "c" else "12")]
            rows = [runs[k] for k in keys]
            for row in rows:
                check(
                    set(row)
                    == {
                        "reports_s",
                        "wall_s",
                        "first",
                        "final",
                        "original",
                        "corrected",
                        "workers",
                    },
                    "Unexpected snapshot fields",
                )
                for k in ("reports_s", "wall_s"):
                    check(type(row[k]) in (int, float) and 0 < row[k] <= 86400, k)
                check(row["reports_s"] <= row["wall_s"], "Inverted time")
                for k in ("first", "final", "original"):
                    check(type(row[k]) is int and 0 <= row[k] <= total, k)
                check(type(row["corrected"]) is bool, "Invalid correction flag")
                check(row["corrected"] or row["first"] == row["final"], "Changed first attempt")
                workers = row["workers"]
                whole = "codex" if arm == "a" else "opencode2" if case == "tests" else "cursor"
                wanted = PARTS[case] if arm == "b" else {"whole": whole}
                check(set(workers) == set(wanted), "Unexpected assignment set")
                for part, agent in wanted.items():
                    worker = workers[part]
                    check(
                        set(worker) == {"agent", "execution_s"} and worker["agent"] == agent,
                        "Unexpected worker",
                    )
                    seconds = worker["execution_s"]
                    check(
                        type(seconds) in (float, int) and 0 < seconds <= row["reports_s"],
                        "Invalid assignment time",
                    )
                    if arm != "c":
                        timings[agent].setdefault(case, {}).setdefault(part, []).append(seconds)
                    if arm == "b":
                        roles[agent] += 1
                if arm != "c":
                    totals[label] += row["wall_s"]
            result[label] = dict(
                mean_s=round(mean(r["wall_s"] for r in rows), 3),
                wall_s=[r["wall_s"] for r in rows],
                reports_s=[r["reports_s"] for r in rows],
                first=[r["first"] for r in rows],
                final=[r["final"] for r in rows],
                corrections=sum(r["corrected"] for r in rows),
            )
            if arm == "c":
                result[label]["agent"] = rows[0]["workers"]["whole"]["agent"]
            if case == "usage":
                result[label]["python312_first"] = [r["original"] for r in rows]
        for i in ("1", "2"):
            a = runs[case + "-a" + i]
            b = runs[case + "-b" + i]
            wins += a["wall_s"] < b["wall_s"]
            ahead += a["wall_s"] < b["reports_s"]
        stats[case] = result
    return dict(
        date="2026-12-21",
        commit=BASE,
        boundary="preparation_to_parent_check",
        advisory_only=True,
        pairs=8,
        controls=3,
        codex_faster=wins,
        codex_before_reports=ahead,
        total_s={k: round(v, 3) for k, v in totals.items()},
        extra_pct=round(100 * (totals["balanced"] / totals["codex"] - 1), 1),
        assignments=dict(roles),
        profiles={
            k: dict(model=m, effort=e, proof=p, execution_s=timings[k])
            for k, (m, e, p) in PROFILES.items()
        },
        cases=stats,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="Original results.json from the private archive")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    projection = extract(args.results)
    if args.check:
        check(projection == json.loads(SNAPSHOT.read_text(encoding="utf-8")), "Snapshot drift")
    else:
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        with SNAPSHOT.open("x", encoding="utf-8") as f:
            json.dump(projection, f, indent=2)
            f.write("\n")
