"""Local Orca JSON protocol. Never replay a mutation or persist raw CLI output."""

import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def executable():
    if os.environ.get("ORCA_CLI_COMMAND"):
        return os.environ["ORCA_CLI_COMMAND"]
    if os.environ.get("ORCA_DEV_REPO_ROOT"):
        return "orca-dev"
    if sys.platform.startswith("linux") and not coordinator():
        return "orca-ide"
    return "orca"


def coordinator():
    return os.getenv("ORCA_AGENT_SESSION_ID") or os.getenv("ORCA_TERMINAL_HANDLE")


def command(*args):
    # account list rejects --environment even for local.
    host = [] if args[:2] == ("account", "list") else ["--environment", "local"]
    return [executable(), *args, *host, "--json"]


def orca(*args, timeout=20):
    result = subprocess.run(command(*args), text=True, capture_output=True, timeout=timeout)
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Invalid Orca response for " + " ".join(args[:2])) from None
    if result.returncode or not data.get("ok"):
        raise ValueError(
            " ".join(args[:2]) + ": " + str((data.get("error") or {}).get("code", "failed"))
        )
    return data["result"]


def git(*args):
    p = subprocess.run(
        ["git", "--no-optional-locks", "--literal-pathspecs", *args], text=True, capture_output=True
    )
    if p.returncode:
        raise ValueError("Git operation failed: " + " ".join(str(a) for a in args[:3]))
    return p.stdout.rstrip("\n")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)
