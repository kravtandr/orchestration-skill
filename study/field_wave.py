"""One explicit batch of supervised Orca dispatches. No monitoring, polling or automatic retries."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parent
AO = Path.home() / ".agents/skills/adaptive-orchestrator/scripts/orchestrator.py"
PROFILES = {
    "astra": ["--agent", "codex", "--model", "gpt-6.3-astra", "--effort", "medium"],
    "local": ["--agent", "opencode2"],
    "kimi": ["--agent", "kimi"],
    "composer": ["--agent", "cursor", "--model", "composer-2.5"],
}
FILES = {
    "queue": ("cli.py", "store.py", "test_jobs.py", "README.md"),
    "quota": ("discovery.py", "test_fix.py"),
    "browser": ("app.js",),
    "repair": ("app.js",),
    "corpus": ("audit.py", "report.json", "test_audit.py"),
}
FILES.update(core=("model.js", "test_model.cjs"), panel=("index.html", "styles.css", "app.js"))
FILES["inbox"] = FILES["core"] + FILES["panel"]
LANG = {
    "queue": "python",
    "quota": "python",
    "browser": "javascript",
    "repair": "javascript",
    "corpus": "python",
    "inbox": "javascript",
    "core": "javascript",
    "panel": "javascript",
}
PART = {
    "core": "CORE only, two files",
    "panel": "INTERFACE only, three files",
    "inbox": "BOTH CORE and INTERFACE, all five files",
}


def fixtures(task):
    if task == "repair":
        return {
            **fixtures("browser"),
            "app.js": (ROOT / "evidence/browser-composer/app.js.txt").read_bytes(),
        }
    if task == "corpus":
        import context

        return context.shards()
    folder = ROOT / "fixtures" / task
    return {p.stem: p.read_bytes() for p in sorted(folder.glob("*.src"))}


def stage(task, receipt, tree):
    inputs = fixtures(task)
    if not inputs:
        return
    child = Path(receipt["workspace"].split("::", 1)[1])
    assert child.resolve() == child and child != tree and child.is_absolute()
    meta = json.loads(
        (
            Path(
                subprocess.check_output(
                    ["git", "rev-parse", "--absolute-git-dir"], cwd=tree, text=True
                ).strip()
            )
            / "adaptive-children"
            / (receipt["dispatchId"] + ".json")
        ).read_text()
    )
    assert meta["workspace"] == receipt["workspace"] and meta["task"] == receipt["taskId"]
    root = child / "inputs"
    root.mkdir()
    for name, body in inputs.items():
        with (root / name).open("xb") as f:
            f.write(body)
        (root / name).chmod(0o444)
    (root / "READY").touch(exist_ok=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def preflight():
    s = json.loads(subprocess.check_output([AO, "status"]))
    if s["policy"]["allow_metered"] or s["policy"]["allow_unverified"]:
        raise ValueError("Require subscription-only policy")
    info = dict(
        at=s["at"],
        active=len(s["workload"]["reserved"]),
        max=s["policy"]["max_parallel"],
        local=s["local"].get("queue"),
        windows={
            p: {k: w["left_pct"] for k, w in x["windows"].items() if w["fresh"]}
            for p, x in s["limits"].items()
            if p in ("codex", "kimi", "cursor")
        },
    )
    return info


def start(task, route, trial, index, state, launch, tree, source):
    slot = "abcd"[index]
    base = state / f"{trial}-{route}"
    base.mkdir(exist_ok=True)
    if (base / "started").exists():
        raise ValueError("Existing attempt, inspect it. Do not resubmit.")
    out = "study/submissions/" + trial + "/" + ("app" if task in ("core", "panel") else slot)
    text = source.replace("@OUT@", out).replace("@PART@", PART.get(task, ""))
    spec = base / "spec.md"
    spec.write_text(text)
    files = FILES.get(task, ())
    opts = ["--skip-setup", "--name", f"field-{trial}-{slot}"] if files else ["--read-only"]
    binary = str(AO)
    if not files and len(text.encode()) > 96000:
        binary = str(ROOT.parent / "adaptive-orchestrator/scripts/orchestrator.py")
        opts.append("--long-context")
    for name in files:
        opts += ["--target", out + "/" + name]
    args = [
        binary,
        "dispatch",
        *PROFILES[route],
        "--title",
        f"Study · {trial} · {slot}",
        "--kind",
        "calibration",
        "--language",
        LANG.get(task, "mixed"),
        "--complexity",
        task,
        "--spec-file",
        str(spec),
        *opts,
    ]
    p = subprocess.run([*args, "--dry-run"], cwd=tree, capture_output=True, text=True)
    if p.returncode:
        return (route, "preview failed", p.stderr[:450])
    draft = json.loads(p.stdout)
    plan = draft["route"]
    if not plan["allowed"] or plan["billing"] not in ("local", "subscription"):
        return (route, "blocked", plan["blockers"])
    if not files:
        cmd = draft["command"]
        if not cmd[cmd.index("--worktree") + 1].endswith("::" + str(tree)):
            return (route, "wrong workspace")
    preview = [route, plan["model"], out, draft["bytes"], "child" if files else "read-only"]
    if not launch:
        return preview
    with (base / "started").open("x") as f:
        json.dump(
            dict(
                time=time.time(),
                task=task,
                route=route,
                slot=slot,
                output=out,
                sha=digest(text.encode()),
            ),
            f,
        )
    with (base / "receipt").open("xb") as stdout, (base / "error").open("xb") as stderr:
        proc = subprocess.run(args, cwd=tree, stdout=stdout, stderr=stderr)
    (base / "exit").write_text(str(proc.returncode))
    if proc.returncode:
        return [route, "FAIL", proc.returncode, (base / "error").read_text()[:1000]]
    r = json.loads((base / "receipt").read_text())
    if files and not r.get("preserve_child"):
        stage(task, r["receipt"], tree)
    return [*preview, r["receipt"], r.get("preserve_child")]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task")
    cli.add_argument("--trial")
    cli.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(PROFILES))
    cli.add_argument("--execute", action="store_true")
    cli.add_argument("--tree", type=Path, default=ROOT.parent)
    cli.add_argument("--spec", type=Path)
    args = cli.parse_args()
    state = Path(os.environ["FIELD_STATE"])
    assert state.is_absolute() and state.is_dir() and not state.stat().st_mode & 0o077
    trial = args.trial or args.task
    assert trial.isalnum() and args.task.isalnum() and len(set(args.profiles)) == len(args.profiles)
    template = "inbox" if args.task in PART else args.task
    source = (args.spec or (ROOT / "tasks" / (template + ".md"))).read_text()
    info = preflight()
    print(info, flush=True)
    if args.execute:
        assert info["active"] + len(args.profiles) <= info["max"]
        snapshot = state / (trial + "-before.json")
        if snapshot.exists():
            snapshot = state / (trial + "-" + "-".join(args.profiles) + "-before.json")
        with snapshot.open("x") as stream:
            json.dump(info, stream)
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = [
            pool.submit(
                start,
                args.task,
                route,
                trial,
                list(PROFILES).index(route),
                state,
                args.execute,
                args.tree.resolve(),
                source,
            )
            for route in args.profiles
        ]
        for task in tasks:
            print(task.result(), flush=True)
