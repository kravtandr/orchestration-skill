"""Validate usage without aggregating independent observations."""

_AGENTS = ("codex", "kimi", "cursor", "opencode2", "coordinator")
_BILLING = ("subscription", "local", "current", "metered", "unknown")
_METRICS = ("input_tokens", "output_tokens", "cache_tokens", "cost", "quota_used_pct")


def _label(value, allowed):
    if not isinstance(value, str) or not value:
        raise ValueError("Invalid label")
    return value if value in allowed else "other"


def _count(value, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError("Invalid count")
    return value


def _source(item):
    if not isinstance(item, dict):
        raise ValueError("Invalid source")
    attempts = _count(item.get("attempts"), 10**12)
    observed = item.get("observed", {})
    samples = item.get("samples", {})
    if not isinstance(observed, dict) or not isinstance(samples, dict):
        raise ValueError("Invalid measurements")

    metrics = {}
    for key in _METRICS:
        if key not in observed and key not in samples:
            continue
        value = observed.get(key)
        if (type(value) not in (int, float) or not 0 <= value <= 10**12
                or (key.endswith("_tokens") and type(value) is not int)):
            raise ValueError("Invalid measurement")
        count = _count(samples.get(key), attempts)
        metrics[key] = {"value": value, "samples": count, "complete": count == attempts}
    return {
        "agent": _label(item.get("agent"), _AGENTS),
        "billing": _label(item.get("billing"), _BILLING),
        "attempts": attempts, "metrics": metrics,
    }


def sources(run):
    if not isinstance(run, dict) or not isinstance(run.get("usage", []), list):
        raise ValueError("Invalid usage")
    return [_source(item) for item in run.get("usage", [])]
