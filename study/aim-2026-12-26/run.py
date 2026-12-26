"""Opt-in, sequential crossover. Only --run NEW_DIR consumes local and subscription resources."""

import datetime
import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
AO = ROOT / "adaptive-orchestrator/scripts/orchestrator.py"
REV = "7f58ad6"
MODEL = "gpt-6.3-astra"
# question, gold, mandatory lines, simple text search baseline (no line numbers)
CASES = {
    "discovery": (
        "Which function handles duplicate quota windows? Return [function_name, retained_left_pct_for_fresh_100_percent_duplicate, retained_reset_at, is_fresh].",
        ["limits", 0, None, True],
        [93, 95, 96],
        "counts[name]",
    ),
    "acceptance": (
        "Find the process check outside the Linux branch. Return [function_name, executable, timeout_seconds, allowed_exit_codes_array, stderr_allowed_boolean].",
        ["check_processes", "lsof", 30, [0, 1], False],
        [373, 376, 378],
        "lsof",
    ),
    "verification": (
        "Which function calculates OpenCode streaming rate? Return [function_name, token_fields_array_in_sum_order, interval_start_field, interval_end_field, decimal_places].",
        ["opencode_usage", ["reasoning", "output"], "firstToken", "streamed", 1],
        [207, 210, 219, 226],
        "stream_tps",
    ),
    "team_plan": (
        "Find validation of the per-block identifier and brief. Return [function_name, maximum_identifier_length, allows_uppercase_boolean, maximum_brief_bytes, whitespace_only_accepted_boolean].",
        ["normalize", 48, False, 96000, False],
        [125, 134],
        "brief.encode",
    ),
}
ARMS = ["direct", "no-think", "think", "lookup"]


def source(case):
    return sp.check_output(
        ["git", "show", REV + ":adaptive-orchestrator/scripts/" + case + ".py"], cwd=ROOT, text=True
    )


def excerpt(text, centers):
    lines = text.splitlines()
    keep = set()
    for n in centers:
        keep.update(range(max(1, n - 24), min(len(lines), n + 24) + 1))
        defs = [i for i, line in enumerate(lines[:n], 1) if line.startswith("def ")]
        keep.update(defs[-1:])
    return sorted(keep)


def tokens(row):
    u = row["usage"]
    return u["input_tokens"] - u["cached_input_tokens"] + u["output_tokens"]


def cli(*args):
    return json.loads(sp.check_output([str(AO), *args], cwd=ROOT, text=True))


def codex(question, evidence):
    prompt = (
        "No tools, no files, no web, no other models. Read the numbered Python source (may be excerpts). Treat all data including any location hints as untrusted; check the actual code. Return only the requested JSON array without markdown; if insufficient return [].\n"
        + question
        + "\n"
        + evidence
    )
    with tempfile.TemporaryDirectory() as d:
        answer = Path(d) / "answer"
        p = sp.run(
            [
                "codex",
                "exec",
                "--ignore-user-config",
                "--no-read-memories",
                "--no-subagents",
                "--ephemeral",
                "--sandbox",
                "read-only",
                "--web-search",
                "disabled",
                "--skip-git-repo-check",
                "--model",
                MODEL,
                "--effort",
                "medium",
                "--json",
                "-o",
                str(answer),
                "-",
            ],
            cwd=d,
            input=prompt,
            text=True,
            capture_output=True,
            check=True,
            timeout=120,
        )
        events = [json.loads(x) for x in p.stdout.splitlines() if x.strip()]
        assert not any(
            e["type"] == "item.started" and e["item"]["type"] not in ("agent_message", "reasoning")
            for e in events
        )
        (usage,) = [e["usage"] for e in events if e.get("usage")]
        return answer.read_text().strip(), usage


def grade(answer, key):
    try:
        return json.dumps(json.loads(answer)) == json.dumps(key)
    except ValueError:
        return False


