"""Comparable token counts, not prices or estimated subscription percentages."""

from runtime import require

HOST = ("host_input_tokens", "host_cache_tokens", "host_output_tokens")


def host_args(parser):
    for key in HOST:
        parser.add_argument("--" + key.replace("_", "-"), type=int)


def host_totals(args):
    values = {k: getattr(args, k) for k in HOST if getattr(args, k) is not None}
    if values:
        count = units(values, "host_")
        require(
            count is not None and 0 < count < 2**53,
            "Provide full host totals including cache (a subset of input) and output",
        )
    return values


def units(values, prefix=""):
    triple = [values.get(prefix + k) for k in ("input_tokens", "cache_tokens", "output_tokens")]
    if any(type(v) not in (float, int) or v < 0 or not float(v).is_integer() for v in triple):
        return None
    total, cached, output = triple
    if cached > total:
        return None
    return int(total - cached + output)


def breakdown(host, buckets):
    # Host totals are inclusive of its own blocks, even when there is no
    # coordinator job. Do not add individual coordinator entries again.
    coordinator = units(host, "host_")
    workers = 0
    for b in buckets:
        if b["agent"] == "coordinator" or b["billing"] == "local":
            continue
        if b.get("incomplete_tokens") or not all(
            b["samples"].get(k) == b["attempts"]
            for k in ("input_tokens", "cache_tokens", "output_tokens")
        ):
            workers = None
            break
        value = units(b["observed"])
        if value is None:
            workers = None
            break
        workers += value
    total = None if workers is None or coordinator is None else workers + coordinator
    return dict(host=coordinator, nonlocal_workers=workers, total=total)
