"""Capture only allowlisted, checked numeric evidence from this supervised research run."""

from datetime import datetime, timedelta, timezone
import json
import re
import sqlite3
import sys

import context
import impact
from field_wave import FILES, ROOT, digest
from evaluate import STATE

sys.path.insert(0, str(ROOT.parent / "adaptive-orchestrator/scripts"))
import settings

NAMES = {
    "astra": "gpt-6.3-astra",
    "local": "litellm/qwen4-35b-a3b-w4a16-think",
    "kimi": "kimi-code/k3.1-pro-highspeed",
    "composer": "composer-2.5",
}
BASE = (
    "queue",
    "quota",
    "browser",
    "corpus",
    "inbox",
    "small",
    "long",
    "deep",
    "cross",
    "code",
    "inverse",
)
ATTEMPTS = [k + "-" + r for k in BASE for r in NAMES] + [
    "wide-kimi",
    "far-kimi",
    "far-local",
    "recode-composer",
    "recross-composer",
    "draft",
    "legacy-astra",
    "repair-composer",
    "medask",
    "deepask",
    "xlask",
    "solo2-astra",
    "solo3-astra",
    *(k + "-" + r for k in ("team", "team2", "team3") for r in ("astra", "kimi")),
]
NUMERIC = (
    "wall_s",
    "execution_s",
    "first_s",
    "input_tokens",
    "output_tokens",
    "cache_tokens",
    "first_input",
    "max_input",
    "steps",
    "tool_calls",
    "rows",
    "fields",
    "missing",
    "extra",
    "n",
    "seed",
    "bytes",
    "grade_s",
    "groups_complete",
)
TAGS = ("timing", "protocol", "webkit", "navigation", "pressure")


def read(p):
    return json.loads(p.read_text())


def check_tree(value):
    if type(value) in (float, int, bool):
        return value
    if isinstance(value, list):
        return [check_tree(item) for item in value]
    if isinstance(value, dict):
        assert all(re.fullmatch("[a-z0-9_]+", k) for k in value)
        return {k: check_tree(v) for k, v in value.items()}
    raise ValueError("Only numeric or boolean measurements allowed")


def stamp(t):
    return datetime.fromtimestamp(t, timezone(timedelta(hours=3))).isoformat(timespec="milliseconds")


def public_answer(p, s):
    """Keep only synthetic result cells. Never copy free-form worker messages."""
    obj = read(p / "answer.json")
    if "cases" in s:
        assert set(obj) == set(impact.KEY)
        words = {"stale"} | {v for row in impact.KEY.values() for v in row if isinstance(v, str)}
        assert all(
            len(row) == 3 and all(type(x) in (int, float, bool) or x in words for x in row)
            for row in obj.values()
        )
        assert impact.score(obj)["cases"] == s["cases"]
    else:
        assert set(obj) == set(context.NAMES)
        for row in obj.values():
            assert len(row) == 4 and type(row[-1]) == int
            assert all(re.fullmatch(prefix + "[0-9a-f]{10}", v) for prefix, v in zip("bpw", row))
        assert context.score(obj, context.create(s["n"], s["seed"])[2])["rows"] == s["rows"]
    return obj


