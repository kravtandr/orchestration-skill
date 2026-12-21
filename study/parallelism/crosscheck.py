"""Measure how the submitted tests behave on other implementations and real defects."""

import argparse
import concurrent.futures
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__:
    from . import replay
else:
    import replay

OUTPUT = replay.ROOT / "crosscheck.json"


def exercise(case):
    authors, arm, original = case
    with tempfile.TemporaryDirectory() as temp:
        for name in replay.BUNDLE:
            source = replay.ROOT / (authors if name == "test_compare.py" else arm) / name
            shutil.copyfile(source, Path(temp) / name)
        if original:
            source = replay.ROOT / original
            shutil.copyfile(source, Path(temp) / source.name)
        response = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "test_compare"],
            cwd=temp,
            check=False,
            capture_output=True,
            text=True,
            timeout=45,
        )
        if response.returncode == 0 and "OK" in response.stderr:
            return []
        failing = re.findall(r"^(?:FAIL|ERROR): (test_\w+)\b", response.stderr, flags=re.MULTILINE)
        if response.returncode != 1 or not failing or "_FailedTest" in response.stderr:
            raise RuntimeError(f"Unexpected test failure in {case}\n{response.stderr[-600:]}")
        return sorted(set(failing))


def measure(data):
    replay.verify_files(data)
    cases = [(author, target, None) for author in replay.ARMS for target in replay.ARMS]
    cases += [
        (author, Path(name).parent.name, name)
        for author in replay.ARMS
        for name in data["originals"]
    ]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        results = dict(zip(cases, pool.map(exercise, cases)))
    rows = {}
    for author in replay.ARMS:
        # Failed controls mean incompatibility. A failure counts as detection only
        # when the same tests pass on the matching final version.
        controls = {arm: results[author, arm, None] for arm in replay.ARMS}
        defects = {}
        for name in data["originals"]:
            arm = Path(name).parent.name
            defects[name] = None if controls[arm] else results[author, arm, name]
        rows[author] = {"accepted_build_failures": controls, "original_defect_failures": defects}
    return rows


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    rows = measure(replay.snapshot())
    if args.check:
        if json.loads(OUTPUT.read_text(encoding="utf-8")) != rows:
            sys.exit("Cross-check differs from the archived results")
        print("Перекрёстная проверка тестов совпала с архивом.")
    else:
        print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
