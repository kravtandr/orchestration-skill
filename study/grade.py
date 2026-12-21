"""Replay the independent acceptance checks. Never import submissions into the coordinator."""

import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from field_wave import ROOT, FILES, digest, fixtures


def collect(task, folder):
    files = {}
    for name in FILES[task]:
        p = folder / name
        if p.is_file():
            assert not p.is_symlink() and p.resolve() == p and p.stat().st_size < 1_000_000
            files[name] = p.read_bytes()
    return files


def pycheck(task, files):
    files = {**{"inputs/" + name: body for name, body in fixtures(task).items()}, **files}
    data = {k: base64.b64encode(v).decode() for k, v in files.items()}
    code = (
        """import os,sys,base64,pathlib
os.mkdir('/tmp/work')
os.chdir('/tmp/work')
for name,payload in %r.items():
 p=pathlib.Path(name)
 p.parent.mkdir(exist_ok=True,parents=True)
 p.write_bytes(base64.b64decode(payload))
"""
        % data
    )
    code += (ROOT / "checks" / (task + ".py")).read_text()
    proc = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "-i",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=80",
            "--user=65534:65534",
            "--cpus=2",
            "--memory=384m",
            "--tmpfs",
            "/tmp:rw,size=64m,mode=1777",
            "python:3.12-slim",
            "python",
            "-I",
            "-B",
            "-",
        ],
        text=True,
        input=code,
        capture_output=True,
        timeout=200,
    )
    if proc.returncode:
        raise ValueError(proc.stderr[-450:])
    return json.loads(proc.stdout.strip().splitlines()[-1]), proc.stderr


def browsercheck(files, engine="chromium", suite="browser"):
    assert suite in ("browser", "navigation")
    if "app.js" not in files:
        return {"missing": False}, "no application"
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        for name, body in fixtures("browser").items():
            (base / name).write_bytes(body)
        (base / "candidate.js").write_bytes(files["app.js"])
        p = subprocess.run(
            ["node", str(ROOT / "checks" / (suite + ".cjs")), tmp, str(base / "candidate.js"), engine],
            capture_output=True,
            text=True,
            timeout=100,
        )
        if p.returncode:
            raise ValueError(p.stderr[-650:])
        return json.loads(p.stdout.strip().splitlines()[-1]), p.stderr


def inboxcheck(files, engine="chromium"):
    assert engine in ("chromium", "webkit")
    assert set(files) == set(FILES["inbox"])
    marks, errors = {}, []
    if engine == "chromium":
        body = {k: base64.b64encode(files[k]).decode() for k in FILES["core"]}
        proc = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--pull=never",
                "-i",
                "--network=none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--pids-limit=80",
                "--user=65534:65534",
                "--cpus=2",
                "--memory=384m",
                "--tmpfs",
                "/tmp:rw,size=64m,mode=1777",
                "node:22-slim",
                "node",
                "-e",
                (ROOT / "checks/inbox-core.cjs").read_text(),
            ],
            text=True,
            input=json.dumps(body),
            capture_output=True,
            timeout=40,
        )
        if proc.returncode:
            raise ValueError(proc.stderr[-750:])
        marks.update(json.loads(proc.stdout.strip().splitlines()[-1]))
        errors.append(proc.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in files.items():
            (Path(tmp) / name).write_bytes(body)
        p = subprocess.run(
            ["node", str(ROOT / "checks/inbox-ui.cjs"), tmp, engine],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if p.returncode:
            raise ValueError(p.stderr[-750:])
        marks.update(json.loads(p.stdout.strip().splitlines()[-1]))
        errors.append(p.stderr)
    return marks, "".join(errors)


def grade(task, folder):
    start = time.monotonic()
    files = collect(task, folder)
    if task == "inbox":
        verdict, details = inboxcheck(files)
    elif task in ("browser", "repair"):
        verdict, details = browsercheck(files)
    else:
        verdict, details = pycheck(task, files)
    assert verdict and all(type(v) is bool for v in verdict.values())
    results = dict(
        groups=verdict,
        grade_s=round(time.monotonic() - start, 3),
        files={k: digest(v) for k, v in files.items()},
        bytes=sum(map(len, files.values())),
    )
    return results, details


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task", choices=FILES)
    cli.add_argument("folder", type=Path)
    a = cli.parse_args()
    results, details = grade(a.task, a.folder.resolve())
    print(details, file=sys.stderr)
    print(json.dumps(results))
    sys.exit(int(not all(results["groups"].values())))