def capture(trial, db):
    p = STATE / trial
    start = read(p / "started")
    route = trial.split("-")[-1] if "-" in trial else "local"
    entry = {"began": stamp(start["time"])}
    if "sha" in start:
        assert re.fullmatch("[a-f0-9]{64}", start["sha"])
        entry["brief_sha256"] = start["sha"]
    if (p / "spec.md").exists():
        assert digest((p / "spec.md").read_bytes()) == start["sha"]
    if trial == "xlask":
        (row,) = db.execute(
            "select status,metrics from jobs where started between ? and ? and complexity='xlask' "
            "and mode='isolated' and kind='calibration'",
            (start["time"], start["time"] + 3),
        )
        assert row[0] == "infra" and "Не подтверждены" in (p / "error").read_text()
        body = context.brief(5200, 713, True).encode()
        assert digest(body) == start["sha"]
        return dict(
            entry,
            task=trial,
            profile="ask",
            mode="ask",
            proof="unconfirmed",
            verdict="infra",
            elapsed_s=json.loads(row[1])["elapsed_s"],
            n=5200,
            seed=713,
            bytes=len(body),
        )
    s = read(p / "score.json")
    result = read(p / "decision.json")
    assert s["model"] == NAMES[route] and s["proof"] == ("launch" if route == "composer" else "verified")
    assert result["verdict"] in {"accepted", "reworked", "rejected", "defect"}
    assert s["task"].isalnum() and s["profile"] in set(NAMES) | {"ask"}
    mode = "ask" if s["profile"] == "ask" else "dispatch"
    entry.update(
        task=s["task"],
        profile=s["profile"],
        model=s["model"],
        proof=s["proof"],
        mode=mode,
        verdict=result["verdict"],
    )
    if mode == "dispatch":
        r = read(p / "receipt")["receipt"]
        (actual,) = db.execute(
            "SELECT status,effort,agent,model FROM jobs WHERE dispatch=? AND kind='calibration'",
            (r["dispatchId"],),
        )
        assert actual[0] == result["verdict"] and actual[3] == s["model"]
        assert actual[1] == ("medium" if route == "astra" else "default")
        entry["effort"] = actual[1]
    if (p / "trace.json").exists():
        s.update(read(p / "trace.json"))
    for k in NUMERIC:
        if k in s and s[k] is not None:
            assert type(s[k]) in (float, int) and s[k] >= 0
            entry[k] = s[k]
    for k in ("by_field", "cases", "groups"):
        if k in s:
            entry[k] = check_tree(s[k])
    for key in TAGS:
        if (p / (key + ".json")).exists():
            entry[key] = check_tree(read(p / (key + ".json")))
    if s.get("delivery"):
        assert s["delivery"] in ("transcript", "reportPath")
        entry["delivery"] = s["delivery"]
    if "files" in s:
        assert s["slot"] in list("abcd") and set(s["files"]) == set(FILES[s["task"]])
        entry["files"] = s["files"]
        entry["slot"] = s["slot"]
        if result["verdict"] == "accepted":
            assert result["retired"] and result.get("branch_deleted") is False
            entry["acceptance_s"] = check_tree(result["acceptance_s"])
        else:
            assert result["preserved"]
    if "cases" in s or ("rows" in s and mode == "dispatch"):
        assert entry["protocol"]["reports"] >= 1
        entry["answer"] = public_answer(p, s)
    if "cases" in s:
        entry["mismatch"] = [name for name, n in s["cases"].items() if n != 3]
    if trial == "small-local":
        # Separate unsolicited correction, manually verified against the eight supplied rows.
        entry["correction"] = {
            "rows": 8,
            "fields": 32,
            "gap_s": round((1797811051453 - 1797811032314) / 1000, 3),
        }
    return entry


def fingerprints():
    # The original tasks and independent checks were frozen before the waves.
    # PLAN, collection code and generator were extended, so validate concrete
    # brief digests separately from the source used to regenerate them.
    manifest = {}
    for file in sorted(STATE.glob("*-hash")):
        for line in file.read_text().splitlines():
            sha, name = line.split(maxsplit=1)
            if not name.startswith(("study/tasks/", "study/checks/", "study/fixtures/")):
                continue
            key = name[len("study/") :]
            assert digest((ROOT / key).read_bytes()) == sha
            manifest[key] = sha
    return dict(sorted(manifest.items()))


def main():
    path = settings.home() / "history.sqlite3"
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        attempts = {name: capture(name, db) for name in ATTEMPTS}
    finally:
        db.close()
    pairs = {k: check_tree(read(STATE / (k + "-pair.json"))) for k in ("team", "team2", "team3")}
    marks = []
    for label in ["queue", "small", "wide", "browser", "code", "inbox", "team", "solo2", "end"]:
        entry = read(STATE / (label + "-before.json"))
        w = entry["windows"]
        values = [
            w["codex"]["weekly"],
            w["kimi"]["session"],
            w["kimi"]["monthly"],
            w["cursor"]["Cursor Models"],
        ]
        marks.append(dict(point=label, at=stamp(entry["at"]), remaining=check_tree(values)))
    report = dict(
        date="2026-12-21",
        base="4a656e552b14023e66a7ceea673f639a39589218",
        snapshots=marks,
        attempts=attempts,
        pairs=pairs,
        frozen=fingerprints(),
    )
    data = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    assert not re.search(r"(/Users/|@|ctx_|task_|session_|run_|/tmp/)", data)
    (ROOT / "results.json").write_text(data)
    print("Exported", len(attempts), "attempts")


if __name__ == "__main__":
    main()
