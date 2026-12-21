"""Return only allowlisted data. Never serialize Orca accounts or conversation content."""

from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import json
import os
from pathlib import Path
import time
import subprocess
import shutil

import experience
from forecast import forecast, number
from runtime import orca, require
from settings import digest


def fetch(*args):
    try:
        return orca(*args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None


def epoch(value):
    return value / 1000 if number(value) and value > 0 else None


def parse_window(item):
    """One provided window object -> (usedPercent, reset in seconds) or None if untrusted."""
    if not isinstance(item, dict):
        return None
    used = item.get("usedPercent")
    if not number(used) or not 0 <= used <= 100:
        return None
    raw = item.get("resetsAt")
    if raw is None:
        return used, None
    reset = epoch(raw)
    return (used, reset) if reset else None


def limits(db, conf, raw, now):
    result = {}
    data = raw.get("rateLimits", {})
    for provider, s in data.items():
        if not isinstance(s, dict) or "status" not in s or s.get("provider", provider) != provider:
            continue
        ts = epoch(s.get("updatedAt"))
        age = now - ts if ts else None
        status = s["status"]
        if status == "ok" and (age is None or age < -60 or age > conf["max_age_s"]):
            status = "stale"
        entry = dict(status=status, age_s=int(age) if age is not None else None, windows={})
        if s.get("planType"):
            entry["plan"] = s["planType"]
        if s.get("prepaidBalance"):
            entry["prepaid_available"] = s["prepaidBalance"].get("available")
        readings = (s.get("usageMetadata") or {}).get("readingAccount") or {}
        acc = raw.get(provider) or {}
        identity = (
            readings.get("accountId")
            or acc.get("activeAccountId")
            or (acc.get("systemDefault") or {}).get("providerAccountId")
        )
        scope = digest([provider, identity, s.get("planType")])
        entry["account"] = scope if identity else None
        groups, unverified = {}, False
        for name in ("session", "weekly", "monthly"):
            if s.get(name) is not None:
                groups.setdefault(name, []).append((s[name], False))
        buckets = s.get("buckets")
        if buckets is None:
            buckets = []
        if not isinstance(buckets, list):
            unverified = True
            buckets = []
        for bucket in buckets:
            name = bucket.get("name") if isinstance(bucket, dict) else None
            if isinstance(name, str) and name.strip():
                groups.setdefault(name, []).append((bucket, True))
            else:
                unverified = True
        for name, items in groups.items():
            parsed = [parse_window(item) for item, _ in items]
            ambiguous = len(items) > 1 or any(p is None for p in parsed) or (
                name in ("session", "weekly", "monthly") and any(extra for _, extra in items)
            )
            if ambiguous:
                # Duplicate, collision or malformed readings: never persist any of them.
                exhausted = status == "ok" and any(
                    p is not None and p[0] == 100 and (p[1] is None or p[1] > now) for p in parsed
                )
                entry["windows"][name] = dict(fresh=False, exhausted=exhausted)
                continue
            used, reset = parsed[0]
            left = 100 - used
            left_pct = round(left, 4)
            if left > 0 and left_pct <= 0:
                left_pct = left  # never round a positive sliver away for admission
            valid = status == "ok" and (reset is None or reset > now)
            window = dict(
                left_pct=left_pct, reset_at=reset, fresh=valid, exhausted=valid and used == 100
            )
            if valid:
                reserve = conf["reserve_pct"].get(provider, 0)
                samples = experience.observe(db, scope + "/" + name, reset, ts, used) if reset else []
                window.update(forecast(samples, now, reset, left, reserve), reserve_pct=reserve)
            entry["windows"][name] = window
        if unverified:
            entry["unverified"] = True
        if status != "unavailable" or entry["windows"]:
            result[provider] = entry
    return result


def catalog(raw):
    return {
        group["agent"]: [
            {
                "id": m["id"],
                "efforts": [e["value"] for e in m.get("efforts", [])],
                "default": bool(m.get("isDefault")),
                "default_effort": m.get("defaultEffort"),
            }
            for m in group.get("models", [])
        ]
        for group in raw or []
    }


def local_script():
    return (
        Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        / "skills/delegate-to-local-llm/scripts/qwen.py"
    )


def local_state(conf, now):
    status = {"adapter": local_script().is_file(), "gpu_pct": None, "queue": None, "active": None}
    setting = conf["telemetry_file"]
    if setting:
        try:
            p = Path(setting).expanduser()
            require(p.is_absolute() and p.is_file() and p.stat().st_size < 16384, "Invalid telemetry")
            data = json.loads(p.read_text())
            require(0 <= now - data["ts"] <= 60, "Expired telemetry")
            for k in ("gpu_pct", "queue", "active"):
                if number(data.get(k)) and 0 <= data[k] and (k != "gpu_pct" or data[k] <= 100):
                    status[k] = data[k]
            status["age_s"] = int(now - data["ts"])
        except (KeyError, OSError, ValueError, TypeError):
            status["metrics"] = "unavailable"
    try:
        cfg = json.loads((Path.home() / ".config/opencode/opencode.json").read_text())
        status["configured"] = cfg.get("model") == conf["routes"]["opencode2"]["configured"]
    except (OSError, ValueError, KeyError):
        status["configured"] = False
    status["cli"] = bool(shutil.which("opencode") or (Path.home() / ".opencode/bin/opencode").exists())
    status["isolated_ask"] = (
        "disabled"
        if "opencode2" in conf["excluded_agents"]
        else ("configured" if status["adapter"] and status["cli"] else "missing")
    )
    return status


def kimi_default_matches(expected):
    """Orca launches Kimi through its own CLI default. Never return raw provider settings."""
    try:
        try:
            import tomllib
        except ImportError:  # macOS Python 3.9
            try:
                import tomli as tomllib
            except ImportError:
                from pip._vendor import tomli as tomllib

        if not expected or any(
            os.getenv(k)
            for k in (
                "KIMI_CODE_HOME",
                "KIMI_CODE_CONFIG",
                "KIMI_API_KEY",
                "MOONSHOT_API_KEY",
                "KIMI_CODE_API_KEY",
                "KIMI_CODE_BASE_URL",
                "KIMI_BASE_URL",
                "KIMI_MODEL",
            )
        ):
            return False
        path = Path.home() / ".kimi-code" / "config.toml"
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        entry = data["models"][expected]
        provider = data["providers"]["managed:kimi-code"]
        return (
            data["default_model"] == expected
            and entry["provider"] == "managed:kimi-code"
            and "kimi-code/" + entry["model"] == expected
            and provider["type"] == "kimi"
            and provider["base_url"].rstrip("/") == "https://api.kimi.ai/coding/v1"
            and isinstance(provider.get("oauth"), dict)
            and bool(provider["oauth"].get("key"))
            and not provider.get("api_key")
        )
    except (ImportError, KeyError, TypeError, ValueError, OSError, AttributeError):
        return False


def discover(db, conf, inventory=True):
    queries = {
        "limits": ("account", "list"),
        "installed": ("agent", "installed", "--worktree", "current"),
        "models": ("agent", "models", "--worktree", "current"),
    }
    if inventory:
        queries.update(
            agents=("agent", "list", "--worktree", "current"),
            workers=("orchestration", "worker-list"),
            workspace=("worktree", "current"),
        )
    with ThreadPoolExecutor(max_workers=len(queries)) as ex:
        futures = {k: ex.submit(fetch, *cmd) for k, cmd in queries.items()}
        raw = {k: f.result() for k, f in futures.items()}
    now = time.time()
    result = dict(
        at=int(now),
        missing=[k for k, v in raw.items() if v is None],
        installed=[a["id"] for a in (raw["installed"] or {}).get("agents", [])],
        models=catalog(raw["models"]),
        limits=limits(db, conf, raw["limits"] or {}, now),
        local=local_state(conf, now),
    )
    if "kimi" in result["installed"]:
        result["kimi_default_ok"] = kimi_default_matches(
            conf["routes"].get("kimi", {}).get("configured")
        )
    if inventory:
        workers = raw["workers"] or {}
        workspace = (raw["workspace"] or {}).get("worktree") or {}
        result["workload"] = dict(
            workspace_live=dict(
                Counter(
                    a["agent"]
                    for a in (raw["agents"] or {}).get("agents", [])
                    if a.get("state") == "working"
                )
            ),
            active_dispatches=[
                r["dispatchId"]
                for r in workers.get("workers", [])
                if r.get("liveness") == "live"
                and r.get("state") not in ("succeeded", "failed", "stopped")
            ],
            child_count=len(workspace.get("childWorktreeIds") or []),
            partial=bool(workers.get("nextCursor") or (raw["agents"] or {}).get("truncated")),
            reserved=[
                {k: r[k] for k in ("id", "dispatch", "status", "agent", "kind", "started")}
                for r in experience.running(db)
            ],
        )
    return result


def route(conf, snapshot, agent, model=None, effort=None, uncertain=False, paid=False):
    policy = conf["routes"].get(agent, {"provider": agent, "billing": "unknown"})
    provider = policy["provider"]
    billing = policy["billing"]
    quota = snapshot["limits"].get(provider, {})
    blockers, warnings = [], []
    if agent not in snapshot["installed"] or agent in conf["excluded_agents"]:
        blockers.append("agent_unavailable")
    if agent in conf["worker_blocks"]:
        blockers.append("worker:" + str(conf["worker_blocks"][agent]))
    if conf["local_only"] and billing != "local":
        blockers.append("local_only")
    models = {m["id"]: m for m in snapshot["models"].get(agent, [])}
    if agent == "kimi":
        # A requested alias constrains the launch. This provider has no Orca --model flag.
        if not snapshot.get("kimi_default_ok") or not policy.get("configured"):
            blockers.append("kimi_subscription_default_unconfirmed")
        if model is not None and model != policy.get("configured"):
            blockers.append("kimi_default_mismatch")
        warnings.append("uses_kimi_code_default")
        if policy.get("quota_multiplier"):
            warnings.append(f"quota_multiplier:{policy['quota_multiplier']}x")
    elif model is not None and model not in models:
        blockers.append("model_not_listed")
    if effort and (agent == "kimi" or effort not in models.get(model, {}).get("efforts", [])):
        blockers.append("unsupported_effort")
    if models and model is None:
        warnings.append("uses_agent_default")
    windows = quota.get("windows", {})
    if policy.get("pool"):
        windows = {k: v for k, v in windows.items() if k in ("session", "weekly", policy["pool"])}
    uncertain_route = False
    if billing == "local":
        local = snapshot["local"]
        if not (local["adapter"] and local["cli"] and local["configured"]):
            blockers.append("local_configuration_not_confirmed")
        if local.get("queue"):
            warnings.append("local_queue")
        warnings.append("worker_auth_separate_from_cli")
    elif billing == "metered":
        if not (paid and conf["allow_metered"]):
            blockers.append("metered_disabled")
        if quota.get("prepaid_available") is False:
            blockers.append("no_balance")
        uncertain_route = quota.get("status") != "ok"
    else:
        uncertain_route = (
            billing == "unknown"
            or quota.get("status") != "ok"
            or quota.get("unverified") is True
            or not windows
            or any(not w["fresh"] for w in windows.values())
            or (policy.get("pool") and policy["pool"] not in windows)
            or ("included" in policy and model not in policy["included"])
        )
        for k, w in windows.items():
            if w.get("exhausted") or (w["fresh"] and w["left_pct"] <= 0):
                blockers.append("exhausted:" + k)
            elif w.get("risk") in ("reserve", "fast"):
                warnings.append(w["risk"] + ":" + k)
    if uncertain_route:
        warnings.append("unverified_billing_or_quota")
        if not (uncertain and conf["allow_unverified"]):
            blockers.append("unverified_disabled")
    return dict(
        agent=agent,
        provider=provider,
        model=model or policy.get("configured") or "configured",
        billing=billing,
        account=quota.get("account"),
        pool=policy.get("pool"),
        blockers=blockers,
        warnings=warnings,
        allowed=not blockers,
    )
