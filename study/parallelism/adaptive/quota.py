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
_MAX_NUMBER = 10 ** 12


def _number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 <= value <= _MAX_NUMBER
        and math.isfinite(value)
    )


def sources(run):
    if not isinstance(run, dict):
        raise ValueError("run must be a dict")

    usage = run.get("usage", [])
    if not isinstance(usage, list):
        raise ValueError("usage must be a list")

    result = []
    for item in usage:
        if not isinstance(item, dict):
            raise ValueError("usage entries must be dicts")

        agent = item.get("agent")
        billing = item.get("billing")
        attempts = item.get("attempts")
        if not isinstance(agent, str) or not agent:
            raise ValueError("agent must be a nonempty string")
        if not isinstance(billing, str) or not billing:
            raise ValueError("billing must be a nonempty string")
        if (
            not isinstance(attempts, int)
            or isinstance(attempts, bool)
            or not 1 <= attempts <= _MAX_NUMBER
        ):
            raise ValueError("invalid attempts")

        observed = item.get("observed", {})
        samples = item.get("samples", {})
        if not isinstance(observed, dict) or not isinstance(samples, dict):
            raise ValueError("observed and samples must be dicts")

        metrics = {}
        for name in _METRICS:
            has_observed = name in observed
            has_samples = name in samples
            if has_observed != has_samples:
                raise ValueError("metric observation and sample count must be paired")
            if not has_observed:
                continue

            value = observed[name]
            count = samples[name]
            if not _number(value):
                raise ValueError("invalid observed value")
            if name in _TOKEN_METRICS and not isinstance(value, int):
                raise ValueError("token observations must be integers")
            if (
                not isinstance(count, int)
                or isinstance(count, bool)
                or not 1 <= count <= attempts
            ):
                raise ValueError("invalid sample count")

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
