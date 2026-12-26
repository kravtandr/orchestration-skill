"""Read policy only from the installed skill and the user's private configuration."""

import hashlib
import json
import os
from pathlib import Path
import re

from runtime import ROOT, require


def home():
    path = Path(
        os.environ.get("ADAPTIVE_HOME") or Path.home() / ".local/state/adaptive-orchestrator"
    ).expanduser()
    require(path.is_absolute() and not path.is_symlink(), "Use a private absolute state directory")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(
        path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o077,
        "State must be private (0700)",
    )
    return path


def config():
    conf = json.loads((ROOT / "config/preferences.json").read_text())
    override = home() / "preferences.json"
    if override.exists():
        data = json.loads(override.read_text())
        # Old private preferences may contain the retired global worker limit.
        data.pop("max_parallel", None)
        for k, v in data.items():
            require(k in conf, "Unknown preference: " + k)
            if isinstance(conf[k], dict):
                conf[k].update(v)
            else:
                conf[k] = v
    for k in ("allow_metered", "allow_unverified", "local_only"):
        require(type(conf[k]) is bool, "Expected boolean: " + k)
    for k in ("max_local", "history_days", "max_age_s"):
        require(type(conf[k]) is int and conf[k] > 0, "Expected positive integer: " + k)
    require(
        type(conf["short_work_s"]) is int and 0 <= conf["short_work_s"] <= 10**12,
        "Expected a nonnegative short_work_s",
    )
    for v in conf["reserve_pct"].values():
        require(type(v) in (float, int) and 0 <= v <= 100, "Invalid reserve")
    for agent, route in conf["routes"].items():
        require(
            route["billing"] in ("subscription", "metered", "unknown", "local"), "Invalid billing"
        )
        windows = route.get("required_windows", [])
        require(
            isinstance(windows, list) and all(isinstance(w, str) and w.strip() for w in windows),
            "Invalid quota windows",
        )
        require(
            route["billing"] != "local" or agent == "opencode2",
            "Only the verified Qwen adapter can be local",
        )
    # Separate from preferences: older installed skills reject unknown keys.
    link = home() / "platform.json"
    if link.exists():
        require(not link.is_symlink() and link.is_file(), "Expected private platform.json")
        profile = json.loads(link.read_text())
        require(
            isinstance(profile, dict) and set(profile) == {"ssh"},
            "Expected only ssh in platform.json",
        )
        host = profile["ssh"]
        require(
            isinstance(host, str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,126}", host),
            "Bad SSH alias",
        )
        require(not conf.get("telemetry_file"), "Select one local telemetry source")
        conf["platform_ssh"] = host
    return conf


def field_study():
    """Frozen field observations only. Never use these to relax a route guard."""
    return json.loads((ROOT / "config/field-study.json").read_text())


def parallelism():
    """A single matched CLI contract, separate from profiles and project history."""
    return json.loads((ROOT / "config/parallelism.json").read_text())


def outcomes():
    """One crossover study. Its wall times never replace project history or task estimates."""
    return json.loads((ROOT / "config/outcomes.json").read_text())


def profiles(private=False):
    """Public model facts and the matching, offline calibration sample."""
    cards = json.loads((ROOT / "config/cards.json").read_text())
    snapshot = json.loads((ROOT / "config/calibration.json").read_text())
    results = snapshot.pop("results")
    for key, rows in results.items():
        cards[key]["calibration"] = dict(snapshot, results=rows)
    study = field_study()
    for key, sample in study["profiles"].items():
        cards[key]["field"] = dict(date=study["meta"]["date"], **sample)
    if private:
        custom = home() / "cards.json"
        if custom.is_file():
            for key, fields in json.loads(custom.read_text()).items():
                cards[key] = dict(cards.get(key, {}), **fields)
    return cards


def card(agent, model=None):
    cards = profiles(private=True)
    return cards.get(f"{agent}/{model}", cards.get(agent, {}))


def field_summary(sample):
    """Keep status compact. Full per-attempt evidence, exclusions and corrections live in inspect."""
    tasks = {
        name: {k: row[k] for k in ("s", "passed", "total", "accepted")}
        for name, row in sample["development"].items()
    }
    result = dict(
        date=sample["date"], effort=sample["effort"], proof=sample["proof"], development=tasks
    )
    # A larger processed prompt is evidence of reach, never a context limit.
    measured = [
        r for r in sample["context"].values() if "first_input" in r and not r.get("excluded")
    ]
    if measured:
        largest = max(measured, key=lambda r: r["first_input"])
        result["largest_prompt"] = {k: largest[k] for k in ("first_input", "s", "passed", "total")}
    if sample.get("test_quality"):
        result["inbox_mutations"] = {k: sample["test_quality"][k] for k in ("detected", "total")}
    return result


def baselines(installed):
    """Present like-for-like direct runs separately from live availability and real task history."""
    result = {}
    for key, profile in profiles(private=True).items():
        if key.split("/", 1)[0] not in installed or not profile.get("calibration"):
            continue
        snapshot = profile["calibration"]
        for run in snapshot["results"]:
            if run["strategy"] == "legacy":
                continue
            row = {
                k: profile[k]
                for k in ("mode", "context_tokens", "context_basis", "reported_tps")
                if k in profile
            }
            row.update({k: run[k] for k in ("effort", "median_s", "correct", "total", "proof")})
            if profile.get("field"):
                row["field"] = field_summary(profile["field"])
            result[key] = dict(
                row, date=snapshot["date"], cases=snapshot["cases"], n=len(run["runs_s"])
            )
    return result


def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:20]


def label(value):
    require(
        isinstance(value, str) and re.fullmatch(r"[\w.+/#:@-]{1,80}", value),
        "Use a short label without spaces",
    )
    return value
