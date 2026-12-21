import math


_AGENTS = {"codex", "kimi", "cursor", "opencode2", "coordinator"}
_BILLING = {"subscription", "local", "current", "metered", "unknown"}
_METRICS = (
    "input_tokens",
    "output_tokens",
    "cache_tokens",
    "cost",
    "quota_used_pct",
)
_TOKEN_METRICS = {"input_tokens", "output_tokens", "cache_tokens"}
_MAX_VALUE = 10 ** 12


def _is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 <= value <= _MAX_VALUE
        and math.isfinite(value)
    )


def _validated_observed(name, value):
    if not _is_number(value):
        raise ValueError("invalid observed metric")
    if name in _TOKEN_METRICS and not isinstance(value, int):
        raise ValueError("token observations must be integers")
    return value


def _validated_samples(value, attempts):
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= attempts
    ):
        raise ValueError("invalid sample count")
    return value


def sources(run):
    if not isinstance(run, dict):
        raise ValueError("run must be an object")
    if "usage" not in run:
        return []
    usage = run["usage"]
    if not isinstance(usage, list):
        raise ValueError("usage must be a list")

    result = []
    for item in usage:
        if not isinstance(item, dict):
            raise ValueError("usage entries must be objects")
        agent = item.get("agent")
        billing = item.get("billing")
        attempts = item.get("attempts")
        if not isinstance(agent, str) or not agent:
            raise ValueError("invalid agent")
        if not isinstance(billing, str) or not billing:
            raise ValueError("invalid billing")
        if (
            not isinstance(attempts, int)
            or isinstance(attempts, bool)
            or not 1 <= attempts <= _MAX_VALUE
        ):
            raise ValueError("invalid attempts")

        observed = item.get("observed", {})
        samples = item.get("samples", {})
        if not isinstance(observed, dict) or not isinstance(samples, dict):
            raise ValueError("observed and samples must be objects")

        metrics = {}
        for name in _METRICS:
            has_observed = name in observed
            has_samples = name in samples
            if has_observed != has_samples:
                raise ValueError("observed metric and sample count must be paired")
            if not has_observed:
                continue
            value = _validated_observed(name, observed[name])
            count = _validated_samples(samples[name], attempts)
            metrics[name] = {
                "value": value,
                "samples": count,
                "complete": count == attempts,
            }

        result.append({
            "agent": agent if agent in _AGENTS else "other",
            "billing": billing if billing in _BILLING else "other",
            "attempts": attempts,
            "metrics": metrics,
        })
    return result