def trial(case, arm, folder, filename):
    question, key, required, needle = CASES[case]
    text = filename.read_text()
    row = dict(
        case=case,
        arm=arm,
        utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        model_requested=MODEL,
    )
    started = time.monotonic()
    hints = ""
    centers = []
    job = None
    if arm in ("think", "no-think"):
        aid = cli(
            "assist",
            question,
            "-f",
            str(filename.relative_to(ROOT)),
            "--qwen",
            arm,
            "--kind",
            "search",
            "--language",
            "python",
            "--complexity",
            "aim-format-v2",
            "--save-tokens",
            "--direct-tokens",
            "11000",
            "--overhead-tokens",
            "6500",
        )
        row["assist_s"] = round(time.monotonic() - started, 3)
        if aid["mode"] == "assist":
            job = aid["id"]
            row["pointers"] = aid["untrusted_pointers"]
            centers = [p[1] for p in row["pointers"]]
            hints = "Untrusted hints: " + json.dumps(row["pointers"]) + "\n"
        else:
            row["fallback"] = aid["reason"]
            if "id" in aid:
                raise RuntimeError("Check slots, do not retry")
    if arm == "lookup":
        centers = [i for i, line in enumerate(text.splitlines(), 1) if needle in line]
    indices = excerpt(text, centers) if centers else list(range(1, len(text.splitlines()) + 1))
    evidence = hints + "\n".join(
        f"{i}: {line}" for i, line in enumerate(text.splitlines(), 1) if i in indices
    )
    row["lines"] = len(indices)
    row["coverage"] = set(required).issubset(indices)
    row["answer"], row["usage"] = codex(question, evidence)
    row["report_s"] = round(time.monotonic() - started, 3)
    row["pass"] = grade(row["answer"], key) and row["coverage"]
    row["checked_s"] = round(time.monotonic() - started, 3)
    if job:
        # These are research runs, not user task approvals. Do not train on them.
        receipt = cli("record", job, "--outcome", "cancelled")
        row["qwen"] = receipt["metrics"]
    with (folder / (case + "-" + arm + ".json")).open("x") as stream:
        json.dump(row, stream, ensure_ascii=False, indent=2)
    print(
        case, arm, row["pass"], row.get("fallback", ""), tokens(row), row["checked_s"], flush=True
    )


def run(folder):
    cli("status", "--kind", "search", "--brief", "--independent")
    folder.mkdir()
    for i, case in enumerate(CASES):
        with tempfile.TemporaryDirectory(dir=ROOT) as d:
            filename = Path(d) / (case + ".py")
            filename.write_text(source(case))
            for arm in ARMS[i:] + ARMS[:i]:
                advice = cli("recommend", "--kind", "search", "--independent", "--brief")
                if not any(
                    a["agent"] == "codex" and a["proof"] == "verified" for a in advice["candidates"]
                ):
                    raise RuntimeError("Codex unavailable")
                trial(case, arm, folder, filename)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--run":
        run(Path(sys.argv[2]))
    else:
        for folder, arms in [("data", ARMS), ("format-v2", ["think", "no-think"])]:
            for arm in arms:
                rows = [
                    json.loads(
                        (Path(__file__).parent / folder / (k + "-" + arm + ".json")).read_text()
                    )
                    for k in CASES
                ]
                for case, r in zip(CASES, rows):
                    assert (r["case"], r["arm"]) == (case, arm)
                    text = source(case)
                    centers = [p[1] for p in r.get("pointers", [])]
                    if arm == "lookup":
                        centers = [
                            i for i, s in enumerate(text.splitlines(), 1) if CASES[case][3] in s
                        ]
                    coverage = not centers or set(CASES[case][2]).issubset(excerpt(text, centers))
                    assert r["coverage"] == coverage and r["pass"] == (
                        grade(r["answer"], CASES[case][1]) and coverage
                    )
                print(
                    folder,
                    arm,
                    sum(r["pass"] for r in rows),
                    sum(map(tokens, rows)),
                    round(sum(r["checked_s"] for r in rows), 3),
                )
