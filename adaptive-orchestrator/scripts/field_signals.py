"""Extract compact observations from frozen orchestrator profiles."""

from statistics import median


_DEVELOPMENT_FAMILIES = {"queue", "quota", "browser", "inbox", "corpus"}
_EXTRA_KEYS = {"cold", "strict", "numbers"}


def _development_signal(row, family):
    if not row:
        return {}
    result = {
        "source": family,
        "n": 1,
        "accepted": bool(row["accepted"]),
        "passed": int(row["passed"]),
        "total": int(row["total"]),
        "s": row["s"],
        "check_s": row["check_s"],
    }
    if "missed" in row:
        result["missed"] = list(row["missed"])
    if "extra" in row:
        result["extra"] = {key: value for key, value in row["extra"].items() if key in _EXTRA_KEYS}
    return result


def _measurement_signal(rows, family, input_bytes):
    valid = [row for row in rows.values() if not row.get("excluded") and not row.get("infra")]
    if not valid:
        return {}

    if family == "code":
        selected = valid
    else:
        if input_bytes is None or input_bytes == 0:
            center = max(row["bytes"] for row in valid)
        else:
            center = input_bytes
        closest = min(valid, key=lambda row: (abs(row["bytes"] - center), row["bytes"]))
        length = closest["bytes"]
        selected = [row for row in valid if abs(row["bytes"] - length) <= length * 0.01]

    result = {
        "source": family,
        "n": len(selected),
        "passed": sum(row["passed"] for row in selected),
        "total": sum(row["total"] for row in selected),
        "s": round(median(row["s"] for row in selected), 3),
        "bytes": max(row["bytes"] for row in selected),
    }
    first_inputs = [row["first_input"] for row in selected if "first_input" in row]
    if first_inputs:
        result["first_input"] = max(first_inputs)
    if input_bytes is not None and input_bytes > 0:
        result["beyond"] = input_bytes > 1.01 * max(row["bytes"] for row in valid)
    return result


def signal(profile, family, input_bytes=None):
    """Return one explainable observation, or an empty dict when unmeasured."""
    if family in _DEVELOPMENT_FAMILIES:
        return _development_signal(profile.get("development", {}).get(family), family)
    if family == "tests":
        row = profile.get("test_quality")
        if not row:
            return {}
        return {
            "source": "mutations",
            "n": 1,
            "passed": row["detected"],
            "total": row["total"],
        }
    if family in {"code", "context"}:
        return _measurement_signal(profile.get(family, {}), family, input_bytes)
    return {}
