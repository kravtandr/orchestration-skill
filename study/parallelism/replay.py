"""Replay a fixed Orca comparison locally, without calling a model or the Orca CLI."""

import argparse
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARMS = ("solo", "adaptive", "four", "serial")
BUNDLE = {"compare.py", "timing.py", "quota.py", "test_compare.py"}


def snapshot():
    return json.loads((ROOT / "results.json").read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_files(data):
    require(tuple(data["runs"]) == ARMS, "Unexpected list of runs")
    files = {
        "CONTRACT.md": data["contract"],
        "check.py": data["check"],
        "mutations.py": data["mutation_suite"],
    }
    originals = {f.relative_to(ROOT).as_posix() for f in (ROOT / "initial").glob("*/*.py")}
    require(originals == set(data["originals"]), "Original versions changed")
    files.update(data["originals"])
    for arm, run in data["runs"].items():
        require(set(run["files"]) == BUNDLE, "Bad manifest for " + arm)
        files.update({arm + "/" + name: value for name, value in run["files"].items()})
    for name, value in files.items():
        require(sha256((ROOT / name).read_bytes()).hexdigest() == value, "Changed file " + name)


def execute(script, *args):
    # Always run the four independent bundles in fresh interpreters: their module names coincide.
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        check=False,
        capture_output=True,
        encoding="utf-8",
        timeout=90,
    )


def compare(arm, before, after, markdown=False):
    with tempfile.TemporaryDirectory() as folder:
        args = []
        for name, run in (("before", before), ("after", after)):
            path = Path(folder) / (name + ".json")
            path.write_text(json.dumps(run, allow_nan=False), encoding="utf-8")
            args.append(str(path))
        if markdown:
            args.append("--markdown")
        result = execute(ROOT / arm / "compare.py", *args)
        require(result.returncode == 0 and not result.stderr, arm + " comparison failed")
        return result.stdout if markdown else json.loads(result.stdout)


def verify_builds(data):
    runs = data["runs"]
    for arm, run in runs.items():
        result = execute(ROOT / "check.py", str(ROOT / arm))
        require(
            result.returncode == 0 and f"Ran {data['checks']} tests" in result.stderr,
            f"{arm} acceptance failed\n{result.stderr[-1100:]}",
        )
        test = execute(ROOT / "mutations.py", str(ROOT / arm))
        require(
            test.returncode == 0 and json.loads(test.stdout) == run["mutations"],
            arm + " mutation result changed",
        )
        # Reconstruct the first source versions even when a defect was caught before full assembly.
        old = list((ROOT / "initial" / arm).glob("*.py"))
        if old:
            with tempfile.TemporaryDirectory() as temp:
                for name in BUNDLE:
                    shutil.copyfile(ROOT / arm / name, Path(temp) / name)
                for original in old:
                    shutil.copyfile(original, Path(temp) / original.name)
                first = execute(ROOT / "check.py", temp)
                require(
                    first.returncode == 1
                    and "FAILED (" in first.stderr
                    and f"Ran {data['checks']} tests" in first.stderr,
                    arm + " regression missing",
                )
        print(
            arm,
            "·",
            data["checks"],
            "проверок прошли · найдено ошибок",
            f"{sum(run['mutations'].values())}/{len(run['mutations'])}",
            "· исходный дефект воспроизведён" if old else "",
        )
    pairs = list(itertools.combinations(ARMS, 2))
    for left, right in pairs:
        before, after = runs[left], runs[right]
        scores = [compare(arm, before, after) for arm in ARMS]
        require(all(score == scores[0] for score in scores), f"Disagreement on {left} vs {right}")
        a, b = before["wall_s"], after["wall_s"]
        require(
            scores[0]["speedup"] == round(a / b, 3)
            and scores[0]["saved_pct"] == round(100 * (a - b) / a, 3)
            and scores[0]["saved_s"] == round(a - b, 3),
            "Incorrect comparison",
        )
    print(f"Совпали результаты всех реализаций. Проверено пар запусков — {len(pairs)}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="*", metavar="RUN")
    parser.add_argument("--bundle", default="solo", choices=ARMS)
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument(
        "--verify", action="store_true", help="Recheck all submissions and original bugs"
    )
    options = parser.parse_args()
    data = snapshot()
    verify_files(data)
    if options.verify and not options.runs and not options.markdown:
        return verify_builds(data)
    if options.verify or len(options.runs) != 2 or any(k not in ARMS for k in options.runs):
        parser.error("Specify --verify or two runs from " + ", ".join(ARMS))
    before, after = (data["runs"][k] for k in options.runs)
    result = compare(options.bundle, before, after, options.markdown)
    print(result.rstrip() if options.markdown else json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
