"""Audit closed-book trials. Read assistant tool invocations only. Retain only counts and flags."""

import json
import re
import sys

from direct import orca, STATE


def audit(p):
    r = json.loads((p / "receipt").read_text())["receipt"]
    record = orca(
        "orchestration", "worker-read", "--dispatch", r["dispatchId"], "--limit", "50", "--full"
    )
    assert record["dispatchId"] == r["dispatchId"] and record["source"] == "transcript"
    blocks = [
        b for m in record["transcript"]["messages"] if m["role"] == "assistant" for b in m["blocks"]
    ]
    calls = [b for b in blocks if b["type"] == "tool-call"]
    assert calls
    summary = dict(calls=len(calls), reports=0, other=0, report_failures=0)
    for b in calls:
        cmd = b.get("input", {}).get("command", "")
        if (
            re.match(r'^(?:/opt/homebrew/bin/bash -lc ["\x27])?orca orchestration send ', cmd)
            and "--type worker_done" in cmd
            and not re.search(r"\b(?:python3|grep|node|sed|awk|curl)\s", cmd)
        ):
            summary["reports"] += 1
            summary["report_failures"] += int(bool(b.get("exitCode")))
        else:
            summary["other"] += 1
            print(p.name, "extra", b["name"], "exit", b.get("exitCode"), flush=True)
    s = json.loads((p / "score.json").read_text())
    if s.get("tool_calls") is not None:
        assert len(calls) == s["tool_calls"], p.name
    print(p.name, summary, flush=True)
    target = p / "protocol.json"
    if target.exists():
        assert json.loads(target.read_text()) == summary
    else:
        target.write_text(json.dumps(summary))


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        audit(STATE / arg)
