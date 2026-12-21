"""Score only the first reported answer, keep unsolicited corrections as separate evidence."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import context
from field_wave import ROOT, AO, PROFILES, digest
from evaluate import trial, cli, STATE

sys.path.insert(0, str(ROOT.parent / "adaptive-orchestrator/scripts"))
from runtime import orca
import verification


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def extract(body, names=context.NAMES):
    objects = []
    decoder = json.JSONDecoder(object_pairs_hook=unique)
    for pos in re.finditer(r"\{", body[:28000]):
        try:
            data, _ = decoder.raw_decode(body, pos.start())
        except ValueError:
            continue
        if isinstance(data, dict) and set(names).intersection(data):
            objects.append(data)
    if len(objects) != 1:
        return {}
    return objects[0]


def trace(receipt):
    d = receipt["dispatchId"]
    report = orca("orchestration", "worker-show", "--dispatch", d, "--full")
    agent = receipt["agent"]
    if agent == "cursor":
        return {}
    sid = report["terminalResource"]["endpointIncarnation"].split(":", 1)[1]
    native = verification.native(sid, agent, receipt["workspace"])
    counts = []
    tools = []
    if agent == "kimi":
        (p,) = (Path.home() / ".kimi-code/sessions").glob("*/" + native + "/agents/main/wire.jsonl")
        for line in p.open():
            e = json.loads(line)
            if e["type"] == "usage.record" and e["usageScope"] == "turn":
                u = e["usage"]
                counts.append(u["inputOther"] + u["inputCacheRead"] + u["inputCacheCreation"])
            if e.get("event", {}).get("type") == "tool.call":
                tools.append(e["event"]["name"])
    elif agent == "codex":
        home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
        (p,) = (home / "sessions").glob("*/*/*/*-" + native + ".jsonl")
        for line in p.open():
            e = json.loads(line)
            v = e["payload"]
            if v.get("type") == "token_count" and v.get("info"):
                counts.append(v["info"]["last_token_usage"]["input_tokens"])
            if e["type"] == "response_item" and v.get("type") in ("custom_tool_call", "function_call"):
                tools.append(v.get("name"))
    elif agent == "opencode2":
        data = json.loads(
            subprocess.check_output(
                ["opencode2", "session", "export", "--standalone", "--sanitize", native],
                stderr=subprocess.DEVNULL,
            )
        )
        for m in data["messages"]:
            if m["type"] != "assistant":
                continue
            t = m.get("tokens") or {}
            c = t.get("cache") or {}
            counts.append(t.get("input", 0) + c.get("read", 0) + c.get("write", 0))
            tools.extend(p["name"] for p in m.get("content", []) if p.get("type") == "tool")
    return dict(
        first_input=counts[0] if counts else None,
        max_input=max(counts) if counts else None,
        tool_calls=len(tools),
        steps=len(counts),
    )


def report(p, data, names=context.NAMES):
    receipt = json.loads((p / "receipt").read_text())["receipt"]
    tasks = orca("orchestration", "task-list", "--run", receipt["runId"], "--full")["tasks"]
    t = next(t for t in tasks if t["id"] == receipt["taskId"])
    raw = t["result"]
    if isinstance(raw, str):
        raw = json.loads(raw)
    assert raw["provenance"] == "worker_report" and raw["outcome"] == "succeeded"
    data.update(trace(receipt))
    obj = extract(raw["body"], names)
    if not obj and isinstance(raw.get("reportPath"), str) and raw["reportPath"].lstrip().startswith("{"):
        # Never resolve a worker-supplied path. Some clients put the entire JSON object here.
        obj = extract(raw["reportPath"], names)
        if obj:
            data["delivery"] = "reportPath"
    return obj


def worker(name, n, seed, decision=None):
    p, m, d, _, data = trial(name)
    spec = (p / "spec.md").read_text()
    assert context.brief(n, seed) == spec and digest(spec.encode()) == m["sha"]
    obj = report(p, data)
    data.update(context.score(obj, context.create(n, seed)[2]), n=n, seed=seed, bytes=len(spec.encode()))
    print(name, data, flush=True)
    if decision:
        assert not (p / "decision.json").exists()
        status = (
            decision
            if decision != "auto"
            else ("accepted" if data["rows"] == 8 and not data["extra"] else "rejected")
        )
        (p / "score.json").write_text(json.dumps(data, indent=2) + "\n")
        (p / "answer.json").write_text(json.dumps(obj))
        res = cli("record", d, "--outcome", status, "--corrections", str(int(status == "reworked")))
        (p / "decision.json").write_text(json.dumps({"verdict": res["record"]["status"]}))


def ask(name, n, seed):
    p = STATE / name
    p.mkdir()
    spec = context.brief(n, seed, True)
    cmd = [
        str(AO),
        "ask",
        "--stdin",
        "--kind",
        "calibration",
        "--complexity",
        name,
        "--language",
        "mixed",
        "Perform this audit on the supplied records. No other data or tools.",
    ]
    then = time.time()
    (p / "started").write_text(json.dumps(dict(time=then, sha=digest(spec.encode()))))
    proc = subprocess.run(cmd, text=True, input=spec, capture_output=True, cwd=ROOT.parent)
    if proc.returncode:
        (p / "error").write_text(proc.stderr)
        raise ValueError(proc.stderr[-170:])
    out = json.loads(proc.stdout)
    assert out["proof"] == "verified"
    data = dict(
        task=name,
        profile="ask",
        proof=out["proof"],
        model=out["model"],
        wall_s=round(time.time() - then, 3),
        n=n,
        seed=seed,
        bytes=len(spec.encode()),
        **out["metrics"],
    )
    data.update(context.score(extract(out["answer"]), context.create(n, seed)[2]))
    (p / "score.json").write_text(json.dumps(data, indent=2) + "\n")
    print(name, data)
    status = "accepted" if data["rows"] == 8 and data["extra"] == 0 else "rejected"
    res = cli("record", out["id"], "--outcome", status)
    (p / "decision.json").write_text(json.dumps({"verdict": res["status"]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("size", type=int)
    parser.add_argument("--seed", type=int, default=713)
    parser.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(PROFILES))
    parser.add_argument("--record", choices=("auto", "reworked", "rejected", "brief"))
    parser.add_argument("--run-isolated", action="store_true")
    args = parser.parse_args()
    if args.run_isolated:
        ask(args.name, args.size, args.seed)
    else:
        for route in args.profiles:
            worker(args.name + "-" + route, args.size, args.seed, args.record)
