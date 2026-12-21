"""Run independent acceptance checks on archived submissions, without a model or an Orca session."""

import argparse
import json
import subprocess
import sys
from grade import browsercheck, inboxcheck, pycheck
from field_wave import ROOT, fixtures
from publish import TEAMS, bundle, read, validate


def check(name, actual, recorded):
    if actual != recorded:
        raise ValueError(f"{name}: replay differed from the recorded run {actual} vs {recorded}")


def replay(data, pressure=False):
    validate(data)
    subprocess.run([sys.executable, "-B", str(ROOT / "checks/verify_key.py")], check=True)
    # Regression group requires a failing test suite and cannot pass on the original file.
    base = fixtures("quota")
    orig, _ = pycheck("quota", {"discovery.py": base["discovery.py"]})
    check("quota baseline", sum(orig.values()), 3)
    orig, _ = browsercheck(fixtures("browser"))
    check("browser baseline", sum(orig.values()), 3)
    print("Baseline: quota 3/14, browser 3/16", flush=True)
    jobs = data["attempts"]
    count = 0
    for name, row in jobs.items():
        if not row.get("files") or row["task"] == "core":
            continue
        task = row["task"]
        files = bundle(name, row)
        tag = name.split("-")[0]
        if tag in TEAMS:
            files.update(bundle(tag + "-kimi", jobs[tag + "-kimi"]))
            task = "inbox"
        if task == "inbox":
            groups, _ = inboxcheck(files)
            check(name + " WebKit", inboxcheck(files, "webkit")[0], row["webkit"])
        elif task in ("browser", "repair"):
            groups, _ = browsercheck(files)
            check(name + " WebKit", browsercheck(files, "webkit")[0], row["webkit"])
            for engine in ("chromium", "webkit"):
                extra, _ = browsercheck(files, engine, "navigation")
                check(name + " " + engine, extra, row["navigation"][engine])
        else:
            groups, _ = pycheck(task, files)
            if task == "queue" and pressure:
                result, _ = pycheck("pressure", files)
                print(
                    name,
                    "new cold starts",
                    result["cold"],
                    "original",
                    row["pressure"]["cold"],
                    flush=True,
                )
                for field in ("numbers", "int32", "strict_invalid"):
                    check(name + " " + field, result[field], row["pressure"][field])
        check(name, groups, row["groups"])
        count += 1
        print(name, f"{sum(groups.values())}/{len(groups)}", flush=True)
    print(json.dumps(dict(builds=count, matched=True)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pressure", action="store_true", help="Repeat 24 cold starts. New race counts may differ."
    )
    replay(read(), parser.parse_args().pressure)
