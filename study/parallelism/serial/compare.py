"""Compare two Adaptive Orchestrator team-stats runs (offline JSON)."""

from __future__ import annotations

import json
import sys

import quota
import timing

_METRIC_NAMES = (
    "input_tokens",
    "output_tokens",
    "cache_tokens",
    "cost",
    "quota_used_pct",
)


def compare(before: dict, after: dict) -> dict:
    """Summarize two runs and compute before/after comparison metrics."""
    before_timing = timing.summarize(before)
    after_timing = timing.summarize(after)
    before_sources = quota.sources(before)
    after_sources = quota.sources(after)

    before_out = dict(before_timing)
    before_out["sources"] = before_sources
    after_out = dict(after_timing)
    after_out["sources"] = after_sources

    both_accepted = (
        before_timing["status"] == "accepted"
        and after_timing["status"] == "accepted"
    )

    if both_accepted:
        bw = before_timing["wall_s"]
        aw = after_timing["wall_s"]
        speedup = round(bw / aw, 3)
        saved_s = round(bw - aw, 3)
        saved_pct = round(100.0 * (bw - aw) / bw, 3)
    else:
        speedup = None
        saved_s = None
        saved_pct = None

    return {
        "before": before_out,
        "after": after_out,
        "accepted": both_accepted,
        "speedup": speedup,
        "saved_s": saved_s,
        "saved_pct": saved_pct,
    }


def _first_pass_label(first_pass: bool) -> str:
    return "да" if first_pass else "нет"


def _format_run_section(title: str, summary: dict) -> list[str]:
    lines = [
        f"## {title}",
        "",
        f"- wall_s: {summary['wall_s']}",
        f"- work_s: {summary['work_s']}",
        f"- busy_s: {summary['busy_s']}",
        f"- parallel_s: {summary['parallel_s']}",
        f"- peak: {summary['peak']}",
        f"- tail_s: {summary['tail_s']}",
        f"- attempts: {summary['attempts']}",
        f"- status: {summary['status']}",
        f"- first_pass: {_first_pass_label(summary['first_pass'])}",
        "",
    ]
    return lines


def _format_sources_section(title: str, sources: list) -> list[str]:
    lines = [f"## {title}", ""]
    if not sources:
        lines.append("_нет данных об использовании_")
        lines.append("")
        return lines
    for entry in sources:
        lines.append(f"### {entry['agent']} / {entry['billing']}")
        lines.append(f"- attempts: {entry['attempts']}")
        metrics = entry.get("metrics") or {}
        for name in _METRIC_NAMES:
            if name not in metrics:
                continue
            m = metrics[name]
            samples = m["samples"]
            attempts = entry["attempts"]
            lines.append(
                f"- {name}: {m['value']} ({samples}/{attempts})"
            )
        lines.append("")
    return lines


def format_markdown(result: dict) -> str:
    """Render comparison result as a Russian Markdown report."""
    parts = ["# Сравнение запусков", ""]
    parts.extend(_format_run_section("До", result["before"]))
    parts.extend(_format_run_section("После", result["after"]))

    parts.append("## Сравнение")
    parts.append("")
    if result["accepted"]:
        parts.append(f"- speedup: {result['speedup']}")
        parts.append(f"- saved_s: {result['saved_s']}")
        parts.append(f"- saved_pct: {result['saved_pct']}")
    else:
        parts.append("Нет сравнения")
    parts.append("")

    parts.extend(
        _format_sources_section("Использование (до)", result["before"]["sources"])
    )
    parts.extend(
        _format_sources_section("Использование (после)", result["after"]["sources"])
    )

    return "\n".join(parts).rstrip() + "\n"


def _load_run(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _cli_error(message: str) -> None:
    sys.stderr.write(message + "\n")
    raise SystemExit(2)


def main(argv: list[str] | None = None) -> None:
    if argv is None:
        argv = sys.argv[1:]

    markdown = False
    positional: list[str] = []
    for arg in argv:
        if arg == "--markdown":
            markdown = True
        elif arg.startswith("-"):
            _cli_error("invalid arguments")
        else:
            positional.append(arg)

    if len(positional) != 2:
        _cli_error("invalid arguments")

    before_path, after_path = positional
    try:
        before = _load_run(before_path)
        after = _load_run(after_path)
        if not isinstance(before, dict) or not isinstance(after, dict):
            raise ValueError("invalid run")
        result = compare(before, after)
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        _cli_error("invalid input")

    if markdown:
        sys.stdout.write(format_markdown(result))
    else:
        json.dump(result, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")


if __name__ == "__main__":
    main()