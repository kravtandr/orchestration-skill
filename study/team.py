"""One simultaneous pair on the same inbox contract. No messaging between halves."""

from concurrent.futures import ThreadPoolExecutor
import argparse
import json
import time

from field_wave import FILES, ROOT, PROFILES, preflight, start, digest
from grade import collect, inboxcheck
from evaluate import STATE, trial, evaluate, PARENT

PARTS = {"astra": "panel", "kimi": "core"}
NAME = "team"


def launch(execute):
    spec = (ROOT / "tasks/inbox.md").read_text()
    info = preflight()
    print(info, flush=True)
    assert info["active"] + len(PARTS) <= info["max"]
    if execute:
        with (STATE / (NAME + "-before.json")).open("x") as f:
            json.dump(info, f)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [
            pool.submit(
                start, part, name, NAME, list(PROFILES).index(name), STATE, execute, PARENT, spec
            )
            for name, part in PARTS.items()
        ]
        for job in jobs:
            print(job.result(), flush=True)


def combine():
    parts = {}
    begin = []
    end = []
    files = {}
    for route, part in PARTS.items():
        p, m, d, tree, data = trial(NAME + "-" + route)
        assert not (p / "score.json").exists() and m["task"] == part
        received = collect(part, tree / m["output"])
        assert set(received) == set(FILES[part]) and not set(received) & set(files)
        files.update(received)
        data.update(
            files={k: digest(v) for k, v in received.items()}, bytes=sum(map(len, received.values()))
        )
        parts[p] = data
        begin.append(m["time"])
        end.append(m["time"] + data["wall_s"])
    start_t = time.monotonic()
    groups, errors = inboxcheck(files)
    grade_s = round(time.monotonic() - start_t, 3)
    webkit, notes = inboxcheck(files, "webkit")
    timing = dict(
        wall_s=round(max(end) - min(begin), 3),
        launch_gap_s=round(max(begin) - min(begin), 3),
        worker_sum_s=round(sum(d["wall_s"] for d in parts.values()), 3),
        grade_s=grade_s,
    )
    print(timing, groups, webkit, errors[:500], notes[:350])
    for p, data in parts.items():
        data.update(groups=groups, grade_s=grade_s)
        print(p.name, {k: v for k, v in data.items() if k not in ("groups", "files")})
        (p / "score.json").write_text(json.dumps(data, indent=2) + "\n")
        (p / "grader.log").write_text(errors)
        (p / "webkit.json").write_text(json.dumps(webkit))
        (p / "webkit.log").write_text(notes)
    (STATE / (NAME + "-pair.json")).write_text(json.dumps(timing))


def integrate():
    # Restore unchanged joint output once, then recheck the complete product for each receipt.
    ready = {}
    for route, part in PARTS.items():
        p, m, d, tree, data = trial(NAME + "-" + route)
        score = json.loads((p / "score.json").read_text())
        assert all(score["groups"].values()) and all(
            json.loads((p / "webkit.json").read_text()).values()
        )
        source = collect(part, tree / m["output"])
        assert {k: digest(v) for k, v in source.items()} == score["files"]
        dest = PARENT / m["output"]
        assert dest == (ROOT / "submissions" / NAME / "app") and dest.resolve() == dest
        ready.update({dest / k: v for k, v in source.items()})
    assert len(ready) == len(FILES["inbox"])
    if any(
        path.exists() and (path.is_symlink() or path.read_bytes() != contents)
        for path, contents in ready.items()
    ):
        raise ValueError("Unexpected integration conflict")
    for path, contents in ready.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(contents)
    for name in PARTS:
        evaluate(NAME + "-" + name, "accept")


if __name__ == "__main__":
    opts = argparse.ArgumentParser(description=__doc__)
    opts.add_argument("action", choices=("dry", "launch", "grade", "integrate"))
    opts.add_argument("--name", default="team")
    args = opts.parse_args()
    NAME = args.name
    assert NAME.isalnum()
    action = args.action
    if action in ("dry", "launch"):
        launch(action == "launch")
    elif action == "grade":
        combine()
    else:
        integrate()
