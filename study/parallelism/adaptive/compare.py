"""Compare two completed Adaptive Orchestrator run JSON payloads."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Mapping, Optional, TextIO

import quota
import timing

_STATUS_RU = {
    "accepted": "принят",
    "defect": "дефект",
    "aborted": "прерван",
}
_METRIC_ORDER = (
    "input_tokens",
    "output_tokens",
    "cache_tokens",
    "cost",
    "quota_used_pct",
)


def _round3(value: float) -> float:
    return round(value, 3)


def _timing_view(summary: Mapping[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "wall_s": summary["wall_s"],
        "status": summary["status"],
        "first_pass": summary["first_pass"],
        "attempts": summary["attempts"],
        "work_s": _round3(summary["work_s"]),
        "busy_s": _round3(summary["busy_s"]),
        "parallel_s": _round3(summary["parallel_s"]),
        "peak": summary["peak"],
        "tail_s": _round3(summary["tail_s"]),
    }
    return out


def compare(before: Mapping[str, Any], after: Mapping[str, Any]) -> Dict[str, Any]:
    """Compare two runs; raises ValueError on invalid run dicts."""
    before_timing = timing.summarize(before)
    after_timing = timing.summarize(after)
    before_sources = quota.sources(before)
    after_sources = quota.sources(after)

    before_out = _timing_view(before_timing)
    before_out["sources"] = before_sources
    after_out = _timing_view(after_timing)
    after_out["sources"] = after_sources

    both_accepted = (
        before_timing["status"] == "accepted" and after_timing["status"] == "accepted"
    )

    speedup: Optional[float]
    saved_s: Optional[float]
    saved_pct: Optional[float]
    if both_accepted:
        raw_speedup = before_timing["wall_s"] / after_timing["wall_s"]
        raw_saved_s = before_timing["wall_s"] - after_timing["wall_s"]
        raw_saved_pct = 100.0 * raw_saved_s / before_timing["wall_s"]
        speedup = _round3(raw_speedup)
        saved_s = _round3(raw_saved_s)
        saved_pct = _round3(raw_saved_pct)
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


def _format_bool_ru(value: bool) -> str:
    return "да" if value else "нет"


def _format_timing_block(label: str, block: Mapping[str, Any]) -> List[str]:
    status = block["status"]
    status_ru = _STATUS_RU.get(status, status)
    lines = [
        f"## {label}",
        "",
        f"- Время на стене: {block['wall_s']} с",
        f"- Статус: {status_ru}",
        f"- С первого раза: {_format_bool_ru(block['first_pass'])}",
        f"- Попыток: {block['attempts']}",
        f"- Сумма длительностей: {block['work_s']} с",
        f"- Занятое время (объединение): {block['busy_s']} с",
        f"- Параллельное время: {block['parallel_s']} с",
        f"- Пик одновременных попыток: {block['peak']}",
        f"- Хвост: {block['tail_s']} с",
        "",
    ]
    sources = block.get("sources") or []
    if not sources:
        lines.append("Использование по источникам: нет данных.")
        lines.append("")
        return lines

    lines.append("### Использование по источникам")
    lines.append("")
    for entry in sources:
        agent = entry["agent"]
        billing = entry["billing"]
        attempts = entry["attempts"]
        lines.append(f"- {agent} / {billing} (попыток: {attempts})")
        metrics = entry.get("metrics") or {}
        ordered_names = [n for n in _METRIC_ORDER if n in metrics]
        extra = sorted(k for k in metrics if k not in _METRIC_ORDER)
        for name in ordered_names + extra:
            metric = metrics[name]
            value = metric["value"]
            samples = metric["samples"]
            lines.append(f"  - {name}: {value} (выборок: {samples}/{attempts})")
        lines.append("")
    return lines


def format_markdown(result: Mapping[str, Any]) -> str:
    """Render a Russian Markdown report from a compare() result."""
    parts: List[str] = ["# Сравнение запусков", ""]
    parts.extend(_format_timing_block("До", result["before"]))
    parts.extend(_format_timing_block("После", result["after"]))

    parts.append("## Сравнение")
    parts.append("")
    if result["accepted"]:
        parts.append(f"- Ускорение: {result['speedup']}")
        parts.append(f"- Экономия времени: {result['saved_s']} с")
        parts.append(f"- Экономия, %: {result['saved_pct']}")
    else:
        parts.append("Нет сравнения")
    parts.append("")
    return "\n".join(parts)


def _load_run(path: str) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("run must be a JSON object")
    return data


def _fail(stderr: TextIO) -> int:
    print("Invalid input.", file=stderr)
    return 2


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    markdown = False
    if "--markdown" in args:
        if args.count("--markdown") != 1:
            return _fail(sys.stderr)
        args.remove("--markdown")
        markdown = True
    if len(args) != 2:
        return _fail(sys.stderr)

    before_path, after_path = args[0], args[1]
    try:
        before_run = _load_run(before_path)
        after_run = _load_run(after_path)
        result = compare(before_run, after_run)
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        return _fail(sys.stderr)

    if markdown:
        text = format_markdown(result)
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")
    else:
        json.dump(result, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())