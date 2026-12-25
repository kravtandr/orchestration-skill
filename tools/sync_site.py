"""Generate the offline handbook from repository sources only. No Orca or user state."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import outcome_study

SKILL = ROOT / "adaptive-orchestrator"
OUTPUT = ROOT / "site/skill-data.js"
INDEX = ROOT / "site/index.html"
LOCAL_ASSET = re.compile(r'((?:src|href)=")([\w-]+\.(?:js|css))(?:\?v=[0-9a-f]+)?(?=")')
sys.path.insert(0, str(SKILL / "scripts"))
import orchestrator
from settings import field_study, outcomes, parallelism as installed_comparison, profiles


def revision():
    digest = hashlib.sha256()
    for path in sorted(SKILL.rglob("*")):
        if path.is_file() and path.suffix in {".md", ".json", ".py", ".yaml", ".yml"}:
            digest.update(path.relative_to(SKILL).as_posix().encode() + b"\0")
            digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


def commands(parser, prefix=""):
    # The CLI defines its command tree with argparse. Only leaf commands run.
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                yield from commands(sub, (prefix + " " + name).strip())
            return
    yield (
        prefix,
        [a.option_strings[0] for a in parser._actions if a.option_strings and a.dest != "help"],
    )


def parallelism():
    """Export only the presentation fields of the separate CLI experiment."""
    path = ROOT / "study/parallelism/results.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    controls = json.loads(path.with_name("crosscheck.json").read_text(encoding="utf-8"))
    runs = {}
    for key in ("solo", "adaptive", "four", "serial"):
        run = data["runs"][key]
        if run["status"] != "accepted":
            raise ValueError("Revisit the comparisons for unfinished runs")
        originals = controls[key]["original_defect_failures"]
        if any(controls[key]["accepted_build_failures"].values()) or any(
            value is None for value in originals.values()
        ):
            raise ValueError("Inspect test compatibility before counting real defects")
        rows = [
            {
                **{
                    k: item[k]
                    for k in ("block", "agent", "proof", "start_s", "end_s", "approved_s")
                },
                # Orca's report timer is more precise than subtracting timeline positions.
                "execution_s": item["metrics"]["execution_s"],
            }
            for item in run["timeline"]
        ]
        runs[key] = {
            **{
                k: run[k]
                for k in (
                    "wall_s",
                    "expected_s",
                    "parallel_s",
                    "peak",
                    "first_pass",
                    "last_report_s",
                    "authors_tests",
                )
            },
            "timeline": rows,
            "qwen": next(
                (
                    {k: t["metrics"][k] for k in ("stream_tps", "execution_s")}
                    for t in run["timeline"]
                    if t["agent"] == "opencode2"
                ),
                None,
            ),
            "followups": [
                {k: event[k] for k in ("block", "start_s", "end_s")} for event in run["followups"]
            ],
            "interruptions": [
                {k: event[k] for k in ("block", "observed_s", "stream_s")}
                for event in run["interruptions"]
            ],
            "detected": sum(run["mutations"].values()),
            "total": len(run["mutations"]),
            "caught_timing": bool(originals["initial/adaptive/timing.py"]),
            "caught_markdown": bool(originals["initial/four/compare.py"]),
        }
    return {"date": data["date"], "checks": data["checks"], "runs": runs}


def comparison_summary(public):
    """The installed skill needs the observations, never the archive or identifiers."""
    runs = public["runs"]
    local = [r for r in runs.values() if r["qwen"]]
    return dict(
        source="cli",
        date=public["date"],
        contracts=1,
        n_per_plan=1,
        boundary="team_start_to_finish",
        single_child_agent=runs["solo"]["timeline"][0]["agent"],
        wall_s={k: r["wall_s"] for k, r in runs.items()},
        first_pass={k: r["first_pass"] for k, r in runs.items()},
        checks=public["checks"],
        test_suites=len(runs),
        caught_timing=sum(r["caught_timing"] for r in runs.values()),
        caught_markdown=sum(r["caught_markdown"] for r in runs.values()),
        qwen_tests=dict(
            boundary="dispatch_to_report",
            seconds=[r["qwen"]["execution_s"] for r in local],
            interruptions=sum(len(r["interruptions"]) for r in local),
        ),
        advisory_only=True,
    )


def data():
    def load(name):
        return json.loads((SKILL / "config" / name).read_text(encoding="utf-8"))

    prefs = load("preferences.json")
    cards = profiles()
    study = field_study()
    comparison = parallelism()
    if installed_comparison() != comparison_summary(comparison):
        raise ValueError("Rebuild the CLI comparison with tools/sync_site.py")
    paired = outcome_study.summary()
    if outcomes() != paired:
        raise ValueError("Rebuild the crossover comparison with tools/sync_site.py")
    strategies = (SKILL / "references/strategies.md").read_text(encoding="utf-8")
    titles = re.findall(r"^\d+\. \*\*(.+?)\.\*\*", strategies, re.MULTILINE)
    return {
        "revision": revision(),
        "study": {key: study[key] for key in ("meta", "comparisons")},
        "parallelism": comparison,
        "paired": paired,
        "advice": {
            "families": list(orchestrator.recommendation.FAMILIES),
            "min_history": orchestrator.recommendation.MIN_HISTORY,
        },
        "defaults": {
            key: prefs[key]
            for key in (
                "max_local",
                "short_work_s",
                "max_age_s",
                "history_days",
                "reserve_pct",
                "allow_metered",
                "allow_unverified",
                "local_only",
            )
        },
        "routes": {
            agent: {
                k: v
                for k, v in row.items()
                if k
                in (
                    "billing",
                    "provider",
                    "pool",
                    "included",
                    "configured",
                    "quota_multiplier",
                    "required_windows",
                )
            }
            for agent, row in prefs["routes"].items()
        },
        "cards": {
            key: {
                k: v
                for k, v in c.items()
                if k
                in (
                    "use",
                    "watch",
                    "context_tokens",
                    "context_note",
                    "context_source",
                    "reported_tps",
                    "calibration",
                    "field",
                    "mode",
                    "measurement_note",
                )
            }
            for key, c in cards.items()
        },
        "strategies": titles,
        "team": {
            "plans": orchestrator.teams.planner.PLANS,
            "modes": orchestrator.teams.planner.MODES,
            "priorities": orchestrator.recommendation.PRIORITIES,
            "coupling": orchestrator.teams.policy.COUPLING,
        },
        "commands": dict(commands(orchestrator.parser())),
        "outcomes": list(orchestrator.experience.OUTCOMES),
    }


def render():
    body = json.dumps(data(), indent=2, ensure_ascii=False)
    return "// Generated by tools/sync_site.py\nconst skill = " + body + ";\n"


def versioned_index(html, generated):
    """Keep offline paths and invalidate only the assets that changed in a warm browser."""

    def update(match):
        attr, filename = match.groups()
        content = (
            generated.encode("utf-8")
            if filename == OUTPUT.name
            else (INDEX.parent / filename).read_bytes()
        )
        return f"{attr}{filename}?v={hashlib.sha256(content).hexdigest()[:12]}"

    return LOCAL_ASSET.sub(update, html)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    if not args.check:
        for exported, summary in (
            (SKILL / "config/parallelism.json", comparison_summary(parallelism())),
            (outcome_study.OUTPUT, outcome_study.summary()),
        ):
            text = json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
            if not exported.exists() or exported.read_text(encoding="utf-8") != text:
                exported.write_text(text, encoding="utf-8")
    expected = render()
    html = INDEX.read_text(encoding="utf-8")
    versioned = versioned_index(html, expected)
    if args.check:
        if (
            html != versioned
            or not OUTPUT.is_file()
            or OUTPUT.read_text(encoding="utf-8") != expected
        ):
            sys.exit(
                "Проверьте описание изменений в site/ и выполните python3 -B tools/sync_site.py"
            )
        print("Данные сайта соответствуют скиллу.")
    else:
        OUTPUT.write_text(expected, encoding="utf-8")
        print(OUTPUT.relative_to(ROOT))
        if html != versioned:
            INDEX.write_text(versioned, encoding="utf-8")
            print(INDEX.relative_to(ROOT))
