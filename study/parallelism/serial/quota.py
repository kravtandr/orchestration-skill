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


def _valid_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, int):
        return 0 <= value <= _MAX_NUMBER
    return math.isfinite(value) and 0 <= value <= _MAX_NUMBER


def _valid_integer(value, minimum, maximum):
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and minimum <= value <= maximum
    )


def sources(run):
    if not isinstance(run, dict):
        raise ValueError("invalid run")

    usage = run.get("usage", [])
    if not isinstance(usage, list):
        raise ValueError("invalid usage")

    result = []
    for item in usage:
        if not isinstance(item, dict):
            raise ValueError("invalid source")

        agent = item.get("agent")
        billing = item.get("billing")
        attempts = item.get("attempts")
        if not isinstance(agent, str) or not agent:
            raise ValueError("invalid agent")
        if not isinstance(billing, str) or not billing:
            raise ValueError("invalid billing")
        if not _valid_integer(attempts, 1, _MAX_NUMBER):
            raise ValueError("invalid attempts")

        observed = item.get("observed", {})
        samples = item.get("samples", {})
        if not isinstance(observed, dict) or not isinstance(samples, dict):
            raise ValueError("invalid metrics")

        metrics = {}
        for name in _METRICS:
            has_observed = name in observed
            has_samples = name in samples
            if has_observed != has_samples:
                raise ValueError("incomplete metric")

            if not has_observed:
                continue

            value = observed[name]
            count = samples[name]
            if name in _TOKEN_METRICS:
                if not _valid_integer(value, 0, _MAX_NUMBER):
                    raise ValueError("invalid token value")
            elif not _valid_number(value):
                raise ValueError("invalid metric value")
            if not _valid_integer(count, 1, attempts):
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
