"""Coordinator operations on already reported, identified trials. Never poll the workers."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from grade import collect, grade, inboxcheck
from field_wave import ROOT, AO, digest, fixtures

STATE = Path(os.environ["FIELD_STATE"])
PARENT = ROOT.parent


def cli(*args):
    result = subprocess.run([str(AO), *args], capture_output=True, text=True, cwd=PARENT)
    if result.returncode:
        raise RuntimeError((result.stderr[-650:], result.stdout[-650:]))
    return json.loads(result.stdout.strip().splitlines()[-1])


def trial(name):
    path = STATE / name
    meta = json.loads((path / "started").read_text())
    run = json.loads((path / "receipt").read_text())
    receipt = run["receipt"]
    assert receipt["state"] == "ready" and receipt["agent"] == run["route"]["agent"]
    dispatch = receipt["dispatchId"]
    verify = cli("verify", dispatch)
    assert (
        verify["state"] == "succeeded"
        and verify["settled"]
        and verify["workspace"] == receipt["workspace"]
    )
    assert verify["task"] == receipt["taskId"] and verify["proof"] in ("verified", "launch")
    if receipt["agent"] in ("kimi", "codex", "opencode2"):
        assert verify["proof"] == "verified" and verify["observed"] == [run["route"]["model"]]
    root = Path(receipt["workspace"].split("::", 1)[1])
    assert root.is_absolute() and root.resolve() == root and root != PARENT
    assert (
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        == subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=PARENT, text=True).strip()
    )
    data = dict(
        task=meta["task"],
        profile=meta["route"],
        slot=meta["slot"],
        model=run["route"]["model"],
        proof=verify["proof"],
        wall_s=round(verify["completed"] - meta["time"], 3),
        **verify["metrics"],
    )
    assert data["wall_s"] >= 0
    return path, meta, dispatch, root, data


def evaluate(name, action):
    path, meta, dispatch, root, data = trial(name)
    folder = root / meta["output"]
    task = meta["task"]
    sample = path / "score.json"
    if action == "grade":
        if sample.exists():
            raise ValueError("A first score already exists")
        scores, details = grade(task, folder)
        (path / "grader.log").write_text(details)
        data.update(scores)
        sample.write_text(json.dumps(data, indent=2) + "\n")
        if task == "inbox":
            additional, notes = inboxcheck(collect(task, folder), "webkit")
            (path / "webkit.json").write_text(json.dumps(additional))
            (path / "webkit.log").write_text(notes)
            print("WebKit", additional, notes[:250])
        print(details[-1150:])
        print({k: v for k, v in data.items() if k != "files"})
        return
    data = json.loads(sample.read_text())
    files = collect(task, folder)
    inputs = fixtures(task)
    if inputs and (root / "inputs").is_dir():
        mounted = root / "inputs"
        assert not mounted.is_symlink()
        assert {p.name for p in mounted.iterdir()} == set(inputs) | {"READY"}
        for key, body in dict(inputs, READY=b"").items():
            assert not (mounted / key).is_symlink() and (mounted / key).read_bytes() == body
        if action == "accept":
            assert not (path / "verified-inputs").exists()
            shutil.move(str(mounted), str(path / "verified-inputs"))
    assert {k: digest(v) for k, v in files.items()} == data["files"]
    assert not (path / "decision.json").exists()
    if action == "reject":
        pressure = (
            json.loads((path / "pressure.json").read_text()) if (path / "pressure.json").exists() else {}
        )
        navigation = (
            json.loads((path / "navigation.json").read_text())
            if (path / "navigation.json").exists()
            else {}
        )
        webkit = (
            json.loads((path / "webkit.json").read_text()) if (path / "webkit.json").exists() else {}
        )
        assert (
            not all(data["groups"].values())
            or not all(webkit.values())
            or any(not all(r.values()) for r in navigation.values())
            or pressure
            and (
                pressure["cold"].get("ok") != 24
                or not all(pressure[k] for k in ("numbers", "int32", "strict_invalid"))
            )
        )
        # Preserve rejected code as inert text for repeatable inspection, never as importable modules.
        dest = ROOT / "evidence" / name
        dest.mkdir(parents=True, exist_ok=True)
        for key, body in files.items():
            p = dest / (key + ".txt")
            if not p.exists():
                p.write_bytes(body)
            assert p.read_bytes() == body
        report = cli("record", dispatch, "--outcome", "rejected", "--review-s", str(data["grade_s"]))
        result = dict(verdict=report["record"]["status"], preserved=True)
    else:
        assert action == "accept" and all(data["groups"].values())
        dest = PARENT / meta["output"]
        assert dest.resolve() == dest and dest.is_relative_to(ROOT / "submissions")
        dest.mkdir(parents=True, exist_ok=True)
        for filename in files:
            p = dest / filename
            if not p.exists():
                shutil.copy2(folder / filename, p)
            assert p.read_bytes() == files[filename]
        ready = cli("accept", dispatch, "--dry-run")
        assert ready["acceptance"]["eligible"]
        start = time.monotonic()
        test = "inbox" if task in ("core", "panel") else task
        report = cli(
            "accept",
            dispatch,
            "--review-s",
            str(data["grade_s"]),
            "--",
            sys.executable,
            "-B",
            str(ROOT / "grade.py"),
            test,
            str(dest),
        )
        result = dict(
            verdict=report["record"]["status"],
            retired=report["acceptance"]["removed"],
            branch_deleted=report["acceptance"].get("branch_deleted"),
            acceptance_s=round(time.monotonic() - start, 3),
        )
    (path / "decision.json").write_text(json.dumps(result))
    print(name, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("grade", "reject", "accept"))
    parser.add_argument("attempt")
    a = parser.parse_args()
    evaluate(a.attempt, a.action)
