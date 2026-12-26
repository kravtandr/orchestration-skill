"""Return only allowlisted data. Never serialize Orca accounts or conversation content."""

from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import json
import os
from pathlib import Path
import time
import subprocess
import shutil
import tempfile

import experience
from forecast import forecast, number
from runtime import orca, coordinator
from settings import digest


def fetch(*args):
    try:
        return orca(*args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None


def epoch(value):
    return value / 1000 if number(value) and value > 0 else None


def limits(db, conf, raw, now):
    def timestamp(value):
        try:
            return epoch(value)
        except OverflowError:
            return None

    result = {}
    data = raw.get("rateLimits", {})
    for provider, s in data.items():
        if not isinstance(s, dict) or "status" not in s or s.get("provider", provider) != provider:
            continue
        ts = timestamp(s.get("updatedAt"))
        age = int(now - ts) if ts else None
        status = s["status"]
        if status == "ok" and (ts is None or not now - conf["max_age_s"] <= ts <= now + 60):
            status = "stale"
        entry = dict(status=status, age_s=age, windows={})
        # Orca can return the previous windows alongside an expired login.
        # Expose a fixed diagnostic only. The provider text is private.
        if provider == "kimi" and status == "error":
            error = s.get("error")
            if isinstance(error, str) and error.startswith("Kimi session expired"):
                entry["issue"] = "kimi_session_expired"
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
        fields = [(k, s[k]) for k in ("session", "weekly", "monthly") if s.get(k) is not None]
        buckets = s.get("buckets")
        if buckets is not None and not isinstance(buckets, list):
            entry["uncertain_provider"] = True
        elif buckets:
            for bucket in buckets:
                name = bucket.get("name") if isinstance(bucket, dict) else None
                if not isinstance(name, str) or not name.strip():
                    entry["uncertain_provider"] = True
                    continue
                fields.append((name, bucket))

        # Count before observing so even the first duplicate stays out of history.
        counts = Counter(name for name, _ in fields)
        for name, item in fields:
            if not isinstance(item, dict):
                continue
            used = item.get("usedPercent")
            if type(used) not in (int, float) or not 0 <= used <= 100:
                continue
            raw_reset = item.get("resetsAt")
            reset = timestamp(raw_reset)
            if raw_reset is not None and not reset:
                continue
            left = 100 - used
            valid = status == "ok" and (reset is None or reset > now)
            if counts[name] > 1:
                # A fresh veto survives ambiguity, but no reset or forecast does.
                if valid and used == 100:
                    entry["windows"][name] = dict(left_pct=0, reset_at=None, fresh=True)
                continue
            window = dict(left_pct=round(left, 4) or left, reset_at=reset, fresh=valid)
            if valid:
                reserve = conf["reserve_pct"].get(provider, 0)
                samples = (
                    experience.observe(db, scope + "/" + name, reset, ts, used) if reset else []
                )
                window.update(forecast(samples, now, reset, left, reserve), reserve_pct=reserve)
            entry["windows"][name] = window
        untrusted = [k for k, n in counts.items() if n > 1 or k not in entry["windows"]]
        if untrusted:
            entry["uncertain_windows"] = untrusted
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
    status = experience.local_telemetry(conf, now)
    status["adapter"] = local_script().is_file()
    try:
        cfg = json.loads((Path.home() / ".config/opencode/opencode.json").read_text())
        status["configured"] = cfg.get("model") == conf["routes"]["opencode2"]["configured"]
    except (OSError, ValueError, KeyError):
        status["configured"] = False
    status["cli"] = bool(
        shutil.which("opencode") or (Path.home() / ".opencode/bin/opencode").exists()
    )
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


def refresh_kimi(db, conf, snap):
    """One bounded metadata check on an expired managed profile. Never initiate login."""
    if snap["limits"].get("kimi", {}).get("issue") != "kimi_session_expired":
        return snap, "not_needed"
    profile = conf["routes"].get("kimi", {})
    if (
        conf["local_only"]
        or "kimi" in conf["excluded_agents"]
        or "kimi" in conf["worker_blocks"]
        or profile.get("billing") != "subscription"
        or profile.get("provider") != "kimi"
        or "kimi" not in snap["installed"]
        or not snap.get("kimi_default_ok")
    ):
        return snap, "not_eligible"
    tool = Path.home() / ".kimi-code/bin/kimi"
    try:
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run(
                [str(tool), "provider", "list"],
                cwd=cwd,
                timeout=10,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        if result.returncode:
            return snap, "client_unavailable"
    except (OSError, subprocess.SubprocessError):
        return snap, "client_unavailable"
    # Only the newly read Orca account windows and normal route checks can show availability.
    return discover(db, conf, False), "reread"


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
        running = experience.running(db)
        result["workload"] = dict(
            native_in_session=sum(
                r["mode"] == "native" and r["owner"] == digest(coordinator()) for r in running
            ),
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
                {
                    k: r[k]
                    for k in (
                        "id",
                        "dispatch",
                        "status",
                        "agent",
                        "kind",
                        "started",
                        "mode",
                        "billing",
                    )
                }
                for r in running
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
    untrusted = quota.get("uncertain_windows", [])
    if policy.get("pool"):
        applicable = ("session", "weekly", policy["pool"])
        windows = {k: v for k, v in windows.items() if k in applicable}
        untrusted = [k for k in untrusted if k in applicable]
    uncertain_route = False
    if billing == "local":
        local = snapshot["local"]
        if not (local["adapter"] and local["cli"] and local["configured"]):
            blockers.append("local_configuration_not_confirmed")
        if conf.get("platform_ssh") and not local.get("engine"):
            blockers.append("platform_unavailable")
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
        missing_windows = [k for k in policy.get("required_windows", []) if k not in windows]
        warnings.extend("missing_window:" + k for k in missing_windows)
        uncertain_route = (
            billing == "unknown"
            or bool(missing_windows)
            or quota.get("status") != "ok"
            or quota.get("uncertain_provider")
            or bool(untrusted)
            or not windows
            or any(not w["fresh"] for w in windows.values())
            or (policy.get("pool") and policy["pool"] not in windows)
            or ("included" in policy and model not in policy["included"])
        )
        for k, w in windows.items():
            if w["fresh"] and w["left_pct"] <= 0:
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
