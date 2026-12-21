"""Extract only numeric pre-report stream counters for completed visible OpenCode trials."""

import json
import sys

from evaluate import STATE
from direct import orca, verification, subprocess


def measure(trial):
    base = STATE / trial
    score = json.loads((base / "score.json").read_text())
    rec = json.loads((base / "receipt").read_text())["receipt"]
    assert rec["agent"] == "opencode2" and score["proof"] == "verified"
    report = orca("orchestration", "worker-show", "--dispatch", rec["dispatchId"], "--full")
    assert report["dispatch"]["id"] == rec["dispatchId"]
    sid = report["terminalResource"]["endpointIncarnation"].split(":", 1)[1]
    native = verification.native(sid, "opencode2", rec["workspace"])
    data = json.loads(
        subprocess.check_output(
            ["opencode2", "session", "export", "--standalone", "--sanitize", native],
            stderr=subprocess.DEVNULL,
        )
    )
    assert data["info"]["id"] == native
    until = verification.timestamp(report["dispatch"]["completedAt"]) * 1000
    replies = [
        m
        for m in data["messages"]
        if m["type"] == "assistant" and m.get("time", {}).get("firstToken", float("inf")) <= until
    ]
    assert replies and all(
        r["model"]["providerID"] + "/" + r["model"]["id"] == score["model"] for r in replies
    )
    result = verification.opencode_usage(replies)
    keep = ("first_token_s", "stream_tokens", "stream_s", "stream_tps", "reasoning_tokens")
    out = {k: result[k] for k in keep if k in result}
    out.update(calls=len(replies), length_stops=sum(r.get("finish") == "length" for r in replies))
    print(trial, out, flush=True)
    p = base / "timing.json"
    if p.exists():
        assert json.loads(p.read_text()) == out
    else:
        p.write_text(json.dumps(out))


if __name__ == "__main__":
    for name in sys.argv[1:]:
        measure(name + "-local")
