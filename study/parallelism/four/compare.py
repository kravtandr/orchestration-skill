"""Compare two Adaptive Orchestrator team-stats runs (offline)."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, Optional

import quota
import timing

_CLI_ERROR = "Ошибка обработки входных данных."


def _round3(value: float) -> float:
    return round(value, 3)


def compare(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("runs must be dicts")

    before_timing = timing.summarize(before)
    after_timing = timing.summarize(after)
    before_sources = quota.sources(before)
    after_sources = quota.sources(after)

    before_out = {**before_timing, "sources": before_sources}
    after_out = {**after_timing, "sources": after_sources}

    both_accepted = (
        before_timing.get("status") == "accepted"
        and after_timing.get("status") == "accepted"
    )

    speedup: Optional[float]
    saved_s: Optional[float]
    saved_pct: Optional[float]

    if both_accepted:
        b_wall = before_timing["wall_s"]
        a_wall = after_timing["wall_s"]
        if not isinstance(b_wall, (int, float)) or not isinstance(a_wall, (int, float)):
            raise ValueError("invalid wall_s")
        if b_wall <= 0 or a_wall <= 0:
            raise ValueError("wall_s must be positive")
        raw_saved = b_wall - a_wall
        speedup = _round3(b_wall / a_wall)
        saved_s = _round3(raw_saved)
        saved_pct = _round3(100.0 * raw_saved / b_wall)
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


def _status_label(status: str) -> str:
    labels = {
        "accepted": "принят",
        "defect": "дефект",
        "aborted": "прерван",
    }
    return labels.get(status, status)


def _first_pass_label(first_pass: bool) -> str:
    return "да" if first_pass else "нет"


def _format_raw_num(value: Any) -> str:
    """Observed or input timings (e.g. wall_s); never rounded."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, int):
        return str(value)
    return repr(value)


def _format_computed_num(value: Any) -> str:
    """Summarized timings and comparison ratios; 3 decimal places."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, int):
        return str(value)
    text = f"{round(value, 3):.3f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _timing_section(title: str, summary: Dict[str, Any]) -> list[str]:
    lines = [
        f"## {title}",
        "",
        f"- Время на стене: {_format_raw_num(summary.get('wall_s'))} с",
        f"- Статус: {_status_label(summary.get('status', ''))}",
        f"- С первого прохода: {_first_pass_label(summary.get('first_pass', False))}",
        f"- Попыток: {summary.get('attempts')}",
        f"- Суммарная работа: {_format_computed_num(summary.get('work_s'))} с",
        f"- Занятое время: {_format_computed_num(summary.get('busy_s'))} с",
        f"- Параллельное время: {_format_computed_num(summary.get('parallel_s'))} с",
        f"- Пик активных: {summary.get('peak')}",
        f"- Хвост: {_format_computed_num(summary.get('tail_s'))} с",
        "",
    ]
    return lines


def _metric_lines(sources: list) -> list[str]:
    lines: list[str] = []
    if not sources:
        lines.append("- Использование: нет данных")
        lines.append("")
        return lines
    lines.append("- Использование по источникам:")
    for entry in sources:
        agent = entry.get("agent", "other")
        billing = entry.get("billing", "other")
        attempts = entry.get("attempts", 0)
        lines.append(f"  - Агент `{agent}`, биллинг `{billing}`, попыток: {attempts}")
        metrics = entry.get("metrics") or {}
        if not metrics:
            lines.append("    - Метрики: нет")
            continue
        for name in sorted(metrics.keys()):
            m = metrics[name]
            val = m.get("value")
            samples = m.get("samples")
            complete = m.get("complete")
            comp = "полные" if complete else "частичные"
            lines.append(
                f"    - {name}: значение {_format_raw_num(val)}, "
                f"выборки {samples}/{attempts} ({comp})"
            )
    lines.append("")
    return lines


def render_markdown(result: Dict[str, Any]) -> str:
    lines = ["# Сравнение запусков", ""]
    lines.extend(_timing_section("До", result["before"]))
    lines.extend(_metric_lines(result["before"].get("sources") or []))
    lines.extend(_timing_section("После", result["after"]))
    lines.extend(_metric_lines(result["after"].get("sources") or []))

    lines.append("## Сравнение")
    lines.append("")
    if not result.get("accepted"):
        lines.append("Нет сравнения")
    else:
        lines.append(f"- Ускорение: {_format_computed_num(result.get('speedup'))}")
        saved = result.get("saved_s")
        pct = result.get("saved_pct")
        lines.append(
            f"- Экономия времени: {_format_computed_num(saved)} с "
            f"({_format_computed_num(pct)}%)"
        )
    lines.append("")
    return "\n".join(lines)


def _load_run(path: str) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("root must be object")
    return data


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    markdown = False
    if "--markdown" in args:
        args.remove("--markdown")
        markdown = True
    if len(args) != 2:
        print(_CLI_ERROR, file=sys.stderr)
        return 2
    try:
        before = _load_run(args[0])
        after = _load_run(args[1])
        result = compare(before, after)
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        print(_CLI_ERROR, file=sys.stderr)
        return 2

    if markdown:
        text = render_markdown(result)
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")
    else:
        json.dump(result, sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())