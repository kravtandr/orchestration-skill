"""Measure reasoning over one frozen codebase in two file orders, never include the key."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KEY = {
    "clock": [900, "ok", True],
    "collision": [1, 75, True],
    "sliver": [0, "reserve", True],
    "trend": [2, 120, "safe"],
    "paths": [True, False, True],
    "planning": [True, True, False],
    "brief": [983040, "id:xyz", False],
    "kimi": [135, 100, "requested"],
    "proof": [True, False, True],
    "review": [False, True, False],
    "stats": [4, 25, 50],
    "guide": [9, 0, "all"],
}


def snapshot():
    source = {}
    for sub in ("code", "quota", "browser"):
        for f in (ROOT / "fixtures" / sub).glob("*.src"):
            name = f.stem
            if name.endswith(".js"):
                k = "site/" + name
            elif name.endswith(".json"):
                k = "adaptive-orchestrator/config/" + name
            elif not name.endswith(".py"):
                continue
            elif name == "sync_site.py":
                k = "tools/" + name
            elif name.startswith("test_"):
                k = "tests/" + name
            else:
                k = "adaptive-orchestrator/scripts/" + name
            assert k not in source
            source[k] = f.read_text()
    return source


def payload(arm):
    if arm == "recode":
        arm = "inverse"
    assert arm in ("code", "inverse")
    q = (ROOT / "tasks/impact.md").read_text()
    files = snapshot()
    blocks = [
        f"--- DATA FILE {name} ---\n{files[name]}" for name in sorted(files, reverse=arm == "inverse")
    ]
    return q + "\n" + "".join(blocks) + "\n--- END DATA ---\n" + q


def score(answer):
    def matches(value, expected):
        if type(expected) in (int, float):
            return type(value) in (int, float) and value == expected
        return type(value) == type(expected) and value == expected

    scores = {}
    for name, row in KEY.items():
        actual = answer.get(name)
        scores[name] = (
            sum(matches(x, y) for x, y in zip(actual, row))
            if isinstance(actual, list) and len(actual) == 3
            else 0
        )
    return dict(
        cases=scores,
        groups_complete=sum(v == 3 for v in scores.values()),
        fields=sum(scores.values()),
        missing=len(set(KEY) - set(answer)),
        extra=len(set(answer) - set(KEY)),
    )


def collect(arm, route, record):
    import direct
    from evaluate import trial, cli

    p, meta, dispatch, _, data = trial(arm + "-" + route)
    spec = payload(arm)
    assert (p / "spec.md").read_text() == spec and hashlib.sha256(spec.encode()).hexdigest() == meta[
        "sha"
    ]
    obj = direct.report(p, data, KEY)
    if not obj:
        # Check only the final assistant text in the exact dispatch, never reconstruct an answer.
        record_data = direct.orca(
            "orchestration", "worker-read", "--dispatch", dispatch, "--limit", "24", "--full"
        )
        assert record_data["dispatchId"] == dispatch and record_data["source"] == "transcript"
        assistant = [
            b["text"]
            for m in record_data["transcript"]["messages"]
            if m["role"] == "assistant"
            for b in m["blocks"]
            if b["type"] == "text" and b.get("text")
        ]
        obj = direct.extract(assistant[-1], KEY) if assistant else {}
        if obj:
            data["delivery"] = "transcript"
            (p / "delivery.json").write_text(
                json.dumps({"source": "transcript", "worker_done_has_object": False})
            )
    data.update(score(obj), bytes=len(spec.encode()))
    print(
        arm, route, data, "diff", {k: obj.get(k) for k, v in data["cases"].items() if v != 3}, flush=True
    )
    if record:
        assert not (p / "decision.json").exists()
        (p / "answer.json").write_text(json.dumps(obj))
        (p / "score.json").write_text(json.dumps(data, indent=2) + "\n")
        status = "accepted" if data["groups_complete"] == len(KEY) and data["extra"] == 0 else "rejected"
        if status == "accepted" and data.get("delivery"):
            status = "reworked"
        item = cli("record", dispatch, "--outcome", status)
        (p / "decision.json").write_text(json.dumps({"verdict": item["record"]["status"]}))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("arm", choices=("code", "inverse", "recode"))
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", type=Path)
    mode.add_argument("--profiles", nargs="+", choices=("astra", "composer", "kimi", "local"))
    cli.add_argument("--record", action="store_true")
    a = cli.parse_args()
    if a.write:
        body = payload(a.arm).encode()
        with a.write.open("xb") as f:
            f.write(body)
        print(a.arm, len(snapshot()), len(body), hashlib.sha256(body).hexdigest())
    else:
        for route in a.profiles:
            collect(a.arm, route, a.record)
