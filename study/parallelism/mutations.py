"""Measure test sensitivity to common contract regressions in temporary copies only."""

import ast
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile

# Wrappers target the public return value. Install before a CLI main guard.
CASES = {
    "touching": (
        "timing",
        "summarize",
        """if {x["end_s"] for x in arg["timeline"] if x["start_s"] < x["end_s"]} & {x["start_s"] for x in arg["timeline"] if x["start_s"] < x["end_s"]}:
    out["peak"] += 1""",
    ),
    "triple": ("timing", "summarize", """out["parallel_s"] = out["work_s"] - out["busy_s"]"""),
    "no_tail": ("timing", "summarize", """out["tail_s"] = 0"""),
    "source_loss": (
        "quota",
        "sources",
        """out = list({(x["agent"],x["billing"]):x for x in out}.values())""",
    ),
    "missing_zero": (
        "quota",
        "sources",
        """for row in out:
    row["metrics"] = {k:v for k,v in row["metrics"].items() if v["value"]}""",
    ),
    "partial": (
        "quota",
        "sources",
        """for row in out:
    for v in row["metrics"].values(): v["complete"] = True""",
    ),
    "leaked_label": (
        "quota",
        "sources",
        """for row, source in zip(out, arg.get("usage", [])):
    row["agent"] = source["agent"]""",
    ),
    "slowdown": (
        "compare",
        "compare",
        """if out["accepted"]: out["saved_s"] = abs(out["saved_s"])""",
    ),
    "ratio": (
        "compare",
        "compare",
        """if out["accepted"]: out["speedup"] = round(rest[0]["wall_s"]/arg["wall_s"], 3)""",
    ),
    "invalid_pair": ("compare", "compare", """if not out["accepted"]: out["speedup"] = 1"""),
}


def replace(source, module, func, body):
    nodes = ast.parse(source).body
    guard = next(
        (n for n in nodes if isinstance(n, ast.If) and "__name__" in ast.unparse(n.test)), None
    )
    lines = source.splitlines(True)
    cut = guard.lineno - 1 if guard else len(lines)
    wrapper = (
        "\n_original = "
        + func
        + "\ndef "
        + func
        + "(arg, *rest):\n    out = _original(arg,*rest)\n    "
        + body.replace("\n", "\n    ")
        + "\n    return out\n\n"
    )
    code = "".join(lines[:cut]) + wrapper + "".join(lines[cut:])
    compile(code, module + ".py", "exec")
    return code


def measure(directory):
    sources = {
        name: (directory / (name + ".py")).read_text()
        for name in ("compare", "test_compare", "quota", "timing")
    }

    def trial(entry):
        current = sources.copy()
        if entry:
            module, func, body = CASES[entry]
            current[module] = replace(current[module], module, func, body)
        with tempfile.TemporaryDirectory() as tmp:
            for key, content in current.items():
                (Path(tmp) / (key + ".py")).write_text(content)
            r = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "test_compare"],
                cwd=tmp,
                text=True,
                capture_output=True,
                timeout=45,
            )
            if r.returncode and (
                not entry or "FAILED (" not in r.stderr or "_FailedTest" in r.stderr
            ):
                raise ValueError(r.stderr[-900:])
            return r.returncode != 0

    trial(None)
    with ThreadPoolExecutor(3) as pool:
        return dict(zip(CASES, pool.map(trial, CASES)))


if __name__ == "__main__":
    print(json.dumps(measure(Path(sys.argv[1]))))
