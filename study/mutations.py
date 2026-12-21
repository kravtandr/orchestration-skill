"""Optional offline mutation experiment on the submitted model tests. No requests to agents."""

import argparse
import base64
import json
import subprocess

from field_wave import ROOT, digest
from publish import bundle, read, validate, ROUTES, TEAMS

OUTPUT = ROOT / "mutations.json"
SUITES = (
    ["inbox-" + name for name in ROUTES] + ["solo2-astra", "solo3-astra"] + [k + "-kimi" for k in TEAMS]
)


def measure():
    data = read()
    validate(data)
    suites = {
        key: base64.b64encode(bundle(key, data["attempts"][key])["test_model.cjs"]).decode()
        for key in SUITES
    }
    driver = (ROOT / "checks/mutants.cjs").read_bytes()
    control = (ROOT / "checks/inbox-core.cjs").read_text()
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
            driver.decode(),
        ],
        text=True,
        input=json.dumps(dict(suites=suites, control=control)),
        capture_output=True,
        timeout=240,
    )
    if proc.returncode:
        raise ValueError(proc.stderr[-1200:])
    return dict(script=digest(driver), suites=json.loads(proc.stdout))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    data = parser.parse_args()
    results = measure()
    for name, row in results["suites"].items():
        print(
            name,
            row["tests"],
            sum(row["detected"].values()),
            [k for k, v in row["detected"].items() if not v],
        )
    if data.check:
        if json.loads(OUTPUT.read_text()) != results:
            raise SystemExit("Изменились результаты дополнительной серии")
    else:
        with OUTPUT.open("x") as f:
            f.write(json.dumps(results, indent=2) + "\n")
