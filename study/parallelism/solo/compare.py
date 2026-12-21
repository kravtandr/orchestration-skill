"""Offline comparison of two team stats JSON files."""

import json
import math
import sys

import quota
import timing


def _summary(run):
    return {**timing.summarize(run), "sources": quota.sources(run)}


def compare(before, after):
    left, right = _summary(before), _summary(after)
    accepted = left["status"] == right["status"] == "accepted"
    speedup = saved = percent = None
    if accepted:
        a, b = left["wall_s"], right["wall_s"]
        delta = a - b
        speedup = round(a / b, 3)
        saved = round(delta, 3)
        percent = round(100 * delta / a, 3)
        if not math.isfinite(speedup) or not math.isfinite(percent):
            raise ValueError("Comparison out of range")
    return {
        "before": left, "after": right, "accepted": accepted,
        "speedup": speedup, "saved_s": saved, "saved_pct": percent,
    }


def _markdown(result):
    lines = ["# Сравнение запусков", ""]
    if result["accepted"]:
        lines.append(f"Ускорение ×{result['speedup']}. "
                     f"Экономия {result['saved_s']:+} с ({result['saved_pct']:+}%).")
    else:
        lines.append("Нет сравнения")

    for key, title in (("before", "До"), ("after", "После")):
        run = result[key]
        first = "да" if run["first_pass"] else "нет"
        lines.extend([
            "", f"## {title}", "",
            f"- Статус {run['status']}, с первой попытки — {first}",
            f"- Попыток {run['attempts']}, пик одновременных попыток {run['peak']}",
            f"- Общее время {run['wall_s']} с, сумма длительностей {run['work_s']} с",
            f"- В работе {run['busy_s']} с, параллельно {run['parallel_s']} с",
            f"- После последней попытки {run['tail_s']} с",
            "", "### Расход по источникам", "",
        ])
        if not run["sources"]:
            lines.append("Нет данных")
        for source in run["sources"]:
            count = source["attempts"]
            lines.append(f"- {source['agent']} / {source['billing']} — попыток {count}")
            if not source["metrics"]:
                lines.append("  - Нет измерений")
            for name, metric in source["metrics"].items():
                lines.append(f"  - `{name}` — {metric['value']} "
                             f"({metric['samples']}/{count})")
    return "\n".join(lines)


def _reject_constant(_):
    raise ValueError("Invalid JSON")


def _read(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream, parse_constant=_reject_constant)


def _main(args):
    try:
        if (len(args) not in (2, 3) or (len(args) == 3 and args[2] != "--markdown")
                or any(arg.startswith("-") for arg in args[:2])):
            raise ValueError("Invalid arguments")
        result = compare(_read(args[0]), _read(args[1]))
        output = (_markdown(result) if len(args) == 3
                  else json.dumps(result, allow_nan=False))
    except (ValueError, OSError, RecursionError, OverflowError):
        print("Invalid arguments or input.", file=sys.stderr)
        return 2
    sys.stdout.buffer.write((output + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
