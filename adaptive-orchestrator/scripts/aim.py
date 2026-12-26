"""Optional SSH connection to an operator-pinned AI Model Platform. No model credentials."""

from contextlib import suppress
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

import aim_probe
from runtime import require
from settings import digest, home

THINK, QUICK = ["litellm/" + name for name in aim_probe.ALIASES]
TTL = 10


def parse(data, now):
    def number(key, maximum):
        n = data[key]
        require(type(n) in (float, int) and 0 <= n <= maximum, "Invalid " + key)
        return n

    require(isinstance(data, dict), "Expected telemetry object")
    ts = number("ts", now + 3)
    require(now - ts <= TTL, "Expired snapshot")
    require(re.fullmatch("[0-9a-f]{24}", data["engine"]), "Invalid instance")
    require(type(data["context"]) is int and data["context"] >= 1048576, "Reduced window")
    require(
        data["parallel"] is None or type(data["parallel"]) is int and data["parallel"] > 0,
        "Invalid parallel slots",
    )
    require(all(type(data[k]) is int and data[k] >= 0 for k in ("active", "queue")), "Bad counts")
    return dict(
        active=data["active"],
        queue=data["queue"],
        kv=number("kv", 1),
        gpu_pct=number("gpu_pct", 100),
        context=data["context"],
        parallel=data["parallel"],
        engine=data["engine"],
        engine_started=number("engine_started", ts),
        sampled_at=min(ts, now),
        age_s=max(0, int(now - ts)),
    )


def fetch(host):
    require(
        isinstance(host, str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,126}", host),
        "Use one SSH alias",
    )
    p = subprocess.run(
        [
            "ssh",
            "-T",
            "-oBatchMode=yes",
            "-oConnectTimeout=3",
            "-oStrictHostKeyChecking=yes",
            "-oClearAllForwardings=yes",
            "-oForwardAgent=no",
            host,
            "python3",
            "-I",
            "-",
        ],
        input=Path(aim_probe.__file__).read_bytes(),
        capture_output=True,
        timeout=9,
    )
    require(not p.returncode and len(p.stdout) <= 2048, "Probe unavailable")
    return json.loads(p.stdout)


def sample(conf, now, fresh=False):
    host = conf["platform_ssh"]
    cache = home() / ("aim-" + digest(host) + ".json")
    try:
        require(conf["routes"]["opencode2"]["configured"] == THINK, "Unsupported route")
        if not fresh and cache.is_file() and not cache.is_symlink():
            try:
                return parse(json.loads(cache.read_bytes()), now)
            except (OSError, ValueError, TypeError, KeyError):
                pass
        data = fetch(host)
        status = parse(data, time.time())
        with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as f:
            try:
                f.write(json.dumps(data, allow_nan=False).encode())
                f.flush()
                os.replace(f.name, cache)
            finally:
                Path(f.name).unlink(missing_ok=True)
        return status
    except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError, RecursionError):
        with suppress(OSError):
            cache.unlink(missing_ok=True)
        return dict(active=None, queue=None, gpu_pct=None, metrics="platform_unavailable")


def capacity(conf, local):
    limit = conf["max_local"]
    if not conf.get("platform_ssh"):
        return limit
    if not local.get("engine") or local["queue"] or local["kv"] >= 0.9:
        return 0
    if local["gpu_pct"] >= 90 or local["kv"] >= 0.7:
        limit = 1
    return min(limit, local.get("parallel") or limit)
